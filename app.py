import os
import csv
import io
import urllib.request
from datetime import datetime
import streamlit as st

from automation.config import (
    load_page_config,
    load_settings,
    load_master_registry,
    load_monthly_compliance,
    load_manpower_ops,
    save_manpower_ops,
    ROLE_DEFINITIONS,
    PERMISSION_LABELS,
    has_permission,
)
from automation.auth import check_authentication
from automation.utils.employee_master import load_employees, save_employees, sync_supabase_employees_to_local
from automation.utils.org_context import get_live_snapshot_cached, render_global_scope_bar
from automation.utils.supabase_client import call_smartoffice_admin, get_monthly_payroll_summary, get_supabase_client, upsert_employee_in_supabase
from automation.modules import (
    attendance_system,
    dashboard,
    director_cockpit,
    lifecycle_cloud,
    master_compliance,
    monthly_compliance,
    compliance_hub,
    admin_panel,
    salary_slip,
    appointment,
    increment,
    joining_offer,
    review_letter,
    experience,
    warning_templates,
)

# 1. Load Page Config, :root Brand Palette, Animations & Watermark
load_page_config()

# 2. Check Authentication (Includes Animation Video Transition)
if not check_authentication():
    st.stop()

st.markdown('<div class="fixed-bg-watermark"></div>', unsafe_allow_html=True)

# 3. Load Live Enterprise Settings & Operational Data
settings = load_settings()
reg = load_master_registry()
monthly_comp = load_monthly_compliance()
employees_dict = load_employees()

establishment_name = settings.get("establishment_name", "AAIKRUPA INFRATECH PVT. LTD.")
owner_name = settings.get("system_owner", "Tarun Swami (TS Global)")
director_name = settings.get("signatory_name", "Karman Gadhvi")
sites_list = settings.get("sites", [
    "M/S. MUNDRA PETROCHEM LIMITED (Mundra)",
    "ANIL Project Site",
    "Aaikrupa Registered Office (Mundra)",
    "Other Client Site",
])

current_user = st.session_state.get("username", "admin")
current_role = st.session_state.get("user_role", "super_admin")
current_display_name = st.session_state.get("user_display_name", "Tarun Swami")
current_role_title = st.session_state.get("user_role_title", "Super Administrator & MD")
allowed_sites_list = st.session_state.get("allowed_sites", ["ALL"])

role_info = ROLE_DEFINITIONS.get(current_role, ROLE_DEFINITIONS["super_admin"])
badge_color = role_info.get("badge_color", "#0072CE")

effective_sites = sites_list
if allowed_sites_list and "ALL" not in allowed_sites_list:
    effective_sites = [s for s in sites_list if s in allowed_sites_list] or sites_list

selected_site = effective_sites[0] if effective_sites else "M/S. MUNDRA PETROCHEM LIMITED (Mundra)"

sites_dict = reg.get("sites", {})
manpower_ops = load_manpower_ops(sites_dict)
site_ops_map = manpower_ops.get("sites", {})
sync_info = manpower_ops.get("smart_office_sync", {})

total_enrolled_all = sum(site_ops_map.get(sc, {}).get("enrolled_total", 0) for sc in sites_dict)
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

emp_records = list(employees_dict.values())
total_emp_records = len(emp_records)
total_emp_gross = sum(float(e.get("gross_salary", 0) or 0) for e in emp_records)
today_date = datetime.now().date()

# Overlay live Supabase counts into sidebar telemetry when signed in
live_snap = get_live_snapshot_cached(st.session_state.get("scope_month_year", "2026-12"))
if live_snap:
    sb_site_stats = live_snap.get("site_stats") or []
    total_workers = sum(b["active_total"] for b in sb_site_stats)
    total_cap = sum(b["labour_cap"] for b in sb_site_stats)
    cap_util_pct = round((total_workers / total_cap * 100), 1) if total_cap > 0 else 0
    sb_site_count = len(sb_site_stats)
else:
    sb_site_count = len(sites_dict)

# -----------------------------------------------------------------------------
# 4. SIDEBAR JUMP MENU — HIERARCHICAL NESTED NAVIGATION (PAGE BY PAGE)
# -----------------------------------------------------------------------------
NAV_GROUPS = {
    "Employee Lifecycle System": [
        ("View Master Employees", "View Master Employees"),
        ("Add Employee (FRM-01)", "Add Employee"),
        ("Attendance & Leave", "Attendance And Leave System"),
        ("Advance Payment", "Advance Payment Management"),
        ("Payroll & Clearance", "Payroll Manager"),
        ("Bank Batch File", "Bank Batch File System"),
    ],
    "HR Domain": [
        ("License & Site Hub", "License and Site Hub"),
        ("Statutory Registers", "Statutory Registers"),
        ("Salary Slip (Form XIX)", "Salary Slip"),
        ("Appointment Letter", "Appointment"),
        ("Employment Offer", "Employment Offer"),
        ("Performance Review", "Performance Review"),
        ("Salary Increment", "Salary Increment"),
        ("Experience & Relieving", "Experience Certificate"),
        ("Disciplinary Actions", "Disciplinary Actions"),
    ],
    "Controls & Rights": [
        ("Role Rights Matrix", "Role Rights Matrix"),
        ("Admin & User Management", "Admin & User Management"),
        ("Executive Director Cockpit", "Executive Director Cockpit"),
    ],
}

with st.sidebar:
    st.markdown("""
        <div style="display: flex; align-items: center; gap: 10px; padding: 4px 2px 12px 2px; border-bottom: 1px solid rgba(255, 255, 255, 0.08); margin-bottom: 6px;">
            <div style="width: 34px; height: 34px; background: var(--brand-blue); border-radius: 9px; display: flex; align-items: center; justify-content: center; font-size: 14px; color: #FFFFFF; font-weight: 800; flex-shrink: 0;">TS</div>
            <div>
                <h3 style="margin: 0; font-size: 15px; font-weight: 800; color: #FFFFFF; letter-spacing: -0.2px;">TS Global HRMS</h3>
                <p style="margin: 1px 0 0 0; font-size: 10.5px; color: #94A3B8;">Aaikrupa &bull; Group Portal</p>
            </div>
        </div>
    """, unsafe_allow_html=True)

    valid_targets = ["Dashboard", "Employee Lifecycle System", "HR Domain", "Customisation of Report", "Controls & Rights"]

    if "nav_selection" not in st.session_state or st.session_state.get("nav_selection") not in valid_targets:
        st.session_state["nav_selection"] = "Dashboard"

    # Query parameter deep-linking
    q_nav = st.query_params.get("nav")
    if q_nav:
        if q_nav in ["director", "cockpit", "board"] and has_permission("can_view_director_cockpit"):
            st.session_state["nav_selection"] = "Controls & Rights"
            st.session_state["active_module"] = "Executive Director Cockpit"
        elif q_nav in ["master", "license"]:
            st.session_state["nav_selection"] = "HR Domain"
            st.session_state["active_module"] = "License and Site Hub"
        elif q_nav in ["monthly", "month"]:
            st.session_state["nav_selection"] = "HR Domain"
            st.session_state["active_module"] = "Statutory Registers"
        elif q_nav in ["dashboard", "home"]:
            st.session_state["nav_selection"] = "Dashboard"
            st.session_state["active_module"] = None
        elif q_nav in ["admin", "settings"] and current_role == "super_admin":
            st.session_state["nav_selection"] = "Controls & Rights"
            st.session_state["active_module"] = "Admin & User Management"

    current_target = st.session_state["nav_selection"]
    current_mod = st.session_state.get("active_module")

    # Ensure grouped sections always open directly onto their active sub-page (no dead hub cards)
    if current_target in NAV_GROUPS:
        valid_group_mods = [m_key for _, m_key in NAV_GROUPS[current_target]]
        if not current_mod or current_mod not in valid_group_mods:
            current_mod = valid_group_mods[0]
            st.session_state["active_module"] = current_mod

    if st.button("🏠 Dashboard", key="nav_Dashboard", type="primary" if current_target == "Dashboard" else "secondary", width="stretch"):
        st.session_state["nav_selection"] = "Dashboard"
        st.session_state["active_module"] = None
        st.rerun()

    st.markdown("""
        <div style="font-size: 10px; text-transform: uppercase; font-weight: 700; letter-spacing: 0.9px; color: #64748B; margin: 8px 0 3px 4px;">
            Jump Menu
        </div>
    """, unsafe_allow_html=True)

    sidebar_sections = [
        ("👥 Employee Lifecycle", "Employee Lifecycle System"),
        ("🏛️ HR Domain & Letters", "HR Domain"),
        ("📊 Custom Reports", "Customisation of Report"),
        ("🔐 Controls & Rights", "Controls & Rights"),
    ]

    for lbl, tgt in sidebar_sections:
        has_subs = tgt in NAV_GROUPS
        is_grp_open = (current_target == tgt)
        arrow = (" ▾" if is_grp_open else " ▸") if has_subs else ""
        if st.button(f"{lbl}{arrow}", key=f"nav_grp_{tgt}", type="primary" if is_grp_open else "secondary", width="stretch"):
            st.session_state["nav_selection"] = tgt
            st.session_state["active_module"] = NAV_GROUPS[tgt][0][1] if has_subs else None
            st.rerun()

        if has_subs and is_grp_open:
            for sub_lbl, sub_key in NAV_GROUPS[tgt]:
                if sub_key == "Admin & User Management" and current_role != "super_admin":
                    continue
                if sub_key == "Executive Director Cockpit" and not has_permission("can_view_director_cockpit"):
                    continue
                is_sub_active = (current_mod == sub_key)
                if st.button(f"↳ {sub_lbl}", key=f"sub_{tgt}_{sub_key}", type="primary" if is_sub_active else "secondary", width="stretch"):
                    st.session_state["nav_selection"] = tgt
                    st.session_state["active_module"] = sub_key
                    st.rerun()

    st.markdown(f"""
        <div style="margin-top: 14px; background: #0F172A; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 10px; padding: 10px;">
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 11px;">
                <span style="color: #94A3B8;">Live Headcount</span>
                <span style="color: #38BDF8; font-weight: 700;">{total_workers} / {total_cap}</span>
            </div>
            <div style="height: 4px; background: #334155; border-radius: 3px; margin: 6px 0; overflow: hidden;">
                <div class="anim-bar-fill" style="height: 100%; width: {min(cap_util_pct, 100)}%; background: #38BDF8;"></div>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 10px; color: #64748B;">
                <span>{sb_site_count} Sites Active</span>
                <span>{approved_dossiers}/{total_dossiers} Approved</span>
            </div>
        </div>
    """, unsafe_allow_html=True)

    if st.button("🚪 Sign Out", key="nav_signout", width="stretch"):
        st.session_state.clear()
        st.query_params.clear()
        st.rerun()

# -----------------------------------------------------------------------------
# 5. UNIFIED SLIM ENTERPRISE TOP BAR
# -----------------------------------------------------------------------------
portal_section = st.session_state["nav_selection"]
active_module = st.session_state.get("active_module")
user_initials = "".join([part[0] for part in current_display_name.split()[:2]]).upper() or "TS"

header_title = active_module if active_module else ("Live Operations Dashboard" if portal_section == "Dashboard" else portal_section)
header_sub = (
    f"{portal_section} &rsaquo; {active_module}"
    if active_module
    else f"TS Global HRMS &rsaquo; {portal_section}"
)

# Coordinated Global Organization Scope Bar first, then slim top bar status reflects active scope
_hdr_ent = st.session_state.get("scope_entity", "ALL")
_hdr_wf = st.session_state.get("scope_workforce", "ALL")
_hdr_mon = st.session_state.get("scope_month_year", "2026-12")

st.markdown(f"""
    <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; padding-bottom: 10px; margin-bottom: 10px; border-bottom: 1px solid var(--border-light);">
        <div>
            <div style="font-size: 11.5px; color: var(--text-muted); margin-bottom: 2px;">{header_sub}</div>
            <div style="font-size: 18px; font-weight: 800; color: var(--text-dark); letter-spacing: -0.3px;">{header_title}</div>
        </div>
        <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
            <span style="padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 600; border: 1px solid var(--border-light); background: var(--bg-main); color: var(--text-muted);">
                {_hdr_ent} &bull; {_hdr_wf} &bull; {_hdr_mon}
            </span>
            <div style="display: flex; align-items: center; gap: 8px; padding: 4px 10px 4px 5px; border-radius: 999px; border: 1px solid var(--border-light); background: var(--bg-main);">
                <div style="width: 26px; height: 26px; border-radius: 50%; background: var(--brand-blue); color: #FFFFFF; display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 11px; flex-shrink: 0;">
                    {user_initials}
                </div>
                <span style="font-size: 12px; font-weight: 700; color: var(--text-dark);">{current_display_name}</span>
            </div>
        </div>
    </div>
""", unsafe_allow_html=True)

# Coordinated Global Organization Scope Bar (Entity -> Client -> Site -> Workforce -> Month)
global_scope = render_global_scope_bar(allowed_sites=allowed_sites_list)
if global_scope.get("site_id") != "ALL" and global_scope.get("scoped_sites"):
    _sc_obj = next((s for s in global_scope["scoped_sites"] if s["site_id"] == global_scope["site_id"]), None)
    if _sc_obj:
        selected_site = _sc_obj["site_name"]

# -----------------------------------------------------------------------------
# 6. MAIN ROUTER — DIRECT SIDEBAR PAGE ROUTING
# -----------------------------------------------------------------------------
if portal_section == "Dashboard":
    dashboard.render(selected_site)

elif portal_section == "Employee Lifecycle System":
    target_mod = active_module or "View Master Employees"
    if target_mod == "View Master Employees":
        cstore = lifecycle_cloud.get_cloud_store()
        if cstore:
            lifecycle_cloud.render_master_directory(cstore)

    elif target_mod == "Add Employee":
        cstore = lifecycle_cloud.get_cloud_store()
        if cstore:
            lifecycle_cloud.render_add_employee_wizard(cstore)

    elif target_mod == "Attendance And Leave System":
        attendance_system.render(selected_site)

    elif target_mod == "Advance Payment Management":
        cstore = lifecycle_cloud.get_cloud_store()
        if cstore:
            lifecycle_cloud.render_advances_ledger(cstore)

    elif target_mod == "Payroll Manager":
        cstore = lifecycle_cloud.get_cloud_store()
        if cstore:
            lifecycle_cloud.render_payroll_and_clearance(cstore)

    elif target_mod == "Bank Batch File System":
        cstore = lifecycle_cloud.get_cloud_store()
        if cstore:
            lifecycle_cloud.render_bank_batch(cstore)

elif portal_section == "HR Domain":
    target_mod = active_module or "License and Site Hub"
    if target_mod == "License and Site Hub":
        master_compliance.render()
    elif target_mod == "Statutory Registers":
        t_reg1, t_reg2 = st.tabs(["📄 Forms A–D & Form 18 Registers", "📊 Monthly Site Compliance Tracker"])
        with t_reg1:
            compliance_hub.render(selected_site)
        with t_reg2:
            monthly_compliance.render(selected_site)
    elif target_mod == "Salary Slip":
        salary_slip.render(selected_site)
    elif target_mod == "Appointment":
        appointment.render(selected_site)
    elif target_mod == "Employment Offer":
        joining_offer.render(selected_site)
    elif target_mod == "Performance Review":
        review_letter.render(selected_site)
    elif target_mod == "Salary Increment":
        increment.render(selected_site)
    elif target_mod == "Experience Certificate":
        experience.render(selected_site)
    elif target_mod == "Disciplinary Actions":
        warning_templates.render(selected_site)

elif portal_section == "Customisation of Report":
    cstore = lifecycle_cloud.get_cloud_store()
    if cstore:
        lifecycle_cloud.render_custom_reports(cstore)

elif portal_section == "Controls & Rights":
    target_mod = active_module or "Role Rights Matrix"
    if target_mod == "Role Rights Matrix":
        selected_role_key = st.selectbox(
            "Inspect Role Permissions",
            list(ROLE_DEFINITIONS.keys()),
            format_func=lambda k: f"{ROLE_DEFINITIONS[k]['title']} ({k})",
            key="ctrl_role_select",
        )
        role_cfg = ROLE_DEFINITIONS[selected_role_key]
        perms = role_cfg.get("permissions", {})
        perm_rows = "".join(
            f"<div class='info-row'><span class='info-label'>{PERMISSION_LABELS.get(pk, pk)}</span>"
            f"<span class='status-pill {'pill-green' if pv else 'pill-red'}'>{'ALLOWED' if pv else 'RESTRICTED'}</span></div>"
            for pk, pv in perms.items()
        )
        st.markdown(f"""
            <div class="modern-card">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 15.5px;">Role Rights Matrix</h4>
                    <span class="status-pill pill-blue">{role_cfg['title']}</span>
                </div>
                {perm_rows}
            </div>
        """, unsafe_allow_html=True)
    elif target_mod == "Admin & User Management":
        if current_role == "super_admin":
            admin_panel.render()
        else:
            st.error("⛔ Admin Control Panel sirf Super Administrator ke liye restricted hai.")
    elif target_mod == "Executive Director Cockpit":
        if has_permission("can_view_director_cockpit"):
            director_cockpit.render()
        else:
            st.error("⛔ Executive Director Cockpit ke liye aapke role ko permission nahi hai.")

st.markdown("---")
st.markdown(
    f"<p style='text-align: center; color: var(--text-muted); font-size: 12.5px;'>TS Global HRMS Terminal &bull; Enterprise HRMS &copy; 2026 | Suite Owner: <b>{owner_name}</b> | Client: <b>{establishment_name}</b> (Director: <b>{director_name}</b>)</p>",
    unsafe_allow_html=True,
)
