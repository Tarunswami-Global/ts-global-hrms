"""
Live Operations Dashboard powered by Supabase Cloud Enterprise Snapshot
(Entity -> Client -> Site -> Manpower vs Staff -> SmartOffice Biometric & Payroll).
"""

from datetime import datetime
import pandas as pd
import streamlit as st

from automation.config import load_master_registry
from automation.utils.org_context import drill_into_site, get_global_scope, get_live_snapshot_cached


def render(selected_site=None):
    scope = get_global_scope()
    snap = get_live_snapshot_cached(scope["month_year"])

    if not snap:
        st.info(
            "Connect Supabase HR/Admin account inside Employee Lifecycle or Attendance to load live multi-site telemetry.",
            icon=":material/cloud_sync:",
        )
        from automation.modules.attendance_system import _render_supabase_auth_box

        _render_supabase_auth_box()
        return

    ent_f = scope["entity_code"]
    cid_f = scope["client_id"]
    sid_f = scope["site_id"]
    wf_f = scope["workforce"]
    month_year = scope["month_year"]

    # Filter site stats & employees according to Global Scope
    site_stats = [
        b for b in snap["site_stats"]
        if (ent_f == "ALL" or b["entity_code"] == ent_f)
        and (cid_f == "ALL" or b["client_id"] == cid_f)
        and (sid_f == "ALL" or b["site_id"] == sid_f)
    ]
    scoped_emps = [
        e for e in snap["employees"]
        if (ent_f == "ALL" or e.get("entity_code") == ent_f)
        and (cid_f == "ALL" or e.get("client_id") == cid_f)
        and (sid_f == "ALL" or e.get("site_id") == sid_f)
        and (wf_f == "ALL" or e.get("manpower_type") == wf_f)
    ]

    active_emps = [e for e in scoped_emps if (e.get("lifecycle_status") or "ACTIVE").upper() == "ACTIVE"]
    total_active = len(active_emps)
    staff_cnt = sum(1 for e in active_emps if e.get("manpower_type") == "STAFF")
    manpower_cnt = total_active - staff_cnt
    total_cap = sum(b["labour_cap"] for b in site_stats)
    cap_pct = round((total_active / total_cap * 100), 1) if total_cap > 0 else 0.0

    present_today = sum(b["present_today"] for b in site_stats)
    mandays_month = round(sum(b["mandays_month"] for b in site_stats), 1)
    ot_hrs = round(sum(b["ot_hrs_month"] for b in site_stats), 1)
    cleared_net = sum(b["cleared_payroll_net"] for b in site_stats)
    gross_monthly = sum(float(e.get("gross_salary") or 0.0) for e in active_emps)

    bank_missing = sum(1 for e in active_emps if not (e.get("account_no") and e.get("ifsc_code")))
    l3_pending = sum(1 for e in active_emps if e.get("l3_approval_status") != "APPROVED")
    docs_overdue = sum(1 for e in active_emps if e.get("provisional_overdue"))

    # SmartOffice Telemetry Strip
    sync_logs = snap.get("sync_logs") or []
    latest_sync = sync_logs[0] if sync_logs else None
    with st.container(border=True):
        s_left, s_mid, s_btn = st.columns([1.8, 2.2, 1.0], vertical_alignment="center")
        with s_left:
            st.markdown("**SmartOffice Biometric Cloud Sync**")
            if latest_sync:
                st.caption(f"Status: `{latest_sync.get('status', 'OK')}` • Last run: `{str(latest_sync.get('completed_at') or latest_sync.get('started_at') or '')[:16]}`")
            else:
                st.caption("Connected to Supabase `ykrminwwcxpijgdiookw`")
        with s_mid:
            st.caption(
                f"Active Scope: **{len(site_stats)} Site(s)** • Workforce: **{wf_f}** • Cycle: **{month_year}** • "
                f"Punches Fetched: **{latest_sync.get('records_fetched', 0) if latest_sync else 0}**"
            )
        with s_btn:
            if st.button("Attendance & Sync", key="dash_go_att", width="stretch", icon=":material/sync:"):
                st.session_state["nav_selection"] = "Employee Lifecycle System"
                st.session_state["active_module"] = "Attendance And Leave System"
                st.rerun()

    # Row 1: 4 Live Multi-Site & Manpower/Staff KPI Cards
    k1, k2, k3, k4 = st.columns(4)
    k1.metric(
        "Active workforce",
        f"{total_active:,} / {total_cap:,}",
        delta=f"{cap_pct}% CLRA cap",
        border=True,
        height="stretch",
    )
    k2.metric(
        "Manpower vs Staff",
        f"{manpower_cnt} MP • {staff_cnt} Staff",
        delta=f"Monthly Gross ₹{gross_monthly / 100000:.2f}L",
        border=True,
        height="stretch",
    )
    k3.metric(
        f"Present ({snap['today_str']}) & Mandays",
        f"{present_today:,} Today",
        delta=f"{mandays_month:,.1f} Mandays • {ot_hrs:.1f}h OT",
        border=True,
        height="stretch",
    )
    k4.metric(
        f"Compliance & Payroll ({month_year})",
        f"₹{cleared_net / 100000:.2f}L Net",
        delta=f"Bank Miss: {bank_missing} • L3 Pend: {l3_pending} • Docs Overdue: {docs_overdue}",
        border=True,
        height="stretch",
    )

    # Row 2: Live Entity -> Client -> Site Matrix Table with Drill-Down
    st.markdown("#### Live Entity, Client & Site Operations Matrix")
    matrix_rows = [
        {
            "Entity": b["entity_code"],
            "Client": b["client_code"],
            "Site Code": b["site_code"],
            "Site Name": b["site_name"],
            "PO / Work Order": b["po_no"],
            "Manpower": b["manpower_active"],
            "Staff": b["staff_active"],
            "Active / Cap": f"{b['active_total']} / {b['labour_cap']} ({b['cap_pct']}%)",
            "Present Today": b["present_today"],
            "Mandays": b["mandays_month"],
            "OT (hrs)": b["ot_hrs_month"],
            "Payroll Status": b["payroll_status"],
            "Cleared Net (INR)": b["cleared_payroll_net"],
            "L3 / Bank / Overdue": f"{b['l3_pending']} / {b['bank_missing']} / {b['docs_overdue']}",
        }
        for b in site_stats
    ]
    sel = st.dataframe(
        pd.DataFrame(matrix_rows),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="dash_site_matrix_df",
        alt="Live Multi-Site Operations Matrix",
    )

    # 1-Click Drill-Down Controls for Chosen Site Row
    chosen_site = None
    sel_rows = sel.selection.rows if sel and getattr(sel, "selection", None) else []
    if sel_rows and sel_rows[0] < len(site_stats):
        chosen_site = site_stats[sel_rows[0]]
    elif len(site_stats) == 1:
        chosen_site = site_stats[0]

    if chosen_site:
        with st.container(horizontal=True, border=True):
            st.markdown(f"**Selected Site:** `{chosen_site['site_code']}` ({chosen_site['entity_code']} • {chosen_site['client_name']})")
            if st.button("Open Site Roster & FRM-01", type="primary", key="dash_dd_roster"):
                drill_into_site(
                    entity_code=chosen_site["entity_code"],
                    client_id=chosen_site["client_id"],
                    site_id=chosen_site["site_id"],
                    nav_section="Employee Lifecycle System",
                    active_module="View Master Employees",
                )
            if st.button("+ Enroll at Site", key="dash_dd_add"):
                drill_into_site(
                    entity_code=chosen_site["entity_code"],
                    client_id=chosen_site["client_id"],
                    site_id=chosen_site["site_id"],
                    nav_section="Employee Lifecycle System",
                    active_module="Add Employee",
                )
            if st.button("Open Site Payroll", key="dash_dd_pay"):
                drill_into_site(
                    entity_code=chosen_site["entity_code"],
                    client_id=chosen_site["client_id"],
                    site_id=chosen_site["site_id"],
                    nav_section="Employee Lifecycle System",
                    active_module="Payroll Manager",
                )

    # Row 3: License / CLRA Alerts + Recent Cloud Lifecycle Events
    col_l, col_r = st.columns(2)
    with col_l:
        with st.container(border=True):
            st.markdown("**CLRA / License & Compliance Alerts**")
            reg = load_master_registry()
            today_d = datetime.now().date()
            alerts = []
            for sc, sinfo in (reg.get("sites") or {}).items():
                for fld, lbl in [("clra_valid_till", "CLRA License"), ("wc_valid_till", "WC Policy")]:
                    raw = sinfo.get(fld)
                    if raw:
                        try:
                            days_left = (datetime.strptime(raw, "%Y-%m-%d").date() - today_d).days
                            if days_left <= 60:
                                alerts.append({"Site": sc, "Policy/License": lbl, "Valid Till": raw, "Days Left": days_left})
                        except ValueError:
                            pass
            for b in site_stats:
                if b["cap_pct"] >= 90:
                    alerts.append({"Site": b["site_code"], "Policy/License": "CLRA Capacity Alert", "Valid Till": f"{b['active_total']}/{b['labour_cap']}", "Days Left": 0})
            if alerts:
                st.dataframe(alerts, width="stretch", hide_index=True, alt="License and Capacity Alerts")
            else:
                st.success("All licenses & CLRA site capacities within healthy bounds.")

    with col_r:
        with st.container(border=True):
            st.markdown("**Recent Live Cloud Lifecycle Activity**")
            ev_rows = [
                {
                    "Date": str(ev.get("effective_date") or "")[:10],
                    "Event": ev.get("event_type", ""),
                    "Remarks": ev.get("remarks") or "",
                }
                for ev in (snap.get("events") or [])[:8]
            ]
            if ev_rows:
                st.dataframe(ev_rows, width="stretch", hide_index=True, alt="Recent Lifecycle Events")
            else:
                st.caption("No recent lifecycle events logged.")
