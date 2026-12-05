from datetime import datetime
import streamlit as st
from automation.config import (
    load_master_registry,
    load_monthly_compliance,
    load_manpower_ops,
)
from automation.utils.employee_master import load_employees
from automation.utils.supabase_client import get_supabase_client


def render(selected_site=None):
    """Renders the live operational Home Dashboard with site-wise manpower & Smart Office sync telemetry."""
    reg = load_master_registry()
    monthly_comp = load_monthly_compliance()
    employees_dict = load_employees()

    sites_dict = reg.get("sites", {})
    manpower_ops = load_manpower_ops(sites_dict)
    site_ops_map = manpower_ops.get("sites", {})
    manpower_events = manpower_ops.get("events", [])
    sync_info = dict(manpower_ops.get("smart_office_sync", {}))

    # Overlay live Supabase Smart Office telemetry if authenticated
    try:
        sb_client, sb_mode, _, _ = get_supabase_client()
        if sb_mode != "unauthenticated":
            last_logs = sb_client.table("sync_logs").select("*").order("started_at", desc=True).limit(1).execute().data or []
            if last_logs:
                ls = last_logs[0]
                sync_info["api_state"] = "SYNCED" if ls.get("status") == "SUCCESS" else ("ERROR" if ls.get("status") == "FAILED" else "PENDING SETUP")
                sync_info["sql_server"] = "Supabase (ykrminwwcxpijgdiookw)"
                sync_info["last_api_sync"] = ls.get("completed_at") or ls.get("started_at") or sync_info.get("last_api_sync")
                sync_info["last_sql_update"] = sync_info["last_api_sync"]
                sync_info["last_punch_count"] = int(ls.get("records_fetched") or 0)
    except Exception:
        pass

    total_enrolled_all = sum(site_ops_map.get(sc, {}).get("enrolled_total", 0) for sc in sites_dict)
    total_transfer_in_all = sum(site_ops_map.get(sc, {}).get("transfer_in", 0) for sc in sites_dict)
    total_transfer_out_all = sum(site_ops_map.get(sc, {}).get("transfer_out", 0) for sc in sites_dict)
    total_workers = sum(
        site_ops_map.get(sc, {}).get("active_payroll", s.get("active_headcount", 0))
        for sc, s in sites_dict.items()
    )
    total_present_today = sum(site_ops_map.get(sc, {}).get("today_present", 0) for sc in sites_dict)
    total_mandays_all = sum(site_ops_map.get(sc, {}).get("total_mandays", 0) for sc in sites_dict)
    total_cap = sum(s.get("labour_cap", 0) for s in sites_dict.values())
    cap_util_pct = round((total_workers / total_cap * 100), 1) if total_cap > 0 else 0
    present_pct = round((total_present_today / total_workers * 100), 1) if total_workers > 0 else 0

    sorted_months = sorted(monthly_comp.keys(), reverse=True)
    latest_month = sorted_months[0] if sorted_months else "N/A"
    latest_month_data = monthly_comp.get(latest_month, {})
    total_wages_paid = sum((s.get("wages_disbursement", {}) or {}).get("amount", 0) for s in latest_month_data.values())
    approved_dossiers = sum(1 for s in latest_month_data.values() if s.get("dossier_status") == "approved")
    total_dossiers = len(latest_month_data)

    # Smart Office API & SQL Sync Status Banner
    api_state = sync_info.get("api_state", "PENDING SETUP")
    if api_state == "SYNCED":
        api_pill_cls, beacon_cls = "pill-green", "beacon-green"
    elif api_state == "ERROR":
        api_pill_cls, beacon_cls = "pill-red", "beacon-red"
    else:
        api_pill_cls, beacon_cls = "pill-amber", "beacon-amber"

    last_api_str = sync_info.get("last_api_sync") or "Not Synced Yet"
    last_sql_str = sync_info.get("last_sql_update") or "Not Updated Yet"
    sql_srv_str = sync_info.get("sql_server") or "SmartOffice SQL"
    punch_cnt = sync_info.get("last_punch_count", 0)
    unmapped_cnt = sync_info.get("unmapped_punches", 0)

    so_c1, so_c2 = st.columns([4.4, 1], gap="small")
    with so_c1:
        st.markdown(f"""
            <div class="modern-card" style="padding: 12px 18px; margin-bottom: 14px; border-left: 4px solid var(--brand-sky); display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px;">
                <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                    <span class="live-beacon {beacon_cls}"></span>
                    <span style="font-size: 13px; font-weight: 800; color: var(--text-dark);">Smart Office Biometric API</span>
                    <span class="status-pill {api_pill_cls}">{api_state}</span>
                </div>
                <div style="display: flex; align-items: center; gap: 18px; flex-wrap: wrap; font-size: 12px; color: var(--text-muted);">
                    <span>Last API Sync: <b style="color: var(--text-dark);">{last_api_str}</b></span>
                    <span>Last SQL Update ({sql_srv_str}): <b style="color: var(--text-dark);">{last_sql_str}</b></span>
                    <span>Punches: <b style="color: var(--brand-blue-dark);">{punch_cnt:,}</b> (Unmapped: <b>{unmapped_cnt}</b>)</span>
                </div>
            </div>
        """, unsafe_allow_html=True)
    with so_c2:
        if st.button("🔌 API & SQL Setup", key="dash_open_sync", use_container_width=True):
            st.session_state["nav_selection"] = "Employee Lifecycle System"
            st.session_state["active_module"] = "Attendance And Leave System"
            st.rerun()

    # Row 1: 4 Dynamic Manpower & Operational KPI Cards
    st.markdown(f"""
    <div class="kpi-grid">
        <div class="modern-card" style="padding: 18px; border-top: 3px solid var(--brand-blue); display: flex; flex-direction: column; justify-content: space-between; min-height: 124px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--text-muted); font-weight: 700;">TOTAL ENROLLED &amp; TRANSFERS</span>
            <div style="font-size: 28px; font-weight: 800; color: var(--text-dark); line-height: 1.2; margin: 6px 0;">{total_enrolled_all:,} <span style="font-size: 13px; font-weight: 600; color: var(--brand-blue);">Staff/Workers</span></div>
            <div style="font-size: 11.5px; font-weight: 600; color: var(--text-muted);">Site Transfers: <span style="color: #15803D;">+{total_transfer_in_all} In</span> &bull; <span style="color: var(--brand-orange-hover);">-{total_transfer_out_all} Out</span></div>
        </div>
        <div class="modern-card" style="padding: 18px; border-top: 3px solid var(--brand-sky); display: flex; flex-direction: column; justify-content: space-between; min-height: 124px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--text-muted); font-weight: 700;">ACTIVE FOR PAYROLL / CAP</span>
            <div style="font-size: 28px; font-weight: 800; color: var(--text-dark); line-height: 1.2; margin: 6px 0;">{total_workers:,} <span style="font-size: 14px; font-weight: 600; color: var(--text-muted);">/ {total_cap:,}</span></div>
            <div style="font-size: 11.5px; font-weight: 600; color: var(--brand-blue);">{cap_util_pct}% Cap Utilized &bull; {len(sites_dict)} Sites</div>
        </div>
        <div class="modern-card" style="padding: 18px; border-top: 3px solid #10B981; display: flex; flex-direction: column; justify-content: space-between; min-height: 124px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--text-muted); font-weight: 700;">TODAY PRESENT (LIVE)</span>
            <div style="font-size: 28px; font-weight: 800; color: #15803D; line-height: 1.2; margin: 6px 0;">{total_present_today:,} <span style="font-size: 14px; font-weight: 600; color: var(--text-muted);">/ {total_workers:,}</span></div>
            <div style="font-size: 11.5px; font-weight: 600; color: #15803D;">{present_pct}% Active Manpower Present Today</div>
        </div>
        <div class="modern-card" style="padding: 18px; border-top: 3px solid var(--brand-orange); display: flex; flex-direction: column; justify-content: space-between; min-height: 124px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; color: var(--text-muted); font-weight: 700;">TOTAL MANDAYS (TILL DATE)</span>
            <div style="font-size: 28px; font-weight: 800; color: var(--text-dark); line-height: 1.2; margin: 6px 0;">{total_mandays_all:,}</div>
            <div style="font-size: 11.5px; font-weight: 600; color: var(--brand-orange-hover);">Wages ({latest_month}): ₹{total_wages_paid / 100000:.2f}L</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # Row 2: Site-Wise Live Manpower Matrix (Site Code Only)
    table_rows_html = ""
    for scode, sinfo in sites_dict.items():
        sop = site_ops_map.get(scode, {})
        enrolled = sop.get("enrolled_total", 0)
        t_in = sop.get("transfer_in", 0)
        t_out = sop.get("transfer_out", 0)
        active_pay = sop.get("active_payroll", sinfo.get("active_headcount", 0))
        cap = sinfo.get("labour_cap", 0) or 1
        pres = sop.get("today_present", 0)
        pres_rate = round((pres / active_pay * 100), 1) if active_pay > 0 else 0
        mandays = sop.get("total_mandays", 0)
        cap_pct = round((active_pay / cap * 100), 1)
        pres_cls = "pill-green" if pres_rate >= 90 else "pill-amber"

        table_rows_html += (
            f"<tr style='border-bottom: 1px solid var(--border-light);'>"
            f"<td style='padding: 11px 12px;'>"
            f"<div style='font-weight: 800; color: var(--brand-blue-dark); font-size: 13px;'>{scode}</div>"
            f"<div style='font-size: 11px; color: var(--text-muted);'>{sinfo.get('entity_id', '')} &bull; Cap {cap} ({cap_pct}%)</div>"
            f"</td>"
            f"<td style='padding: 11px 10px; text-align: right; font-weight: 700; color: var(--text-dark);'>{enrolled:,}</td>"
            f"<td style='padding: 11px 10px; text-align: center; white-space: nowrap;'>"
            f"<span class='status-pill pill-green' style='font-size: 10.5px; padding: 2px 7px;'>+{t_in} In</span> "
            f"<span class='status-pill pill-amber' style='font-size: 10.5px; padding: 2px 7px;'>-{t_out} Out</span>"
            f"</td>"
            f"<td style='padding: 11px 10px; text-align: right; font-weight: 800; color: var(--brand-blue-dark); font-size: 13.5px;'>{active_pay:,}</td>"
            f"<td style='padding: 11px 10px; text-align: right; white-space: nowrap;'>"
            f"<span style='font-weight: 700; color: #15803D;'>{pres:,}</span> "
            f"<span class='status-pill {pres_cls}' style='font-size: 10px; padding: 2px 7px;'>{pres_rate}%</span>"
            f"</td>"
            f"<td style='padding: 11px 12px; text-align: right; font-weight: 800; color: var(--text-dark);'>{mandays:,}</td>"
            f"</tr>"
        )

    st.markdown(f"""
        <div class="modern-card" style="padding: 18px 20px; margin-bottom: 16px;">
            <div style="display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 12px;">
                <div>
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 15.5px;">Site-Wise Live Manpower, Transfers, Attendance &amp; Mandays</h4>
                    <div style="font-size: 12px; color: var(--text-muted); margin-top: 2px;">Updated dynamically from enrollments, site-to-site transfers &amp; daily site muster</div>
                </div>
                <span class="status-pill pill-blue">{len(sites_dict)} Sites &bull; {approved_dossiers}/{total_dossiers} Dossiers Approved ({latest_month})</span>
            </div>
            <div style="overflow-x: auto;">
                <table class="manpower-table" style="width: 100%; border-collapse: collapse; font-size: 13px;">
                    <thead>
                        <tr style="background: var(--bg-light); border-top: 1px solid var(--border-light); border-bottom: 1.5px solid var(--border-light); color: var(--text-muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px;">
                            <th style="padding: 10px 12px; text-align: left;">Site Code &amp; Entity</th>
                            <th style="padding: 10px 10px; text-align: right;">Total Enrolled</th>
                            <th style="padding: 10px 10px; text-align: center;">Site Transfers</th>
                            <th style="padding: 10px 10px; text-align: right;">Active (Payroll)</th>
                            <th style="padding: 10px 10px; text-align: right;">Today Present</th>
                            <th style="padding: 10px 12px; text-align: right;">Total Mandays</th>
                        </tr>
                    </thead>
                    <tbody>
                        {table_rows_html}
                        <tr style="background: var(--bg-light); border-top: 2px solid var(--brand-blue); font-weight: 800; color: var(--text-dark);">
                            <td style="padding: 11px 12px;">TOTAL ACROSS ALL SITES ({len(sites_dict)})</td>
                            <td style="padding: 11px 10px; text-align: right;">{total_enrolled_all:,}</td>
                            <td style="padding: 11px 10px; text-align: center;">+{total_transfer_in_all} In / -{total_transfer_out_all} Out</td>
                            <td style="padding: 11px 10px; text-align: right; color: var(--brand-blue-dark);">{total_workers:,}</td>
                            <td style="padding: 11px 10px; text-align: right; color: #15803D;">{total_present_today:,} ({present_pct}%)</td>
                            <td style="padding: 11px 12px; text-align: right; color: var(--brand-orange-hover);">{total_mandays_all:,}</td>
                        </tr>
                    </tbody>
                </table>
            </div>
        </div>
    """, unsafe_allow_html=True)

    # Row 3: Live License & Policy Alerts + Recent Operational & Compliance Changes
    today_date = datetime.now().date()
    expiry_alerts = []
    for scode, sinfo in sites_dict.items():
        for field, label in [("clra_valid_till", "CLRA License"), ("wc_valid_till", "WC Policy")]:
            raw_dt = sinfo.get(field, "")
            if raw_dt:
                try:
                    dt_val = datetime.strptime(raw_dt, "%Y-%m-%d").date()
                    days_left = (dt_val - today_date).days
                    if days_left <= 45:
                        expiry_alerts.append({
                            "site_code": scode,
                            "item": label,
                            "days_left": days_left,
                        })
                except ValueError:
                    pass
    expiry_alerts.sort(key=lambda x: x["days_left"])

    recent_events = []
    for scode, comp in latest_month_data.items():
        w = comp.get("wages_disbursement", {}) or {}
        if w.get("date"):
            recent_events.append((w["date"], "💸", f"Wages Disbursed — {scode}", f"₹{w.get('amount', 0):,.0f} ({w.get('bank_ref', '')})"))
        pf = comp.get("pf_ecr", {}) or {}
        if pf.get("date"):
            recent_events.append((pf["date"], "🏛️", f"PF ECR Filed — {scode}", f"₹{pf.get('amount', 0):,.0f} (TRRN {pf.get('trrn', '')})"))
        sub_dt = comp.get("submitted_to_client")
        if sub_dt:
            recent_events.append((sub_dt, "📁", f"Dossier Submitted — {scode}", comp.get("client_approval_status", comp.get("dossier_status", ""))))

    for emp in employees_dict.values():
        for warn in emp.get("warnings", []):
            if warn.get("date"):
                recent_events.append((warn["date"], "⚠️", f"Disciplinary Notice — {emp.get('name', '')}", f"{warn.get('violation_type', '')} ({warn.get('ref_no', '')})"))
        for appr in emp.get("appraisals", []):
            if appr.get("date"):
                recent_events.append((appr["date"], "⭐", f"Performance Appraisal — {emp.get('name', '')}", appr.get("summary", "Updated")))

    for ev in manpower_events:
        recent_events.append((ev.get("date", ""), ev.get("icon", "🔄"), ev.get("title", ""), ev.get("detail", "")))

    recent_events.sort(key=lambda x: x[0], reverse=True)

    d_col1, d_col2 = st.columns([1, 1.2], gap="medium")

    with d_col1:
        alerts_html = ""
        if expiry_alerts:
            for al in expiry_alerts[:5]:
                days = al["days_left"]
                badge_cls = "pill-red" if days < 0 else "pill-amber"
                badge_txt = f"EXPIRED ({abs(days)}d ago)" if days < 0 else f"{days}d LEFT"
                alerts_html += (
                    f"<div class='info-row'>"
                    f"<span class='info-label' style='white-space: normal;'><b>{al['item']}</b> &bull; {al['site_code']}</span>"
                    f"<span class='status-pill {badge_cls}'>{badge_txt}</span>"
                    f"</div>"
                )
        else:
            alerts_html = "<div class='info-row'><span class='info-label'>All CLRA licenses &amp; WC policies valid &gt;45 days</span><span class='status-pill pill-green'>CLEAR</span></div>"

        st.markdown(f"""
            <div class="modern-card" style="height: 100%;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
                    <h4 style="margin: 0; color: var(--brand-orange-hover); font-size: 15px;">Live License &amp; Policy Alerts</h4>
                    <span class="status-pill pill-amber">As of {today_date.strftime('%d %b %Y')}</span>
                </div>
                {alerts_html}
            </div>
        """, unsafe_allow_html=True)

    with d_col2:
        feed_html = ""
        for dt_str, icon, title, detail in recent_events[:6]:
            feed_html += (
                f"<div class='task-row' style='margin-bottom: 7px;'>"
                f"<div class='task-row-left'><span>{icon}</span>"
                f"<span class='task-text'><b>{title}</b> &mdash; <span style='color: var(--text-muted);'>{detail}</span></span></div>"
                f"<span class='task-time'>{dt_str}</span>"
                f"</div>"
            )
        if not feed_html:
            feed_html = "<p style='color: var(--text-muted); font-size: 13px; margin: 0;'>No recent activity logged yet.</p>"

        st.markdown(f"""
            <div class="modern-card" style="height: 100%;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 15px;">Recent Operational &amp; Compliance Changes</h4>
                    <span class="status-pill pill-green">Live Feed &bull; {len(recent_events)} Events</span>
                </div>
                {feed_html}
            </div>
        """, unsafe_allow_html=True)
