"""
Cloud Employee Lifecycle, FRM-01 Onboarding Wizard, Split-Site Payroll,
Clearance Gate, Bank Batch & Custom Cloud Reports module for TS Global HRMS.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from automation.payroll.db import (
    DOC_CHECKLIST_MASTER,
    REPORT_DATASET_COLUMNS,
    compute_month_calendar_stats,
    compute_provisional_deadline,
    compute_salary_breakdown,
)


def parse_dynamic_rules_text(raw: str) -> list[dict]:
    rules = []
    for part in (raw or "").split(","):
        s = part.strip()
        if not s:
            continue
        for sym, op in ((">=", "gte"), ("<=", "lte"), ("!=", "neq"), ("~", "contains"), ("=", "eq")):
            if sym in s:
                field, val = s.split(sym, 1)
                rules.append({"field": field.strip(), "op": op, "value": val.strip()})
                break
    return rules
from automation.payroll.service import (
    build_split_preview,
    export_bank_batch_bytes,
    export_cloud_report_bytes,
    get_attendance_matrix_view,
    get_bank_batch_view,
    get_clearance_view,
    get_deductions_view,
    get_payroll_view,
    import_master_link_csv,
    render_frm01_print_html,
    run_and_save_payroll,
    run_cloud_report,
    save_advance_row,
    save_attendance_row,
    scan_attendance_exceptions,
    scan_clearance_gate,
)
from automation.payroll.supabase_store import CloudStore, StoreError
from automation.utils.employee_master import sync_supabase_employees_to_local
from automation.utils.org_context import get_global_scope, invalidate_org_snapshot
from automation.utils.supabase_client import get_supabase_config

IST = ZoneInfo("Asia/Kolkata")


def _filter_rows_by_workforce(
    store: CloudStore,
    client_id: int,
    site_id: int,
    rows: list[dict],
    code_key: str = "employee_code",
) -> tuple[list[dict], str]:
    """Filters site rows by Global Scope Workforce track (`ALL`, `MANPOWER`, `STAFF`)."""
    wf = (get_global_scope().get("workforce") or "ALL").upper()
    if wf not in ("MANPOWER", "STAFF") or not rows:
        return rows, wf
    bundles = store.list_employees_bundle(client_id, site_id)
    allowed_codes = set()
    for b in bundles:
        prof = b.get("profile") or b
        mtype = (prof.get("manpower_type") or "WORKER").upper()
        norm = "STAFF" if mtype == "STAFF" else "MANPOWER"
        if norm == wf:
            allowed_codes.add(prof["employee_code"])
    return [r for r in rows if r.get(code_key) in allowed_codes], wf


def get_cloud_store() -> CloudStore | None:
    """Builds an authenticated CloudStore from active Supabase session or service key."""
    _, _, svc_key = get_supabase_config()
    token = st.session_state.get("sb_access_token") or svc_key
    email = st.session_state.get("sb_user_email") or st.session_state.get("username") or "HR_ADMIN"
    if not token:
        from automation.modules.attendance_system import _render_supabase_auth_box

        _render_supabase_auth_box()
        return None
    try:
        return CloudStore(token, user_email=email)
    except Exception as exc:
        st.error(f"Could not initialize Supabase Cloud Store: {exc}")
        return None


def _month_options() -> list[str]:
    today = datetime.now(IST).date()
    base_ym = today.year * 12 + today.month - 1
    opts = [f"{(base_ym - i) // 12:04d}-{(base_ym - i) % 12 + 1:02d}" for i in range(-1, 12)]
    for fixed in ("2026-12", "2026-11"):
        if fixed not in opts:
            opts.append(fixed)
    return sorted(set(opts), reverse=True)


def render_cloud_context_bar(store: CloudStore, show_rules_editor: bool = True):
    """Renders shared Client / Site / Month / Mon-Sat Working Days control bar."""
    clients = store.list_clients()
    if not clients:
        st.warning("No active clients found in Supabase `clients` table.")
        return None, None, None, None, "2026-12", compute_month_calendar_stats("2026-12")

    default_cid = st.session_state.get("lc_client_id") or clients[0]["client_id"]
    if not any(c["client_id"] == default_cid for c in clients):
        default_cid = clients[0]["client_id"]

    m_opts = _month_options()
    default_month = st.session_state.get("lc_month_year") or (
        "2026-12" if "2026-12" in m_opts else m_opts[0]
    )

    with st.container(border=True):
        c1, c2, c3, c4 = st.columns([1.3, 1.5, 1.0, 1.4], vertical_alignment="bottom")
        with c1:
            client_ids = [c["client_id"] for c in clients]
            client_map = {c["client_id"]: c for c in clients}
            client_id = st.selectbox(
                "Client",
                client_ids,
                index=client_ids.index(default_cid),
                format_func=lambda cid: f"{client_map[cid]['client_name']} ({client_map[cid].get('entity_code', 'AIPL')})",
                key="lc_ctx_client",
            )
            st.session_state["lc_client_id"] = client_id

        sites = store.list_sites(client_id)
        if not sites:
            st.info("Add a site under this client to continue.")
            return client_id, None, None, None, default_month, compute_month_calendar_stats(default_month)

        default_sid = st.session_state.get("lc_site_id") or sites[0]["site_id"]
        if not any(s["site_id"] == default_sid for s in sites):
            default_sid = sites[0]["site_id"]

        with c2:
            site_ids = [s["site_id"] for s in sites]
            site_map = {s["site_id"]: s for s in sites}
            site_id = st.selectbox(
                "Operating Site",
                site_ids,
                index=site_ids.index(default_sid),
                format_func=lambda sid: f"{site_map[sid]['site_code']} [{site_map[sid].get('entity_code', 'AIPL')}] — {site_map[sid]['site_name']}",
                key="lc_ctx_site",
            )
            st.session_state["lc_site_id"] = site_id
            active_site = site_map[site_id]

        with c3:
            month_year = st.selectbox(
                "Cycle Month",
                m_opts,
                index=m_opts.index(default_month) if default_month in m_opts else 0,
                key="lc_ctx_month",
            )
            st.session_state["lc_month_year"] = month_year

        cycle = store.ensure_cycle(client_id, site_id, month_year)
        cal_stats = compute_month_calendar_stats(month_year)
        frozen = cycle["attendance_status"] == "FROZEN"

        with c4:
            st.caption(
                f"Cal: **{cal_stats['total_calendar_days']}** | "
                f"Sun: **{cal_stats['sunday_count']}** | "
                f"Mon–Sat: **{cal_stats['standard_working_days']}**"
            )
            wd_c1, wd_c2 = st.columns([1.0, 1.1], vertical_alignment="bottom")
            with wd_c1:
                ed_wd = st.number_input(
                    "Pay divisor",
                    min_value=1,
                    max_value=31,
                    value=int(cycle["editable_working_days"]),
                    disabled=frozen,
                    key=f"lc_wd_{cycle['cycle_id']}",
                )
            with wd_c2:
                btn_row = st.container(horizontal=True)
                with btn_row:
                    if st.button("Apply", key=f"lc_apply_wd_{cycle['cycle_id']}", disabled=frozen):
                        try:
                            store.update_cycle_working_days(cycle["cycle_id"], int(ed_wd))
                            st.success("Working days updated.")
                            st.rerun()
                        except StoreError as exc:
                            st.error(exc.message)
                    lock_lbl = "Unlock" if frozen else "Freeze"
                    if st.button(lock_lbl, key=f"lc_lock_{cycle['cycle_id']}"):
                        target = "OPEN" if frozen else "FROZEN"
                        store.toggle_cycle_lock(cycle["cycle_id"], target)
                        st.success(f"Cycle set to {target}.")
                        st.rerun()

        if show_rules_editor:
            with st.container(horizontal=True):
                with st.popover("Add Client"):
                    with st.form("lc_new_client_form"):
                        nc_ent = st.selectbox("Group Entity", ["AIPL", "ASHAPURA", "PMT", "GBBS"])
                        nc_code = st.text_input("Client code", placeholder="TATA_SOLAR")
                        nc_name = st.text_input("Client name", placeholder="Tata Power Solar")
                        ns_code = st.text_input("Primary site code", placeholder="KUTCH-1")
                        ns_name = st.text_input("Primary site name", placeholder="Kutch Phase 1")
                        nc_po = st.text_input("Work Order / PO No.", placeholder="PO-TATA-2026-01")
                        nc_cap = st.number_input("CLRA Labour Cap", min_value=1, value=100, step=10)
                        nc_shift = st.number_input("Default shift hrs", min_value=4.0, max_value=16.0, value=8.0)
                        if st.form_submit_button("Create client", type="primary"):
                            try:
                                res = store.create_client_with_site({
                                    "entity_code": nc_ent,
                                    "client_code": nc_code, "client_name": nc_name,
                                    "site_code": ns_code, "site_name": ns_name,
                                    "po_no": nc_po, "labour_cap": int(nc_cap),
                                    "default_shift_hrs": nc_shift,
                                })
                                st.session_state["lc_client_id"] = res["client_id"]
                                st.session_state["lc_site_id"] = res["site_id"]
                                invalidate_org_snapshot()
                                st.success("Client & site created.")
                                st.rerun()
                            except StoreError as exc:
                                st.error(exc.message)

                with st.popover("Add Site"):
                    with st.form("lc_new_site_form"):
                        s_ent = st.selectbox("Entity", ["AIPL", "ASHAPURA", "PMT", "GBBS"])
                        s_code = st.text_input("Site code", placeholder="LAYDOWN-2")
                        s_name = st.text_input("Site name", placeholder="ADANI MPL / LAYDOWN-2")
                        s_dept = st.text_input("Default department", value="PIPING")
                        s_po = st.text_input("Work Order / PO No.", placeholder="PO-ADANI-2026-02")
                        s_cap = st.number_input("CLRA Labour Cap", min_value=1, value=100, step=10)
                        s_mode = st.selectbox("Workforce Mode", ["BOTH", "MANPOWER_ONLY", "STAFF_ONLY"])
                        s_hrs = st.number_input("Default shift hrs", min_value=4.0, max_value=16.0, value=8.0)
                        if st.form_submit_button("Create site", type="primary"):
                            try:
                                res = store.create_site({
                                    "client_id": client_id, "entity_code": s_ent,
                                    "site_code": s_code, "site_name": s_name,
                                    "department_default": s_dept, "po_no": s_po,
                                    "labour_cap": int(s_cap), "manpower_mode": s_mode,
                                    "default_shift_hrs": s_hrs,
                                })
                                st.session_state["lc_site_id"] = res["site_id"]
                                invalidate_org_snapshot()
                                st.success("Site created.")
                                st.rerun()
                            except StoreError as exc:
                                st.error(exc.message)

                with st.popover("Site Statutory & Salary Rules"):
                    with st.form(f"lc_rules_form_{site_id}"):
                        r1, r2 = st.columns(2)
                        with r1:
                            sr_name = st.text_input("Site display name", value=active_site["site_name"])
                            ent_opts = ["AIPL", "ASHAPURA", "PMT", "GBBS"]
                            cur_ent = active_site.get("entity_code") if active_site.get("entity_code") in ent_opts else "AIPL"
                            sr_ent = st.selectbox("Group Entity", ent_opts, index=ent_opts.index(cur_ent))
                            sr_po = st.text_input("PO No.", value=active_site.get("po_no") or "")
                            sr_clra = st.text_input("CLRA License No.", value=active_site.get("clra_license_no") or "")
                            sr_cap = st.number_input("CLRA Cap", min_value=1, value=int(active_site.get("labour_cap") or 100))
                            sr_hrs = st.number_input("Shift hrs", value=float(active_site["default_shift_hrs"]))
                            sr_ot = st.number_input("OT multiplier", value=float(active_site["ot_multiplier"]), step=0.25)
                        with r2:
                            sr_pf_cap = st.number_input("PF wage cap", value=float(active_site["pf_wage_cap"]))
                            sr_pf_emp = st.number_input("PF Emp %", value=float(active_site["pf_emp_pct"]))
                            sr_pf_empr = st.number_input("PF Empr %", value=float(active_site["pf_empr_pct"]))
                            sr_esic_cap = st.number_input("ESIC cap", value=float(active_site["esic_wage_cap"]))
                            sr_basic = st.number_input("Basic+VDA % of Gross", value=float(active_site["basic_vda_pct"]))
                            sr_hra = st.number_input("HRA % of Basic", value=float(active_site["hra_pct_of_basic"]))
                            sr_bon = st.number_input("Bonus % of Basic", value=float(active_site["bonus_pct_of_basic"]))
                        sr_lv = st.number_input("Leave % of Basic", value=float(active_site["leave_pct_of_basic"]))
                        sr_floors = st.text_area("Skill minimum Basic+VDA floors (JSON)", value=active_site["skill_floors_json"], height=90)
                        sr_pt = st.text_area("PT slab rules (JSON)", value=active_site["pt_slab_json"], height=70)
                        if st.form_submit_button("Save site rules", type="primary"):
                            try:
                                store.update_site_rules(site_id, {
                                    "site_name": sr_name, "entity_code": sr_ent, "po_no": sr_po,
                                    "clra_license_no": sr_clra, "labour_cap": int(sr_cap),
                                    "default_shift_hrs": sr_hrs, "ot_multiplier": sr_ot,
                                    "pf_wage_cap": sr_pf_cap, "pf_emp_pct": sr_pf_emp, "pf_empr_pct": sr_pf_empr,
                                    "esic_wage_cap": sr_esic_cap, "basic_vda_pct": sr_basic, "hra_pct_of_basic": sr_hra,
                                    "bonus_pct_of_basic": sr_bon, "leave_pct_of_basic": sr_lv,
                                    "skill_floors_json": sr_floors, "pt_slab_json": sr_pt,
                                })
                                invalidate_org_snapshot()
                                st.success("Site rules & CLRA metadata saved.")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"Rule save error: {exc}")

    return client_id, site_id, active_site, cycle, month_year, cal_stats


# ---------------------------------------------------------------------------
# MODULE 1: VIEW MASTER EMPLOYEES (DIRECTORY, FRM-01 EDIT, PRINT, TRANSFER, EXIT)
# ---------------------------------------------------------------------------

def render_master_directory(store: CloudStore):
    scope = get_global_scope()
    client_id, site_id, active_site, cycle, month_year, _ = render_cloud_context_bar(store)
    if not site_id:
        return

    dir_scope = st.segmented_control(
        "Directory Scope",
        ["Active Site Only", "Global Scope (Multi-Site / Client)"],
        default="Global Scope (Multi-Site / Client)" if scope["site_id"] == "ALL" else "Active Site Only",
        key="lc_dir_scope_seg",
    ) or "Active Site Only"

    if dir_scope == "Global Scope (Multi-Site / Client)":
        employees = store.list_employees_multi(
            entity_code=scope["entity_code"],
            client_id=None if scope["client_id"] == "ALL" else int(scope["client_id"]),
            site_id=None if scope["site_id"] == "ALL" else int(scope["site_id"]),
        )
    else:
        employees = store.list_employees_bundle(client_id, site_id)

    total_cnt = len(employees)
    mp_cnt = sum(1 for e in employees if e.get("manpower_type") != "STAFF")
    st_cnt = total_cnt - mp_cnt
    l3_ok = sum(1 for e in employees if e.get("l3_approval_status") == "APPROVED")
    overdue = sum(1 for e in employees if e.get("provisional_overdue"))
    floor_var = sum(1 for e in employees if e.get("floor_variance_flag") == 1)
    miss_doj = sum(1 for e in employees if not e.get("doj"))
    non_pf = sum(1 for e in employees if e.get("pf_applicable") != "YES" or len(str(e.get("uan_no") or "")) != 12)

    kcols = st.columns(6)
    kpis = [
        ("Total roster", f"{total_cnt} ({mp_cnt} MP / {st_cnt} Staff)", None),
        ("L3 approved", f"{l3_ok}/{total_cnt}", None),
        ("7-day doc overdue", str(overdue), None),
        ("Rule 1 variance", str(floor_var), None),
        ("Missing DOJ", str(miss_doj), None),
        ("Non-PF / No UAN", str(non_pf), None),
    ]
    for col, (lbl, val, delta) in zip(kcols, kpis):
        col.metric(lbl, val, delta=delta, border=True)

    f1, f2, f3, f4, f5 = st.columns([1.6, 0.9, 0.9, 0.9, 1.0], vertical_alignment="bottom")
    with f1:
        q = st.text_input("Search roster", placeholder="Name, Code, Site, Gate Pass, Punch, UAN...", key="lc_dir_q").strip().lower()
    with f2:
        wf_opts = ["ALL", "MANPOWER", "STAFF"]
        def_wf = scope["workforce"] if scope["workforce"] in wf_opts else "ALL"
        tf = st.selectbox("Type", wf_opts, index=wf_opts.index(def_wf), key="lc_dir_type")
    with f3:
        pf_f = st.selectbox("PF Track", ["ALL", "PF_OK", "PF_NO"], key="lc_dir_pf")
    with f4:
        bf = st.selectbox("Bank KYC", ["ALL", "BANK_OK", "BANK_MISSING"], key="lc_dir_bank")
    with f5:
        ff = st.selectbox(
            "Compliance flag",
            ["ALL", "FLOOR_VAR", "MISSING_DOJ", "PROVISIONAL_OVERDUE", "PENDING_L3", "L3_APPROVED", "EXITED"],
            key="lc_dir_flag",
        )

    filtered = []
    for e in employees:
        valid_uan = e.get("pf_applicable") == "YES" and len(str(e.get("uan_no") or "")) == 12
        bank_ok = bool(e.get("account_no") and e.get("ifsc_code"))
        if tf != "ALL" and e.get("manpower_type") != tf:
            continue
        if pf_f == "PF_OK" and not valid_uan:
            continue
        if pf_f == "PF_NO" and valid_uan:
            continue
        if bf == "BANK_OK" and not bank_ok:
            continue
        if bf == "BANK_MISSING" and bank_ok:
            continue
        if ff == "FLOOR_VAR" and not e.get("floor_variance_flag"):
            continue
        if ff == "MISSING_DOJ" and e.get("doj"):
            continue
        if ff == "PROVISIONAL_OVERDUE" and not e.get("provisional_overdue"):
            continue
        if ff == "PENDING_L3" and e.get("l3_approval_status") == "APPROVED":
            continue
        if ff == "L3_APPROVED" and e.get("l3_approval_status") != "APPROVED":
            continue
        if ff == "EXITED" and (e.get("lifecycle_status") or "").upper() != "EXITED":
            continue
        if q:
            hay = f"{e.get('employee_code','')} {e.get('full_name','')} {e.get('gate_pass_id') or ''} {e.get('punch_code') or ''} {e.get('uan_no') or ''} {e.get('designation') or ''}".lower()
            if q not in hay:
                continue
        filtered.append(e)

    table_rows = [
        {
            "Emp Code": e["employee_code"],
            "Entity": e.get("entity_code") or "AIPL",
            "Client": e.get("client_code") or "",
            "Site": e.get("site_code") or "",
            "Full Name": e["full_name"],
            "Gate Pass": e.get("gate_pass_id") or "",
            "Punch ID": e.get("punch_code") or "",
            "Type": e.get("manpower_type") or "",
            "Designation": e.get("designation") or "",
            "Shift": e.get("shift_pattern") or "GS",
            "DOJ": e.get("doj") or "MISSING",
            "Gross (INR)": float(e.get("gross_salary") or 0),
            "Dossier": e.get("dossier_status") or "PROVISIONAL",
            "L3": e.get("l3_approval_status") or "PENDING",
            "Bank": "OK" if (e.get("account_no") and e.get("ifsc_code")) else "Missing",
            "SO Sync": "Synced" if e.get("smartoffice_synced_at") else "Pending",
            "Status": e.get("lifecycle_status") or "ACTIVE",
        }
        for e in filtered
    ]

    with st.container(horizontal=True):
        if st.button("Enroll new employee (5-Step FRM-01)", type="primary", icon=":material/person_add:"):
            st.session_state["active_module"] = "Add Employee"
            st.rerun()
        if st.button("Sync roster to local letters/slips master", icon=":material/sync:"):
            ok_s, res_s = sync_supabase_employees_to_local()
            if ok_s:
                st.success(f"Synced {res_s} records into local letters/salary slip master.")
            else:
                st.error(f"Sync failed: {res_s}")
        if filtered:
            csv_bytes = pd.DataFrame(table_rows).to_csv(index=False).encode("utf-8")
            st.download_button("Export filtered CSV", data=csv_bytes, file_name=f"Roster_{active_site['site_code']}.csv", mime="text/csv")

    sel_state = st.dataframe(
        table_rows,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="multi-row",
        key=f"lc_roster_df_{site_id}",
        alt="Cloud Master Employee Roster Table",
    )

    sel_indices = sel_state.selection.rows if sel_state and getattr(sel_state, "selection", None) else []
    sel_codes = [filtered[i]["employee_code"] for i in sel_indices if i < len(filtered)]
    if sel_codes:
        with st.container(horizontal=True, border=True):
            st.write(f"**{len(sel_codes)} selected**")
            if st.button("Bulk approve L3", type="primary", key="lc_bulk_l3"):
                upd = store.bulk_employee_action(sel_codes, "APPROVE_L3")
                st.success(f"L3 approved for {upd} employees.")
                st.rerun()
            if st.button("Bulk mark Bank Verified", key="lc_bulk_bank"):
                upd = store.bulk_employee_action(sel_codes, "VERIFY_BANK")
                st.success(f"Bank verified for {upd} employees.")
                st.rerun()

    if not filtered:
        st.info("No matching employees found for current site filters.")
        return

    st.divider()
    default_emp_idx = sel_indices[0] if sel_indices and sel_indices[0] < len(filtered) else 0
    emp_codes = [e["employee_code"] for e in filtered]
    emp_labels = {e["employee_code"]: f"{e['employee_code']} — {e['full_name']} ({e.get('designation') or '-'})" for e in filtered}
    chosen_code = st.selectbox(
        "Select employee to open Dossier, Print FRM-01, Transfer Site, SmartOffice Sync or Exit",
        emp_codes,
        index=default_emp_idx,
        format_func=lambda c: emp_labels[c],
        key="lc_dir_selected_emp",
    )
    bundle = store.get_employee_bundle(chosen_code)
    if not bundle:
        return

    t_edit, t_prt, t_tr, t_so = st.tabs([
        "✏️ Edit FRM-01 Dossier",
        "🖨️ Print 4-Page FRM-01",
        "🔄 Mid-Month Site Transfer",
        "🔌 SmartOffice Sync & Exit",
    ])
    with t_edit:
        _render_edit_frm01_panel(store, bundle, active_site)
    with t_prt:
        html_str = render_frm01_print_html(store, chosen_code)
        if html_str:
            with st.container(horizontal=True):
                st.download_button(
                    "Download official 4-Page FRM-01 (.html)",
                    data=html_str.encode("utf-8"),
                    file_name=f"FRM01_{chosen_code}.html",
                    mime="text/html",
                    type="primary",
                )
            st.iframe(html_str, width="stretch", height=880, alt=f"Printable FRM-01 Dossier for {chosen_code}")
    with t_tr:
        _render_transfer_panel(store, client_id, bundle, active_site)
    with t_so:
        _render_smartoffice_exit_panel(store, bundle)


def _render_edit_frm01_panel(store: CloudStore, bundle: dict, active_site: dict):
    p = bundle["profile"]
    k = bundle["kyc"]
    s = bundle["salary"]
    docs = bundle["docs"] or []
    code = p["employee_code"]

    with st.form(f"lc_edit_frm_{code}"):
        st.caption(f"Editing **{p['full_name']}** ({code}) — Priority Compulsory & Optional Dossier Fields")
        t1, t2, t3, t4 = st.tabs(["1. Personal & Address", "2. KYC & Bank", "3. Deployment & Shift", "4. Salary & Approvals / Docs"])

        with t1:
            c1, c2, c3 = st.columns(3)
            with c1:
                full_name = st.text_input("Full Name *", value=p.get("full_name") or "")
                father = st.text_input("Father's / Husband's Name *", value=p.get("father_spouse_name") or "")
                dob = st.text_input("DOB (YYYY-MM-DD)", value=str(p.get("dob") or ""))
                gender = st.selectbox("Gender", ["Male", "Female", "Other"], index=["Male", "Female", "Other"].index(p.get("gender")) if p.get("gender") in ("Male", "Female", "Other") else 0)
            with c2:
                marital = st.selectbox("Marital Status", ["Single", "Married", "Widowed"], index=["Single", "Married", "Widowed"].index(p.get("marital_status")) if p.get("marital_status") in ("Single", "Married", "Widowed") else 0)
                mobile = st.text_input("Primary Mobile", value=p.get("mobile_primary") or "")
                doj = st.text_input("DOJ (YYYY-MM-DD)", value=str(p.get("doj") or ""))
                accomm = st.selectbox("Accommodation", ["SELF", "COLONY"], index=0 if p.get("accommodation_type") != "COLONY" else 1)
            with c3:
                local_addr = st.text_input("Local / Site Address", value=p.get("local_address") or "")
                perm_addr = st.text_input("Permanent Address", value=p.get("permanent_address") or "")
                police = st.text_input("Nearest Police Station", value=p.get("nearest_police_station") or "")
                email = st.text_input("Email", value=p.get("email") or "")

        with t2:
            c1, c2, c3 = st.columns(3)
            with c1:
                aadhaar = st.text_input("Aadhaar No.", value=k.get("aadhaar_no") or "", max_chars=12)
                pan = st.text_input("PAN No.", value=k.get("pan_no") or "", max_chars=10)
                pf_app = st.selectbox("PF Applicable", ["NO", "YES"], index=1 if k.get("pf_applicable") == "YES" else 0)
                uan = st.text_input("UAN No. (12 digits)", value=k.get("uan_no") or "", max_chars=12)
            with c2:
                esic_app = st.selectbox("ESIC Applicable", ["NO", "YES"], index=1 if k.get("esic_applicable") == "YES" else 0)
                esic_ip = st.text_input("ESIC IP No.", value=k.get("esic_ip_no") or "")
                bank_name = st.text_input("Bank Name", value=k.get("bank_name") or "")
                branch_name = st.text_input("Branch", value=k.get("branch_name") or "")
            with c3:
                acc_no = st.text_input("Account No.", value=k.get("account_no") or "")
                ifsc = st.text_input("IFSC Code", value=k.get("ifsc_code") or "")
                ben_name = st.text_input("Beneficiary Name", value=k.get("beneficiary_name") or full_name)
                bank_ver = st.checkbox("Bank Verified", value=bool(k.get("bank_verified_flag")))

        with t3:
            c1, c2, c3 = st.columns(3)
            with c1:
                mtype = st.selectbox("Manpower Type", ["MANPOWER", "STAFF"], index=1 if p.get("manpower_type") == "STAFF" else 0)
                dept = st.text_input("Department", value=p.get("department") or "")
                desig = st.text_input("Designation / Trade", value=p.get("designation") or "")
            with c2:
                shift_opts = ["GS", "NS", "12HRS", "ROTATIONAL"]
                cur_sh = p.get("shift_pattern") if p.get("shift_pattern") in shift_opts else "GS"
                shift_pat = st.selectbox("Shift Pattern", shift_opts, index=shift_opts.index(cur_sh))
                gp = st.text_input("Gate Pass ID", value=p.get("gate_pass_id") or "")
                punch = st.text_input("Punch Code", value=p.get("punch_code") or "")
            with c3:
                lc_opts = ["ACTIVE", "DRAFT", "ON_HOLD", "EXITED"]
                cur_lc = p.get("lifecycle_status") if p.get("lifecycle_status") in lc_opts else "ACTIVE"
                lc_status = st.selectbox("Lifecycle Status", lc_opts, index=lc_opts.index(cur_lc))
                safety = st.selectbox("Safety Induction", ["PENDING", "COMPLETED"], index=1 if p.get("safety_induction_status") == "COMPLETED" else 0)
                med = st.selectbox("Medical Fitness", ["PENDING", "FIT", "UNFIT"], index=["PENDING", "FIT", "UNFIT"].index(p.get("medical_fitness_status")) if p.get("medical_fitness_status") in ("PENDING", "FIT", "UNFIT") else 0)

        with t4:
            sc1, sc2, sc3, sc4 = st.columns(4)
            with sc1:
                skill = st.text_input("Skill Category", value=s.get("skill_category") or desig)
            with sc2:
                pay_basis = st.selectbox("Pay Basis", ["MONTHLY", "PER_DAY"], index=1 if s.get("pay_basis") == "PER_DAY" else 0)
            with sc3:
                gross = st.number_input("Gross Monthly (INR)", value=float(s.get("gross_salary") or 0.0), step=500.0)
            with sc4:
                ot_opts = ["SINGLE", "DOUBLE", "NA"]
                ot_rule = st.selectbox("OT Rule", ot_opts, index=ot_opts.index(s.get("ot_rule")) if s.get("ot_rule") in ot_opts else 0)

            ap1, ap2, ap3, ap4 = st.columns(4)
            with ap1:
                l1 = st.checkbox("L1 HR Approved", value=bool(p.get("l1_hr_approved")))
            with ap2:
                l2 = st.checkbox("L2 Site Approved", value=bool(p.get("l2_site_approved")))
            with ap3:
                l3 = st.selectbox("L3 Approval", ["PENDING", "APPROVED", "REJECTED"], index=["PENDING", "APPROVED", "REJECTED"].index(p.get("l3_approval_status")) if p.get("l3_approval_status") in ("PENDING", "APPROVED", "REJECTED") else 0)
            with ap4:
                decl = st.checkbox("Declaration Signed", value=bool(p.get("declaration_accepted")))

            doc_df = pd.DataFrame([
                {
                    "doc_sr": d.get("doc_sr"),
                    "Document": d.get("doc_name"),
                    "Requirement": d.get("requirement_rule"),
                    "Submitted": bool(d.get("submitted")),
                    "Remarks": d.get("hr_remarks") or "",
                }
                for d in docs
            ])
            edited_docs = st.data_editor(
                doc_df,
                disabled=["doc_sr", "Document", "Requirement"],
                hide_index=True,
                width="stretch",
                key=f"lc_edit_docs_{code}",
                alt="12-Document Verification Checklist",
            )

        if st.form_submit_button("Save Employee Dossier & Sync Shift", type="primary"):
            try:
                docs_payload = [
                    {"doc_sr": int(r["doc_sr"]), "submitted": 1 if r["Submitted"] else 0, "hr_remarks": r["Remarks"]}
                    for _, r in edited_docs.iterrows()
                ]
                store.update_employee(code, {
                    "full_name": full_name.strip().upper(),
                    "father_spouse_name": father.strip(),
                    "dob": dob.strip() or None,
                    "gender": gender,
                    "marital_status": marital,
                    "mobile_primary": mobile.strip(),
                    "email": email.strip(),
                    "doj": doj.strip() or None,
                    "accommodation_type": accomm,
                    "local_address": local_addr.strip(),
                    "permanent_address": perm_addr.strip(),
                    "nearest_police_station": police.strip(),
                    "aadhaar_no": aadhaar.strip(),
                    "pan_no": pan.strip().upper(),
                    "pf_applicable": pf_app,
                    "uan_no": uan.strip(),
                    "esic_applicable": esic_app,
                    "esic_ip_no": esic_ip.strip(),
                    "bank_name": bank_name.strip(),
                    "branch_name": branch_name.strip(),
                    "account_no": acc_no.strip(),
                    "ifsc_code": ifsc.strip().upper(),
                    "beneficiary_name": ben_name.strip(),
                    "bank_verified_flag": 1 if bank_ver else 0,
                    "manpower_type": mtype,
                    "department": dept.strip(),
                    "designation": desig.strip(),
                    "shift_pattern": shift_pat,
                    "gate_pass_id": gp.strip(),
                    "punch_code": punch.strip(),
                    "lifecycle_status": lc_status,
                    "safety_induction_status": safety,
                    "medical_fitness_status": med,
                    "skill_category": skill.strip() or desig.strip(),
                    "pay_basis": pay_basis,
                    "gross_salary": gross,
                    "ot_rule": ot_rule,
                    "l1_hr_approved": 1 if l1 else 0,
                    "l2_site_approved": 1 if l2 else 0,
                    "l3_approval_status": l3,
                    "declaration_accepted": 1 if decl else 0,
                    "docs": docs_payload,
                })
                sync_supabase_employees_to_local()
                invalidate_org_snapshot()
                st.success(f"FRM-01 dossier updated & shift synced for {code}!")
                st.rerun()
            except StoreError as exc:
                st.error(exc.message)


def _render_transfer_panel(store: CloudStore, client_id: int, bundle: dict, active_site: dict):
    p = bundle["profile"]
    code = p["employee_code"]
    sites = store.list_sites(client_id)
    other_sites = [s for s in sites if s["site_id"] != active_site["site_id"]] or sites

    st.caption(f"Current Site: **{active_site['site_code']} — {active_site['site_name']}**")
    with st.form(f"lc_tr_form_{code}"):
        tc1, tc2 = st.columns(2)
        with tc1:
            target_sid = st.selectbox(
                "Destination Site *",
                [s["site_id"] for s in other_sites],
                format_func=lambda sid: next(f"{x['site_code']} — {x['site_name']}" for x in other_sites if x["site_id"] == sid),
            )
            eff_date = st.date_input("Effective Transfer Date *", value=datetime.now(IST).date())
        with tc2:
            reason = st.text_input("Transfer Reason", placeholder="Site shutdown / redeployment")
            new_gross = st.number_input("Revised Gross Salary (0 = keep current)", min_value=0.0, value=0.0, step=500.0)
        if st.form_submit_button("Execute Mid-Month Site Transfer", type="primary"):
            try:
                res = store.transfer_employee_site(
                    code,
                    int(target_sid),
                    eff_date.strftime("%Y-%m-%d"),
                    reason=reason.strip(),
                    new_gross_salary=new_gross if new_gross > 0 else None,
                )
                invalidate_org_snapshot()
                st.success(f"Transferred {code} -> {res.get('to_site_code')} effective {eff_date}!")
                st.rerun()
            except StoreError as exc:
                st.error(exc.message)

    allocs = bundle.get("allocations") or []
    if allocs:
        st.caption("Site Allocation History")
        st.dataframe(allocs, width="stretch", hide_index=True, alt="Employee Site Allocation Timeline")


def _render_smartoffice_exit_panel(store: CloudStore, bundle: dict):
    p = bundle["profile"]
    code = p["employee_code"]
    c1, c2 = st.columns(2)
    with c1:
        with st.container(border=True):
            st.markdown("**SmartOffice Biometric Push**")
            st.caption(f"Last synced: `{p.get('smartoffice_synced_at') or 'Never'}` | Punch Code: `{p.get('punch_code') or '-'}`")
            if st.button("Push Employee to SmartOffice Devices", type="primary", key=f"lc_push_so_{code}"):
                try:
                    res = store.push_smartoffice_employee(code, action="add_employee")
                    st.success(f"Pushed to SmartOffice cleanly: {res.get('response')}")
                    st.rerun()
                except StoreError as exc:
                    st.error(exc.message)
    with c2:
        with st.container(border=True):
            st.markdown("**Offboard / Exit Employee**")
            with st.form(f"lc_exit_form_{code}"):
                dor = st.date_input("Relieving / Exit Date (DOR)", value=datetime.now(IST).date())
                rem = st.text_input("Exit Remarks", placeholder="Resigned / Project completed")
                exp_so = st.checkbox("Also expire user access in SmartOffice Devices", value=True)
                if st.form_submit_button("Confirm Exit & Sync"):
                    try:
                        res = store.exit_employee(code, dor.strftime("%Y-%m-%d"), remarks=rem, expire_smartoffice=exp_so)
                        sync_supabase_employees_to_local()
                        invalidate_org_snapshot()
                        if res.get("smartoffice_warning"):
                            st.warning(f"Exited in Cloud (SmartOffice pending: {res['smartoffice_warning']})")
                        else:
                            st.success(f"{code} marked EXITED & SmartOffice expired!")
                        st.rerun()
                    except StoreError as exc:
                        st.error(exc.message)


# ---------------------------------------------------------------------------
# MODULE 2: ADD EMPLOYEE (5-STEP FRM-01 WIZARD + SYSTEMATIC SYNC)
# ---------------------------------------------------------------------------

def render_add_employee_wizard(store: CloudStore):
    client_id, site_id, active_site, _, _, _ = render_cloud_context_bar(store, show_rules_editor=False)
    if not site_id:
        return

    site_emps = store.list_employees_bundle(client_id, site_id)
    site_active_cnt = sum(1 for e in site_emps if (e.get("lifecycle_status") or "ACTIVE").upper() == "ACTIVE")
    site_cap = int(active_site.get("labour_cap") or 100)
    free_slots = site_cap - site_active_cnt

    wiz_state = st.session_state.setdefault("lc_wiz", {
        "full_name": "", "father_spouse_name": "", "dob": "", "gender": "Male", "marital_status": "Single",
        "mobile_primary": "", "doj": datetime.now(IST).strftime("%Y-%m-%d"), "accommodation_type": "SELF",
        "room_bed_no": "", "local_address": "", "permanent_address": "", "employee_code": "",
        "mother_name": "", "blood_group": "", "spouse_name": "", "nationality": "Indian",
        "religion_category": "", "mobile_alt": "", "email": "", "local_dist": "", "local_state": "",
        "local_pin": "", "perm_dist": "", "perm_state": "", "perm_pin": "", "nearest_police_station": "",
        "nearest_railway_station": "", "photo_data": "",
        "em1_name": "", "em1_rel": "", "em1_mob": "", "em2_name": "", "em2_rel": "", "em2_mob": "",
        "gate_pass_id": "", "punch_code": "", "manpower_type": "MANPOWER", "department": active_site["department_default"],
        "designation": "", "shift_pattern": "GS", "work_zone": "", "reporting_incharge": "",
        "incharge_mobile": "", "safety_induction_status": "PENDING", "medical_fitness_status": "PENDING",
        "aadhaar_no": "", "pan_no": "", "pf_applicable": "NO", "uan_no": "", "esic_applicable": "NO",
        "esic_ip_no": "", "bank_name": "", "branch_name": "", "account_no": "", "ifsc_code": "",
        "beneficiary_name": "", "account_type": "SAVINGS",
        "skill_category": "", "pay_basis": "MONTHLY", "gross_salary": 18000.0, "per_day_contract_rate": 0.0, "ot_rule": "SINGLE",
        "l1_hr_approved": False, "l2_site_approved": False, "l3_approval_status": "PENDING", "declaration_accepted": False,
        "nominees": [{"sr_no": i + 1, "member_name": "", "relation": "", "dob": "", "aadhaar_no": "", "residing_with": True, "nominee_pct": 100 if i == 0 else 0} for i in range(4)],
        "edu": [{"record_type": "EDU", "title_or_org": lvl, "specialization_or_designation": "", "board_or_period_from": "", "pass_year_or_to": "", "grade_or_last_salary": "", "verified_or_reason": ""} for lvl in ["10th / Matriculation", "12th / Higher Sec.", "ITI / NCVT", "Diploma / Degree"]],
        "exp": [{"record_type": "EXP", "title_or_org": "", "specialization_or_designation": "", "board_or_period_from": "", "pass_year_or_to": "", "grade_or_last_salary": "", "verified_or_reason": ""} for _ in range(3)],
        "docs": [{"doc_sr": sr, "doc_name": nm, "requirement_rule": req, "submitted": False, "hr_remarks": ""} for sr, nm, req in DOC_CHECKLIST_MASTER],
        "done_emp_code": None, "done_sync_msg": "",
    })

    if wiz_state.get("done_emp_code"):
        code = wiz_state["done_emp_code"]
        st.success(f"Employee **{code}** enrolled & synced cleanly!", icon=":material/check_circle:")
        st.caption(wiz_state.get("done_sync_msg", ""))
        html_str = render_frm01_print_html(store, code)
        with st.container(horizontal=True):
            if html_str:
                st.download_button("Download Printable 4-Page FRM-01 (.html)", data=html_str.encode("utf-8"), file_name=f"FRM01_{code}.html", mime="text/html", type="primary")
            if st.button("+ Enroll another employee"):
                st.session_state.pop("lc_wiz", None)
                st.rerun()
            if st.button("Open Master Directory"):
                st.session_state.pop("lc_wiz", None)
                st.session_state["active_module"] = "View Master Employees"
                st.rerun()
        if html_str:
            st.iframe(html_str, width="stretch", height=760, alt=f"FRM-01 Print Preview for {code}")
        return

    req_items = [
        ("Full Name", wiz_state["full_name"]), ("Father/Spouse", wiz_state["father_spouse_name"]),
        ("DOB", wiz_state["dob"]), ("Mobile", wiz_state["mobile_primary"]), ("DOJ", wiz_state["doj"]),
        ("Local Addr", wiz_state["local_address"]), ("Perm Addr", wiz_state["permanent_address"]),
        ("Emergency 1", wiz_state["em1_name"] and wiz_state["em1_mob"]), ("Aadhaar", wiz_state["aadhaar_no"]),
        ("PAN", wiz_state["pan_no"]), ("Bank Name", wiz_state["bank_name"]),
        ("Account No", wiz_state["account_no"]), ("IFSC", wiz_state["ifsc_code"]),
        ("Designation", wiz_state["designation"]), ("Gross Salary", float(wiz_state["gross_salary"] or 0) > 0),
    ]
    missing = [lbl for lbl, ok in req_items if not ok]
    done_cnt = len(req_items) - len(missing)
    deadline_preview = compute_provisional_deadline(wiz_state["doj"]) or "Set DOJ"
    if not missing:
        st.success(f"Compulsory Readiness: **{done_cnt}/{len(req_items)}** (100% Ready) | 7-Day Provisional Target: `{deadline_preview}`")
    else:
        st.warning(f"Compulsory Readiness: **{done_cnt}/{len(req_items)}** | Pending: {', '.join(missing[:8])}{'...' if len(missing) > 8 else ''} | 7-Day Target: `{deadline_preview}`")

    with st.container(border=True):
        wt1, wt2 = st.columns([1.2, 2.0], vertical_alignment="center")
        with wt1:
            wiz_state["manpower_type"] = st.segmented_control(
                "Workforce Track *",
                ["MANPOWER", "STAFF"],
                default=wiz_state.get("manpower_type") if wiz_state.get("manpower_type") in ("MANPOWER", "STAFF") else "MANPOWER",
                format_func=lambda v: "Manpower (Contract / Trade)" if v == "MANPOWER" else "Staff (Salaried / Supv.)",
                key="wiz_track_top_seg",
            ) or "MANPOWER"
        with wt2:
            if wiz_state["manpower_type"] == "MANPOWER":
                st.info(
                    f"**Site CLRA Guard:** `{active_site['site_code']}` ({active_site.get('entity_code', 'AIPL')}) — Active **{site_active_cnt}/{site_cap}** (**+{free_slots} free slots**) • Applies Trade Minimum Floor, Form-B/Medical Form-O, & `WOP → OT` Rule."
                )
            else:
                st.info(
                    f"**Staff Track:** `{active_site['site_code']}` ({active_site.get('entity_code', 'AIPL')}) — Uses Dynamic Mon–Sat Attendance, Staff EL/CO Ledger, HRA/Bonus Structure & 60-Day Appointment Clause."
                )

    steps = [
        "1. Personal & Address",
        "2. Emergency, Family & Exp",
        "3. KYC, Bank & Deployment",
        "4. Salary & Rule 1",
        "5. Approvals, Docs & Sync",
    ]
    cur_step = st.segmented_control("FRM-01 Enrollment Step", steps, default=st.session_state.get("lc_wiz_step", steps[0]), key="lc_wiz_step_ctl") or steps[0]
    st.session_state["lc_wiz_step"] = cur_step

    if cur_step == steps[0]:
        with st.container(border=True):
            st.markdown("**Step 1A — Compulsory Personal, Joining & Address (Sec 1 & 2)**")
            c1, c2, c3 = st.columns(3)
            wiz_state["full_name"] = c1.text_input("Full Name (As per Aadhaar) *", value=wiz_state["full_name"])
            wiz_state["father_spouse_name"] = c2.text_input("Father's / Husband's Name *", value=wiz_state["father_spouse_name"])
            wiz_state["dob"] = c3.text_input("DOB (YYYY-MM-DD) *", value=wiz_state["dob"])
            wiz_state["gender"] = c1.selectbox("Gender *", ["Male", "Female", "Other"], index=["Male", "Female", "Other"].index(wiz_state["gender"]))
            wiz_state["marital_status"] = c2.selectbox("Marital Status *", ["Single", "Married", "Widowed"], index=["Single", "Married", "Widowed"].index(wiz_state["marital_status"]))
            wiz_state["mobile_primary"] = c3.text_input("Primary Mobile (+91) *", value=wiz_state["mobile_primary"], max_chars=10)
            wiz_state["doj"] = c1.text_input("Date of Joining (YYYY-MM-DD) *", value=wiz_state["doj"])
            wiz_state["accommodation_type"] = c2.selectbox("Site Accommodation *", ["SELF", "COLONY"], index=0 if wiz_state["accommodation_type"] == "SELF" else 1)
            wiz_state["room_bed_no"] = c3.text_input("Room / Bed No.", value=wiz_state["room_bed_no"])
            wiz_state["local_address"] = st.text_input("Present / Local Site Address *", value=wiz_state["local_address"])
            if st.checkbox("Permanent Address same as Local Address"):
                wiz_state["permanent_address"] = wiz_state["local_address"]
            wiz_state["permanent_address"] = st.text_input("Permanent Home Address *", value=wiz_state["permanent_address"])

        with st.expander("Step 1B — Optional Demographics, PIN, Station & Passport Photo"):
            o1, o2, o3 = st.columns(3)
            wiz_state["employee_code"] = o1.text_input("Payroll Code (blank = auto)", value=wiz_state["employee_code"])
            wiz_state["mother_name"] = o2.text_input("Mother's Name", value=wiz_state["mother_name"])
            wiz_state["blood_group"] = o3.text_input("Blood Group", value=wiz_state["blood_group"])
            wiz_state["spouse_name"] = o1.text_input("Spouse Name", value=wiz_state["spouse_name"])
            wiz_state["email"] = o2.text_input("Email ID", value=wiz_state["email"])
            wiz_state["nearest_police_station"] = o3.text_input("Nearest Police Station", value=wiz_state["nearest_police_station"])
            photo_file = st.file_uploader("Passport Photo (JPG/PNG)", type=["png", "jpg", "jpeg"])
            if photo_file:
                b64 = base64.b64encode(photo_file.getvalue()).decode("ascii")
                wiz_state["photo_data"] = f"data:{photo_file.type};base64,{b64}"

    elif cur_step == steps[1]:
        with st.container(border=True):
            st.markdown("**Step 2A — Emergency Contacts (Sec 4)**")
            c1, c2, c3 = st.columns(3)
            wiz_state["em1_name"] = c1.text_input("Primary Emergency Contact Name *", value=wiz_state["em1_name"])
            wiz_state["em1_rel"] = c2.text_input("Relationship *", value=wiz_state["em1_rel"])
            wiz_state["em1_mob"] = c3.text_input("Mobile & City *", value=wiz_state["em1_mob"])
            wiz_state["em2_name"] = c1.text_input("Secondary Contact (Optional)", value=wiz_state["em2_name"])
            wiz_state["em2_rel"] = c2.text_input("Secondary Rel.", value=wiz_state["em2_rel"])
            wiz_state["em2_mob"] = c3.text_input("Secondary Mobile", value=wiz_state["em2_mob"])

        st.markdown("**Step 2B — Family Nominees (Sec 5)**")
        wiz_state["nominees"] = st.data_editor(pd.DataFrame(wiz_state["nominees"]), width="stretch", hide_index=True, key="wiz_nom_ed", alt="Family Nominees Grid").to_dict("records")
        with st.expander("Step 2C — Education (Sec 6) & Previous Experience (Sec 7)"):
            wiz_state["edu"] = st.data_editor(pd.DataFrame(wiz_state["edu"]), width="stretch", hide_index=True, key="wiz_edu_ed", alt="Education Grid").to_dict("records")
            wiz_state["exp"] = st.data_editor(pd.DataFrame(wiz_state["exp"]), width="stretch", hide_index=True, key="wiz_exp_ed", alt="Previous Experience Grid").to_dict("records")

    elif cur_step == steps[2]:
        with st.container(border=True):
            st.markdown("**Step 3A — Statutory KYC & Bank Details (Sec 3)**")
            k1, k2, k3 = st.columns(3)
            wiz_state["aadhaar_no"] = k1.text_input("Aadhaar No. (12 digits) *", value=wiz_state["aadhaar_no"], max_chars=12)
            wiz_state["pan_no"] = k2.text_input("PAN Card No. *", value=wiz_state["pan_no"], max_chars=10)
            wiz_state["pf_applicable"] = k3.selectbox("PF Applicable", ["NO", "YES"], index=1 if wiz_state["pf_applicable"] == "YES" else 0)
            wiz_state["uan_no"] = k1.text_input("UAN No. (12 digits)", value=wiz_state["uan_no"], max_chars=12)
            wiz_state["esic_applicable"] = k2.selectbox("ESIC Applicable", ["NO", "YES"], index=1 if wiz_state["esic_applicable"] == "YES" else 0)
            wiz_state["esic_ip_no"] = k3.text_input("ESIC IP No.", value=wiz_state["esic_ip_no"])
            wiz_state["bank_name"] = k1.text_input("Bank Name *", value=wiz_state["bank_name"])
            wiz_state["account_no"] = k2.text_input("Account No. *", value=wiz_state["account_no"])
            wiz_state["ifsc_code"] = k3.text_input("IFSC Code *", value=wiz_state["ifsc_code"])
            wiz_state["beneficiary_name"] = k1.text_input("Beneficiary Name", value=wiz_state["beneficiary_name"] or wiz_state["full_name"])
            wiz_state["branch_name"] = k2.text_input("Branch Name", value=wiz_state["branch_name"])
            wiz_state["account_type"] = k3.selectbox("Account Type", ["SAVINGS", "SALARY", "CURRENT"], index=["SAVINGS", "SALARY", "CURRENT"].index(wiz_state["account_type"]))

        with st.container(border=True):
            st.markdown("**Step 3B — Site Deployment, Shift & Biometric IDs (Sec 8 & 10)**")
            d1, d2, d3 = st.columns(3)
            wiz_state["manpower_type"] = d1.selectbox("Manpower Type *", ["MANPOWER", "STAFF"], index=1 if wiz_state["manpower_type"] == "STAFF" else 0)
            wiz_state["department"] = d2.text_input("Department *", value=wiz_state["department"])
            wiz_state["designation"] = d3.text_input("Designation / Trade *", value=wiz_state["designation"])
            wiz_state["shift_pattern"] = d1.selectbox("Assigned Shift *", ["GS", "NS", "12HRS", "ROTATIONAL"], index=["GS", "NS", "12HRS", "ROTATIONAL"].index(wiz_state["shift_pattern"]))
            wiz_state["gate_pass_id"] = d2.text_input("Gate Pass ID", value=wiz_state["gate_pass_id"])
            wiz_state["punch_code"] = d3.text_input("SmartOffice Punch Code", value=wiz_state["punch_code"])
            wiz_state["work_zone"] = d1.text_input("Work Zone / Sub-site", value=wiz_state["work_zone"])
            wiz_state["safety_induction_status"] = d2.selectbox("Safety Induction", ["PENDING", "COMPLETED"], index=1 if wiz_state["safety_induction_status"] == "COMPLETED" else 0)
            wiz_state["medical_fitness_status"] = d3.selectbox("Medical Fitness", ["PENDING", "FIT", "UNFIT"], index=["PENDING", "FIT", "UNFIT"].index(wiz_state["medical_fitness_status"]))

    elif cur_step == steps[3]:
        with st.container(border=True):
            st.markdown("**Step 4 — Wage Category & Live Rule 1 Breakdown (Sec 9)**")
            s1, s2, s3 = st.columns(3)
            wiz_state["skill_category"] = s1.text_input("Skill Category (Minimum Floor Check) *", value=wiz_state["skill_category"] or wiz_state["designation"], placeholder="HELPER / RIGGER / WELDER")
            wiz_state["pay_basis"] = s2.selectbox("Pay Basis *", ["MONTHLY", "PER_DAY"], index=1 if wiz_state["pay_basis"] == "PER_DAY" else 0)
            wiz_state["gross_salary"] = s3.number_input("Gross Monthly Salary (INR) *", min_value=0.0, value=float(wiz_state["gross_salary"] or 0.0), step=500.0)
            wiz_state["per_day_contract_rate"] = s1.number_input("Per Day Rate (If PER_DAY)", min_value=0.0, value=float(wiz_state["per_day_contract_rate"] or 0.0), step=50.0)
            wiz_state["ot_rule"] = s2.selectbox("OT Rule *", ["SINGLE", "DOUBLE", "NA"], index=["SINGLE", "DOUBLE", "NA"].index(wiz_state["ot_rule"]))

            if float(wiz_state["gross_salary"] or 0) > 0:
                bd = compute_salary_breakdown(float(wiz_state["gross_salary"]), wiz_state["skill_category"] or wiz_state["designation"], active_site)
                st.info(
                    f"**Rule 1 Preview:** Basic+VDA ₹{bd['basic_vda']:,.0f} | HRA ₹{bd['hra']:,.0f} | Bonus ₹{bd['bonus']:,.0f} | Leave ₹{bd['leave_amt']:,.0f} | Other Earnings ₹{bd['other_earnings']:,.0f}"
                )
                if bd["floor_variance_flag"]:
                    st.warning(f"Rule 1 Floor Variance Flag: Statutory components exceed Gross by ₹{bd['floor_variance_amt']:,.0f}. Other Earnings clamped to ₹0.")

    else:
        with st.container(border=True):
            st.markdown("**Step 5A — Authorizations & 12-Document Checklist (Sec 11–14)**")
            a1, a2, a3, a4 = st.columns(4)
            wiz_state["l1_hr_approved"] = a1.checkbox("L1 HR Approved", value=bool(wiz_state["l1_hr_approved"]))
            wiz_state["l2_site_approved"] = a2.checkbox("L2 Site Approved", value=bool(wiz_state["l2_site_approved"]))
            wiz_state["l3_approval_status"] = a3.selectbox("L3 Final Approval", ["PENDING", "APPROVED", "REJECTED"], index=["PENDING", "APPROVED", "REJECTED"].index(wiz_state["l3_approval_status"]))
            wiz_state["declaration_accepted"] = a4.checkbox("Declaration Accepted", value=bool(wiz_state["declaration_accepted"]))

            wiz_state["docs"] = st.data_editor(
                pd.DataFrame(wiz_state["docs"]),
                disabled=["doc_sr", "doc_name", "requirement_rule"],
                hide_index=True,
                width="stretch",
                key="wiz_docs_ed",
                alt="12-Document Onboarding Checklist",
            ).to_dict("records")

        with st.container(border=True):
            st.markdown("**Step 5B — Systematic Shift, Lifecycle Event & SmartOffice Biometric Sync**")
            st.checkbox("Auto-Assign Attendance Shift (GS/NS) & Log ONBOARDING Event in Supabase", value=True, disabled=True, key="wiz_auto_shift_ok")
            push_so = st.checkbox("Immediately Push Profile to SmartOffice Biometric Devices", value=True, key="wiz_push_so_chk")

            if st.button("Save, Sync Shift & Enroll Employee (FRM-01)", type="primary", width="stretch"):
                if not wiz_state["full_name"].strip():
                    st.error("Full Name is compulsory before enrolling.")
                else:
                    try:
                        payload = {
                            "client_id": client_id,
                            "site_id": site_id,
                            "employee_code": wiz_state["employee_code"].strip(),
                            "full_name": wiz_state["full_name"].strip().upper(),
                            "father_spouse_name": wiz_state["father_spouse_name"].strip(),
                            "mother_name": wiz_state["mother_name"].strip(),
                            "dob": wiz_state["dob"].strip() or None,
                            "gender": wiz_state["gender"],
                            "blood_group": wiz_state["blood_group"].strip(),
                            "marital_status": wiz_state["marital_status"],
                            "spouse_name": wiz_state["spouse_name"].strip(),
                            "nationality": wiz_state["nationality"],
                            "doj": wiz_state["doj"].strip() or None,
                            "mobile_primary": wiz_state["mobile_primary"].strip(),
                            "email": wiz_state["email"].strip(),
                            "local_address": wiz_state["local_address"].strip(),
                            "permanent_address": wiz_state["permanent_address"].strip(),
                            "nearest_police_station": wiz_state["nearest_police_station"].strip(),
                            "accommodation_type": wiz_state["accommodation_type"],
                            "room_bed_no": wiz_state["room_bed_no"].strip(),
                            "photo_data": wiz_state["photo_data"] or None,
                            "gate_pass_id": wiz_state["gate_pass_id"].strip(),
                            "punch_code": wiz_state["punch_code"].strip(),
                            "manpower_type": wiz_state["manpower_type"],
                            "department": wiz_state["department"].strip(),
                            "designation": wiz_state["designation"].strip(),
                            "shift_pattern": wiz_state["shift_pattern"],
                            "work_zone": wiz_state["work_zone"].strip(),
                            "safety_induction_status": wiz_state["safety_induction_status"],
                            "medical_fitness_status": wiz_state["medical_fitness_status"],
                            "aadhaar_no": wiz_state["aadhaar_no"].strip(),
                            "pan_no": wiz_state["pan_no"].strip().upper(),
                            "pf_applicable": wiz_state["pf_applicable"],
                            "uan_no": wiz_state["uan_no"].strip(),
                            "esic_applicable": wiz_state["esic_applicable"],
                            "esic_ip_no": wiz_state["esic_ip_no"].strip(),
                            "bank_name": wiz_state["bank_name"].strip(),
                            "branch_name": wiz_state["branch_name"].strip(),
                            "account_no": wiz_state["account_no"].strip(),
                            "ifsc_code": wiz_state["ifsc_code"].strip().upper(),
                            "beneficiary_name": (wiz_state["beneficiary_name"] or wiz_state["full_name"]).strip(),
                            "account_type": wiz_state["account_type"],
                            "skill_category": (wiz_state["skill_category"] or wiz_state["designation"]).strip(),
                            "pay_basis": wiz_state["pay_basis"],
                            "gross_salary": float(wiz_state["gross_salary"] or 0.0),
                            "per_day_contract_rate": float(wiz_state["per_day_contract_rate"] or 0.0),
                            "ot_rule": wiz_state["ot_rule"],
                            "l1_hr_approved": 1 if wiz_state["l1_hr_approved"] else 0,
                            "l2_site_approved": 1 if wiz_state["l2_site_approved"] else 0,
                            "l3_approval_status": wiz_state["l3_approval_status"],
                            "declaration_accepted": 1 if wiz_state["declaration_accepted"] else 0,
                            "emergency_contacts": [
                                {"priority": 1, "contact_name": wiz_state["em1_name"], "relationship": wiz_state["em1_rel"], "mobile_city": wiz_state["em1_mob"]},
                                {"priority": 2, "contact_name": wiz_state["em2_name"], "relationship": wiz_state["em2_rel"], "mobile_city": wiz_state["em2_mob"]},
                            ],
                            "nominees": wiz_state["nominees"],
                            "edu_exp": wiz_state["edu"] + wiz_state["exp"],
                            "docs": [{"doc_sr": int(d["doc_sr"]), "submitted": 1 if d["submitted"] else 0, "hr_remarks": d.get("hr_remarks", "")} for d in wiz_state["docs"]],
                        }
                        res = store.create_employee(payload)
                        emp_code = res["employee_code"]
                        sync_notes = [f"Shift ({wiz_state['shift_pattern']}) & Lifecycle Event Synced"]
                        if push_so:
                            try:
                                store.push_smartoffice_employee(emp_code, action="add_employee")
                                sync_notes.append(f"SmartOffice Pushed ({res.get('punch_code') or emp_code})")
                            except StoreError as so_exc:
                                sync_notes.append(f"SmartOffice Push Pending ({so_exc.message})")
                        sync_supabase_employees_to_local()
                        invalidate_org_snapshot()
                        wiz_state["done_emp_code"] = emp_code
                        wiz_state["done_sync_msg"] = " • ".join(sync_notes)
                        st.rerun()
                    except StoreError as exc:
                        st.error(exc.message)


# ---------------------------------------------------------------------------
# MODULE 3: STAGE 2 CLOUD PAYROLL ATTENDANCE MATRIX & SPLIT PREVIEW
# ---------------------------------------------------------------------------

def render_cloud_attendance_subpanel(store: CloudStore):
    client_id, site_id, active_site, cycle, month_year, cal_stats = render_cloud_context_bar(store, show_rules_editor=False)
    if not site_id:
        return

    with st.container(horizontal=True):
        if st.button("Sync SmartOffice (Last 2 Days)", type="primary", icon=":material/sync:"):
            today_ist = datetime.now(IST).date()
            from_d = (today_ist - timedelta(days=2)).strftime("%Y-%m-%d")
            to_d = today_ist.strftime("%Y-%m-%d")
            try:
                res = store.invoke_smartoffice_sync(from_d, to_d, recalculate=True)
                invalidate_org_snapshot()
                st.success(f"Synced {res.get('recordsFetched', 0)} punches ({res.get('dailyAttendanceRecalculated', 0)} rows recalculated).")
                st.rerun()
            except StoreError as exc:
                st.error(exc.message)

        if st.button("Full Month Sync", icon=":material/cloud_sync:"):
            from_d = f"{month_year}-01"
            to_d = f"{month_year}-{cal_stats['total_calendar_days']:02d}"
            try:
                res = store.invoke_smartoffice_sync(from_d, to_d, recalculate=True)
                invalidate_org_snapshot()
                st.success(f"Synced {res.get('recordsFetched', 0)} punches ({res.get('dailyAttendanceRecalculated', 0)} rows recalculated).")
                st.rerun()
            except StoreError as exc:
                st.error(exc.message)

        if st.button("Sync Approved Leaves -> Cycle", icon=":material/event_available:"):
            res = store.sync_approved_leaves_to_cycle(cycle["cycle_id"], client_id, site_id, month_year)
            st.success(f"Synced {res['synced_days']} leave days across {res['synced_employees']} employees into payroll cycle.")
            st.rerun()

        if st.button("Run Exception Scan", icon=":material/warning:"):
            excs = scan_attendance_exceptions(store, cycle["cycle_id"])
            st.info(f"Exception scan complete: {len(excs)} exception(s) flagged.")
            st.rerun()

    att_data = get_attendance_matrix_view(store, client_id, site_id, month_year)
    rows = att_data["rows"]
    total_days = cal_stats["total_calendar_days"]
    frozen = cycle["attendance_status"] == "FROZEN"

    t_mat, t_split, t_lv, t_exc, t_imp = st.tabs([
        "Daily Matrix (1–31 & OT)",
        "Mid-Month Split Preview",
        "Staff Leave Ledger & Exit Register",
        f"Exception Queue ({sum(1 for e in att_data['exceptions'] if not e.get('resolved_flag'))})",
        "Master Link CSV Import",
    ])

    with t_mat:
        if not rows:
            st.info("No employees mapped to this site in this month.")
        else:
            st.caption(f"Sundays in {month_year}: {cal_stats['sunday_days']} (auto-routed to OT). Double-click a cell to change P / A / WO / PH / HD / WOP / EL.")
            df_rows = []
            for r in rows:
                d = {
                    "Emp Code": r["employee_code"],
                    "Full Name": r["full_name"],
                    "Split": r.get("split_badge") or "",
                }
                for day_n in range(1, total_days + 1):
                    dk = f"day_{day_n:02d}"
                    d[str(day_n)] = r.get(dk) or ""
                d["OT Hrs"] = float(r.get("ot_hours") or 0.0)
                d["Final Paid"] = float(r.get("final_paid_days") or 0.0)
                df_rows.append(d)

            edited_mat = st.data_editor(
                pd.DataFrame(df_rows),
                disabled=["Emp Code", "Full Name", "Split", "Final Paid"] if not frozen else True,
                hide_index=True,
                width="stretch",
                key=f"lc_att_mat_{cycle['cycle_id']}",
                alt="Monthly Payroll Attendance Matrix",
            )
            if not frozen and st.button("Save Matrix Changes", type="primary", key=f"lc_save_mat_{cycle['cycle_id']}"):
                orig_df = pd.DataFrame(df_rows)
                saved = 0
                for idx, row_ser in edited_mat.iterrows():
                    if not row_ser.equals(orig_df.iloc[idx]):
                        d_codes = [row_ser[str(dn)] for dn in range(1, total_days + 1)]
                        n_codes = [rows[idx].get(f"night_{dn:02d}") for dn in range(1, total_days + 1)]
                        save_attendance_row(store, cycle["cycle_id"], rows[idx]["employee_code"], d_codes, n_codes, ot_hours=float(row_ser["OT Hrs"] or 0.0))
                        saved += 1
                st.success(f"Saved attendance updates for {saved} employee row(s).")
                st.rerun()

    with t_split:
        sp_rows = build_split_preview(store, client_id, month_year)
        if not sp_rows:
            st.info("No mid-month site transfers detected in this cycle month.")
        else:
            flat = []
            for r in sp_rows:
                t = r["totals"]
                for sg in r["segments"]:
                    flat.append({
                        "Emp Code": r["employee_code"], "Name": r["full_name"],
                        "Site & Window": f"{sg['site_code']} ({sg['allocation_from'][5:]}..{sg['allocation_to'][5:]})",
                        "Paid Days": sg["final_paid_days"], "Earn Gross": sg["earn_gross"], "OT Pay": sg["ot_pay"],
                        "PF (Emp)": sg["pf_emp"], "ESIC (Emp)": sg["esic_emp"], "PT": sg["pt_ded"], "Total Est Net": t["net_before_advance"],
                    })
            st.dataframe(flat, width="stretch", hide_index=True, alt="Mid-Month Split Payroll Preview")

    with t_lv:
        lv_df = pd.DataFrame([
            {
                "Emp Code": r["employee_code"], "Name": r["full_name"], "Present": r["present_days"],
                "Open EL": r["open_el"], "Earn Leave": r["earn_leave"], "Comm. Off": r["comm_off"],
                "Leave Adjusted": r["leave_adjusted"], "Final Paid": r["final_paid_days"],
            }
            for r in rows
        ])
        ed_lv = st.data_editor(lv_df, disabled=["Emp Code", "Name", "Present", "Final Paid"], hide_index=True, width="stretch", key=f"lc_lv_ed_{cycle['cycle_id']}", alt="Staff Leave Ledger")
        if st.button("Save Leave Adjustments", key=f"lc_save_lv_{cycle['cycle_id']}"):
            for idx, r in ed_lv.iterrows():
                if not r.equals(lv_df.iloc[idx]):
                    open_el, earn, co, adj = float(r["Open EL"] or 0), float(r["Earn Leave"] or 0), float(r["Comm. Off"] or 0), float(r["Leave Adjusted"] or 0)
                    closing = max(0.0, open_el + earn + co - adj)
                    store.upsert_staff_leave(cycle["cycle_id"], rows[idx]["employee_id"], open_el, earn, co, adj, closing)
            st.success("Leave ledger saved.")
            st.rerun()

    with t_exc:
        excs = att_data["exceptions"]
        if excs:
            st.dataframe(excs, width="stretch", hide_index=True, alt="Attendance Exception Queue")
            open_excs = [e for e in excs if not e.get("resolved_flag")]
            if open_excs:
                ex_id = st.selectbox("Resolve exception", [e["id"] for e in open_excs], format_func=lambda i: next(f"#{x['id']} {x['exception_type']}: {x['details']}" for x in open_excs if x["id"] == i))
                if st.button("Mark Resolved", key="lc_res_exc"):
                    store.resolve_exception(int(ex_id))
                    st.rerun()
        else:
            st.success("Zero attendance exceptions flagged.")

    with t_imp:
        csv_txt = st.text_area("Paste Master Link CSV (`identifier,1,2,...,31,ot_hours`)", height=160, key="lc_imp_csv")
        if st.button("Map & Import CSV Attendance", type="primary", key="lc_btn_imp_csv") and csv_txt.strip():
            res = import_master_link_csv(store, cycle["cycle_id"], csv_txt)
            st.success(f"Mapped {res['mapped_count']} employees | Unmapped exceptions logged: {res['unmapped_count']}")
            st.rerun()


# ---------------------------------------------------------------------------
# MODULE 4: STAGE 3 CLOUD ADVANCE & DEDUCTION LEDGER
# ---------------------------------------------------------------------------

def render_advances_ledger(store: CloudStore):
    client_id, site_id, active_site, cycle, month_year, _ = render_cloud_context_bar(store, show_rules_editor=False)
    if not site_id:
        return

    with st.popover("+ Add Deduction Head"):
        with st.form("lc_add_head_form"):
            h_code = st.text_input("Head Code", placeholder="CANTEEN")
            h_name = st.text_input("Head Name", placeholder="Canteen Bill")
            if st.form_submit_button("Save Deduction Head", type="primary"):
                try:
                    store.create_deduction_head(client_id, h_code.strip().upper().replace(" ", "_"), h_name.strip())
                    st.success("Deduction head added.")
                    st.rerun()
                except StoreError as exc:
                    st.error(exc.message)

    ded = get_deductions_view(store, client_id, site_id, month_year)
    rows, wf = _filter_rows_by_workforce(store, client_id, site_id, ded["rows"])
    if wf in ("MANPOWER", "STAFF"):
        st.caption(f"Global Scope Workforce Filter Active: **{wf}** ({len(rows)} of {len(ded['rows'])} employees)")
    if not rows:
        st.info("No active employees matching the current site/workforce/month filter.")
        return

    st.dataframe(
        [
            {
                "Emp Code": r["employee_code"], "Name": r["full_name"], "Paid Days": r["final_paid_days"],
                "Earn+OT (INR)": round(r["projected_earn_gross"] + r["projected_ot_pay"], 2),
                "Max Headroom": r["max_deductible_headroom"], "Opening Bal": r["opening_balance"],
                "New Adv": r["new_advance_issued"], "Planned Rec": r["planned_recovery"],
                "Actual Applied": r["actual_recovery_applied"], "Closing Bal": r["closing_balance"],
                "Custom Heads": r["custom_deductions_total"],
            }
            for r in rows
        ],
        width="stretch",
        hide_index=True,
        alt="Advance & Deduction Ledger",
    )

    with st.container(border=True):
        st.markdown("**Edit Employee Advance & Recovery (Negative Net-Pay Safeguard Active)**")
        sel_code = st.selectbox("Select employee", [r["employee_code"] for r in rows], format_func=lambda c: next(f"{x['employee_code']} — {x['full_name']} (Headroom ₹{x['max_deductible_headroom']:,.0f})" for x in rows if x["employee_code"] == c), key="lc_adv_emp")
        cur = next(r for r in rows if r["employee_code"] == sel_code)
        with st.form(f"lc_adv_save_form_{sel_code}"):
            a1, a2, a3 = st.columns(3)
            open_bal = a1.number_input("Opening Balance (INR)", min_value=0.0, value=float(cur["opening_balance"]), step=100.0)
            new_adv = a2.number_input("New Advance Issued (INR)", min_value=0.0, value=float(cur["new_advance_issued"]), step=100.0)
            plan_rec = a3.number_input("Planned Recovery (INR)", min_value=0.0, value=float(cur["planned_recovery"]), step=100.0)
            notes = st.text_input("Deduction Notes", value=cur["deduction_notes"])
            if st.form_submit_button("Save & Apply Safeguard", type="primary"):
                try:
                    res = save_advance_row(store, cycle["cycle_id"], sel_code, open_bal, new_adv, plan_rec, deduction_notes=notes)
                    if res["safeguard_capped"]:
                        st.warning(f"Safeguard capped recovery to ₹{res['actual_recovery_applied']:,.2f}; carry-forward Closing Balance: ₹{res['closing_balance']:,.2f}")
                    else:
                        st.success(f"Saved! Applied Recovery ₹{res['actual_recovery_applied']:,.2f} | Closing Bal ₹{res['closing_balance']:,.2f}")
                    st.rerun()
                except StoreError as exc:
                    st.error(exc.message)


# ---------------------------------------------------------------------------
# MODULE 5: STAGES 4 & 5 — CLEARANCE GATE + SPLIT-SITE PAYROLL & ANNEXURE-1
# ---------------------------------------------------------------------------

def render_payroll_and_clearance(store: CloudStore):
    client_id, site_id, active_site, cycle, month_year, _ = render_cloud_context_bar(store, show_rules_editor=False)
    if not site_id:
        return

    st_run, st_gate = st.tabs([
        "🧮 Stage 5: Split-Site Payroll & Annexure-1",
        "🚦 Stage 4: Pre-Payroll Clearance Gate",
    ])

    with st_run:
        with st.container(horizontal=True):
            if st.button("Compute & Save Payroll Run", type="primary", icon=":material/calculate:"):
                res = run_and_save_payroll(store, client_id, site_id, month_year)
                invalidate_org_snapshot()
                _r_cnt = res["run"].get("total_headcount") or res["run"].get("total_employees", 0)
                st.success(f"Saved Payroll Run v{res['run']['run_version']} ({_r_cnt} lines | Cleared Net ₹{float(res['run']['cleared_net_payable']):,.0f}).")
                st.rerun()

        pr = get_payroll_view(store, client_id, site_id, month_year)
        hdr = pr["run"]
        if not hdr:
            st.info("Click **Compute & Save Payroll Run** above to generate split-site payroll and Annexure-1.")
        else:
            with st.container(horizontal=True, vertical_alignment="bottom"):
                runs = pr["runs"]
                run_id = st.selectbox(
                    "Select Run Version",
                    [r["run_id"] for r in runs],
                    format_func=lambda rid: next(
                        f"Run v{x['run_version']} — {x.get('run_status') or x.get('payroll_lock_status', 'DRAFT')}"
                        for x in runs if x["run_id"] == rid
                    ),
                    key="lc_pr_run_sel",
                )
                if run_id != hdr["run_id"]:
                    pr = get_payroll_view(store, client_id, site_id, month_year, run_id=run_id)
                    hdr = pr["run"]
                _hdr_status = hdr.get("run_status") or hdr.get("payroll_lock_status", "DRAFT")
                if _hdr_status != "LOCKED" and st.button("Approve Run"):
                    store.update_payroll_lock(hdr["run_id"], "APPROVED")
                    invalidate_org_snapshot()
                    st.rerun()
                if _hdr_status != "LOCKED" and st.button("Lock Run", type="primary"):
                    store.update_payroll_lock(hdr["run_id"], "LOCKED")
                    invalidate_org_snapshot()
                    st.rerun()

            lines, wf = _filter_rows_by_workforce(store, client_id, site_id, pr["lines"])
            if wf in ("MANPOWER", "STAFF"):
                st.caption(f"Global Scope Workforce Filter Active: **{wf}** ({len(lines)} of {len(pr['lines'])} payroll lines; Annexure-1 reflects full site run)")
            k1, k2, k3, k4 = st.columns(4)
            clr_lines = [l for l in lines if l.get("clearance_status") == "CLEARED"]
            hold_lines = [l for l in lines if l.get("clearance_status") != "CLEARED"]
            k1.metric("Headcount", f"{len(lines)} ({len(clr_lines)} Clr)", border=True)
            k2.metric("Earn Gross", f"₹{sum(float(l.get('earn_gross') or 0) for l in lines):,.0f}", border=True)
            k3.metric("Cleared Net", f"₹{sum(float(l.get('net_payable') or 0) for l in clr_lines):,.0f}", border=True)
            k4.metric("Hold Net", f"₹{sum(float(l.get('net_payable') or 0) for l in hold_lines):,.0f}", border=True)

            pt1, pt2 = st.tabs(["Payroll Register (FORM-A/B/C)", "Annexure-1 Client Billing Summary"])
            with pt1:
                st.dataframe(lines, width="stretch", hide_index=True, alt="Split-Site Payroll Register")
            with pt2:
                st.dataframe(pr["annexure1"], width="stretch", hide_index=True, alt="Annexure-1 Billing Summary")

    with st_gate:
        if st.button("Scan & Evaluate Compliance Gate", type="primary", icon=":material/fact_check:"):
            sc = scan_clearance_gate(store, client_id, site_id, month_year)
            invalidate_org_snapshot()
            st.success(f"Scanned {sc['scanned']} employees: {sc['cleared']} CLEARED | {sc['on_hold']} ON HOLD.")
            st.rerun()

        _, _, raw_rows = get_clearance_view(store, client_id, site_id, month_year)
        rows, wf = _filter_rows_by_workforce(store, client_id, site_id, raw_rows)
        if wf in ("MANPOWER", "STAFF"):
            st.caption(f"Global Scope Workforce Filter Active: **{wf}** ({len(rows)} of {len(raw_rows)} employees)")
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total", len(rows), border=True)
        clr_rows = [r for r in rows if r["clearance_status"] == "CLEARED"]
        hold_rows = [r for r in rows if r["clearance_status"] != "CLEARED"]
        m2.metric("Cleared", len(clr_rows), border=True)
        m3.metric("On Hold", len(hold_rows), border=True)
        m4.metric("Cleared Net (INR)", f"₹{sum(float(r.get('est_net_payable') or 0) for r in clr_rows):,.0f}", border=True)

        st.dataframe(
            [
                {
                    "Emp Code": r["employee_code"], "Name": r["full_name"], "Paid Days": r["final_paid_days"],
                    "Est Net (INR)": r["est_net_payable"], "Track": r["pf_compliance_track"],
                    "Gate": r["clearance_status"], "Auto Hold Reasons": ", ".join(r["auto_hold_reasons"]) or "NONE",
                    "Override": r.get("manual_override_status") or "",
                }
                for r in rows
            ],
            width="stretch", hide_index=True, alt="Pre-Payroll Clearance Gate Table",
        )
        if rows:
            with st.expander("Manual Clearance Override"):
                ov_code = st.selectbox("Employee", [r["employee_code"] for r in rows], key="lc_ov_emp")
                ov_status = st.selectbox("Override Status", ["FORCE_CLEAR", "MANUAL_HOLD", ""], key="lc_ov_st")
                ov_reason = st.text_input("Override Reason", key="lc_ov_reason")
                if st.button("Apply Override", type="primary", key="lc_ov_btn"):
                    target = ov_status or None
                    cur_r = next(r for r in rows if r["employee_code"] == ov_code)
                    from automation.payroll.db import resolve_clearance_status
                    clr = resolve_clearance_status(cur_r["computed_hold_reasons"], target)
                    store.set_clearance_override(cycle["cycle_id"], client_id, site_id, cur_r["employee_id"], clr, target, ov_reason.strip() or None)
                    invalidate_org_snapshot()
                    st.success(f"Gate set to {clr} for {ov_code}.")
                    st.rerun()


# ---------------------------------------------------------------------------
# MODULE 6: STAGE 6 — CONFIGURABLE BANK BATCH FILE SYSTEM
# ---------------------------------------------------------------------------

def render_bank_batch(store: CloudStore):
    client_id, site_id, active_site, cycle, month_year, _ = render_cloud_context_bar(store, show_rules_editor=False)
    if not site_id:
        return

    track = st.segmented_control("Compliance Track", ["COMPLIANCE_PF", "NON_COMPLIANCE"], default="COMPLIANCE_PF", key="lc_bank_track") or "COMPLIANCE_PF"
    data = get_bank_batch_view(store, client_id, site_id, month_year, track=track)
    if not data["run"]:
        st.info("Run **Compute & Save Payroll Run** inside Payroll Manager first to prepare Bank Batch disbursement.")
        return

    eligible_rows, wf = _filter_rows_by_workforce(store, client_id, site_id, data["eligible"])
    excluded_rows, _ = _filter_rows_by_workforce(store, client_id, site_id, data["excluded"])
    if wf in ("MANPOWER", "STAFF"):
        st.caption(f"Global Scope Workforce Filter Active: **{wf}** (table preview filtered; bank export generates full site run batch)")

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Eligible Beneficiaries", len(eligible_rows), border=True)
    k2.metric("Eligible Payout (INR)", f"₹{sum(float(r.get('net_payable') or 0) for r in eligible_rows):,.0f}", border=True)
    k3.metric("Excluded / On Hold", len(excluded_rows), border=True)
    k4.metric("Held Amount (INR)", f"₹{sum(float(r.get('net_payable') or 0) for r in excluded_rows):,.0f}", border=True)

    with st.container(horizontal=True):
        if data["eligible"]:
            xlsx_bytes, xlsx_name, xlsx_mime = export_bank_batch_bytes(store, client_id, site_id, month_year, track=track, fmt="XLSX")
            csv_bytes, csv_name, csv_mime = export_bank_batch_bytes(store, client_id, site_id, month_year, track=track, fmt="CSV")
            st.download_button("Download Bank Excel (.xlsx)", data=xlsx_bytes, file_name=xlsx_name, mime=xlsx_mime, type="primary")
            st.download_button("Download Bank CSV", data=csv_bytes, file_name=csv_name, mime=csv_mime)

    b1, b2 = st.columns(2)
    with b1:
        st.markdown("**Eligible Beneficiaries**")
        st.dataframe(
            [{"Code": r["employee_code"], "Beneficiary": r["beneficiary_name"], "Account": r["account_no"], "IFSC": r["ifsc_code"], "Net": r["net_payable"]} for r in eligible_rows],
            width="stretch", hide_index=True, alt="Eligible Bank Beneficiaries",
        )
    with b2:
        st.markdown("**Excluded (On Hold / Missing Bank)**")
        st.dataframe(
            [{"Code": r["employee_code"], "Name": r["full_name"], "Net": r["net_payable"], "Reason": ", ".join(r["exclude_reasons"])} for r in excluded_rows],
            width="stretch", hide_index=True, alt="Excluded Bank Beneficiaries",
        )

    with st.expander("Configure Bank Export Column Template"):
        tpl_df = pd.DataFrame(data["bank_template"])
        ed_tpl = st.data_editor(tpl_df, disabled=["key"], hide_index=True, width="stretch", key=f"lc_bank_tpl_{site_id}", alt="Bank Export Columns")
        if st.button("Save Bank Column Format", type="primary", key=f"lc_save_btpl_{site_id}"):
            store.update_bank_template(site_id, ed_tpl.to_dict("records"))
            st.success("Site bank template saved.")
            st.rerun()


# ---------------------------------------------------------------------------
# HUB 3: CLOUD PRESET & CUSTOM REPORT BUILDER
# ---------------------------------------------------------------------------

def render_custom_reports(store: CloudStore):
    client_id, site_id, active_site, cycle, month_year, _ = render_cloud_context_bar(store, show_rules_editor=False)
    if not client_id:
        return

    tpls = store.list_report_templates(client_id)
    st.markdown("**1. Saved Cloud Preset & Custom Templates (Click to Run)**")
    with st.container(horizontal=True):
        for t in tpls:
            tag = "PRESET" if t["report_category"] == "PRESET" else "CUSTOM"
            if st.button(f"{tag}: {t['template_name']}", key=f"lc_rpt_tpl_{t['id']}"):
                st.session_state["lc_rpt_active"] = run_cloud_report(store, client_id, None if st.session_state.get("lc_rpt_scope") == "ALL SITES" else site_id, month_year, template_id=t["id"])

    with st.container(border=True):
        st.markdown("**2. Custom Report Parameters, Filters & Columns**")
        r1, r2, r3, r4 = st.columns([1.4, 1.0, 1.2, 1.4])
        ds_list = list(REPORT_DATASET_COLUMNS.keys())
        ds = r1.selectbox("Base Dataset", ds_list, key="lc_rpt_ds")
        scope = r2.selectbox("Site Scope", ["Active Site Only", "ALL SITES"], key="lc_rpt_scope")
        q_search = r3.text_input("Quick Search", placeholder="Any column text...", key="lc_rpt_q")
        rules_txt = r4.text_input("Rule Filters", placeholder="designation=WELDER, absent_days>=3", key="lc_rpt_rules")

        avail_cols = REPORT_DATASET_COLUMNS[ds]
        col_keys = [ck for ck, _ in avail_cols]
        col_lbls = {ck: cl for ck, cl in avail_cols}
        sel_cols = st.multiselect("Columns to Include", col_keys, default=col_keys[:12], format_func=lambda k: col_lbls[k], key=f"lc_rpt_cols_{ds}")

        with st.container(horizontal=True):
            if st.button("Run Custom Report", type="primary", icon=":material/play_arrow:"):
                flt = {"rules": parse_dynamic_rules_text(rules_txt)}
                if q_search.strip():
                    flt["search"] = q_search.strip()
                target_sid = None if scope == "ALL SITES" else site_id
                st.session_state["lc_rpt_active"] = run_cloud_report(store, client_id, target_sid, month_year, base_dataset=ds, filters=flt, selected_columns=sel_cols or col_keys)

            with st.popover("Save as Custom Cloud Template"):
                tpl_name = st.text_input("Template Name", placeholder="My Custom Audit Sheet", key="lc_new_tpl_name")
                if st.button("Save Template", type="primary", key="lc_save_tpl_btn") and tpl_name.strip():
                    flt = {"rules": parse_dynamic_rules_text(rules_txt)}
                    if q_search.strip():
                        flt["search"] = q_search.strip()
                    store.save_report_template({
                        "client_id": client_id,
                        "template_name": tpl_name.strip(),
                        "base_dataset": ds,
                        "filters_json": flt,
                        "selected_columns_json": sel_cols or col_keys,
                    })
                    st.success(f"Saved '{tpl_name.strip()}' to Supabase Cloud!")
                    st.rerun()

    res = st.session_state.get("lc_rpt_active")
    if res:
        st.subheader(f"{res['template_name']} ({res['row_count']} rows)")
        with st.container(horizontal=True):
            xlsx_b, xlsx_fn, xlsx_m = export_cloud_report_bytes(res, "XLSX")
            csv_b, csv_fn, csv_m = export_cloud_report_bytes(res, "CSV")
            st.download_button("Export Excel (.xlsx)", data=xlsx_b, file_name=xlsx_fn, mime=xlsx_m, type="primary")
            st.download_button("Export CSV", data=csv_b, file_name=csv_fn, mime=csv_m)
        disp_rows = [{c["label"]: r.get(c["key"], "") for c in res["columns"]} for r in res["rows"]]
        st.dataframe(disp_rows, width="stretch", hide_index=True, alt=res["template_name"])
