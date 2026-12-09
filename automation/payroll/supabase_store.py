"""
Supabase PostgREST & Auth data-access layer for TS Global Payroll.
All database operations execute with the signed-in HR/Admin user's JWT so
Postgres Row-Level Security (RLS) is enforced on every call.
"""

import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from supabase import Client, create_client

from .config import SUPABASE_PUBLISHABLE_KEY, SUPABASE_URL
from .db import (
    DOC_CHECKLIST_MASTER,
    compute_month_calendar_stats,
    compute_provisional_deadline,
    compute_salary_breakdown,
    month_bounds,
    normalize_gender,
    prev_date_str,
    to_db_employee_category,
    to_ui_manpower_type,
)


class StoreError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class SupabaseAuthService:
    """Handles Supabase Auth sign-in, session refresh, and HR/Admin role verification."""

    @staticmethod
    def _new_client() -> Client:
        return create_client(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY)

    @classmethod
    def _fetch_roles(cls, access_token: str, user_id: str) -> list[str]:
        sb = cls._new_client()
        sb.postgrest.auth(access_token)
        res = sb.table("user_roles").select("role").eq("user_id", user_id).execute()
        return [str(r.get("role") or "").lower() for r in (res.data or [])]

    @classmethod
    def sign_in(cls, email: str, password: str) -> dict[str, Any]:
        sb = cls._new_client()
        try:
            auth_res = sb.auth.sign_in_with_password({"email": email.strip(), "password": password})
        except Exception as exc:
            raise StoreError(f"Sign-in failed: {exc}", 401) from exc

        session = getattr(auth_res, "session", None)
        user = getattr(auth_res, "user", None)
        if not session or not user:
            raise StoreError("Invalid email or password.", 401)

        roles = cls._fetch_roles(session.access_token, user.id)
        if not any(r in ("admin", "hr") for r in roles):
            raise StoreError("Access denied: admin or hr role is required.", 403)

        return {
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
            "expires_at": int(getattr(session, "expires_at", None) or (time.time() + 3500)),
            "user_id": user.id,
            "email": user.email,
            "roles": roles,
        }

    @classmethod
    def refresh(cls, refresh_token: str) -> dict[str, Any]:
        sb = cls._new_client()
        try:
            auth_res = sb.auth.refresh_session(refresh_token)
        except Exception as exc:
            raise StoreError(f"Session expired: {exc}", 401) from exc

        session = getattr(auth_res, "session", None)
        user = getattr(auth_res, "user", None)
        if not session or not user:
            raise StoreError("Session refresh failed.", 401)

        roles = cls._fetch_roles(session.access_token, user.id)
        if not any(r in ("admin", "hr") for r in roles):
            raise StoreError("Access denied: admin or hr role is required.", 403)

        return {
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
            "expires_at": int(getattr(session, "expires_at", None) or (time.time() + 3500)),
            "user_id": user.id,
            "email": user.email,
            "roles": roles,
        }

    @classmethod
    def verify_bearer(cls, access_token: str) -> dict[str, Any]:
        sb = cls._new_client()
        try:
            user_res = sb.auth.get_user(access_token)
        except Exception as exc:
            raise StoreError(f"Invalid session token: {exc}", 401) from exc
        user = getattr(user_res, "user", None)
        if not user:
            raise StoreError("Invalid or expired session token.", 401)

        roles = cls._fetch_roles(access_token, user.id)
        if not any(r in ("admin", "hr") for r in roles):
            raise StoreError("Access denied: admin or hr role is required.", 403)

        return {
            "access_token": access_token,
            "user_id": user.id,
            "email": user.email,
            "roles": roles,
        }


def _serialize_client(row: dict) -> dict:
    d = dict(row)
    d["client_id"] = d["id"]
    return d


def _serialize_site(row: dict) -> dict:
    d = dict(row)
    d["site_id"] = d["id"]
    d["skill_floors_json"] = json.dumps(d.get("skill_floors") or {})
    d["pt_slab_json"] = json.dumps(d.get("pt_slabs") or [])
    d["bank_template_json"] = json.dumps(d.get("bank_template") or {})
    return d


def _serialize_run(row: dict) -> dict:
    """Normalizes payroll_run_header rows with both DB names and UI aliases."""
    d = dict(row)
    d["run_id"] = d.get("id")
    status = d.get("payroll_lock_status") or d.get("run_status") or "DRAFT"
    d["payroll_lock_status"] = status
    d["run_status"] = status
    d["total_headcount"] = int(d.get("total_employees") or d.get("total_headcount") or 0)
    d["cleared_headcount"] = int(d.get("cleared_employees") or d.get("cleared_headcount") or 0)
    d["hold_headcount"] = int(d.get("hold_employees") or d.get("hold_headcount") or 0)
    d["total_gross"] = float(d.get("total_earn_gross") or d.get("total_gross") or 0.0)
    for k in ("total_earn_gross", "total_ot_pay", "total_net_payable", "cleared_net_payable", "hold_net_payable"):
        if k in d and d[k] is not None:
            d[k] = float(d[k])
    return d


def _serialize_cycle(row: dict) -> dict:
    d = dict(row)
    d["cycle_id"] = d["id"]
    return d


def _serialize_head(row: dict) -> dict:
    d = dict(row)
    d["head_id"] = d["id"]
    return d


def _serialize_sal(row: dict, emp_code: str | None = None) -> dict:
    d = dict(row)
    d["structure_id"] = d["id"]
    if emp_code:
        d["employee_code"] = emp_code
    d["floor_variance_flag"] = 1 if d.get("floor_variance_flag") else 0
    d["is_current"] = 1 if d.get("is_current") else 0
    for k in ("per_day_contract_rate", "gross_salary", "basic_vda", "hra", "bonus", "leave_amt", "other_earnings", "floor_variance_amt"):
        if k in d and d[k] is not None:
            d[k] = float(d[k])
    return d


class CloudStore:
    """PostgREST-backed repository authenticated as the current HR/Admin user."""

    def __init__(self, access_token: str, user_email: str = "HR_ADMIN", user_id: str | None = None):
        self.access_token = access_token
        self.user_email = user_email
        self.user_id = user_id
        if access_token and access_token.startswith("sb_secret_"):
            self.sb = create_client(SUPABASE_URL, access_token)
        else:
            self.sb = create_client(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY)
            if access_token:
                self.sb.postgrest.auth(access_token)

    def _fetch_all(self, table: str, select: str = "*", filters: list[tuple] | None = None, order_col: str | None = None, desc: bool = False) -> list[dict]:
        rows: list[dict] = []
        offset = 0
        page_size = 1000
        while True:
            q = self.sb.table(table).select(select)
            for op, col, val in (filters or []):
                if op == "eq":
                    q = q.eq(col, val)
                elif op == "in":
                    q = q.in_(col, val)
                elif op == "gte":
                    q = q.gte(col, val)
                elif op == "lte":
                    q = q.lte(col, val)
                elif op == "is":
                    q = q.is_(col, val)
            if order_col:
                q = q.order(order_col, desc=desc)
            res = q.range(offset, offset + page_size - 1).execute()
            batch = res.data or []
            rows.extend(batch)
            if len(batch) < page_size:
                break
            offset += page_size
        return rows

    def log_audit(
        self,
        client_id: int | None,
        entity_type: str,
        entity_id: Any,
        action: str,
        actor: str | None = None,
        old_val: Any = None,
        new_val: Any = None,
        reason: str | None = None,
    ) -> None:
        self.sb.table("payroll_audit_logs").insert(
            {
                "client_id": client_id,
                "entity_type": entity_type,
                "entity_id": str(entity_id),
                "action": action,
                "actor": actor or self.user_email,
                "old_value": old_val,
                "new_value": new_val,
                "reason": reason,
            }
        ).execute()

    def get_lookups(self) -> dict[str, dict]:
        depts = {r["id"]: r for r in self._fetch_all("departments", "*")}
        desigs = {r["id"]: r for r in self._fetch_all("designations", "*")}
        locs = {r["id"]: r for r in self._fetch_all("locations", "*")}
        companies = {r["id"]: r for r in self._fetch_all("companies", "*")}
        return {"depts": depts, "desigs": desigs, "locs": locs, "companies": companies}

    def _resolve_designation_id(self, designation_name: str | None, lookups: dict) -> int | None:
        if not designation_name:
            return None
        target = designation_name.strip().upper()
        for did, d in lookups["desigs"].items():
            if (d.get("designation_name") or "").strip().upper() == target or (d.get("designation_code") or "").strip().upper() == target:
                return did
        ins = self.sb.table("designations").insert({"designation_code": target, "designation_name": designation_name.strip()}).execute()
        return ins.data[0]["id"] if ins.data else None

    def _resolve_department_id(self, dept_name: str | None, lookups: dict) -> int | None:
        if not dept_name:
            return next(iter(lookups["depts"].keys()), None)
        target = dept_name.strip().upper()
        for did, d in lookups["depts"].items():
            if (d.get("short_name") or "").strip().upper() == target or (d.get("full_name") or "").strip().upper() == target:
                return did
        ins = self.sb.table("departments").insert({"short_name": target[:30], "full_name": dept_name.strip()}).execute()
        return ins.data[0]["id"] if ins.data else None

    # ------------------------------------------------------------------
    # Clients, Sites & Payroll Cycles
    # ------------------------------------------------------------------

    def list_clients(self) -> list[dict]:
        rows = self._fetch_all("clients", "*", [("eq", "is_active", True)], order_col="id")
        return [_serialize_client(r) for r in rows]

    def list_all_sites(self, entity_code: str | None = None, client_id: int | None = None) -> list[dict]:
        filters = [("eq", "is_active", True)]
        if client_id:
            filters.append(("eq", "client_id", int(client_id)))
        if entity_code and entity_code != "ALL":
            filters.append(("eq", "entity_code", entity_code.upper()))
        rows = self._fetch_all("site_rule_master", "*", filters, order_col="id")
        return [_serialize_site(r) for r in rows]

    def list_sites(self, client_id: int) -> list[dict]:
        return self.list_all_sites(client_id=client_id)

    def get_site(self, site_id: int) -> dict | None:
        res = self.sb.table("site_rule_master").select("*").eq("id", site_id).execute()
        return _serialize_site(res.data[0]) if res.data else None

    def create_client_with_site(self, data: dict) -> dict:
        client_code = (data.get("client_code") or "").strip().upper().replace(" ", "_")
        client_name = (data.get("client_name") or "").strip()
        site_code = (data.get("site_code") or "").strip().upper().replace(" ", "-")
        site_name = (data.get("site_name") or "").strip()
        if not client_code or not client_name or not site_code or not site_name:
            raise StoreError("Client code, client name, site code, and site name are required.")

        dup = self.sb.table("clients").select("id").eq("client_code", client_code).execute()
        if dup.data:
            raise StoreError(f"Client code '{client_code}' already exists.")

        c_payload = {
            "client_code": client_code,
            "client_name": client_name,
            "entity_code": (data.get("entity_code") or "AIPL").strip().upper(),
            "rc_no": (data.get("rc_no") or "").strip() or None,
            "contact_person": (data.get("contact_person") or "").strip() or None,
            "contact_email": (data.get("contact_email") or "").strip() or None,
            "location": (data.get("location") or "").strip() or None,
        }
        c_res = self.sb.table("clients").insert(c_payload).execute()
        client_id = c_res.data[0]["id"]

        s_res = self.sb.table("site_rule_master").insert(
            {
                "client_id": client_id,
                "site_code": site_code,
                "site_name": site_name,
                "department_default": (data.get("department_default") or site_code).strip(),
                "default_shift_hrs": float(data.get("default_shift_hrs") or 8.0),
                "ot_multiplier": float(data.get("ot_multiplier") or 1.0),
                "entity_code": (data.get("entity_code") or "AIPL").strip().upper(),
                "po_no": (data.get("po_no") or "").strip() or None,
                "clra_license_no": (data.get("clra_license_no") or "").strip() or None,
                "labour_cap": int(data.get("labour_cap") or 100),
                "site_incharge": (data.get("site_incharge") or "").strip() or None,
                "site_location": (data.get("site_location") or data.get("location") or "").strip() or None,
                "nature_of_work": (data.get("nature_of_work") or "").strip() or None,
                "manpower_mode": (data.get("manpower_mode") or "BOTH").strip().upper(),
            }
        ).execute()
        site_id = s_res.data[0]["id"]

        heads_payload = [
            {"client_id": client_id, "head_code": code, "head_name": name, "sort_order": order}
            for code, name, order in [
                ("ADVANCE", "Salary Advance Recovery", 10),
                ("COLONY_MESS", "Colony / Mess Bill Deduction", 20),
                ("PPE_DAMAGE", "PPE / Tool Damage Recovery", 30),
                ("PENALTY", "Safety / Disciplinary Penalty", 40),
                ("OTHER", "Other Debit / Adjustment", 50),
            ]
        ]
        self.sb.table("deduction_head_master").insert(heads_payload).execute()
        self.log_audit(client_id, "CLIENT", client_id, "CREATE_CLIENT", new_val=data)
        return {"client_id": client_id, "site_id": site_id}

    def create_site(self, data: dict) -> dict:
        client_id = data.get("client_id")
        site_code = (data.get("site_code") or "").strip().upper().replace(" ", "-")
        site_name = (data.get("site_name") or "").strip()
        if not client_id or not site_code or not site_name:
            raise StoreError("client_id, site_code, and site_name are required.")

        dup = self.sb.table("site_rule_master").select("id").eq("client_id", client_id).eq("site_code", site_code).execute()
        if dup.data:
            raise StoreError(f"Site code '{site_code}' already exists for this client.")

        s_res = self.sb.table("site_rule_master").insert(
            {
                "client_id": client_id,
                "site_code": site_code,
                "site_name": site_name,
                "department_default": (data.get("department_default") or site_code).strip(),
                "default_shift_hrs": float(data.get("default_shift_hrs") or 8.0),
                "ot_multiplier": float(data.get("ot_multiplier") or 1.0),
                "entity_code": (data.get("entity_code") or "AIPL").strip().upper(),
                "po_no": (data.get("po_no") or "").strip() or None,
                "clra_license_no": (data.get("clra_license_no") or "").strip() or None,
                "labour_cap": int(data.get("labour_cap") or 100),
                "site_incharge": (data.get("site_incharge") or "").strip() or None,
                "site_location": (data.get("site_location") or "").strip() or None,
                "nature_of_work": (data.get("nature_of_work") or "").strip() or None,
                "manpower_mode": (data.get("manpower_mode") or "BOTH").strip().upper(),
            }
        ).execute()
        site_id = s_res.data[0]["id"]
        self.log_audit(client_id, "SITE", site_id, "CREATE_SITE", new_val=data)
        return {"site_id": site_id}

    def update_site_rules(self, site_id: int, data: dict) -> None:
        old = self.get_site(site_id)
        if not old:
            raise StoreError("Site not found.", 404)

        def _jsonb_val(key_new: str, key_legacy: str):
            val = data.get(key_new, data.get(key_legacy, old.get(key_new)))
            if isinstance(val, str):
                return json.loads(val)
            return val

        payload = {
            "site_name": data.get("site_name", old["site_name"]),
            "default_shift_hrs": float(data.get("default_shift_hrs", old["default_shift_hrs"])),
            "ot_multiplier": float(data.get("ot_multiplier", old["ot_multiplier"])),
            "ot_base": data.get("ot_base", old["ot_base"]),
            "sunday_wop_rule": data.get("sunday_wop_rule", old["sunday_wop_rule"]),
            "pf_wage_cap": float(data.get("pf_wage_cap", old["pf_wage_cap"])),
            "pf_emp_pct": float(data.get("pf_emp_pct", old["pf_emp_pct"])),
            "pf_empr_pct": float(data.get("pf_empr_pct", old["pf_empr_pct"])),
            "esic_wage_cap": float(data.get("esic_wage_cap", old["esic_wage_cap"])),
            "esic_emp_pct": float(data.get("esic_emp_pct", old["esic_emp_pct"])),
            "esic_empr_pct": float(data.get("esic_empr_pct", old["esic_empr_pct"])),
            "basic_vda_pct": float(data.get("basic_vda_pct", old["basic_vda_pct"])),
            "hra_pct_of_basic": float(data.get("hra_pct_of_basic", old["hra_pct_of_basic"])),
            "bonus_pct_of_basic": float(data.get("bonus_pct_of_basic", old["bonus_pct_of_basic"])),
            "leave_pct_of_basic": float(data.get("leave_pct_of_basic", old["leave_pct_of_basic"])),
            "skill_floors": _jsonb_val("skill_floors", "skill_floors_json"),
            "pt_slabs": _jsonb_val("pt_slabs", "pt_slab_json"),
            "entity_code": (data.get("entity_code") or old.get("entity_code") or "AIPL").upper(),
            "po_no": data.get("po_no", old.get("po_no")),
            "clra_license_no": data.get("clra_license_no", old.get("clra_license_no")),
            "labour_cap": int(data.get("labour_cap", old.get("labour_cap") or 100)),
            "site_incharge": data.get("site_incharge", old.get("site_incharge")),
            "manpower_mode": (data.get("manpower_mode") or old.get("manpower_mode") or "BOTH").upper(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self.sb.table("site_rule_master").update(payload).eq("id", site_id).execute()
        self.log_audit(old["client_id"], "SITE_RULE", site_id, "UPDATE_RULES", old_val=old, new_val=payload)

    def ensure_cycle(self, client_id: int, site_id: int, month_year: str) -> dict:
        res = (
            self.sb.table("payroll_cycles")
            .select("*")
            .eq("client_id", client_id)
            .eq("site_id", site_id)
            .eq("month_year", month_year)
            .execute()
        )
        if res.data:
            return _serialize_cycle(res.data[0])
        stats = compute_month_calendar_stats(month_year)
        ins = (
            self.sb.table("payroll_cycles")
            .upsert(
                {
                    "client_id": client_id,
                    "site_id": site_id,
                    "month_year": month_year,
                    "total_calendar_days": stats["total_calendar_days"],
                    "sunday_count": stats["sunday_count"],
                    "standard_working_days": stats["standard_working_days"],
                    "editable_working_days": stats["standard_working_days"],
                    "attendance_status": "OPEN",
                },
                on_conflict="client_id,site_id,month_year",
            )
            .execute()
        )
        return _serialize_cycle(ins.data[0])

    def get_cycle(self, cycle_id: int) -> dict | None:
        res = self.sb.table("payroll_cycles").select("*").eq("id", cycle_id).execute()
        return _serialize_cycle(res.data[0]) if res.data else None

    def update_cycle_working_days(self, cycle_id: int, wd: int) -> dict:
        cyc = self.get_cycle(cycle_id)
        if not cyc:
            raise StoreError("Cycle not found.", 404)
        if cyc["attendance_status"] == "FROZEN":
            raise StoreError("Cycle is FROZEN. Unfreeze before changing working days.")
        self.sb.table("payroll_cycles").update({"editable_working_days": wd}).eq("id", cycle_id).execute()
        self.log_audit(
            cyc["client_id"],
            "CYCLE",
            cycle_id,
            "UPDATE_WORKING_DAYS",
            old_val={"editable_working_days": cyc["editable_working_days"]},
            new_val={"editable_working_days": wd},
        )
        return {"editable_working_days": wd}

    def toggle_cycle_lock(self, cycle_id: int, target: str) -> dict:
        cyc = self.get_cycle(cycle_id)
        if not cyc:
            raise StoreError("Cycle not found.", 404)
        upd = {
            "attendance_status": target,
            "frozen_by": self.user_email if target == "FROZEN" else None,
            "frozen_at": datetime.now(timezone.utc).isoformat() if target == "FROZEN" else None,
        }
        self.sb.table("payroll_cycles").update(upd).eq("id", cycle_id).execute()
        self.log_audit(
            cyc["client_id"],
            "CYCLE",
            cycle_id,
            f"CYCLE_{target}",
            old_val={"status": cyc["attendance_status"]},
            new_val={"status": target},
        )
        return {"attendance_status": target}

    def list_deduction_heads(self, client_id: int) -> list[dict]:
        rows = self._fetch_all(
            "deduction_head_master",
            "*",
            [("eq", "client_id", client_id), ("eq", "is_active", True)],
            order_col="sort_order",
        )
        return [_serialize_head(r) for r in rows]

    def create_deduction_head(self, client_id: int, head_code: str, head_name: str) -> dict:
        res = (
            self.sb.table("deduction_head_master")
            .insert({"client_id": client_id, "head_code": head_code, "head_name": head_name, "sort_order": 90})
            .execute()
        )
        head = _serialize_head(res.data[0])
        self.log_audit(client_id, "DEDUCTION_HEAD", head["head_id"], "CREATE_HEAD", new_val=head)
        return head

    # ------------------------------------------------------------------
    # Employee Serialization & Master Queries
    # ------------------------------------------------------------------

    @staticmethod
    def merge_employee_profile(emp: dict, frm01: dict | None, lookups: dict) -> dict:
        f = dict(frm01 or {})
        dept = lookups["depts"].get(emp.get("department_id")) or {}
        desig = lookups["desigs"].get(emp.get("designation_id")) or {}
        p_code = emp.get("payroll_code") or emp.get("employee_code")
        profile = dict(f)
        profile.update(
            {
                "employee_id": emp["id"],
                "employee_code": p_code,
                "payroll_code": p_code,
                "smartoffice_code": emp.get("employee_code"),
                "punch_code": emp.get("employee_code"),
                "punch_aliases": emp.get("punch_aliases") or [emp.get("employee_code")],
                "gate_pass_id": emp.get("gate_pass_no"),
                "full_name": emp.get("full_name"),
                "mobile_primary": emp.get("phone"),
                "email": emp.get("email"),
                "gender": emp.get("gender"),
                "dob": emp.get("dob"),
                "doj": emp.get("doj"),
                "exit_date": emp.get("dor"),
                "lifecycle_status": emp.get("employment_status") or "ACTIVE",
                "manpower_type": to_ui_manpower_type(emp.get("employee_category")),
                "employee_category": emp.get("employee_category") or "WORKER",
                "department": dept.get("full_name") or dept.get("short_name") or emp.get("site_code"),
                "designation": desig.get("designation_name") or "",
                "site_code": emp.get("site_code"),
                "client_id": f.get("client_id"),
                "site_id": f.get("site_id"),
                "l1_hr_approved": 1 if f.get("l1_hr_approved") else 0,
                "l2_site_approved": 1 if f.get("l2_site_approved") else 0,
                "declaration_accepted": 1 if f.get("declaration_accepted") else 0,
            }
        )
        return profile

    def _resolve_employee_row(self, emp_code: str) -> dict | None:
        res = self.sb.table("employees").select("*").eq("payroll_code", emp_code).execute()
        if res.data:
            return res.data[0]
        res2 = self.sb.table("employees").select("*").eq("employee_code", emp_code).execute()
        return res2.data[0] if res2.data else None

    def _build_employee_bundles(self, frm_rows: list[dict]) -> list[dict]:
        if not frm_rows:
            return []
        lookups = self.get_lookups()
        sites_by_id = {s["site_id"]: s for s in self.list_all_sites()}
        clients_by_id = {c["client_id"]: c for c in self.list_clients()}
        emp_ids = [r["employee_id"] for r in frm_rows]
        frm_by_eid = {r["employee_id"]: r for r in frm_rows}

        emps = self._fetch_all("employees", "*", [("in", "id", emp_ids)])
        kycs = self._fetch_all("employee_kyc_bank", "*", [("in", "employee_id", emp_ids)])
        sals = self._fetch_all(
            "employee_salary_structure",
            "*",
            [("in", "employee_id", emp_ids), ("eq", "is_current", True)],
        )
        docs = self._fetch_all("emp_doc_checklist", "employee_id,submitted", [("in", "employee_id", emp_ids)])
        allocs = self._fetch_all("employee_site_allocations", "*", [("in", "employee_id", emp_ids)], order_col="from_date")

        kyc_by_eid = {r["employee_id"]: r for r in kycs}
        sal_by_eid = {r["employee_id"]: r for r in sals}
        doc_stats: dict[int, list[int]] = {}
        for d in docs:
            st = doc_stats.setdefault(d["employee_id"], [0, 0])
            st[1] += 1
            if d.get("submitted"):
                st[0] += 1
        alloc_cnt: dict[int, int] = {}
        for a in allocs:
            alloc_cnt[a["employee_id"]] = alloc_cnt.get(a["employee_id"], 0) + 1

        out = []
        today_str = datetime.now().strftime("%Y-%m-%d")
        for emp in emps:
            eid = emp["id"]
            prof = self.merge_employee_profile(emp, frm_by_eid.get(eid), lookups)
            k = kyc_by_eid.get(eid) or {}
            s = _serialize_sal(sal_by_eid[eid], prof["employee_code"]) if eid in sal_by_eid else {}
            ds = doc_stats.get(eid, [0, 12])
            deadline = prof.get("provisional_deadline") or compute_provisional_deadline(prof.get("doj"))
            site_d = sites_by_id.get(prof.get("site_id")) or {}
            cli_d = clients_by_id.get(prof.get("client_id")) or {}
            row = {
                **prof,
                "entity_code": site_d.get("entity_code") or cli_d.get("entity_code") or "AIPL",
                "client_name": cli_d.get("client_name") or "",
                "client_code": cli_d.get("client_code") or "",
                "site_code": site_d.get("site_code") or emp.get("site_code") or "",
                "site_name": site_d.get("site_name") or "",
                "aadhaar_no": k.get("aadhaar_no") or emp.get("aadhar_no"),
                "pan_no": k.get("pan_no"),
                "pf_applicable": k.get("pf_applicable") or "NO",
                "uan_no": k.get("uan_no"),
                "esic_applicable": k.get("esic_applicable") or "NO",
                "esic_ip_no": k.get("esic_ip_no"),
                "bank_name": k.get("bank_name"),
                "account_no": k.get("account_no"),
                "ifsc_code": k.get("ifsc_code"),
                "bank_verified_flag": 1 if k.get("bank_verified_flag") else 0,
                "gross_salary": s.get("gross_salary", 0.0),
                "basic_vda": s.get("basic_vda", 0.0),
                "hra": s.get("hra", 0.0),
                "bonus": s.get("bonus", 0.0),
                "leave_amt": s.get("leave_amt", 0.0),
                "other_earnings": s.get("other_earnings", 0.0),
                "floor_variance_amt": s.get("floor_variance_amt", 0.0),
                "floor_variance_flag": s.get("floor_variance_flag", 0),
                "pay_basis": s.get("pay_basis", "MONTHLY"),
                "skill_category": s.get("skill_category", prof.get("designation")),
                "ot_rule": s.get("ot_rule", "SINGLE"),
                "docs_submitted": ds[0],
                "docs_total": ds[1],
                "allocation_count": alloc_cnt.get(eid, 1),
                "provisional_deadline": deadline,
                "provisional_overdue": bool(prof.get("dossier_status") == "PROVISIONAL" and deadline and today_str > deadline),
                "smartoffice_synced_at": emp.get("smartoffice_synced_at"),
            }
            out.append(row)
        out.sort(key=lambda r: r["employee_code"] or "")
        return out

    def list_employees_bundle(self, client_id: int, site_id: int) -> list[dict]:
        frm_rows = self._fetch_all(
            "employee_frm01_extended",
            "*",
            [("eq", "client_id", client_id), ("eq", "site_id", site_id)],
        )
        return self._build_employee_bundles(frm_rows)

    def list_employees_multi(
        self,
        entity_code: str | None = None,
        client_id: int | None = None,
        site_id: int | None = None,
        manpower_type: str | None = None,
    ) -> list[dict]:
        target_sites = self.list_all_sites(entity_code=entity_code, client_id=client_id)
        if site_id:
            target_sites = [s for s in target_sites if s["site_id"] == int(site_id)]
        site_ids = [s["site_id"] for s in target_sites]
        if not site_ids:
            return []
        frm_rows = self._fetch_all("employee_frm01_extended", "*", [("in", "site_id", site_ids)])
        rows = self._build_employee_bundles(frm_rows)
        if manpower_type and manpower_type.upper() in ("MANPOWER", "STAFF"):
            rows = [r for r in rows if r.get("manpower_type") == manpower_type.upper()]
        return rows

    def get_enterprise_live_snapshot(self, month_year: str, date_str: str | None = None) -> dict:
        today_str = date_str or datetime.now().strftime("%Y-%m-%d")
        clients = self.list_clients()
        sites = self.list_all_sites()
        all_bundles = self.list_employees_multi()

        m_start, m_end, _ = month_bounds(month_year)
        month_att = self._fetch_all(
            "daily_attendance",
            "employee_id,attendance_date,status,overtime_minutes",
            [("gte", "attendance_date", m_start), ("lte", "attendance_date", m_end)],
        )
        today_present_eids = {
            r["employee_id"]
            for r in month_att
            if str(r.get("attendance_date"))[:10] == today_str
            and (r.get("status") or "").upper() in ("PRESENT", "LATE", "WOP", "HALF_DAY", "ON_DUTY")
        }
        mandays_by_eid: dict[int, float] = {}
        ot_mins_by_eid: dict[int, int] = {}
        for r in month_att:
            eid = r["employee_id"]
            st = (r.get("status") or "").upper()
            if st in ("PRESENT", "LATE", "ON_DUTY", "HOLIDAY", "ON_LEAVE"):
                mandays_by_eid[eid] = mandays_by_eid.get(eid, 0.0) + 1.0
            elif st == "HALF_DAY":
                mandays_by_eid[eid] = mandays_by_eid.get(eid, 0.0) + 0.5
            ot_mins_by_eid[eid] = ot_mins_by_eid.get(eid, 0) + int(r.get("overtime_minutes") or 0)

        cycles = self._fetch_all("payroll_cycles", "*", [("eq", "month_year", month_year)])
        cyc_by_sid = {c["site_id"]: c for c in cycles}
        cyc_ids = [c["id"] for c in cycles if c.get("id") is not None]
        runs = (
            self._fetch_all("payroll_run_header", "*", [("in", "cycle_id", cyc_ids)], order_col="run_version", desc=True)
            if cyc_ids else []
        )
        latest_run_by_sid: dict[int, dict] = {}
        for rn in runs:
            srn = _serialize_run(rn)
            latest_run_by_sid.setdefault(srn["site_id"], srn)

        sync_logs = self.get_sync_logs(limit=3)
        events = self._fetch_all("employee_lifecycle_events", "*", order_col="id", desc=True)[:12]

        client_map = {c["client_id"]: c for c in clients}
        by_site = {}
        for s in sites:
            sid = s["site_id"]
            cli = client_map.get(s["client_id"]) or {}
            by_site[sid] = {
                "site_id": sid,
                "site_code": s["site_code"],
                "site_name": s["site_name"],
                "entity_code": s.get("entity_code") or cli.get("entity_code") or "AIPL",
                "client_id": s["client_id"],
                "client_code": cli.get("client_code") or "",
                "client_name": cli.get("client_name") or "",
                "po_no": s.get("po_no") or "",
                "clra_license_no": s.get("clra_license_no") or "",
                "labour_cap": int(s.get("labour_cap") or 100),
                "site_incharge": s.get("site_incharge") or "",
                "active_total": 0,
                "manpower_active": 0,
                "staff_active": 0,
                "present_today": 0,
                "mandays_month": 0.0,
                "ot_hrs_month": 0.0,
                "monthly_gross_sum": 0.0,
                "bank_missing": 0,
                "l3_pending": 0,
                "docs_overdue": 0,
                "cycle_status": (cyc_by_sid.get(sid) or {}).get("attendance_status", "OPEN"),
                "latest_payroll_net": float((latest_run_by_sid.get(sid) or {}).get("total_net_payable") or 0.0),
                "cleared_payroll_net": float((latest_run_by_sid.get(sid) or {}).get("cleared_net_payable") or 0.0),
                "payroll_status": (latest_run_by_sid.get(sid) or {}).get("run_status", "NOT_RUN"),
            }

        for r in all_bundles:
            sid = r.get("site_id")
            if sid not in by_site:
                continue
            bucket = by_site[sid]
            is_active = (r.get("lifecycle_status") or "ACTIVE").upper() == "ACTIVE"
            if is_active:
                bucket["active_total"] += 1
                if r.get("manpower_type") == "STAFF":
                    bucket["staff_active"] += 1
                else:
                    bucket["manpower_active"] += 1
            eid = r["employee_id"]
            if eid in today_present_eids:
                bucket["present_today"] += 1
            bucket["mandays_month"] += mandays_by_eid.get(eid, 0.0)
            bucket["ot_hrs_month"] += ot_mins_by_eid.get(eid, 0) / 60.0
            bucket["monthly_gross_sum"] += float(r.get("gross_salary") or 0.0)
            if not (r.get("account_no") and r.get("ifsc_code")):
                bucket["bank_missing"] += 1
            if r.get("l3_approval_status") != "APPROVED":
                bucket["l3_pending"] += 1
            if r.get("provisional_overdue"):
                bucket["docs_overdue"] += 1

        site_stats = list(by_site.values())
        for b in site_stats:
            b["ot_hrs_month"] = round(b["ot_hrs_month"], 1)
            b["mandays_month"] = round(b["mandays_month"], 1)
            b["monthly_gross_sum"] = round(b["monthly_gross_sum"], 0)
            b["cap_pct"] = round((b["active_total"] / b["labour_cap"] * 100), 1) if b["labour_cap"] > 0 else 0.0

        return {
            "clients": clients,
            "sites": sites,
            "employees": all_bundles,
            "site_stats": site_stats,
            "sync_logs": sync_logs,
            "events": events,
            "today_str": today_str,
            "month_year": month_year,
        }

    def get_employee_bundle(self, emp_code: str) -> dict | None:
        emp = self._resolve_employee_row(emp_code)
        if not emp:
            return None
        eid = emp["id"]
        lookups = self.get_lookups()
        sites_all = {r["id"]: r for r in self._fetch_all("site_rule_master", "id,site_code,site_name")}

        frm_res = self.sb.table("employee_frm01_extended").select("*").eq("employee_id", eid).execute()
        frm = frm_res.data[0] if frm_res.data else {}
        profile = self.merge_employee_profile(emp, frm, lookups)

        kyc_res = self.sb.table("employee_kyc_bank").select("*").eq("employee_id", eid).execute()
        kyc = dict(kyc_res.data[0]) if kyc_res.data else {}
        if kyc:
            kyc["employee_code"] = profile["employee_code"]
            kyc["bank_verified_flag"] = 1 if kyc.get("bank_verified_flag") else 0

        sal_hist_raw = self._fetch_all("employee_salary_structure", "*", [("eq", "employee_id", eid)], order_col="id", desc=True)
        sal_history = [_serialize_sal(s, profile["employee_code"]) for s in sal_hist_raw]
        curr_sal = next((s for s in sal_history if s.get("is_current")), sal_history[0] if sal_history else {})

        docs = self._fetch_all("emp_doc_checklist", "*", [("eq", "employee_id", eid)], order_col="doc_sr")
        for d in docs:
            d["submitted"] = 1 if d.get("submitted") else 0
            d["pending_flag"] = 1 if d.get("pending_flag") else 0

        contacts = self._fetch_all("emp_emergency_contacts", "*", [("eq", "employee_id", eid)], order_col="priority")
        nominees = self._fetch_all("emp_family_nominees", "*", [("eq", "employee_id", eid)], order_col="sr_no")
        for n in nominees:
            n["residing_with"] = 1 if n.get("residing_with") else 0
        edu_exp = self._fetch_all("emp_edu_exp", "*", [("eq", "employee_id", eid)], order_col="id")
        for item in edu_exp:
            item["verified_flag"] = 1 if item.get("verified_flag") else 0

        allocs = self._fetch_all("employee_site_allocations", "*", [("eq", "employee_id", eid)], order_col="from_date")
        for a in allocs:
            sm = sites_all.get(a["site_id"]) or {}
            a["site_code"] = sm.get("site_code")
            a["site_name"] = sm.get("site_name")

        events = self._fetch_all("employee_lifecycle_events", "*", [("eq", "employee_id", eid)], order_col="effective_date", desc=True)

        return {
            "profile": profile,
            "kyc": kyc,
            "salary": curr_sal,
            "salary_history": sal_history,
            "docs": docs,
            "emergency_contacts": contacts,
            "nominees": nominees,
            "edu_exp": edu_exp,
            "allocations": allocs,
            "lifecycle_events": events,
        }

    def _generate_next_payroll_code(self, site_code: str) -> str:
        prefix = f"AIPL-{site_code[:3].upper()}-"
        rows = self._fetch_all("employees", "payroll_code")
        max_n = 0
        for r in rows:
            pc = r.get("payroll_code") or ""
            if pc.startswith(prefix):
                tail = pc[len(prefix):]
                if tail.isdigit():
                    max_n = max(max_n, int(tail))
        return f"{prefix}{max_n + 1:03d}"

    def _sync_child_tables(self, eid: int, data: dict) -> None:
        if "emergency_contacts" in data:
            self.sb.table("emp_emergency_contacts").delete().eq("employee_id", eid).execute()
            payload = []
            for idx, c in enumerate(data.get("emergency_contacts") or [], start=1):
                if (c.get("contact_name") or "").strip():
                    payload.append(
                        {
                            "employee_id": eid,
                            "priority": int(c.get("priority", idx)),
                            "contact_name": c["contact_name"].strip(),
                            "relationship": c.get("relationship"),
                            "mobile_city": c.get("mobile_city"),
                        }
                    )
            if payload:
                self.sb.table("emp_emergency_contacts").insert(payload).execute()

        if "nominees" in data:
            self.sb.table("emp_family_nominees").delete().eq("employee_id", eid).execute()
            payload = []
            for idx, n in enumerate(data.get("nominees") or [], start=1):
                if (n.get("member_name") or "").strip():
                    payload.append(
                        {
                            "employee_id": eid,
                            "sr_no": int(n.get("sr_no", idx)),
                            "member_name": n["member_name"].strip(),
                            "relation": n.get("relation"),
                            "dob": n.get("dob") or None,
                            "aadhaar_no": n.get("aadhaar_no"),
                            "residing_with": str(n.get("residing_with", "1")) in ("1", "True", "true", "YES"),
                            "nominee_pct": float(n.get("nominee_pct") or 0),
                        }
                    )
            if payload:
                self.sb.table("emp_family_nominees").insert(payload).execute()

        if "edu_exp" in data:
            self.sb.table("emp_edu_exp").delete().eq("employee_id", eid).execute()
            payload = []
            for item in data.get("edu_exp") or []:
                if (item.get("title_or_org") or "").strip() or (item.get("institution_or_reason") or "").strip() or (item.get("specialization_or_designation") or "").strip():
                    payload.append(
                        {
                            "employee_id": eid,
                            "record_type": (item.get("record_type") or "EDU").upper(),
                            "title_or_org": item.get("title_or_org"),
                            "specialization_or_designation": item.get("specialization_or_designation"),
                            "institution_or_reason": item.get("institution_or_reason"),
                            "from_or_pass_year": item.get("from_or_pass_year"),
                            "to_date": item.get("to_date"),
                            "grade_or_last_salary": item.get("grade_or_last_salary"),
                            "verified_flag": bool(item.get("verified_flag")),
                        }
                    )
            if payload:
                self.sb.table("emp_edu_exp").insert(payload).execute()

    def create_employee(self, data: dict) -> dict:
        client_id = data.get("client_id")
        site_id = data.get("site_id")
        full_name = (data.get("full_name") or "").strip()
        if not client_id or not site_id or not full_name:
            raise StoreError("client_id, site_id, and full_name are required.")

        site_d = self.get_site(int(site_id))
        if not site_d:
            raise StoreError("Site not found.", 404)

        lookups = self.get_lookups()
        payroll_code = (data.get("employee_code") or "").strip().upper() or self._generate_next_payroll_code(site_d["site_code"])
        gate_pass = (data.get("gate_pass_id") or "").strip() or None
        punch_code = (data.get("punch_code") or "").strip() or gate_pass or payroll_code
        doj = (data.get("doj") or "").strip() or None
        deadline = compute_provisional_deadline(doj)

        if gate_pass:
            dup_gp = self.sb.table("employees").select("payroll_code").eq("gate_pass_no", gate_pass).execute()
            if dup_gp.data:
                raise StoreError(f"Gate Pass '{gate_pass}' already assigned to {dup_gp.data[0]['payroll_code']}.")
        dup_pc = self.sb.table("employees").select("payroll_code").eq("employee_code", punch_code).execute()
        if dup_pc.data:
            raise StoreError(f"Punch Code '{punch_code}' already assigned to {dup_pc.data[0]['payroll_code']}.")

        docs_in = data.get("docs") or []
        all_mandatory_done = bool(docs_in) and all(
            bool(d.get("submitted")) for d in docs_in if int(d.get("doc_sr", 0)) in (1, 3, 4, 5, 10, 11, 12)
        )
        dossier_status = data.get("dossier_status") or ("COMPLETE" if all_mandatory_done else "PROVISIONAL")

        emp_payload = {
            "employee_code": punch_code,
            "payroll_code": payroll_code,
            "punch_aliases": data.get("punch_aliases") or [punch_code],
            "full_name": full_name,
            "email": (data.get("email") or "").strip() or None,
            "phone": (data.get("mobile_primary") or "").strip() or None,
            "gender": normalize_gender(data.get("gender")),
            "dob": (data.get("dob") or "").strip() or None,
            "doj": doj,
            "dor": (data.get("exit_date") or "").strip() or None,
            "employment_type": "FULL_TIME",
            "employment_status": (data.get("lifecycle_status") or "ACTIVE").upper(),
            "employee_category": to_db_employee_category(data.get("manpower_type")),
            "company_id": next(iter(lookups["companies"].keys()), 1),
            "location_id": next(iter(lookups["locs"].keys()), 1),
            "department_id": self._resolve_department_id(data.get("department") or site_d["department_default"], lookups),
            "designation_id": self._resolve_designation_id(data.get("designation"), lookups),
            "gate_pass_no": gate_pass,
            "aadhar_no": (data.get("aadhaar_no") or "").strip() or None,
            "site_code": site_d["site_code"],
        }
        emp_res = self.sb.table("employees").insert(emp_payload).execute()
        eid = emp_res.data[0]["id"]

        frm_payload = {
            "employee_id": eid,
            "client_id": int(client_id),
            "site_id": int(site_id),
            "father_spouse_name": data.get("father_spouse_name"),
            "mother_name": data.get("mother_name"),
            "blood_group": data.get("blood_group"),
            "marital_status": data.get("marital_status"),
            "spouse_name": data.get("spouse_name"),
            "nationality": data.get("nationality") or "Indian",
            "religion_category": data.get("religion_category"),
            "mobile_alt": data.get("mobile_alt"),
            "local_address": data.get("local_address"),
            "local_dist": data.get("local_dist"),
            "local_state": data.get("local_state"),
            "local_pin": data.get("local_pin"),
            "permanent_address": data.get("permanent_address"),
            "perm_dist": data.get("perm_dist"),
            "perm_state": data.get("perm_state"),
            "perm_pin": data.get("perm_pin"),
            "nearest_police_station": data.get("nearest_police_station"),
            "nearest_railway_station": data.get("nearest_railway_station"),
            "accommodation_type": data.get("accommodation_type") or "SELF",
            "room_bed_no": data.get("room_bed_no"),
            "work_zone": data.get("work_zone"),
            "shift_pattern": data.get("shift_pattern") or "GS",
            "reporting_incharge": data.get("reporting_incharge"),
            "incharge_mobile": data.get("incharge_mobile"),
            "form_b_sr_no": data.get("form_b_sr_no"),
            "safety_induction_status": data.get("safety_induction_status") or "PENDING",
            "medical_fitness_status": data.get("medical_fitness_status") or "PENDING",
            "medical_fitness_date": data.get("medical_fitness_date") or None,
            "source_of_hiring": data.get("source_of_hiring"),
            "referred_by_name": data.get("referred_by_name"),
            "referrer_designation": data.get("referrer_designation"),
            "referrer_mobile": data.get("referrer_mobile"),
            "trade_test_result": data.get("trade_test_result"),
            "tested_by": data.get("tested_by"),
            "evaluation_remarks": data.get("evaluation_remarks"),
            "recommended_grade": data.get("recommended_grade"),
            "total_exp_years": int(data.get("total_exp_years") or 0),
            "total_exp_months": int(data.get("total_exp_months") or 0),
            "photo_data": data.get("photo_data") or None,
            "declaration_place": data.get("declaration_place"),
            "declaration_date": data.get("declaration_date") or None,
            "declaration_accepted": bool(data.get("declaration_accepted")),
            "payroll_master_entry_date": data.get("payroll_master_entry_date") or None,
            "archived_by": data.get("archived_by"),
            "l1_hr_approved": bool(data.get("l1_hr_approved")),
            "l1_by": data.get("l1_by"),
            "l1_date": data.get("l1_date") or None,
            "l2_site_approved": bool(data.get("l2_site_approved")),
            "l2_by": data.get("l2_by"),
            "l2_date": data.get("l2_date") or None,
            "l3_approval_status": data.get("l3_approval_status") or "PENDING",
            "l3_by": data.get("l3_by"),
            "l3_date": data.get("l3_date") or None,
            "dossier_status": dossier_status,
            "provisional_deadline": deadline,
        }
        self.sb.table("employee_frm01_extended").insert(frm_payload).execute()

        uan = (data.get("uan_no") or "").strip() or None
        esic_ip = (data.get("esic_ip_no") or "").strip() or None
        pf_app = data.get("pf_applicable") or ("YES" if (uan and len(uan) == 12) else "NO")
        esic_app = data.get("esic_applicable") or ("YES" if esic_ip else "NO")
        acc_no = (data.get("account_no") or "").strip() or None
        ifsc = (data.get("ifsc_code") or "").strip().upper() or None
        self.sb.table("employee_kyc_bank").insert(
            {
                "employee_id": eid,
                "aadhaar_no": (data.get("aadhaar_no") or "").strip() or None,
                "pan_no": (data.get("pan_no") or "").strip().upper() or None,
                "pf_applicable": pf_app,
                "uan_no": uan,
                "prev_pf_member_id": data.get("prev_pf_member_id"),
                "esic_applicable": esic_app,
                "esic_ip_no": esic_ip,
                "dl_or_voter_id": data.get("dl_or_voter_id"),
                "bank_name": data.get("bank_name"),
                "branch_name": data.get("branch_name"),
                "account_no": acc_no,
                "ifsc_code": ifsc,
                "beneficiary_name": (data.get("beneficiary_name") or full_name).strip(),
                "account_type": data.get("account_type") or "SAVINGS",
                "bank_verified_flag": bool(acc_no and ifsc and data.get("bank_verified_flag", True)),
            }
        ).execute()

        doc_map = {int(d["doc_sr"]): d for d in docs_in if "doc_sr" in d}
        docs_payload = []
        for sr, name, req in DOC_CHECKLIST_MASTER:
            d_in = doc_map.get(sr, {})
            sub = bool(d_in.get("submitted"))
            docs_payload.append(
                {
                    "employee_id": eid,
                    "doc_sr": sr,
                    "doc_name": name,
                    "requirement_rule": req,
                    "submitted": sub,
                    "pending_flag": not sub,
                    "hr_remarks": d_in.get("hr_remarks"),
                }
            )
        self.sb.table("emp_doc_checklist").insert(docs_payload).execute()

        self._sync_child_tables(eid, data)

        # Initial site allocation + lifecycle ONBOARDING event
        eff_doj = doj or datetime.now().strftime("%Y-%m-%d")
        lc_res = self.sb.table("employee_lifecycle_events").insert(
            {
                "employee_id": eid,
                "event_type": "ONBOARDING",
                "effective_date": eff_doj,
                "new_data": {"client_id": int(client_id), "site_id": int(site_id), "site_code": site_d["site_code"]},
                "remarks": "FRM-01 Initial Enrollment",
                "created_by": self.user_id,
            }
        ).execute()
        lc_id = lc_res.data[0]["id"] if lc_res.data else None
        self.sb.table("employee_site_allocations").insert(
            {
                "employee_id": eid,
                "client_id": int(client_id),
                "site_id": int(site_id),
                "from_date": eff_doj,
                "to_date": None,
                "transfer_reason": "Initial Onboarding",
                "lifecycle_event_id": lc_id,
            }
        ).execute()

        gross = float(data.get("gross_salary") or 0.0)
        skill = (data.get("skill_category") or data.get("designation") or "").strip().upper()
        pay_basis = (data.get("pay_basis") or "MONTHLY").upper()
        sal = compute_salary_breakdown(gross, skill, site_d)
        self.sb.table("employee_salary_structure").insert(
            {
                "employee_id": eid,
                "client_id": int(client_id),
                "site_id": int(site_id),
                "effective_from": eff_doj,
                "manpower_type": (data.get("manpower_type") or "MANPOWER").upper(),
                "skill_category": skill,
                "pay_basis": pay_basis,
                "per_day_contract_rate": float(data.get("per_day_contract_rate") or 0.0),
                "gross_salary": sal["gross_salary"],
                "basic_vda": sal["basic_vda"],
                "hra": sal["hra"],
                "bonus": sal["bonus"],
                "leave_amt": sal["leave_amt"],
                "other_earnings": sal["other_earnings"],
                "floor_variance_amt": sal["floor_variance_amt"],
                "floor_variance_flag": bool(sal["floor_variance_flag"]),
                "ot_rule": (data.get("ot_rule") or "SINGLE").upper(),
                "is_current": True,
            }
        ).execute()

        self._sync_shift_assignment(eid, data.get("shift_pattern") or "GS", eff_doj, shift_id=data.get("shift_id"))
        self.log_audit(int(client_id), "EMPLOYEE", payroll_code, "ENROLL_FRM01", new_val={"full_name": full_name, "gross": gross})
        return {"employee_code": payroll_code, "employee_id": eid, "punch_code": punch_code}

    def _sync_shift_assignment(self, eid: int, shift_code: str, effective_from: str, shift_id: int | None = None) -> None:
        sid = int(shift_id) if shift_id else None
        if not sid:
            code = (shift_code or "GS").strip().upper()
            res = self.sb.table("shifts").select("id,code").execute().data or []
            matched = next((s for s in res if (s.get("code") or "").upper() == code), None)
            if not matched and res:
                matched = next((s for s in res if (s.get("code") or "").upper() == "GS"), res[0])
            sid = matched["id"] if matched else None
        if not sid:
            return
        self.sb.table("employee_shift_assignments").upsert(
            {
                "employee_id": eid,
                "shift_id": sid,
                "effective_from": effective_from,
                "weekly_off_days": [0],
            },
            on_conflict="employee_id,effective_from",
        ).execute()

    def update_employee(self, emp_code: str, data: dict) -> None:
        emp = self._resolve_employee_row(emp_code)
        if not emp:
            raise StoreError("Employee not found.", 404)
        eid = emp["id"]
        frm_res = self.sb.table("employee_frm01_extended").select("*").eq("employee_id", eid).execute()
        frm = frm_res.data[0] if frm_res.data else {}
        site_id = int(frm.get("site_id") or 1)
        client_id = int(frm.get("client_id") or 1)
        site_d = self.get_site(site_id) or {}
        lookups = self.get_lookups()

        doj = (data.get("doj") if "doj" in data else emp.get("doj")) or None
        deadline = compute_provisional_deadline(doj)

        if data.get("docs") is not None:
            for d in data["docs"]:
                sub = bool(d.get("submitted"))
                self.sb.table("emp_doc_checklist").update(
                    {
                        "submitted": sub,
                        "pending_flag": not sub,
                        "hr_remarks": d.get("hr_remarks"),
                        "verified_at": datetime.now(timezone.utc).isoformat() if sub else None,
                    }
                ).eq("employee_id", eid).eq("doc_sr", int(d["doc_sr"])).execute()

        mand_res = (
            self.sb.table("emp_doc_checklist")
            .select("id")
            .eq("employee_id", eid)
            .in_("doc_sr", [1, 3, 4, 5, 10, 11, 12])
            .eq("submitted", False)
            .execute()
        )
        dossier_status = data.get("dossier_status") or ("COMPLETE" if not (mand_res.data) else "PROVISIONAL")

        gate_pass = (data.get("gate_pass_id") if "gate_pass_id" in data else emp.get("gate_pass_no")) or None
        punch_code = (data.get("punch_code") if "punch_code" in data else emp.get("employee_code")) or gate_pass or emp["payroll_code"]

        emp_upd = {
            "gate_pass_no": gate_pass,
            "employee_code": punch_code,
            "full_name": data.get("full_name", emp.get("full_name")),
            "dob": (data.get("dob") if "dob" in data else emp.get("dob")) or None,
            "gender": normalize_gender(data.get("gender", emp.get("gender"))),
            "phone": data.get("mobile_primary", emp.get("phone")),
            "email": data.get("email", emp.get("email")),
            "employee_category": to_db_employee_category(data.get("manpower_type", to_ui_manpower_type(emp.get("employee_category")))),
            "doj": doj,
            "dor": (data.get("exit_date") if "exit_date" in data else emp.get("dor")) or None,
            "employment_status": (data.get("lifecycle_status") or emp.get("employment_status") or "ACTIVE").upper(),
            "aadhar_no": (data.get("aadhaar_no") if "aadhaar_no" in data else emp.get("aadhar_no")) or None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if "department" in data:
            emp_upd["department_id"] = self._resolve_department_id(data.get("department"), lookups)
        if "designation" in data:
            emp_upd["designation_id"] = self._resolve_designation_id(data.get("designation"), lookups)
        self.sb.table("employees").update(emp_upd).eq("id", eid).execute()

        frm_upd = {
            "father_spouse_name": data.get("father_spouse_name", frm.get("father_spouse_name")),
            "mother_name": data.get("mother_name", frm.get("mother_name")),
            "blood_group": data.get("blood_group", frm.get("blood_group")),
            "marital_status": data.get("marital_status", frm.get("marital_status")),
            "spouse_name": data.get("spouse_name", frm.get("spouse_name")),
            "nationality": data.get("nationality", frm.get("nationality")),
            "religion_category": data.get("religion_category", frm.get("religion_category")),
            "mobile_alt": data.get("mobile_alt", frm.get("mobile_alt")),
            "local_address": data.get("local_address", frm.get("local_address")),
            "local_dist": data.get("local_dist", frm.get("local_dist")),
            "local_state": data.get("local_state", frm.get("local_state")),
            "local_pin": data.get("local_pin", frm.get("local_pin")),
            "permanent_address": data.get("permanent_address", frm.get("permanent_address")),
            "perm_dist": data.get("perm_dist", frm.get("perm_dist")),
            "perm_state": data.get("perm_state", frm.get("perm_state")),
            "perm_pin": data.get("perm_pin", frm.get("perm_pin")),
            "nearest_police_station": data.get("nearest_police_station", frm.get("nearest_police_station")),
            "nearest_railway_station": data.get("nearest_railway_station", frm.get("nearest_railway_station")),
            "accommodation_type": data.get("accommodation_type", frm.get("accommodation_type")),
            "room_bed_no": data.get("room_bed_no", frm.get("room_bed_no")),
            "work_zone": data.get("work_zone", frm.get("work_zone")),
            "shift_pattern": data.get("shift_pattern", frm.get("shift_pattern")),
            "reporting_incharge": data.get("reporting_incharge", frm.get("reporting_incharge")),
            "incharge_mobile": data.get("incharge_mobile", frm.get("incharge_mobile")),
            "form_b_sr_no": data.get("form_b_sr_no", frm.get("form_b_sr_no")),
            "safety_induction_status": data.get("safety_induction_status", frm.get("safety_induction_status")),
            "medical_fitness_status": data.get("medical_fitness_status", frm.get("medical_fitness_status")),
            "medical_fitness_date": (data.get("medical_fitness_date") if "medical_fitness_date" in data else frm.get("medical_fitness_date")) or None,
            "source_of_hiring": data.get("source_of_hiring", frm.get("source_of_hiring")),
            "referred_by_name": data.get("referred_by_name", frm.get("referred_by_name")),
            "referrer_designation": data.get("referrer_designation", frm.get("referrer_designation")),
            "referrer_mobile": data.get("referrer_mobile", frm.get("referrer_mobile")),
            "trade_test_result": data.get("trade_test_result", frm.get("trade_test_result")),
            "tested_by": data.get("tested_by", frm.get("tested_by")),
            "evaluation_remarks": data.get("evaluation_remarks", frm.get("evaluation_remarks")),
            "recommended_grade": data.get("recommended_grade", frm.get("recommended_grade")),
            "total_exp_years": int(data.get("total_exp_years", frm.get("total_exp_years") or 0)),
            "total_exp_months": int(data.get("total_exp_months", frm.get("total_exp_months") or 0)),
            "photo_data": data.get("photo_data", frm.get("photo_data")),
            "declaration_place": data.get("declaration_place", frm.get("declaration_place")),
            "declaration_date": (data.get("declaration_date") if "declaration_date" in data else frm.get("declaration_date")) or None,
            "declaration_accepted": bool(data.get("declaration_accepted", frm.get("declaration_accepted"))),
            "payroll_master_entry_date": (data.get("payroll_master_entry_date") if "payroll_master_entry_date" in data else frm.get("payroll_master_entry_date")) or None,
            "archived_by": data.get("archived_by", frm.get("archived_by")),
            "l1_hr_approved": bool(data.get("l1_hr_approved", frm.get("l1_hr_approved"))),
            "l1_by": data.get("l1_by", frm.get("l1_by")),
            "l1_date": (data.get("l1_date") if "l1_date" in data else frm.get("l1_date")) or None,
            "l2_site_approved": bool(data.get("l2_site_approved", frm.get("l2_site_approved"))),
            "l2_by": data.get("l2_by", frm.get("l2_by")),
            "l2_date": (data.get("l2_date") if "l2_date" in data else frm.get("l2_date")) or None,
            "l3_approval_status": data.get("l3_approval_status", frm.get("l3_approval_status")),
            "l3_by": data.get("l3_by", frm.get("l3_by")),
            "l3_date": (data.get("l3_date") if "l3_date" in data else frm.get("l3_date")) or None,
            "dossier_status": dossier_status,
            "provisional_deadline": deadline,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self.sb.table("employee_frm01_extended").update(frm_upd).eq("employee_id", eid).execute()

        self._sync_child_tables(eid, data)

        kyc_res = self.sb.table("employee_kyc_bank").select("*").eq("employee_id", eid).execute()
        kyc_old = kyc_res.data[0] if kyc_res.data else {}
        uan = (data.get("uan_no") if "uan_no" in data else kyc_old.get("uan_no") or "")
        uan = (uan or "").strip() or None
        esic_ip = (data.get("esic_ip_no") if "esic_ip_no" in data else kyc_old.get("esic_ip_no") or "")
        esic_ip = (esic_ip or "").strip() or None
        acc_no = (data.get("account_no") if "account_no" in data else kyc_old.get("account_no") or "")
        acc_no = (acc_no or "").strip() or None
        ifsc = (data.get("ifsc_code") if "ifsc_code" in data else kyc_old.get("ifsc_code") or "")
        ifsc = (ifsc or "").strip().upper() or None
        self.sb.table("employee_kyc_bank").upsert(
            {
                "employee_id": eid,
                "aadhaar_no": (data.get("aadhaar_no") if "aadhaar_no" in data else kyc_old.get("aadhaar_no")) or None,
                "pan_no": (data.get("pan_no") if "pan_no" in data else kyc_old.get("pan_no")) or None,
                "pf_applicable": data.get("pf_applicable", kyc_old.get("pf_applicable", "NO")),
                "uan_no": uan,
                "prev_pf_member_id": data.get("prev_pf_member_id", kyc_old.get("prev_pf_member_id")),
                "esic_applicable": data.get("esic_applicable", kyc_old.get("esic_applicable", "NO")),
                "esic_ip_no": esic_ip,
                "dl_or_voter_id": data.get("dl_or_voter_id", kyc_old.get("dl_or_voter_id")),
                "bank_name": data.get("bank_name", kyc_old.get("bank_name")),
                "branch_name": data.get("branch_name", kyc_old.get("branch_name")),
                "account_no": acc_no,
                "ifsc_code": ifsc,
                "beneficiary_name": data.get("beneficiary_name", kyc_old.get("beneficiary_name")) or data.get("full_name", emp.get("full_name")),
                "account_type": data.get("account_type", kyc_old.get("account_type", "SAVINGS")),
                "bank_verified_flag": bool(acc_no and ifsc and data.get("bank_verified_flag", kyc_old.get("bank_verified_flag", True))),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            on_conflict="employee_id",
        ).execute()

        if "gross_salary" in data:
            new_gross = float(data.get("gross_salary") or 0.0)
            desig_name = data.get("designation") or (lookups["desigs"].get(emp.get("designation_id")) or {}).get("designation_name") or ""
            skill = (data.get("skill_category") or desig_name or "").strip().upper()
            pay_basis = (data.get("pay_basis") or "MONTHLY").upper()
            ot_rule = (data.get("ot_rule") or "SINGLE").upper()
            sal_res = self.sb.table("employee_salary_structure").select("*").eq("employee_id", eid).eq("is_current", True).execute()
            curr_sal = sal_res.data[0] if sal_res.data else None
            sal_changed = (
                not curr_sal
                or abs(float(curr_sal["gross_salary"]) - new_gross) > 0.01
                or (curr_sal.get("skill_category") or "") != skill
                or curr_sal.get("pay_basis") != pay_basis
                or curr_sal.get("ot_rule") != ot_rule
            )
            if sal_changed:
                eff_from = data.get("effective_from") or datetime.now().strftime("%Y-%m-%d")
                if curr_sal:
                    self.sb.table("employee_salary_structure").update({"is_current": False, "effective_to": eff_from}).eq("id", curr_sal["id"]).execute()
                bd = compute_salary_breakdown(new_gross, skill, site_d)
                self.sb.table("employee_salary_structure").insert(
                    {
                        "employee_id": eid,
                        "client_id": client_id,
                        "site_id": site_id,
                        "effective_from": eff_from,
                        "manpower_type": (data.get("manpower_type") or to_ui_manpower_type(emp.get("employee_category"))).upper(),
                        "skill_category": skill,
                        "pay_basis": pay_basis,
                        "per_day_contract_rate": float(data.get("per_day_contract_rate") or 0.0),
                        "gross_salary": bd["gross_salary"],
                        "basic_vda": bd["basic_vda"],
                        "hra": bd["hra"],
                        "bonus": bd["bonus"],
                        "leave_amt": bd["leave_amt"],
                        "other_earnings": bd["other_earnings"],
                        "floor_variance_amt": bd["floor_variance_amt"],
                        "floor_variance_flag": bool(bd["floor_variance_flag"]),
                        "ot_rule": ot_rule,
                        "is_current": True,
                    }
                ).execute()

        if "shift_pattern" in data or "shift_id" in data:
            eff_shift_date = doj or datetime.now().strftime("%Y-%m-%d")
            self._sync_shift_assignment(eid, data.get("shift_pattern") or frm.get("shift_pattern") or "GS", eff_shift_date, shift_id=data.get("shift_id"))

        self.log_audit(client_id, "EMPLOYEE", emp["payroll_code"] or emp_code, "UPDATE_FRM01", new_val={"dossier_status": dossier_status})

    def bulk_employee_action(self, codes: list[str], action: str) -> int:
        emps = self.sb.table("employees").select("id,payroll_code").in_("payroll_code", codes).execute().data or []
        eids = [e["id"] for e in emps]
        if not eids:
            return 0
        now_iso = datetime.now(timezone.utc).isoformat()
        today_str = datetime.now().strftime("%Y-%m-%d")
        if action == "APPROVE_L3":
            self.sb.table("employee_frm01_extended").update(
                {
                    "l1_hr_approved": True,
                    "l2_site_approved": True,
                    "l3_approval_status": "APPROVED",
                    "l3_by": self.user_email,
                    "l3_date": today_str,
                    "updated_at": now_iso,
                }
            ).in_("employee_id", eids).execute()
        elif action == "VERIFY_BANK":
            kycs = self.sb.table("employee_kyc_bank").select("employee_id,account_no,ifsc_code").in_("employee_id", eids).execute().data or []
            ok_ids = [k["employee_id"] for k in kycs if k.get("account_no") and k.get("ifsc_code")]
            if ok_ids:
                self.sb.table("employee_kyc_bank").update({"bank_verified_flag": True, "updated_at": now_iso}).in_("employee_id", ok_ids).execute()
        self.log_audit(None, "EMPLOYEE_BULK", f"{len(eids)}_RECORDS", action, new_val={"employee_codes": codes})
        return len(eids)

    # ------------------------------------------------------------------
    # Mid-Month Site Transfer Timeline & Split Engine Support
    # ------------------------------------------------------------------

    def transfer_employee_site(
        self,
        emp_code: str,
        target_site_id: int,
        effective_date: str,
        reason: str = "",
        target_client_id: int | None = None,
        new_gross_salary: float | None = None,
    ) -> dict:
        emp = self._resolve_employee_row(emp_code)
        if not emp:
            raise StoreError("Employee not found.", 404)
        eid = emp["id"]
        target_site = self.get_site(int(target_site_id))
        if not target_site:
            raise StoreError("Target site not found.", 404)
        tgt_client_id = int(target_client_id or target_site["client_id"])

        try:
            datetime.strptime(effective_date[:10], "%Y-%m-%d")
        except ValueError as exc:
            raise StoreError("effective_date must be YYYY-MM-DD.") from exc
        eff_date = effective_date[:10]

        frm_res = self.sb.table("employee_frm01_extended").select("*").eq("employee_id", eid).execute()
        frm = frm_res.data[0] if frm_res.data else {}
        old_site_id = frm.get("site_id")

        allocs = self._fetch_all("employee_site_allocations", "*", [("eq", "employee_id", eid)], order_col="from_date")
        # Close active open allocation (or prevent overlapping future transfers)
        for a in allocs:
            if a.get("to_date") is None or a.get("to_date") >= eff_date:
                if a["from_date"][:10] >= eff_date:
                    # Delete or overwrite same-day/future open segment
                    self.sb.table("employee_site_allocations").delete().eq("id", a["id"]).execute()
                else:
                    self.sb.table("employee_site_allocations").update({"to_date": prev_date_str(eff_date)}).eq("id", a["id"]).execute()

        lc_res = self.sb.table("employee_lifecycle_events").insert(
            {
                "employee_id": eid,
                "event_type": "TRANSFER",
                "effective_date": eff_date,
                "previous_data": {"site_id": old_site_id, "site_code": emp.get("site_code")},
                "new_data": {"site_id": int(target_site_id), "site_code": target_site["site_code"]},
                "remarks": reason or f"Transferred to {target_site['site_code']}",
                "created_by": self.user_id,
            }
        ).execute()
        lc_id = lc_res.data[0]["id"] if lc_res.data else None

        new_alloc = self.sb.table("employee_site_allocations").insert(
            {
                "employee_id": eid,
                "client_id": tgt_client_id,
                "site_id": int(target_site_id),
                "from_date": eff_date,
                "to_date": None,
                "transfer_reason": reason or f"Site Transfer to {target_site['site_code']}",
                "lifecycle_event_id": lc_id,
            }
        ).execute()

        self.sb.table("employees").update({"site_code": target_site["site_code"], "updated_at": datetime.now(timezone.utc).isoformat()}).eq("id", eid).execute()
        self.sb.table("employee_frm01_extended").update({"client_id": tgt_client_id, "site_id": int(target_site_id), "updated_at": datetime.now(timezone.utc).isoformat()}).eq("employee_id", eid).execute()

        if new_gross_salary is not None:
            curr_sal_res = self.sb.table("employee_salary_structure").select("*").eq("employee_id", eid).eq("is_current", True).execute()
            curr_sal = curr_sal_res.data[0] if curr_sal_res.data else {}
            if curr_sal:
                self.sb.table("employee_salary_structure").update({"is_current": False, "effective_to": prev_date_str(eff_date)}).eq("id", curr_sal["id"]).execute()
            skill = (curr_sal.get("skill_category") or "").strip().upper()
            bd = compute_salary_breakdown(float(new_gross_salary), skill, target_site)
            self.sb.table("employee_salary_structure").insert(
                {
                    "employee_id": eid,
                    "client_id": tgt_client_id,
                    "site_id": int(target_site_id),
                    "effective_from": eff_date,
                    "manpower_type": curr_sal.get("manpower_type") or "MANPOWER",
                    "skill_category": skill,
                    "pay_basis": curr_sal.get("pay_basis") or "MONTHLY",
                    "per_day_contract_rate": float(curr_sal.get("per_day_contract_rate") or 0.0),
                    "gross_salary": bd["gross_salary"],
                    "basic_vda": bd["basic_vda"],
                    "hra": bd["hra"],
                    "bonus": bd["bonus"],
                    "leave_amt": bd["leave_amt"],
                    "other_earnings": bd["other_earnings"],
                    "floor_variance_amt": bd["floor_variance_amt"],
                    "floor_variance_flag": bool(bd["floor_variance_flag"]),
                    "ot_rule": curr_sal.get("ot_rule") or "SINGLE",
                    "is_current": True,
                }
            ).execute()

        self.log_audit(
            tgt_client_id,
            "SITE_TRANSFER",
            emp["payroll_code"] or emp_code,
            "TRANSFER",
            old_val={"site_id": old_site_id},
            new_val={"site_id": int(target_site_id), "effective_date": eff_date},
            reason=reason,
        )
        return {"allocation": new_alloc.data[0] if new_alloc.data else {}, "site_code": target_site["site_code"], "effective_date": eff_date}

    # ------------------------------------------------------------------
    # Stage 2 & Stage 3 Queries
    # ------------------------------------------------------------------

    def get_employees_for_site_month(self, client_id: int, site_id: int, month_year: str) -> tuple[list[dict], dict[int, list[dict]]]:
        """
        Returns active employees for site_id PLUS any employees who had an allocation
        at site_id during month_year before or after a mid-month transfer.
        """
        m_start, m_end, _ = month_bounds(month_year)
        lookups = self.get_lookups()
        alloc_site = self._fetch_all(
            "employee_site_allocations",
            "employee_id",
            [("eq", "client_id", client_id), ("eq", "site_id", site_id), ("lte", "from_date", m_end)],
        )
        frm_site = self._fetch_all(
            "employee_frm01_extended",
            "employee_id",
            [("eq", "client_id", client_id), ("eq", "site_id", site_id)],
        )
        eids = sorted({r["employee_id"] for r in alloc_site} | {r["employee_id"] for r in frm_site})
        if not eids:
            return [], {}

        all_allocs = self._fetch_all("employee_site_allocations", "*", [("in", "employee_id", eids)], order_col="from_date")
        allocs_by_eid: dict[int, list[dict]] = {}
        for a in all_allocs:
            allocs_by_eid.setdefault(a["employee_id"], []).append(a)

        # Keep employees whose monthly clipped allocations actually include site_id (or have no allocations and frm_site matches)
        frm_site_set = {r["employee_id"] for r in frm_site}
        filtered_eids = []
        for eid in eids:
            e_allocs = allocs_by_eid.get(eid) or []
            overlaps_site = any(
                a["site_id"] == site_id and (a["from_date"][:10] <= m_end) and ((a.get("to_date") or m_end)[:10] >= m_start)
                for a in e_allocs
            )
            if overlaps_site or (not e_allocs and eid in frm_site_set):
                filtered_eids.append(eid)

        if not filtered_eids:
            return [], {}

        emps = self._fetch_all("employees", "*", [("in", "id", filtered_eids)])
        frm_all = self._fetch_all("employee_frm01_extended", "*", [("in", "employee_id", filtered_eids)])
        frm_by_eid = {r["employee_id"]: r for r in frm_all}
        profiles = [self.merge_employee_profile(e, frm_by_eid.get(e["id"]), lookups) for e in emps]
        profiles.sort(key=lambda p: p["employee_code"] or "")
        return profiles, allocs_by_eid

    def get_month_attendance(self, emp_ids: list[int], month_year: str) -> dict[int, list[dict]]:
        if not emp_ids:
            return {}
        m_start, m_end, _ = month_bounds(month_year)
        rows = self._fetch_all(
            "daily_attendance",
            "*",
            [("in", "employee_id", emp_ids), ("gte", "attendance_date", m_start), ("lte", "attendance_date", m_end)],
            order_col="attendance_date",
        )
        by_eid: dict[int, list[dict]] = {}
        for r in rows:
            by_eid.setdefault(r["employee_id"], []).append(r)
        return by_eid

    def upsert_daily_attendance(self, records: list[dict]) -> None:
        if not records:
            return
        self.sb.table("daily_attendance").upsert(records, on_conflict="employee_id,attendance_date").execute()

    def get_staff_leave_map(self, cycle_id: int) -> dict[int, dict]:
        rows = self._fetch_all("staff_leave_ledger", "*", [("eq", "cycle_id", cycle_id)])
        return {r["employee_id"]: r for r in rows}

    def upsert_staff_leave(self, cycle_id: int, eid: int, open_el: float, earn_leave: float, comm_off: float, leave_adjusted: float, closing: float) -> None:
        self.sb.table("staff_leave_ledger").upsert(
            {
                "cycle_id": cycle_id,
                "employee_id": eid,
                "open_el": open_el,
                "earn_leave": earn_leave,
                "comm_off": comm_off,
                "leave_adjusted": leave_adjusted,
                "closing_balance": closing,
            },
            on_conflict="cycle_id,employee_id",
        ).execute()

    def list_exceptions(self, cycle_id: int) -> list[dict]:
        rows = self._fetch_all("attendance_exception_queue", "*", [("eq", "cycle_id", cycle_id)], order_col="id", desc=True)
        eids = sorted({r["employee_id"] for r in rows if r.get("employee_id")})
        emp_map = {}
        if eids:
            for e in self._fetch_all("employees", "id,full_name,gate_pass_no,payroll_code", [("in", "id", eids)]):
                emp_map[e["id"]] = e
        for r in rows:
            r["exc_id"] = r["id"]
            e = emp_map.get(r.get("employee_id")) or {}
            r["full_name"] = e.get("full_name")
            r["gate_pass_id"] = e.get("gate_pass_no")
            r["employee_code"] = e.get("payroll_code")
            r["resolved_flag"] = 1 if r.get("resolved_flag") else 0
        rows.sort(key=lambda r: (r["resolved_flag"], -r["id"]))
        return rows

    def replace_auto_exceptions(self, cycle_id: int, new_rows: list[dict]) -> None:
        (
            self.sb.table("attendance_exception_queue")
            .delete()
            .eq("cycle_id", cycle_id)
            .eq("resolved_flag", False)
            .in_("exception_type", ["PRE_DOJ_PUNCH", "POST_EXIT_PUNCH", "MISSING_DOJ", "MISSED_PUNCH"])
            .execute()
        )
        if new_rows:
            self.sb.table("attendance_exception_queue").insert(new_rows).execute()

    def insert_exceptions(self, rows: list[dict]) -> None:
        if rows:
            self.sb.table("attendance_exception_queue").insert(rows).execute()

    def resolve_exception(self, exc_id: int) -> dict | None:
        res = self.sb.table("attendance_exception_queue").select("*").eq("id", exc_id).execute()
        if not res.data:
            return None
        row = res.data[0]
        self.sb.table("attendance_exception_queue").update(
            {"resolved_flag": True, "resolved_by": self.user_email, "resolved_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", exc_id).execute()
        self.log_audit(row["client_id"], "ATT_EXCEPTION", exc_id, "RESOLVE_EXCEPTION", reason=row["details"])
        return row

    def list_leave_exits(self, emp_ids: list[int]) -> list[dict]:
        if not emp_ids:
            return []
        events = self._fetch_all(
            "employee_lifecycle_events",
            "*",
            [("in", "employee_id", emp_ids), ("in", "event_type", ["EXIT", "NOTICE_GIVEN", "REHIRE", "TRANSFER"])],
            order_col="id",
            desc=True,
        )
        emp_map = {e["id"]: e for e in self._fetch_all("employees", "id,payroll_code,full_name,gate_pass_no", [("in", "id", emp_ids)])}
        out = []
        for ev in events:
            em = emp_map.get(ev["employee_id"]) or {}
            nd = ev.get("new_data") or {}
            out.append(
                {
                    "exit_id": ev["id"],
                    "employee_code": em.get("payroll_code"),
                    "full_name": em.get("full_name"),
                    "gate_pass_id": em.get("gate_pass_no"),
                    "record_type": ev["event_type"],
                    "exit_date": ev.get("effective_date"),
                    "return_date": nd.get("return_date"),
                    "exit_status": nd.get("exit_status") or ev["event_type"].lower(),
                    "remarks": ev.get("remarks"),
                }
            )
        return out

    def log_lifecycle_exit(self, client_id: int, site_id: int, emp_code: str, record_type: str, exit_date: str | None, return_date: str | None, exit_status: str, remarks: str | None) -> None:
        emp = self._resolve_employee_row(emp_code)
        if not emp:
            raise StoreError("Employee not found.", 404)
        eid = emp["id"]
        ev_type = "EXIT" if record_type == "EXIT" else ("REHIRE" if record_type == "REJOIN" else "NOTICE_GIVEN")
        self.sb.table("employee_lifecycle_events").insert(
            {
                "employee_id": eid,
                "event_type": ev_type,
                "effective_date": exit_date or datetime.now().strftime("%Y-%m-%d"),
                "previous_data": {"employment_status": emp.get("employment_status"), "dor": emp.get("dor")},
                "new_data": {"exit_status": exit_status, "return_date": return_date},
                "remarks": remarks,
                "created_by": self.user_id,
            }
        ).execute()
        if record_type == "EXIT" and exit_status in ("without info", "removed", "terminated") and exit_date:
            self.sb.table("employees").update({"dor": exit_date, "employment_status": "EXITED", "updated_at": datetime.now(timezone.utc).isoformat()}).eq("id", eid).execute()
        self.log_audit(client_id, "LEAVE_EXIT", emp_code, f"LOG_{record_type}", new_val={"exit_status": exit_status, "exit_date": exit_date})

    # ------------------------------------------------------------------
    # Stage 3 Deductions
    # ------------------------------------------------------------------

    def get_deductions_data(self, client_id: int, site_id: int, month_year: str) -> dict:
        profiles, allocs_by_eid = self.get_employees_for_site_month(client_id, site_id, month_year)
        eids = [p["employee_id"] for p in profiles]
        cycle = self.ensure_cycle(client_id, site_id, month_year)
        heads = self.list_deduction_heads(client_id)
        if not eids:
            return {"cycle": cycle, "heads": heads, "profiles": [], "kyc": {}, "sal_hist": {}, "att": {}, "allocs": {}, "ledgers": {}, "line_items": {}, "leave": {}}

        kycs = {r["employee_id"]: r for r in self._fetch_all("employee_kyc_bank", "*", [("in", "employee_id", eids)])}
        sal_all = self._fetch_all("employee_salary_structure", "*", [("in", "employee_id", eids)], order_col="id", desc=True)
        sal_hist: dict[int, list[dict]] = {}
        for s in sal_all:
            sal_hist.setdefault(s["employee_id"], []).append(_serialize_sal(s))
        att = self.get_month_attendance(eids, month_year)
        ledgers = {r["employee_id"]: r for r in self._fetch_all("advance_deduction_ledger", "*", [("eq", "cycle_id", cycle["cycle_id"])])}
        l_ids = [r["id"] for r in ledgers.values()]
        line_items: dict[int, list[dict]] = {}
        if l_ids:
            for li in self._fetch_all("deduction_line_items", "*", [("in", "ledger_id", l_ids)]):
                line_items.setdefault(li["ledger_id"], []).append(li)
        leave = self.get_staff_leave_map(cycle["cycle_id"])

        return {
            "cycle": cycle,
            "heads": heads,
            "profiles": profiles,
            "kyc": kycs,
            "sal_hist": sal_hist,
            "att": att,
            "allocs": allocs_by_eid,
            "ledgers": ledgers,
            "line_items": line_items,
            "leave": leave,
        }

    def save_advance_deduction(self, cycle_id: int, client_id: int, site_id: int, eid: int, payload: dict, processed_items: list[dict]) -> int:
        res = (
            self.sb.table("advance_deduction_ledger")
            .upsert(
                {
                    "employee_id": eid,
                    "client_id": client_id,
                    "site_id": site_id,
                    "cycle_id": cycle_id,
                    **payload,
                },
                on_conflict="cycle_id,employee_id",
            )
            .execute()
        )
        ledger_id = res.data[0]["id"]
        self.sb.table("deduction_line_items").delete().eq("ledger_id", ledger_id).execute()
        if processed_items:
            rows = [{"ledger_id": ledger_id, **it} for it in processed_items]
            self.sb.table("deduction_line_items").insert(rows).execute()
        return ledger_id

    # ------------------------------------------------------------------
    # Stage 4: Pre-Payroll Clearance Gate
    # ------------------------------------------------------------------

    def get_clearance_map(self, cycle_id: int) -> dict[int, dict]:
        rows = self._fetch_all("payment_clearance_gate", "*", [("eq", "cycle_id", cycle_id)])
        return {r["employee_id"]: r for r in rows}

    def upsert_clearance_rows(self, records: list[dict]) -> None:
        if records:
            self.sb.table("payment_clearance_gate").upsert(records, on_conflict="cycle_id,employee_id").execute()

    def set_clearance_override(self, cycle_id: int, client_id: int, site_id: int, eid: int, clearance_status: str, override_status: str | None, reason: str | None) -> dict:
        payload = {
            "cycle_id": cycle_id,
            "client_id": client_id,
            "site_id": site_id,
            "employee_id": eid,
            "clearance_status": clearance_status,
            "manual_override_status": override_status,
            "manual_override_by": self.user_email if override_status else None,
            "override_reason": reason,
            "cleared_at": datetime.now(timezone.utc).isoformat() if clearance_status == "CLEARED" else None,
        }
        res = self.sb.table("payment_clearance_gate").upsert(payload, on_conflict="cycle_id,employee_id").execute()
        self.log_audit(client_id, "CLEARANCE_GATE", f"{cycle_id}:{eid}", override_status or "RESET_OVERRIDE", reason=reason)
        return res.data[0] if res.data else payload

    # ------------------------------------------------------------------
    # Stage 5: Cloud Payroll Run & Line Items
    # ------------------------------------------------------------------

    def list_payroll_runs(self, cycle_id: int) -> list[dict]:
        rows = self._fetch_all("payroll_run_header", "*", [("eq", "cycle_id", cycle_id)], order_col="run_version", desc=True)
        return [_serialize_run(r) for r in rows]

    def get_payroll_run_bundle(self, cycle_id: int, run_id: int | None = None) -> tuple[dict | None, list[dict]]:
        runs = self.list_payroll_runs(cycle_id)
        if not runs:
            return None, []
        hdr = next((r for r in runs if r["id"] == run_id), runs[0]) if run_id else runs[0]
        lines = self._fetch_all("payroll_line_items", "*", [("eq", "run_id", hdr["id"])], order_col="id")
        return hdr, lines

    def create_payroll_run(self, header_payload: dict, line_payloads: list[dict]) -> dict:
        cycle_id = header_payload["cycle_id"]
        existing = self.list_payroll_runs(cycle_id)
        if existing and existing[0]["payroll_lock_status"] == "LOCKED":
            raise StoreError("Payroll cycle is LOCKED. Unlock or create revision isn't permitted.")

        next_ver = (existing[0]["run_version"] + 1) if existing else 1
        db_header = {
            "cycle_id": cycle_id,
            "client_id": header_payload["client_id"],
            "site_id": header_payload["site_id"],
            "run_version": next_ver,
            "payroll_lock_status": header_payload.get("payroll_lock_status") or header_payload.get("run_status") or "DRAFT",
            "total_employees": int(header_payload.get("total_employees") or header_payload.get("total_headcount") or len(line_payloads)),
            "cleared_employees": int(header_payload.get("cleared_employees") or header_payload.get("cleared_headcount") or 0),
            "hold_employees": int(header_payload.get("hold_employees") or header_payload.get("hold_headcount") or 0),
            "total_earn_gross": float(header_payload.get("total_earn_gross") or header_payload.get("total_gross") or 0.0),
            "total_ot_pay": float(header_payload.get("total_ot_pay") or 0.0),
            "total_net_payable": float(header_payload.get("total_net_payable") or 0.0),
            "cleared_net_payable": float(header_payload.get("cleared_net_payable") or 0.0),
            "hold_net_payable": float(header_payload.get("hold_net_payable") or 0.0),
        }
        hdr_ins = self.sb.table("payroll_run_header").insert(db_header).execute()
        hdr = _serialize_run(hdr_ins.data[0])

        if line_payloads:
            for ln in line_payloads:
                ln["run_id"] = hdr["id"]
            self.sb.table("payroll_line_items").insert(line_payloads).execute()

        self.log_audit(
            db_header["client_id"],
            "PAYROLL_RUN",
            hdr["id"],
            f"RUN_PAYROLL_V{next_ver}",
            new_val={"total_employees": db_header["total_employees"], "total_net_payable": db_header["total_net_payable"]},
        )
        return hdr

    def update_payroll_lock(self, run_id: int, target_status: str) -> dict:
        res = self.sb.table("payroll_run_header").select("*").eq("id", run_id).execute()
        if not res.data:
            raise StoreError("Payroll run not found.", 404)
        hdr = res.data[0]
        upd = {
            "payroll_lock_status": target_status,
            "approved_by": self.user_email if target_status in ("APPROVED", "LOCKED") else None,
            "approved_at": datetime.now(timezone.utc).isoformat() if target_status in ("APPROVED", "LOCKED") else None,
        }
        self.sb.table("payroll_run_header").update(upd).eq("id", run_id).execute()
        self.log_audit(hdr["client_id"], "PAYROLL_RUN", run_id, f"SET_STATUS_{target_status}")
        return _serialize_run({**hdr, **upd})

    # ------------------------------------------------------------------
    # Stage 6: Configurable Bank Batch Export
    # ------------------------------------------------------------------

    def update_bank_template(self, site_id: int, columns_cfg: list[dict]) -> None:
        old = self.get_site(site_id)
        if not old:
            raise StoreError("Site not found.", 404)
        self.sb.table("site_rule_master").update(
            {"bank_template": columns_cfg, "updated_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", site_id).execute()
        self.log_audit(old["client_id"], "BANK_TEMPLATE", site_id, "UPDATE_TEMPLATE", new_val=columns_cfg)

    def list_bank_batches(self, run_id: int) -> list[dict]:
        rows = self._fetch_all("bank_batch_header", "*", [("eq", "run_id", run_id)], order_col="id", desc=True)
        for r in rows:
            r["batch_id"] = r["id"]
        return rows

    def record_bank_batch(self, payload: dict) -> dict:
        res = self.sb.table("bank_batch_header").insert({**payload, "exported_by": self.user_email}).execute()
        row = res.data[0]
        row["batch_id"] = row["id"]
        self.log_audit(payload["client_id"], "BANK_BATCH", row["id"], "EXPORT_BANK_BATCH", new_val=payload)
        return row

    # ------------------------------------------------------------------
    # Preset & Custom Report Builder Templates
    # ------------------------------------------------------------------

    def list_report_templates(self, client_id: int | None = None) -> list[dict]:
        rows = self._fetch_all("report_templates", "*", order_col="id")
        if client_id is not None:
            rows = [r for r in rows if r.get("client_id") in (None, client_id)]
        return rows

    def get_report_template(self, tpl_id: int | None = None, tpl_code: str | None = None) -> dict | None:
        if tpl_id:
            res = self.sb.table("report_templates").select("*").eq("id", tpl_id).execute()
            return res.data[0] if res.data else None
        if tpl_code:
            res = self.sb.table("report_templates").select("*").eq("template_code", tpl_code).execute()
            return res.data[0] if res.data else None
        return None

    def save_report_template(self, data: dict) -> dict:
        tpl_code = (data.get("template_code") or "").strip().upper().replace(" ", "_") or f"CUSTOM_{int(datetime.now(timezone.utc).timestamp())}"
        tpl_name = (data.get("template_name") or "").strip()
        base_dataset = (data.get("base_dataset") or "EMPLOYEE_MASTER").strip().upper()
        if not tpl_name:
            raise StoreError("template_name is required.")
        payload = {
            "client_id": data.get("client_id"),
            "template_code": tpl_code,
            "template_name": tpl_name,
            "report_category": "CUSTOM",
            "base_dataset": base_dataset,
            "filters_json": data.get("filters_json") or {},
            "selected_columns_json": data.get("selected_columns_json") or [],
            "group_by": data.get("group_by"),
            "sort_by": data.get("sort_by"),
            "is_default": False,
            "created_by": self.user_email,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        res = self.sb.table("report_templates").upsert(payload, on_conflict="template_code").execute()
        return res.data[0]

    def delete_report_template(self, tpl_id: int) -> None:
        tpl = self.get_report_template(tpl_id=tpl_id)
        if not tpl:
            raise StoreError("Report template not found.", 404)
        if tpl.get("report_category") == "PRESET":
            raise StoreError("System PRESET templates cannot be deleted.", 400)
        self.sb.table("report_templates").delete().eq("id", tpl_id).execute()

    # ------------------------------------------------------------------
    # SmartOffice Biometric Sync Unification (aaikrupa-attendance)
    # ------------------------------------------------------------------

    def get_sync_logs(self, limit: int = 10) -> list[dict]:
        res = self.sb.table("sync_logs").select("*").order("id", desc=True).limit(limit).execute()
        return res.data or []

    def invoke_smartoffice_sync(self, from_date: str, to_date: str, recalculate: bool = True) -> dict:
        url = f"{SUPABASE_URL}/functions/v1/sync-smartoffice-logs"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "apikey": SUPABASE_PUBLISHABLE_KEY,
            "Content-Type": "application/json",
        }
        try:
            resp = httpx.post(
                url,
                headers=headers,
                json={"fromDate": from_date, "toDate": to_date, "recalculate": recalculate},
                timeout=45.0,
            )
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"raw": resp.text}
        except Exception as exc:
            raise StoreError(f"SmartOffice sync request failed: {exc}", 502) from exc

        if resp.status_code >= 400:
            raise StoreError(data.get("error") or f"SmartOffice sync error ({resp.status_code})", resp.status_code)
        self.log_audit(None, "SMARTOFFICE", f"{from_date}..{to_date}", "SYNC_LOGS", new_val=data)
        return data

    def push_smartoffice_employee(self, emp_code: str, action: str = "add_employee", exit_date: str | None = None) -> dict:
        emp = self._resolve_employee_row(emp_code)
        if not emp:
            raise StoreError("Employee not found.", 404)
        eid = emp["id"]
        lookups = self.get_lookups()
        dept_name = lookups["depts"].get(emp.get("department_id"), {}).get("short_name") or "Default"
        desig_name = lookups["desigs"].get(emp.get("designation_id"), {}).get("designation_name") or "Default"

        if action == "set_user_expiration":
            body = {
                "action": "set_user_expiration",
                "payload": {
                    "SerialNumber": "0",
                    "EmployeeCode": emp["employee_code"],
                    "ExpirationDate": exit_date or emp.get("dor") or datetime.now().strftime("%Y-%m-%d"),
                },
            }
        else:
            body = {
                "action": "add_employee",
                "payload": {
                    "StaffCode": emp["employee_code"],
                    "StaffName": emp["full_name"],
                    "Gender": emp.get("gender") or "Male",
                    "Status": "Working" if (emp.get("employment_status") or "ACTIVE").upper() == "ACTIVE" else "Resigned",
                    "CompanySName": "Default",
                    "DepartmentSName": dept_name,
                    "Location": emp.get("site_code") or "Default",
                    "Designation": desig_name,
                    "Grade": "Default",
                    "Team": "Default",
                    "DOJ": emp.get("doj") or datetime.now().strftime("%Y-%m-%d"),
                },
            }

        url = f"{SUPABASE_URL}/functions/v1/smartoffice-admin"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "apikey": SUPABASE_PUBLISHABLE_KEY,
            "Content-Type": "application/json",
        }
        try:
            resp = httpx.post(url, headers=headers, json=body, timeout=30.0)
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {"raw": resp.text}
        except Exception as exc:
            raise StoreError(f"SmartOffice admin request failed: {exc}", 502) from exc

        if resp.status_code >= 400 or data.get("ok") is False:
            err_msg = data.get("error") or f"SmartOffice push failed ({resp.status_code})"
            raise StoreError(err_msg, 502 if resp.status_code < 400 else resp.status_code)

        now_iso = datetime.now(timezone.utc).isoformat()
        self.sb.table("employees").update({"smartoffice_synced_at": now_iso, "updated_at": now_iso}).eq("id", eid).execute()
        self.sb.table("employee_lifecycle_events").insert(
            {
                "employee_id": eid,
                "event_type": "SMARTOFFICE_EXIT" if action == "set_user_expiration" else "SMARTOFFICE_PUSH",
                "effective_date": exit_date or datetime.now().strftime("%Y-%m-%d"),
                "new_data": data,
                "remarks": f"Systematic sync via {action}",
                "created_by": self.user_id,
            }
        ).execute()
        self.log_audit(None, "SMARTOFFICE", emp["payroll_code"] or emp["employee_code"], action.upper(), new_val=data)
        return {"smartoffice_synced_at": now_iso, "response": data}

    def exit_employee(self, emp_code: str, exit_date: str, remarks: str | None = None, expire_smartoffice: bool = False) -> dict:
        emp = self._resolve_employee_row(emp_code)
        if not emp:
            raise StoreError("Employee not found.", 404)
        eid = emp["id"]
        now_iso = datetime.now(timezone.utc).isoformat()
        self.sb.table("employees").update(
            {"dor": exit_date, "employment_status": "EXITED", "updated_at": now_iso}
        ).eq("id", eid).execute()

        # Close any open site allocation cleanly on exit date
        open_allocs = self.sb.table("employee_site_allocations").select("*").eq("employee_id", eid).is_("to_date", "null").execute().data or []
        for al in open_allocs:
            self.sb.table("employee_site_allocations").update({"to_date": exit_date}).eq("id", al["id"]).execute()

        self.sb.table("employee_lifecycle_events").insert(
            {
                "employee_id": eid,
                "event_type": "EXIT",
                "effective_date": exit_date,
                "previous_data": {"employment_status": emp.get("employment_status"), "dor": emp.get("dor")},
                "new_data": {"employment_status": "EXITED", "dor": exit_date},
                "remarks": remarks or "Exited via Employee Lifecycle",
                "created_by": self.user_id,
            }
        ).execute()
        so_res = None
        so_warning = None
        if expire_smartoffice:
            try:
                so_res = self.push_smartoffice_employee(emp_code, action="set_user_expiration", exit_date=exit_date)
            except StoreError as exc:
                so_warning = exc.message
        self.log_audit(None, "EMPLOYEE", emp["payroll_code"] or emp_code, "EXIT", new_val={"dor": exit_date, "so_warning": so_warning})
        return {"employee_code": emp["payroll_code"] or emp_code, "dor": exit_date, "smartoffice": so_res, "smartoffice_warning": so_warning}

    def _apply_approved_leave_days(self, lr: dict, leave_code: str) -> int:
        from datetime import date
        f_dt = date.fromisoformat(str(lr["from_date"])[:10])
        t_dt = date.fromisoformat(str(lr["to_date"])[:10])
        eid = int(lr["employee_id"])
        is_half = str(lr.get("day_type") or "").upper() in ("HALF", "HALF_DAY")
        upserts = []
        cur = f_dt
        while cur <= t_dt:
            iso = cur.isoformat()
            upserts.append(
                {
                    "employee_id": eid,
                    "attendance_date": iso,
                    "status": "HALF_DAY" if is_half else "ON_LEAVE",
                    "leave_request_id": lr["id"],
                    "is_regularized": True,
                    "remark": f"Approved {leave_code or 'EL'} leave",
                    "solution": "Synced from Leave Approval",
                }
            )
            cur = cur + timedelta(days=1)
        if upserts:
            self.upsert_daily_attendance(upserts)
        return len(upserts)

    def review_leave_request(self, leave_id: int, target_status: str) -> dict:
        status = target_status.upper()
        if status not in ("APPROVED", "REJECTED"):
            raise StoreError("status must be APPROVED or REJECTED.")
        res = self.sb.table("leave_requests").select("*, leave_types(code)").eq("id", leave_id).execute()
        if not res.data:
            raise StoreError("Leave request not found.", 404)
        lr = res.data[0]
        now_iso = datetime.now(timezone.utc).isoformat()
        self.sb.table("leave_requests").update({"status": status, "reviewed_at": now_iso, "updated_at": now_iso}).eq("id", leave_id).execute()

        days_synced = 0
        if status == "APPROVED":
            lcode = (lr.get("leave_types") or {}).get("code") or "EL"
            days_synced = self._apply_approved_leave_days(lr, lcode)
            # Also sync leave_balances & staff_leave_ledger for that month if cycle exists
            month_year = str(lr["from_date"])[:7]
            f_year = int(month_year[:4])
            lb_res = (
                self.sb.table("leave_balances")
                .select("*")
                .eq("employee_id", lr["employee_id"])
                .eq("leave_type_id", lr["leave_type_id"])
                .eq("year", f_year)
                .execute()
            )
            delta = 0.5 if str(lr.get("day_type") or "").upper() in ("HALF", "HALF_DAY") else float(days_synced)
            if lb_res.data:
                lb = lb_res.data[0]
                new_used = float(lb.get("used") or 0) + delta
                self.sb.table("leave_balances").update({"used": new_used, "updated_at": now_iso}).eq("id", lb["id"]).execute()

            cycles = self.sb.table("payroll_cycles").select("id,client_id,site_id").eq("month_year", month_year).execute().data or []
            for cy in cycles:
                self.sync_approved_leaves_to_cycle(cy["id"], cy["client_id"], cy["site_id"], month_year)

        self.log_audit(None, "LEAVE", str(leave_id), f"LEAVE_{status}", new_val={"days_synced": days_synced})
        return {"leave_id": leave_id, "status": status, "days_synced": days_synced}

    def sync_approved_leaves_to_cycle(self, cycle_id: int, client_id: int, site_id: int, month_year: str) -> dict:
        m_start, m_end, _ = month_bounds(month_year)
        profiles, _ = self.get_employees_for_site_month(client_id, site_id, month_year)
        eids = [p["employee_id"] for p in profiles]
        if not eids:
            return {"synced_employees": 0, "synced_days": 0}

        # Sync APPROVED leave_requests overlapping this month into daily_attendance
        lrs = (
            self.sb.table("leave_requests")
            .select("*, leave_types(code)")
            .in_("employee_id", eids)
            .eq("status", "APPROVED")
            .lte("from_date", m_end)
            .gte("to_date", m_start)
            .execute()
            .data
            or []
        )
        days_synced = 0
        for lr in lrs:
            lcode = (lr.get("leave_types") or {}).get("code") or "EL"
            days_synced += self._apply_approved_leave_days(lr, lcode)

        # Pull leave_balances & daily_attendance ON_LEAVE counts into staff_leave_ledger
        year = int(month_year[:4])
        lbs = self.sb.table("leave_balances").select("*, leave_types(code)").in_("employee_id", eids).eq("year", year).execute().data or []
        bal_by_eid = {}
        for b in lbs:
            rec = bal_by_eid.setdefault(b["employee_id"], {"open_el": 0.0, "used_el": 0.0, "co_used": 0.0})
            code = (b.get("leave_types") or {}).get("code") or ""
            if code == "EL":
                rec["open_el"] += float(b.get("allocated") or 0)
                rec["used_el"] += float(b.get("used") or 0)
            elif code in ("CO", "COMP_OFF"):
                rec["co_used"] += float(b.get("used") or 0)

        att_by_eid = self.get_month_attendance(eids, month_year)
        existing_ledger = self.get_staff_leave_map(cycle_id)
        synced_emps = 0
        for p in profiles:
            eid = p["employee_id"]
            e_att = att_by_eid.get(eid) or []
            on_leave_days = sum(1.0 for r in e_att if (r.get("status") or "").upper() == "ON_LEAVE")
            b = bal_by_eid.get(eid) or {"open_el": 0.0, "used_el": 0.0, "co_used": 0.0}
            cur_l = existing_ledger.get(eid) or {}
            adj = max(float(cur_l.get("leave_adjusted") or 0.0), on_leave_days)
            open_el = b["open_el"] if b["open_el"] > 0 else float(cur_l.get("open_el") or 0.0)
            earn_el = float(cur_l.get("earn_leave") or 0.0)
            co = b["co_used"] if b["co_used"] > 0 else float(cur_l.get("comm_off") or 0.0)
            if adj > 0 or open_el > 0 or co > 0:
                closing = max(0.0, open_el + earn_el + co - adj)
                self.upsert_staff_leave(cycle_id, eid, open_el, earn_el, co, adj, closing)
                synced_emps += 1

        return {"synced_employees": synced_emps, "synced_days": days_synced}
