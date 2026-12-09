"""Pure service layer orchestrating TS Global Cloud Payroll, Attendance Split, Clearance, Bank Batch, Reports & FRM-01."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .db import (
    DEFAULT_BANK_TEMPLATE,
    REPORT_DATASET_COLUMNS,
    allocate_month_segments,
    apply_dynamic_filters_and_projection,
    build_annexure1_summary,
    compute_month_calendar_stats,
    compute_split_site_cycle_summary,
    daily_rows_to_matrix,
    evaluate_employee_hold_reasons,
    export_table_to_xlsx_bytes,
    matrix_to_daily_upserts,
    resolve_clearance_status,
)
from .supabase_store import CloudStore, StoreError

_TPL_DIR = Path(__file__).resolve().parent
_JINJA_ENV = Environment(
    loader=FileSystemLoader(str(_TPL_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def build_site_and_cycle_maps(store: CloudStore, client_id: int, month_year: str):
    sites = store.list_sites(client_id)
    site_rules_by_id = {s["site_id"]: s for s in sites}
    cycle_by_site_id = {s["site_id"]: store.ensure_cycle(client_id, s["site_id"], month_year) for s in sites}
    return site_rules_by_id, cycle_by_site_id


def _site_split_badge(segs: list[dict], site_rules_by_id: dict[int, dict]) -> str | None:
    if len(segs) <= 1:
        return None
    parts = []
    for sg in segs:
        scode = (site_rules_by_id.get(sg["site_id"]) or {}).get("site_code") or f"S{sg['site_id']}"
        parts.append(f"{scode} ({sg['from_date'][8:10]}–{sg['to_date'][8:10]})")
    return " → ".join(parts)


def get_attendance_matrix_view(store: CloudStore, client_id: int, site_id: int, month_year: str) -> dict:
    cycle = store.ensure_cycle(client_id, site_id, month_year)
    cal_stats = compute_month_calendar_stats(month_year)
    site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, client_id, month_year)

    profiles, allocs_by_eid = store.get_employees_for_site_month(client_id, site_id, month_year)
    eids = [p["employee_id"] for p in profiles]
    att_by_eid = store.get_month_attendance(eids, month_year)
    leave_by_eid = store.get_staff_leave_map(cycle["cycle_id"])
    leave_exits = store.list_leave_exits(eids)
    exceptions = store.list_exceptions(cycle["cycle_id"])

    rows = []
    for p in profiles:
        eid = p["employee_id"]
        e_att = att_by_eid.get(eid) or []
        segs = allocate_month_segments(
            allocs_by_eid.get(eid) or [],
            month_year,
            {"client_id": client_id, "site_id": p.get("site_id") or site_id},
        )
        site_ranges = [(s["from_date"], s["to_date"]) for s in segs if s["site_id"] == site_id]
        mat = daily_rows_to_matrix(e_att, month_year, active_site_ranges=site_ranges)
        lv = leave_by_eid.get(eid) or {}
        leave_adj = float(lv.get("leave_adjusted") or 0.0)

        split_res = compute_split_site_cycle_summary(
            month_year,
            segs,
            e_att,
            site_rules_by_id,
            cycle_by_site_id,
            {},
            {},
            leave_adjusted=leave_adj,
        )
        site_segs = [s for s in split_res["segments"] if s["site_id"] == site_id]
        row = {
            "cycle_id": cycle["cycle_id"],
            "client_id": client_id,
            "site_id": site_id,
            "employee_id": eid,
            "employee_code": p["employee_code"],
            "full_name": p["full_name"],
            "gate_pass_id": p.get("gate_pass_id"),
            "punch_code": p.get("punch_code"),
            "manpower_type": p.get("manpower_type"),
            "designation": p.get("designation"),
            "doj": p.get("doj"),
            "exit_date": p.get("exit_date"),
            "lifecycle_status": p.get("lifecycle_status"),
            **mat["days"],
            **mat["nights"],
            "in_site_mask": mat["in_site_mask"],
            "split_badge": _site_split_badge(segs, site_rules_by_id),
            "is_split": split_res["is_split"],
            "present_days": sum(s["present_days"] for s in site_segs),
            "absent_days": sum(s["absent_days"] for s in site_segs),
            "half_days": sum(s["half_days"] for s in site_segs),
            "paid_holidays": sum(s["paid_holidays"] for s in site_segs),
            "wo_days": sum(s["wo_days"] for s in site_segs),
            "sunday_wop_days": sum(s["sunday_wop_days"] for s in site_segs),
            "night_mandays": sum(s["night_mandays"] for s in site_segs),
            "ot_hours": mat["ot_hours"],
            "regular_paid_days": sum(s["regular_paid_days"] for s in site_segs),
            "leave_adjusted_days": sum(s["leave_adjusted_days"] for s in site_segs),
            "final_paid_days": round(sum(s["final_paid_days"] for s in site_segs), 2),
            "hr_remark": mat["hr_remark"],
            "open_el": float(lv.get("open_el") or 0.0),
            "earn_leave": float(lv.get("earn_leave") or 0.0),
            "comm_off": float(lv.get("comm_off") or 0.0),
            "leave_adjusted": leave_adj,
            "closing_balance": float(lv.get("closing_balance") or 0.0),
        }
        rows.append(row)

    return {
        "cycle": cycle,
        "calendar": cal_stats,
        "rows": rows,
        "leave_exits": leave_exits,
        "exceptions": exceptions,
    }


def save_attendance_row(store: CloudStore, cycle_id: int, emp_code: str, day_codes: list, night_codes: list, ot_hours: float = 0.0, hr_remark: str | None = None):
    cycle = store.get_cycle(int(cycle_id))
    if not cycle:
        raise StoreError("Cycle not found.", 404)
    if cycle["attendance_status"] == "FROZEN":
        raise StoreError("Attendance cycle is FROZEN. Unlock first to edit.")
    bundle = store.get_employee_bundle(emp_code)
    if not bundle:
        raise StoreError("Employee not found.", 404)
    eid = bundle["profile"]["employee_id"]
    month_year = cycle["month_year"]
    segs = allocate_month_segments(
        bundle["allocations"],
        month_year,
        {"client_id": cycle["client_id"], "site_id": bundle["profile"].get("site_id") or cycle["site_id"]},
    )
    allowed_ranges = [(s["from_date"], s["to_date"]) for s in segs if s["site_id"] == cycle["site_id"]]
    upserts = matrix_to_daily_upserts(
        eid,
        month_year,
        day_codes,
        night_codes,
        allowed_ranges=allowed_ranges or None,
        ot_hours=ot_hours,
        hr_remark=hr_remark,
    )
    store.upsert_daily_attendance(upserts)
    return len(upserts)


def scan_attendance_exceptions(store: CloudStore, cycle_id: int) -> list[dict]:
    cycle = store.get_cycle(int(cycle_id))
    if not cycle:
        raise StoreError("Cycle not found.", 404)
    cid, sid, month_year = cycle["client_id"], cycle["site_id"], cycle["month_year"]
    profiles, allocs_by_eid = store.get_employees_for_site_month(cid, sid, month_year)
    eids = [p["employee_id"] for p in profiles]
    att_by_eid = store.get_month_attendance(eids, month_year)
    _, _, total_days = __import__("automation.payroll.db", fromlist=["month_bounds"]).month_bounds(month_year)

    new_excs = []
    for p in profiles:
        eid = p["employee_id"]
        if not p.get("doj"):
            new_excs.append({
                "cycle_id": cycle_id, "client_id": cid, "site_id": sid,
                "raw_identifier": p["employee_code"], "employee_id": eid,
                "exception_type": "MISSING_DOJ",
                "details": f"{p['full_name']} has no Date of Joining (DOJ).",
            })
        segs = allocate_month_segments(allocs_by_eid.get(eid) or [], month_year, {"client_id": cid, "site_id": sid})
        site_ranges = [(s["from_date"], s["to_date"]) for s in segs if s["site_id"] == sid]
        mat = daily_rows_to_matrix(att_by_eid.get(eid) or [], month_year, active_site_ranges=site_ranges)
        for d in range(1, total_days + 1):
            date_str = f"{month_year}-{d:02d}"
            val = (mat["days"].get(f"day_{d:02d}") or "").upper()
            if val in ("P", "WOP", "HD"):
                if p.get("doj") and date_str < str(p["doj"])[:10]:
                    new_excs.append({
                        "cycle_id": cycle_id, "client_id": cid, "site_id": sid,
                        "raw_identifier": p["employee_code"], "employee_id": eid,
                        "exception_type": "PRE_DOJ_PUNCH",
                        "details": f"Worked {date_str} ({val}) before DOJ {p['doj']}.",
                    })
                    break
                if p.get("exit_date") and date_str > str(p["exit_date"])[:10]:
                    new_excs.append({
                        "cycle_id": cycle_id, "client_id": cid, "site_id": sid,
                        "raw_identifier": p["employee_code"], "employee_id": eid,
                        "exception_type": "POST_EXIT_PUNCH",
                        "details": f"Worked {date_str} ({val}) after Exit Date {p['exit_date']}.",
                    })
                    break

    store.replace_auto_exceptions(cycle_id, new_excs)
    return new_excs


def import_master_link_csv(store: CloudStore, cycle_id: int, csv_text: str) -> dict:
    cycle = store.get_cycle(int(cycle_id))
    if not cycle:
        raise StoreError("Cycle not found.", 404)
    if cycle["attendance_status"] == "FROZEN":
        raise StoreError("Cycle is FROZEN.")

    month_year = cycle["month_year"]
    profiles, allocs_by_eid = store.get_employees_for_site_month(cycle["client_id"], cycle["site_id"], month_year)
    lookup = {}
    profile_by_eid = {}
    for p in profiles:
        eid = p["employee_id"]
        profile_by_eid[eid] = p
        for key in [p["employee_code"], p.get("gate_pass_id"), p.get("punch_code")]:
            if key:
                lookup[str(key).strip().upper()] = eid
        for alias in (p.get("punch_aliases") or []):
            if alias:
                lookup[str(alias).strip().upper()] = eid

    reader = csv.DictReader(io.StringIO(csv_text))
    mapped_count = 0
    unmapped_rows = []
    upserts_all = []
    for row in reader:
        ident = (row.get("identifier") or row.get("Punch_Code") or row.get("Gate_Pass_ID") or row.get("punch_code") or "").strip().upper()
        if not ident:
            continue
        eid = lookup.get(ident)
        if not eid:
            unmapped_rows.append({
                "cycle_id": int(cycle_id), "client_id": cycle["client_id"], "site_id": cycle["site_id"],
                "raw_identifier": ident, "employee_id": None, "exception_type": "UNMAPPED_ID",
                "details": f"Uploaded punch/gate-pass ID '{ident}' not found in Master Link.",
            })
            continue
        segs = allocate_month_segments(
            allocs_by_eid.get(eid) or [], month_year,
            {"client_id": cycle["client_id"], "site_id": profile_by_eid[eid].get("site_id") or cycle["site_id"]},
        )
        allowed_ranges = [(s["from_date"], s["to_date"]) for s in segs if s["site_id"] == cycle["site_id"]]
        day_codes = [(row.get(f"day_{d:02d}") or row.get(str(d)) or "").strip().upper() or None for d in range(1, 32)]
        night_codes = [(row.get(f"N{d}") or row.get(f"night_{d:02d}") or "").strip().upper() or None for d in range(1, 32)]
        ot_hrs = float(row.get("ot_hours") or 0.0)
        upserts_all.extend(matrix_to_daily_upserts(eid, month_year, day_codes, night_codes, allowed_ranges=allowed_ranges or None, ot_hours=ot_hrs))
        mapped_count += 1

    store.upsert_daily_attendance(upserts_all)
    store.insert_exceptions(unmapped_rows)
    return {"mapped_count": mapped_count, "unmapped_count": len(unmapped_rows)}


def compute_employee_headroom_and_totals(store: CloudStore, client_id: int, site_id: int, month_year: str, p: dict, data: dict, site_rules_by_id: dict, cycle_by_site_id: dict):
    eid = p["employee_id"]
    k = data["kyc"].get(eid) or {}
    sal_hist = data["sal_hist"].get(eid) or []
    curr_sal = next((s for s in sal_hist if s.get("is_current")), sal_hist[0] if sal_hist else {})
    segs = allocate_month_segments(
        data["allocs"].get(eid) or [],
        month_year,
        {"client_id": client_id, "site_id": p.get("site_id") or site_id},
    )
    leave_adj = float((data["leave"].get(eid) or {}).get("leave_adjusted") or 0.0)
    res = compute_split_site_cycle_summary(
        month_year, segs, data["att"].get(eid) or [], site_rules_by_id, cycle_by_site_id,
        k, curr_sal, sal_hist, leave_adjusted=leave_adj,
    )
    tot = res["totals"]
    headroom = max(0.0, round(tot.get("total_earnings", 0.0) - tot.get("statutory_deductions", 0.0), 2))
    return res, curr_sal, k, headroom


def build_split_preview(store: CloudStore, client_id: int, month_year: str) -> list[dict]:
    site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, client_id, month_year)
    if not site_rules_by_id:
        return []
    seen = {}
    first_sid = next(iter(site_rules_by_id.keys()))
    ded_data = store.get_deductions_data(client_id, first_sid, month_year)
    for sid in site_rules_by_id:
        if sid != first_sid:
            d2 = store.get_deductions_data(client_id, sid, month_year)
            ded_data["kyc"].update(d2["kyc"])
            ded_data["sal_hist"].update(d2["sal_hist"])
            ded_data["allocs"].update(d2["allocs"])
            ded_data["att"].update(d2["att"])
            ded_data["leave"].update(d2["leave"])
            for p in d2["profiles"]:
                seen[p["employee_id"]] = p
        for p in ded_data["profiles"]:
            seen[p["employee_id"]] = p

    rows = []
    for eid, p in seen.items():
        segs = allocate_month_segments(ded_data["allocs"].get(eid) or [], month_year, {"client_id": client_id, "site_id": p.get("site_id") or first_sid})
        res = compute_split_site_cycle_summary(
            month_year, segs, ded_data["att"].get(eid) or [],
            site_rules_by_id, cycle_by_site_id,
            ded_data["kyc"].get(eid) or {},
            next((s for s in (ded_data["sal_hist"].get(eid) or []) if s.get("is_current")), {}),
            ded_data["sal_hist"].get(eid) or [],
            leave_adjusted=float((ded_data["leave"].get(eid) or {}).get("leave_adjusted") or 0.0),
        )
        if res["is_split"]:
            rows.append({
                "employee_code": p["employee_code"],
                "full_name": p["full_name"],
                "segments": [
                    {**sg, "site_code": (site_rules_by_id.get(sg["site_id"]) or {}).get("site_code") or f"S{sg['site_id']}"}
                    for sg in res["segments"]
                ],
                "totals": res["totals"],
            })
    return rows


def get_deductions_view(store: CloudStore, client_id: int, site_id: int, month_year: str) -> dict:
    data = store.get_deductions_data(client_id, site_id, month_year)
    site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, client_id, month_year)
    rows = []
    for p in data["profiles"]:
        eid = p["employee_id"]
        res, curr_sal, k, headroom = compute_employee_headroom_and_totals(
            store, client_id, site_id, month_year, p, data, site_rules_by_id, cycle_by_site_id
        )
        tot = res["totals"]
        led = data["ledgers"].get(eid) or {}
        lid = led.get("id")
        rows.append({
            "employee_id": eid,
            "employee_code": p["employee_code"],
            "full_name": p["full_name"],
            "gate_pass_id": p.get("gate_pass_id"),
            "manpower_type": p.get("manpower_type"),
            "designation": p.get("designation"),
            "is_split": res["is_split"],
            "gross_salary": curr_sal.get("gross_salary", 0.0),
            "final_paid_days": tot.get("final_paid_days", 0.0),
            "projected_earn_gross": tot.get("earn_gross", 0.0),
            "projected_ot_pay": tot.get("ot_pay", 0.0),
            "projected_statutory": tot.get("statutory_deductions", 0.0),
            "max_deductible_headroom": headroom,
            "opening_balance": float(led.get("opening_balance") or 0.0),
            "new_advance_issued": float(led.get("new_advance_issued") or 0.0),
            "issue_date": led.get("issue_date"),
            "planned_recovery": float(led.get("planned_recovery") or 0.0),
            "actual_recovery_applied": float(led.get("actual_recovery_applied") or 0.0),
            "closing_balance": float(led.get("closing_balance") or 0.0),
            "custom_deductions_total": float(led.get("custom_deductions_total") or 0.0),
            "deduction_notes": led.get("deduction_notes") or "",
            "line_items": data["line_items"].get(lid, []) if lid else [],
        })
    return {"cycle": data["cycle"], "heads": data["heads"], "rows": rows}


def save_advance_row(
    store: CloudStore,
    cycle_id: int,
    emp_code: str,
    opening_balance: float,
    new_advance_issued: float,
    planned_recovery: float,
    line_items: list[dict] | None = None,
    issue_date: str | None = None,
    deduction_notes: str | None = None,
) -> dict:
    cycle = store.get_cycle(int(cycle_id))
    if not cycle:
        raise StoreError("Cycle not found.", 404)
    if cycle["attendance_status"] == "FROZEN":
        raise StoreError("Cycle is FROZEN; deductions are locked.")

    ded_data = store.get_deductions_data(cycle["client_id"], cycle["site_id"], cycle["month_year"])
    prof = next((p for p in ded_data["profiles"] if p["employee_code"] == emp_code), None)
    if not prof:
        raise StoreError("Employee not found in this site/month cycle.", 404)

    site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, cycle["client_id"], cycle["month_year"])
    _, _, _, headroom = compute_employee_headroom_and_totals(
        store, cycle["client_id"], cycle["site_id"], cycle["month_year"], prof, ded_data, site_rules_by_id, cycle_by_site_id
    )

    total_available_adv = max(0.0, opening_balance + new_advance_issued)
    requested_adv = min(planned_recovery, total_available_adv)
    actual_adv = min(requested_adv, headroom)
    remaining_headroom = max(0.0, round(headroom - actual_adv, 2))

    applied_custom_total = 0.0
    processed_items = []
    for item in (line_items or []):
        p_amt = max(0.0, float(item.get("planned_amount") or 0.0))
        if p_amt <= 0:
            continue
        applied = min(p_amt, remaining_headroom)
        carry = round(p_amt - applied, 2)
        remaining_headroom = max(0.0, round(remaining_headroom - applied, 2))
        applied_custom_total += applied
        processed_items.append({
            "head_id": item.get("head_id"),
            "head_code": item.get("head_code") or "OTHER",
            "planned_amount": p_amt,
            "applied_amount": applied,
            "carried_forward_amount": carry,
            "remarks": item.get("remarks"),
        })

    closing_balance = round((opening_balance + new_advance_issued) - actual_adv + sum(i["carried_forward_amount"] for i in processed_items), 2)
    store.save_advance_deduction(
        int(cycle_id), cycle["client_id"], cycle["site_id"], prof["employee_id"],
        {
            "opening_balance": opening_balance,
            "new_advance_issued": new_advance_issued,
            "issue_date": issue_date or None,
            "planned_recovery": planned_recovery,
            "actual_recovery_applied": actual_adv,
            "closing_balance": closing_balance,
            "custom_deductions_total": round(applied_custom_total, 2),
            "deduction_notes": deduction_notes,
        },
        processed_items,
    )
    return {
        "actual_recovery_applied": actual_adv,
        "custom_deductions_total": round(applied_custom_total, 2),
        "closing_balance": closing_balance,
        "safeguard_capped": (requested_adv > actual_adv) or any(i["carried_forward_amount"] > 0 for i in processed_items),
    }


def get_clearance_view(store: CloudStore, client_id: int, site_id: int, month_year: str):
    ded_data = store.get_deductions_data(client_id, site_id, month_year)
    cycle = ded_data["cycle"]
    cycle_id = cycle["cycle_id"]
    site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, client_id, month_year)
    gate_map = store.get_clearance_map(cycle_id)
    excs = store.list_exceptions(cycle_id)
    unres_counts = {}
    for ex in excs:
        if not ex.get("resolved_flag") and ex.get("employee_id"):
            unres_counts[ex["employee_id"]] = unres_counts.get(ex["employee_id"], 0) + 1

    today_str = datetime.now().strftime("%Y-%m-%d")
    rows = []
    for p in ded_data["profiles"]:
        eid = p["employee_id"]
        res, _, k, _ = compute_employee_headroom_and_totals(
            store, client_id, site_id, month_year, p, ded_data, site_rules_by_id, cycle_by_site_id
        )
        tot = res["totals"]
        led = ded_data["ledgers"].get(eid) or {}
        tot_ded = tot.get("statutory_deductions", 0.0) + float(led.get("actual_recovery_applied") or 0.0) + float(led.get("custom_deductions_total") or 0.0)
        est_net = max(0.0, round(tot.get("total_earnings", 0.0) - tot_ded, 2))
        computed_reasons = evaluate_employee_hold_reasons(p, k, unres_counts.get(eid, 0), today_str=today_str)
        existing_gate = gate_map.get(eid) or {}
        auto_reasons = existing_gate.get("auto_hold_reasons") if existing_gate else computed_reasons
        override_st = existing_gate.get("manual_override_status")
        clr_status = existing_gate.get("clearance_status") or resolve_clearance_status(auto_reasons, override_st)
        rows.append({
            "employee_id": eid,
            "employee_code": p["employee_code"],
            "full_name": p["full_name"],
            "manpower_type": p.get("manpower_type"),
            "designation": p.get("designation"),
            "doj": p.get("doj"),
            "dossier_status": p.get("dossier_status"),
            "l3_approval_status": p.get("l3_approval_status"),
            "bank_ok": bool(k.get("account_no") and k.get("ifsc_code")),
            "pf_compliance_track": tot.get("pf_compliance_track", "NON_COMPLIANCE"),
            "final_paid_days": tot.get("final_paid_days", 0.0),
            "est_net_payable": est_net,
            "clearance_status": clr_status,
            "auto_hold_reasons": auto_reasons or [],
            "computed_hold_reasons": computed_reasons,
            "manual_override_status": override_st,
            "manual_override_by": existing_gate.get("manual_override_by"),
            "override_reason": existing_gate.get("override_reason"),
        })
    cleared_cnt = sum(1 for r in rows if r["clearance_status"] == "CLEARED")
    summary = {
        "total": len(rows),
        "cleared": cleared_cnt,
        "on_hold": len(rows) - cleared_cnt,
        "cleared_amount": round(sum(r["est_net_payable"] for r in rows if r["clearance_status"] == "CLEARED"), 2),
        "hold_amount": round(sum(r["est_net_payable"] for r in rows if r["clearance_status"] == "ON_HOLD"), 2),
    }
    return cycle, summary, rows


def scan_clearance_gate(store: CloudStore, client_id: int, site_id: int, month_year: str, reset_overrides: bool = False) -> dict:
    cycle, _, rows = get_clearance_view(store, client_id, site_id, month_year)
    now_iso = datetime.now(timezone.utc).isoformat()
    upserts = []
    for r in rows:
        reasons = r["computed_hold_reasons"]
        override = None if reset_overrides else r["manual_override_status"]
        clr_status = resolve_clearance_status(reasons, override)
        upserts.append({
            "cycle_id": cycle["cycle_id"],
            "client_id": int(client_id),
            "site_id": int(site_id),
            "employee_id": r["employee_id"],
            "clearance_status": clr_status,
            "auto_hold_reasons": reasons,
            "manual_override_status": override,
            "manual_override_by": None if reset_overrides else r["manual_override_by"],
            "override_reason": None if reset_overrides else r["override_reason"],
            "cleared_at": now_iso if clr_status == "CLEARED" else None,
        })
    store.upsert_clearance_rows(upserts)
    return {
        "scanned": len(upserts),
        "cleared": sum(1 for u in upserts if u["clearance_status"] == "CLEARED"),
        "on_hold": sum(1 for u in upserts if u["clearance_status"] == "ON_HOLD"),
    }


def _enrich_payroll_lines(store: CloudStore, lines: list[dict], client_id: int, month_year: str, ded_cache: dict | None = None, sites_map: dict | None = None) -> list[dict]:
    if not lines:
        return []
    sites = sites_map or {s["site_id"]: s for s in store.list_sites(client_id)}
    all_emps, all_kyc, all_sal, all_led = {}, {}, {}, {}
    cache = dict(ded_cache or {})
    for sid in {ln["site_id"] for ln in lines}:
        if sid not in cache:
            cache[sid] = store.get_deductions_data(client_id, sid, month_year)
        d = cache[sid]
        all_kyc.update(d["kyc"])
        for eid, slist in d["sal_hist"].items():
            all_sal[eid] = next((x for x in slist if x.get("is_current")), slist[0] if slist else {})
        all_led.update(d["ledgers"])
        for p in d["profiles"]:
            all_emps[p["employee_id"]] = p

    enriched = []
    for ln in lines:
        eid = ln["employee_id"]
        p = all_emps.get(eid) or {}
        k = all_kyc.get(eid) or {}
        sal = all_sal.get(eid) or {}
        led = all_led.get(eid) or {}
        sm = sites.get(ln["site_id"]) or {}
        emp_code = p.get("employee_code") or str(eid)
        enriched.append({
            **ln,
            "employee_code": emp_code,
            "payroll_code": emp_code,
            "full_name": p.get("full_name") or "",
            "designation": p.get("designation") or "",
            "gate_pass_id": p.get("gate_pass_id"),
            "gate_pass_no": p.get("gate_pass_id"),
            "site_code": sm.get("site_code") or p.get("site_code"),
            "site_name": sm.get("site_name") or sm.get("site_code") or "",
            "gross_salary": float(sal.get("gross_salary") or 0.0),
            "pf_applicable": k.get("pf_applicable") or "NO",
            "closing_balance": float(led.get("closing_balance") or 0.0),
            "bank_name": k.get("bank_name"),
            "branch_name": k.get("branch_name"),
            "account_no": k.get("account_no"),
            "ifsc_code": k.get("ifsc_code"),
            "beneficiary_name": k.get("beneficiary_name") or p.get("full_name") or "",
            "uan_no": k.get("uan_no"),
            "esic_ip_no": k.get("esic_ip_no"),
            "bank_verified_flag": bool(k.get("bank_verified_flag")),
        })
    enriched.sort(key=lambda r: (r["employee_code"], r.get("allocation_from") or ""))
    return enriched


def run_and_save_payroll(store: CloudStore, client_id: int, site_id: int, month_year: str) -> dict:
    ded_data = store.get_deductions_data(client_id, site_id, month_year)
    cycle = ded_data["cycle"]
    cycle_id = cycle["cycle_id"]
    site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, client_id, month_year)
    gate_map = store.get_clearance_map(cycle_id)
    today_str = datetime.now().strftime("%Y-%m-%d")

    line_payloads = []
    tot_gross = tot_ot = tot_net = clr_net = hold_net = 0.0
    clr_cnt = hold_cnt = 0

    for p in ded_data["profiles"]:
        eid = p["employee_id"]
        res, _, k, _ = compute_employee_headroom_and_totals(
            store, client_id, site_id, month_year, p, ded_data, site_rules_by_id, cycle_by_site_id
        )
        site_segs = [s for s in res["segments"] if s["site_id"] == site_id]
        if not site_segs:
            continue

        paid_days = round(sum(s["final_paid_days"] for s in site_segs), 2)
        earn_basic = round(sum(s["earn_basic"] for s in site_segs), 2)
        earn_hra = round(sum(s["earn_hra"] for s in site_segs), 2)
        earn_bonus = round(sum(s["earn_bonus"] for s in site_segs), 2)
        earn_leave = round(sum(s["earn_leave"] for s in site_segs), 2)
        earn_other = round(sum(s["earn_other"] for s in site_segs), 2)
        earn_gross = round(sum(s["earn_gross"] for s in site_segs), 2)
        night_md = round(sum(s["night_mandays"] for s in site_segs), 2)
        sun_wop = round(sum(s["sunday_wop_days"] for s in site_segs), 2)
        ot_hrs = round(sum(s["ot_hours"] for s in site_segs), 2)
        ot_pay = round(sum(s["ot_pay"] for s in site_segs), 2)
        total_earnings = round(earn_gross + ot_pay, 2)
        pf_emp = round(sum(s["pf_emp"] for s in site_segs), 2)
        pf_empr = round(sum(s["pf_empr"] for s in site_segs), 2)
        esic_emp = round(sum(s["esic_emp"] for s in site_segs), 2)
        esic_empr = round(sum(s["esic_empr"] for s in site_segs), 2)
        pt_ded = round(sum(s["pt_ded"] for s in site_segs), 2)

        led = ded_data["ledgers"].get(eid) or {}
        req_adv = float(led.get("actual_recovery_applied") or 0.0)
        req_other = float(led.get("custom_deductions_total") or 0.0)
        avail_after_stat = max(0.0, round(total_earnings - (pf_emp + esic_emp + pt_ded), 2))
        adv_ded = min(req_adv, avail_after_stat)
        other_ded = min(req_other, max(0.0, round(avail_after_stat - adv_ded, 2)))
        total_ded = round(pf_emp + esic_emp + pt_ded + adv_ded + other_ded, 2)
        net_payable = max(0.0, round(total_earnings - total_ded, 2))
        employer_ctc = round(total_earnings + pf_empr + esic_empr, 2)

        gate = gate_map.get(eid) or {}
        if gate:
            clr_status = gate.get("clearance_status") or "ON_HOLD"
        else:
            reasons = evaluate_employee_hold_reasons(p, k, 0, today_str=today_str)
            clr_status = resolve_clearance_status(reasons, None)
        hold_flag = clr_status != "CLEARED"

        track = res["totals"].get("pf_compliance_track", "NON_COMPLIANCE")
        line_payloads.append({
            "cycle_id": cycle_id,
            "employee_id": eid,
            "site_id": site_id,
            "allocation_from": site_segs[0]["allocation_from"],
            "allocation_to": site_segs[-1]["allocation_to"],
            "manpower_type": p.get("manpower_type") or "MANPOWER",
            "pf_compliance_track": track,
            "clearance_status": clr_status,
            "paid_days": paid_days,
            "per_day_rate": site_segs[-1]["per_day_rate"],
            "earn_basic": earn_basic,
            "earn_hra": earn_hra,
            "earn_bonus": earn_bonus,
            "earn_leave": earn_leave,
            "earn_other": earn_other,
            "earn_gross": earn_gross,
            "night_mandays": night_md,
            "sunday_wop_days": sun_wop,
            "ot_hours": ot_hrs,
            "ot_pay": ot_pay,
            "total_earnings": total_earnings,
            "pf_emp": pf_emp,
            "pf_empr": pf_empr,
            "esic_emp": esic_emp,
            "esic_empr": esic_empr,
            "pt_ded": pt_ded,
            "advance_ded": adv_ded,
            "other_ded_total": other_ded,
            "total_deductions": total_ded,
            "net_payable": net_payable,
            "employer_ctc": employer_ctc,
            "hold_flag": hold_flag,
        })
        tot_gross += earn_gross
        tot_ot += ot_pay
        tot_net += net_payable
        if hold_flag:
            hold_cnt += 1
            hold_net += net_payable
        else:
            clr_cnt += 1
            clr_net += net_payable

    hdr = store.create_payroll_run(
        {
            "cycle_id": cycle_id,
            "client_id": client_id,
            "site_id": site_id,
            "payroll_lock_status": "DRAFT",
            "total_employees": len(line_payloads),
            "cleared_employees": clr_cnt,
            "hold_employees": hold_cnt,
            "total_earn_gross": round(tot_gross, 2),
            "total_ot_pay": round(tot_ot, 2),
            "total_net_payable": round(tot_net, 2),
            "cleared_net_payable": round(clr_net, 2),
            "hold_net_payable": round(hold_net, 2),
        },
        line_payloads,
    )
    enriched = _enrich_payroll_lines(store, line_payloads, client_id, month_year, ded_cache={site_id: ded_data}, sites_map=site_rules_by_id)
    annexure1 = build_annexure1_summary(enriched, site_rules_by_id)
    return {"run": hdr, "lines": enriched, "annexure1": annexure1}


def get_payroll_view(store: CloudStore, client_id: int, site_id: int, month_year: str, run_id: int | None = None) -> dict:
    cycle = store.ensure_cycle(client_id, site_id, month_year)
    runs = store.list_payroll_runs(cycle["cycle_id"])
    hdr, raw_lines = store.get_payroll_run_bundle(cycle["cycle_id"], run_id)
    if not hdr:
        return {"cycle": cycle, "runs": runs, "run": None, "lines": [], "annexure1": []}
    site_rules_by_id = {s["site_id"]: s for s in store.list_sites(client_id)}
    enriched = _enrich_payroll_lines(store, raw_lines, client_id, month_year, sites_map=site_rules_by_id)
    annexure1 = build_annexure1_summary(enriched, site_rules_by_id)
    return {"cycle": cycle, "runs": runs, "run": hdr, "lines": enriched, "annexure1": annexure1}


def _resolve_bank_template(site: dict) -> list[dict]:
    tpl = site.get("bank_template")
    return tpl if (isinstance(tpl, list) and tpl) else DEFAULT_BANK_TEMPLATE


def _bank_eligible_and_excluded(enriched_lines: list[dict], compliance_track: str | None = None):
    eligible, excluded = [], []
    for r in enriched_lines:
        if compliance_track and compliance_track != "ALL" and r.get("pf_compliance_track") != compliance_track:
            continue
        reasons = []
        if r.get("clearance_status") != "CLEARED" or r.get("hold_flag"):
            reasons.append("CLEARANCE_ON_HOLD")
        if not r.get("account_no") or not r.get("ifsc_code"):
            reasons.append("MISSING_BANK_OR_IFSC")
        if float(r.get("net_payable") or 0.0) <= 0:
            reasons.append("ZERO_NET_PAYABLE")
        if reasons:
            excluded.append({**r, "exclude_reasons": reasons})
        else:
            eligible.append(r)
    return eligible, excluded


def get_bank_batch_view(store: CloudStore, client_id: int, site_id: int, month_year: str, track: str = "ALL") -> dict:
    site = store.get_site(site_id) or {}
    cycle = store.ensure_cycle(client_id, site_id, month_year)
    hdr, raw_lines = store.get_payroll_run_bundle(cycle["cycle_id"])
    if not hdr:
        return {"run": None, "bank_template": _resolve_bank_template(site), "eligible": [], "excluded": [], "batches": [], "eligible_total": 0.0, "excluded_total": 0.0}
    enriched = _enrich_payroll_lines(store, raw_lines, client_id, month_year)
    eligible, excluded = _bank_eligible_and_excluded(enriched, None if track == "ALL" else track)
    batches = store.list_bank_batches(hdr["run_id"])
    return {
        "run": hdr,
        "bank_template": _resolve_bank_template(site),
        "eligible": eligible,
        "excluded": excluded,
        "batches": batches,
        "eligible_total": round(sum(float(x["net_payable"] or 0.0) for x in eligible), 2),
        "excluded_total": round(sum(float(x["net_payable"] or 0.0) for x in excluded), 2),
    }


def export_bank_batch_bytes(store: CloudStore, client_id: int, site_id: int, month_year: str, track: str = "COMPLIANCE_PF", fmt: str = "XLSX") -> tuple[bytes, str, str]:
    site = store.get_site(int(site_id)) or {}
    cycle = store.ensure_cycle(int(client_id), int(site_id), month_year)
    hdr, raw_lines = store.get_payroll_run_bundle(cycle["cycle_id"])
    if not hdr:
        raise StoreError("Compute & Save Payroll Run in Payroll Manager first before exporting Bank Batch.", 400)
    enriched = _enrich_payroll_lines(store, raw_lines, int(client_id), month_year)
    eligible, _ = _bank_eligible_and_excluded(enriched, track)
    if not eligible:
        raise StoreError(f"No eligible CLEARED beneficiaries with verified Bank/IFSC in track {track}.", 400)

    tpl = [c for c in _resolve_bank_template(site) if c.get("enabled", True)]
    columns = [{"key": c["key"], "label": c["header"]} for c in tpl]
    export_rows = []
    for idx, r in enumerate(eligible, start=1):
        row_dict = {
            "sr_no": idx,
            "employee_code": r["employee_code"],
            "beneficiary_name": r.get("beneficiary_name") or r["full_name"],
            "bank_name": r.get("bank_name") or "",
            "branch_name": r.get("branch_name") or "",
            "account_no": r.get("account_no") or "",
            "ifsc_code": r.get("ifsc_code") or "",
            "net_payable": round(float(r.get("net_payable") or 0.0), 2),
            "pf_compliance_track": r.get("pf_compliance_track"),
            "site_code": site.get("site_code") or "",
            "remarks": f"Salary {month_year} ({site.get('site_code', '')})",
        }
        export_rows.append({c["key"]: row_dict.get(c["key"], r.get(c["key"], "")) for c in tpl})

    total_amt = round(sum(float(r["net_payable"] or 0.0) for r in eligible), 2)
    fname_base = f"BankBatch_{site.get('site_code', 'SITE')}_{month_year}_{track}"
    store.record_bank_batch({
        "run_id": hdr["run_id"],
        "client_id": int(client_id),
        "site_id": int(site_id),
        "site_name": site.get("site_name") or site.get("site_code") or "",
        "compliance_track": track,
        "beneficiary_count": len(eligible),
        "batch_total_amount": total_amt,
        "export_format": fmt,
        "file_path": f"{fname_base}.{fmt.lower()}",
    })

    if fmt == "CSV":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=[c["label"] for c in columns])
        writer.writeheader()
        for r in export_rows:
            writer.writerow({c["label"]: r.get(c["key"], "") for c in columns})
        return buf.getvalue().encode("utf-8"), f"{fname_base}.csv", "text/csv"

    xlsx_bytes = export_table_to_xlsx_bytes(f"Bank Batch ({track}) - {month_year}", columns, export_rows)
    return xlsx_bytes, f"{fname_base}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def build_report_dataset(store: CloudStore, base_dataset: str, client_id: int, site_id: int | None, month_year: str) -> list[dict]:
    sites = store.list_sites(client_id)
    target_sites = [s for s in sites if (not site_id or s["site_id"] == site_id)]
    site_map = {s["site_id"]: s for s in sites}

    if base_dataset == "EMPLOYEE_MASTER":
        rows = []
        today_str = datetime.now().strftime("%Y-%m-%d")
        for s in target_sites:
            cyc = store.ensure_cycle(client_id, s["site_id"], month_year)
            gate_map = store.get_clearance_map(cyc["cycle_id"])
            for emp in store.list_employees_bundle(client_id, s["site_id"]):
                g_row = gate_map.get(emp["employee_id"]) or {}
                reasons = g_row.get("auto_hold_reasons") or evaluate_employee_hold_reasons(emp, emp, 0, today_str)
                rows.append({
                    **emp,
                    "site_code": s["site_code"],
                    "clearance_status": g_row.get("clearance_status") or resolve_clearance_status(reasons, None),
                    "hold_reasons": ", ".join(reasons) if reasons else "NONE",
                })
        return rows

    if base_dataset == "ATTENDANCE_MATRIX":
        site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, client_id, month_year)
        rows = []
        for s in target_sites:
            sid = s["site_id"]
            cyc = cycle_by_site_id[sid]
            profs, allocs_by = store.get_employees_for_site_month(client_id, sid, month_year)
            eids = [p["employee_id"] for p in profs]
            att_by = store.get_month_attendance(eids, month_year)
            lv_by = store.get_staff_leave_map(cyc["cycle_id"])
            for p in profs:
                eid = p["employee_id"]
                e_att = att_by.get(eid) or []
                segs = allocate_month_segments(allocs_by.get(eid) or [], month_year, {"client_id": client_id, "site_id": sid})
                site_ranges = [(sg["from_date"], sg["to_date"]) for sg in segs if sg["site_id"] == sid]
                mat = daily_rows_to_matrix(e_att, month_year, active_site_ranges=site_ranges)
                leave_adj = float((lv_by.get(eid) or {}).get("leave_adjusted") or 0.0)
                split_res = compute_split_site_cycle_summary(month_year, segs, e_att, site_rules_by_id, cycle_by_site_id, {}, {}, leave_adjusted=leave_adj)
                s_segs = [x for x in split_res["segments"] if x["site_id"] == sid]
                f_paid = round(sum(x["final_paid_days"] for x in s_segs), 2)
                rows.append({
                    "site_id": sid, "site_code": s["site_code"], "site_name": s["site_name"],
                    "employee_code": p["employee_code"], "payroll_code": p["employee_code"], "full_name": p["full_name"],
                    "manpower_type": p.get("manpower_type"), "designation": p.get("designation"),
                    "doj": p.get("doj") or "", "gate_pass_id": p.get("gate_pass_id"), "gate_pass_no": p.get("gate_pass_id"),
                    **mat["days"],
                    "present_days": sum(x["present_days"] for x in s_segs),
                    "absent_days": sum(x["absent_days"] for x in s_segs),
                    "half_days": sum(x["half_days"] for x in s_segs),
                    "paid_holidays": sum(x["paid_holidays"] for x in s_segs),
                    "wo_days": sum(x["wo_days"] for x in s_segs),
                    "sunday_wop_days": sum(x["sunday_wop_days"] for x in s_segs),
                    "night_mandays": sum(x["night_mandays"] for x in s_segs),
                    "ot_hours": mat["ot_hours"],
                    "regular_paid_days": sum(x["regular_paid_days"] for x in s_segs),
                    "leave_adjusted_days": sum(x["leave_adjusted_days"] for x in s_segs),
                    "final_paid_days": f_paid, "paid_days": f_paid,
                    "is_split": split_res["is_split"],
                    "split_badge": _site_split_badge(segs, site_rules_by_id) or "",
                    "hr_remark": mat["hr_remark"] or "",
                })
        return rows

    if base_dataset in ("PAYROLL_REGISTER", "ANNEXURE_1"):
        site_rules_by_id, cycle_by_site_id = build_site_and_cycle_maps(store, client_id, month_year)
        reg_rows = []
        for s in target_sites:
            sid = s["site_id"]
            cyc = cycle_by_site_id[sid]
            hdr, raw_lines = store.get_payroll_run_bundle(cyc["cycle_id"])
            if hdr and raw_lines:
                reg_rows.extend(_enrich_payroll_lines(store, raw_lines, client_id, month_year))
            else:
                ded_data = store.get_deductions_data(client_id, sid, month_year)
                gate_map = store.get_clearance_map(cyc["cycle_id"])
                today_str = datetime.now().strftime("%Y-%m-%d")
                for p in ded_data["profiles"]:
                    eid = p["employee_id"]
                    res, curr_sal, k, _ = compute_employee_headroom_and_totals(store, client_id, sid, month_year, p, ded_data, site_rules_by_id, cycle_by_site_id)
                    s_segs = [x for x in res["segments"] if x["site_id"] == sid]
                    if not s_segs:
                        continue
                    t_earn = round(sum(x["total_earnings"] for x in s_segs), 2)
                    stat = round(sum(x["statutory_deductions"] for x in s_segs), 2)
                    led = ded_data["ledgers"].get(eid) or {}
                    adv = float(led.get("actual_recovery_applied") or 0.0)
                    oth = float(led.get("custom_deductions_total") or 0.0)
                    net = max(0.0, round(t_earn - stat - adv - oth, 2))
                    clr = (gate_map.get(eid) or {}).get("clearance_status") or resolve_clearance_status(evaluate_employee_hold_reasons(p, k, 0, today_str), None)
                    reg_rows.append({
                        "site_id": sid, "site_code": s["site_code"], "site_name": s["site_name"],
                        "employee_code": p["employee_code"], "payroll_code": p["employee_code"],
                        "gate_pass_no": p.get("gate_pass_id"), "full_name": p["full_name"],
                        "manpower_type": p.get("manpower_type"), "designation": p.get("designation"),
                        "gross_salary": float((curr_sal or {}).get("gross_salary") or 0.0),
                        "pf_applicable": k.get("pf_applicable") or "NO",
                        "closing_balance": float(led.get("closing_balance") or 0.0),
                        "pf_compliance_track": res["totals"].get("pf_compliance_track", "NON_COMPLIANCE"),
                        "clearance_status": clr, "hold_flag": clr != "CLEARED",
                        "paid_days": round(sum(x["final_paid_days"] for x in s_segs), 2),
                        "per_day_rate": s_segs[-1]["per_day_rate"],
                        "earn_basic": round(sum(x["earn_basic"] for x in s_segs), 2),
                        "earn_hra": round(sum(x["earn_hra"] for x in s_segs), 2),
                        "earn_bonus": round(sum(x["earn_bonus"] for x in s_segs), 2),
                        "earn_leave": round(sum(x["earn_leave"] for x in s_segs), 2),
                        "earn_other": round(sum(x["earn_other"] for x in s_segs), 2),
                        "earn_gross": round(sum(x["earn_gross"] for x in s_segs), 2),
                        "night_mandays": round(sum(x["night_mandays"] for x in s_segs), 2),
                        "sunday_wop_days": round(sum(x["sunday_wop_days"] for x in s_segs), 2),
                        "ot_hours": round(sum(x["ot_hours"] for x in s_segs), 2),
                        "ot_pay": round(sum(x["ot_pay"] for x in s_segs), 2),
                        "total_earnings": t_earn,
                        "pf_emp": round(sum(x["pf_emp"] for x in s_segs), 2),
                        "pf_empr": round(sum(x["pf_empr"] for x in s_segs), 2),
                        "esic_emp": round(sum(x["esic_emp"] for x in s_segs), 2),
                        "esic_empr": round(sum(x["esic_empr"] for x in s_segs), 2),
                        "pt_ded": round(sum(x["pt_ded"] for x in s_segs), 2),
                        "advance_ded": adv, "other_ded_total": oth,
                        "total_deductions": round(stat + adv + oth, 2),
                        "net_payable": net,
                        "employer_ctc": round(sum(x["employer_ctc"] for x in s_segs), 2),
                        "account_no": k.get("account_no"), "ifsc_code": k.get("ifsc_code"), "uan_no": k.get("uan_no"),
                    })
        return build_annexure1_summary(reg_rows, site_map) if base_dataset == "ANNEXURE_1" else reg_rows

    if base_dataset == "TRADE_HEADCOUNT":
        att_rows = build_report_dataset(store, "ATTENDANCE_MATRIX", client_id, site_id, month_year)
        emp_gross_map = {}
        for s in target_sites:
            for e in store.list_employees_bundle(client_id, s["site_id"]):
                emp_gross_map[e["employee_code"]] = float(e.get("gross_salary") or 0.0)
        groups = {}
        for r in att_rows:
            key = (r["site_code"], r.get("manpower_type") or "MANPOWER", r.get("designation") or "UNASSIGNED")
            g_row = groups.setdefault(key, {
                "site_id": r["site_id"], "site_code": key[0], "manpower_type": key[1], "designation": key[2],
                "headcount": 0, "present_days": 0.0, "absent_days": 0.0, "sunday_wop_days": 0.0,
                "night_mandays": 0.0, "ot_hours": 0.0, "final_paid_days": 0.0, "gross_monthly_sum": 0.0, "earn_gross_sum": 0.0,
            })
            g_row["headcount"] += 1
            for fld in ("present_days", "absent_days", "sunday_wop_days", "night_mandays", "ot_hours", "final_paid_days"):
                g_row[fld] = round(g_row[fld] + float(r.get(fld) or 0.0), 2)
            g_row["gross_monthly_sum"] = round(g_row["gross_monthly_sum"] + emp_gross_map.get(r["employee_code"], 0.0), 2)
        out_th = []
        for g_row in sorted(groups.values(), key=lambda x: (x["site_code"], x["manpower_type"], x["designation"])):
            g_row["day_count"] = g_row["present_days"]
            g_row["night_count"] = g_row["night_mandays"]
            g_row["ot_count"] = g_row["sunday_wop_days"]
            out_th.append(g_row)
        return out_th

    if base_dataset == "ABSENT_CHECKER":
        out = []
        for s in target_sites:
            sid = s["site_id"]
            profs, _ = store.get_employees_for_site_month(client_id, sid, month_year)
            att_by = store.get_month_attendance([p["employee_id"] for p in profs], month_year)
            for p in profs:
                for a in att_by.get(p["employee_id"]) or []:
                    st = (a.get("status") or "").upper()
                    if st in ("ABSENT", "MISSED_PUNCH", "HALF_DAY") or a.get("remark") or a.get("solution"):
                        out.append({
                            "site_id": sid, "site_code": s["site_code"],
                            "employee_code": p["employee_code"], "payroll_code": p["employee_code"],
                            "full_name": p["full_name"], "manpower_type": p.get("manpower_type"),
                            "designation": p.get("designation"),
                            "attendance_date": str(a["attendance_date"])[:10],
                            "status": st, "remark": a.get("remark") or "",
                            "solution": a.get("solution") or "",
                            "lifecycle_status": p.get("lifecycle_status") or "ACTIVE",
                        })
        out.sort(key=lambda r: (r["attendance_date"], r["employee_code"]))
        return out

    return []


def run_cloud_report(store: CloudStore, client_id: int, site_id: int | None, month_year: str, template_id: int | None = None, base_dataset: str = "EMPLOYEE_MASTER", filters: dict | None = None, selected_columns: list[str] | None = None) -> dict:
    tpl = store.get_report_template(tpl_id=template_id) if template_id else None
    ds = tpl["base_dataset"] if tpl else base_dataset
    flt = filters if filters is not None else (tpl.get("filters_json") if tpl else {})
    cols = selected_columns if selected_columns is not None else (tpl.get("selected_columns_json") if tpl else None)
    raw = build_report_dataset(store, ds, client_id, site_id, month_year)
    result = apply_dynamic_filters_and_projection(raw, ds, flt, cols)
    title = tpl["template_name"] if tpl else f"Custom Report — {ds}"
    return {"template_name": title, "base_dataset": ds, "row_count": len(result["rows"]), **result}


def export_cloud_report_bytes(report_result: dict, fmt: str = "XLSX") -> tuple[bytes, str, str]:
    title = report_result["template_name"]
    safe_name = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in title)[:48]
    if fmt == "CSV":
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=[c["label"] for c in report_result["columns"]])
        writer.writeheader()
        for r in report_result["rows"]:
            writer.writerow({c["label"]: r.get(c["key"], "") for c in report_result["columns"]})
        return buf.getvalue().encode("utf-8"), f"{safe_name}.csv", "text/csv"
    xlsx_bytes = export_table_to_xlsx_bytes(title, report_result["columns"], report_result["rows"])
    return xlsx_bytes, f"{safe_name}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def render_frm01_print_html(store: CloudStore, emp_code: str) -> str | None:
    bundle = store.get_employee_bundle(emp_code)
    if not bundle:
        return None
    p = bundle["profile"]
    clients = {c["client_id"]: c for c in store.list_clients()}
    client = clients.get(p.get("client_id")) or {}
    site = store.get_site(int(p["site_id"])) if p.get("site_id") else {}
    edu_rows = [r for r in bundle["edu_exp"] if r.get("record_type") == "EDU"]
    exp_rows = [r for r in bundle["edu_exp"] if r.get("record_type") == "EXP"]
    age_val = ""
    if p.get("dob"):
        try:
            dob_dt = datetime.strptime(str(p["dob"])[:10], "%Y-%m-%d")
            today = datetime.now()
            age_val = today.year - dob_dt.year - ((today.month, today.day) < (dob_dt.month, dob_dt.day))
        except ValueError:
            age_val = ""
    tpl = _JINJA_ENV.get_template("frm01_print.html")
    return tpl.render(
        p=p, client=client, site=site, kyc=bundle["kyc"], sal=bundle["salary"],
        docs=bundle["docs"], contacts=bundle["emergency_contacts"], nominees=bundle["nominees"],
        edu_rows=edu_rows, exp_rows=exp_rows, age_val=age_val,
    )
