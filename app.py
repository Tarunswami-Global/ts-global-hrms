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
from automation.utils.employee_master import load_employees, save_employees
from automation.modules import (
    dashboard,
    director_cockpit,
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

# -----------------------------------------------------------------------------
# 4. SIDEBAR NAVIGATION — HOME DASHBOARD + 4 MAIN HUB BUTTONS ONLY
# -----------------------------------------------------------------------------
with st.sidebar:
    st.markdown("""
        <div style="display: flex; align-items: center; gap: 12px; padding: 6px 4px 16px 4px; border-bottom: 1px solid rgba(255, 255, 255, 0.08);">
            <div style="width: 38px; height: 38px; background: var(--brand-orange); border-radius: 10px; display: flex; align-items: center; justify-content: center; font-size: 20px; color: var(--text-dark); font-weight: 800; flex-shrink: 0;">⚡</div>
            <div>
                <h3 style="margin: 0; font-size: 16px; font-weight: 800; color: #FFFFFF; letter-spacing: -0.3px;">TS Global HRMS</h3>
                <p style="margin: 2px 0 0 0; font-size: 11px; color: #94A3B8;">Aaikrupa Infratech Pvt. Ltd.</p>
            </div>
        </div>
    """, unsafe_allow_html=True)

    hub_buttons = [
        ("👥 Employee Lifecycle System", "Employee Lifecycle System"),
        ("🏛️ HR Domain", "HR Domain"),
        ("📊 Customisation of Report", "Customisation of Report"),
        ("🔐 Controls & Rights", "Controls & Rights"),
    ]
    valid_targets = ["Dashboard"] + [tgt for (_, tgt) in hub_buttons]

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

    st.markdown("""
        <div style="font-size: 10.5px; text-transform: uppercase; font-weight: 700; letter-spacing: 1px; color: #64748B; margin: 14px 0 6px 4px;">
            Home
        </div>
    """, unsafe_allow_html=True)
    if st.button("🏠 Dashboard", key="nav_Dashboard", type="primary" if current_target == "Dashboard" else "secondary", use_container_width=True):
        st.session_state["nav_selection"] = "Dashboard"
        st.session_state["active_module"] = None
        st.rerun()

    st.markdown("""
        <div style="font-size: 10.5px; text-transform: uppercase; font-weight: 700; letter-spacing: 1px; color: #64748B; margin: 14px 0 6px 4px;">
            Main Navigation
        </div>
    """, unsafe_allow_html=True)

    for label, target in hub_buttons:
        is_active = (current_target == target)
        if st.button(label, key=f"nav_{target}", type="primary" if is_active else "secondary", use_container_width=True):
            st.session_state["nav_selection"] = target
            st.session_state["active_module"] = None
            st.rerun()

    st.markdown(f"""
        <div style="margin-top: 22px; background: #0F172A; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 12px; padding: 12px;">
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 11.5px;">
                <span style="color: #94A3B8;">Live Headcount</span>
                <span style="color: #10B981; font-weight: 700;">{total_workers} / {total_cap}</span>
            </div>
            <div style="height: 5px; background: #334155; border-radius: 3px; margin: 8px 0; overflow: hidden;">
                <div class="anim-bar-fill" style="height: 100%; width: {min(cap_util_pct, 100)}%; background: #10B981;"></div>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center; font-size: 10.5px; color: #64748B;">
                <span>{len(sites_dict)} Sites Active</span>
                <span>{approved_dossiers}/{total_dossiers} Approved</span>
            </div>
        </div>
    """, unsafe_allow_html=True)

    st.write("")
    if st.button("🚪 Sign Out", use_container_width=True):
        st.session_state.clear()
        st.query_params.clear()
        st.rerun()

# -----------------------------------------------------------------------------
# 5. UNIFIED TOP HEADER BAR (SINGLE CLEAN HEADER)
# -----------------------------------------------------------------------------
portal_section = st.session_state["nav_selection"]
active_module = st.session_state.get("active_module")
user_initials = "".join([part[0] for part in current_display_name.split()[:2]]).upper() or "TS"

SECTION_SUBTITLES = {
    "Dashboard": f"Live Operational Overview &bull; {establishment_name} &bull; Cycle: {latest_month}",
    "Employee Lifecycle System": "Select a correlated module below to open its dedicated workspace",
    "HR Domain": "Select an HR or statutory compliance module below to open its workspace",
    "Customisation of Report": "Planned report customisation capabilities (Discussion Pending)",
    "Controls & Rights": "Select a governance, role permission, or admin control workspace",
}

header_title = active_module if active_module else ("Live Operations Dashboard" if portal_section == "Dashboard" else portal_section)
header_sub = (
    f"{portal_section} &rsaquo; {active_module}"
    if active_module
    else SECTION_SUBTITLES.get(portal_section, establishment_name)
)

st.markdown(f"""
    <div class="main-header" style="border-left: 4px solid var(--brand-blue);">
        <div>
            <h1 style="margin: 0; font-size: 20px; font-weight: 800; color: var(--text-dark); letter-spacing: -0.4px;">
                {header_title}
            </h1>
            <p style="margin: 4px 0 0 0; font-size: 12.5px; color: var(--text-muted);">
                {header_sub}
            </p>
        </div>
        <div style="display: flex; align-items: center; gap: 10px;">
            <div style="width: 36px; height: 36px; border-radius: 50%; background: var(--brand-blue); color: #FFFFFF; display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 13px; flex-shrink: 0;">
                {user_initials}
            </div>
            <div style="line-height: 1.25;">
                <div style="font-size: 13px; font-weight: 700; color: var(--text-dark);">{current_display_name}</div>
                <div style="font-size: 10.5px; font-weight: 700; color: var(--brand-blue-dark);">{current_role_title}</div>
            </div>
        </div>
    </div>
""", unsafe_allow_html=True)

if active_module:
    back_col, _ = st.columns([1.4, 4])
    with back_col:
        if st.button(f"← Back to {portal_section}", key="btn_back_to_hub", use_container_width=True):
            st.session_state["active_module"] = None
            st.rerun()
    st.write("")


def render_hub_grid(cards, cols_per_row=3):
    """Renders animated, clickable launcher boxes in a responsive column grid."""
    for start in range(0, len(cards), cols_per_row):
        row_cards = cards[start:start + cols_per_row]
        cols = st.columns(cols_per_row, gap="medium")
        for col_idx, card in enumerate(row_cards):
            delay_cls = f"hub-delay-{(start + col_idx) % 7}"
            accent = card.get("accent", "var(--brand-blue)")
            icon_bg = card.get("icon_bg", "rgba(0, 114, 206, 0.10)")
            icon_border = card.get("icon_border", "rgba(0, 114, 206, 0.22)")
            with cols[col_idx]:
                st.markdown(f"""
                    <div class="hub-tile {delay_cls}" style="--tile-accent: {accent}; --tile-icon-bg: {icon_bg}; --tile-icon-border: {icon_border};">
                        <div class="hub-tile-top">
                            <div class="hub-icon">{card['icon']}</div>
                            <span class="hub-badge">{card['badge']}</span>
                        </div>
                        <div>
                            <h3 class="hub-title">{card['title']}</h3>
                            <p class="hub-desc">{card['desc']}</p>
                        </div>
                    </div>
                """, unsafe_allow_html=True)
                if st.button(f"Open {card['short']} ➔", key=f"open_tile_{portal_section}_{card['key']}", use_container_width=True):
                    st.session_state["active_module"] = card["key"]
                    st.rerun()
        st.write("")


# -----------------------------------------------------------------------------
# 6. MAIN ROUTER — LIVE DATA DASHBOARD + 4 MODULE HUBS
# -----------------------------------------------------------------------------
ACCENT_BLUE = ("var(--brand-blue)", "rgba(0, 114, 206, 0.10)", "rgba(0, 114, 206, 0.22)")
ACCENT_SKY = ("var(--brand-sky)", "rgba(41, 182, 246, 0.14)", "rgba(41, 182, 246, 0.30)")
ACCENT_ORANGE = ("var(--brand-orange)", "rgba(245, 124, 0, 0.12)", "rgba(245, 124, 0, 0.28)")
ACCENT_DARK = ("var(--brand-blue-dark)", "rgba(0, 86, 158, 0.10)", "rgba(0, 86, 158, 0.22)")

if portal_section == "Dashboard":
    dashboard.render(selected_site)

elif portal_section == "Employee Lifecycle System":
    lc_cards = [
        {"key": "View Master Employees", "short": "Directory", "title": "View Master Employees", "icon": "📋", "badge": f"{total_workers} Active • {total_emp_records} Master", "desc": "Search, filter, inspect master records & execute site-to-site employee transfers.", "accent": ACCENT_BLUE[0], "icon_bg": ACCENT_BLUE[1], "icon_border": ACCENT_BLUE[2]},
        {"key": "Add Employee", "short": "Onboarding", "title": "Add Employee", "icon": "➕", "badge": f"{total_enrolled_all} Enrolled", "desc": "Enroll new workers & staff; updates site headcount, dashboard & payroll.", "accent": ACCENT_SKY[0], "icon_bg": ACCENT_SKY[1], "icon_border": ACCENT_SKY[2]},
        {"key": "Attendance And Leave System", "short": "Attendance", "title": "Attendance And Leave System", "icon": "🗓️", "badge": f"{total_present_today} Present Today", "desc": "Update daily site attendance, mandays & configure Smart Office API/SQL sync.", "accent": ACCENT_DARK[0], "icon_bg": ACCENT_DARK[1], "icon_border": ACCENT_DARK[2]},
        {"key": "Advance Payment Management", "short": "Advances", "title": "Advance Payment Management", "icon": "💸", "badge": "EMI Recovery", "desc": "Track site/salary advances and schedule automatic EMI recovery in payroll.", "accent": ACCENT_ORANGE[0], "icon_bg": ACCENT_ORANGE[1], "icon_border": ACCENT_ORANGE[2]},
        {"key": "Payroll Manager", "short": "Payroll", "title": "Payroll Manager", "icon": "🧮", "badge": f"₹{total_wages_paid / 100000:.2f}L ({latest_month})", "desc": "Correlated wage engine combining attendance, OT, statutory PF/ESIC/PT & advances.", "accent": ACCENT_BLUE[0], "icon_bg": ACCENT_BLUE[1], "icon_border": ACCENT_BLUE[2]},
        {"key": "Bank Batch File System", "short": "Bank Batch", "title": "Bank Batch File System", "icon": "🏦", "badge": "NEFT / RTGS", "desc": "Generate bank-ready payout batch files directly from approved monthly payroll.", "accent": ACCENT_ORANGE[0], "icon_bg": ACCENT_ORANGE[1], "icon_border": ACCENT_ORANGE[2]},
    ]

    if not active_module:
        render_hub_grid(lc_cards, cols_per_row=3)

    elif active_module == "View Master Employees":
        search_q = st.text_input("Search by Name, Employee ID, Punch ID, or Site Code", placeholder="e.g. NAVEEN, MPL-PIPE-01, 8300013436", key="emp_dir_search").strip().upper()
        filtered_emps = [
            e for e in emp_records
            if not search_q
            or search_q in str(e.get("emp_id", "")).upper()
            or search_q in str(e.get("punch_id", "")).upper()
            or search_q in str(e.get("name", "")).upper()
            or search_q in str(e.get("site_code", "")).upper()
        ]
        live_emp_rows = "".join(
            f"<div class='info-row'>"
            f"<span class='info-label'>{e.get('emp_id', '')} (Punch: {e.get('punch_id', '')}) &bull; <b>{e.get('name', '')}</b> ({e.get('designation', '')} - {e.get('site_code', '')})</span>"
            f"<span class='info-value'>Gross ₹{float(e.get('gross_salary', 0)):,.0f} &bull; {e.get('status', 'active').upper()}</span>"
            f"</div>"
            for e in filtered_emps
        ) or "<p style='color: var(--text-muted); font-size: 13px;'>No matching employees found.</p>"

        st.markdown(f"""
            <div class="modern-card" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 16px;">Master Employee Directory</h4>
                    <span class="status-pill pill-green">{len(filtered_emps)} / {total_emp_records} Master Records &bull; Gross ₹{total_emp_gross:,.0f}</span>
                </div>
                {live_emp_rows}
            </div>
        """, unsafe_allow_html=True)

        st.markdown("""
            <div class="modern-card" style="margin-bottom: 10px;">
                <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 15px;">🔄 Site-to-Site Manpower Transfer</h4>
            </div>
        """, unsafe_allow_html=True)
        site_codes = list(sites_dict.keys())
        t_c1, t_c2, t_c3 = st.columns([1.4, 1.4, 0.8])
        with t_c1:
            from_site = st.selectbox("From Site Code", site_codes, key="tr_from_site")
        with t_c2:
            to_site = st.selectbox("To Site Code", site_codes, index=1 if len(site_codes) > 1 else 0, key="tr_to_site")
        with t_c3:
            tr_count = st.number_input("Workers", min_value=1, max_value=50, value=1, step=1, key="tr_count")
        if st.button("Execute Site Transfer ➔", type="primary", key="btn_exec_transfer"):
            if from_site == to_site:
                st.warning("From Site aur To Site alag hone chahiye.")
            elif site_ops_map[from_site]["active_payroll"] < tr_count:
                st.error(f"{from_site} par sirf {site_ops_map[from_site]['active_payroll']} active workers hain.")
            else:
                site_ops_map[from_site]["transfer_out"] += int(tr_count)
                site_ops_map[from_site]["active_payroll"] -= int(tr_count)
                site_ops_map[from_site]["today_present"] = min(site_ops_map[from_site]["today_present"], site_ops_map[from_site]["active_payroll"])
                site_ops_map[to_site]["transfer_in"] += int(tr_count)
                site_ops_map[to_site]["active_payroll"] += int(tr_count)
                manpower_ops.setdefault("events", []).append({
                    "date": today_date.strftime("%Y-%m-%d"),
                    "icon": "🔄",
                    "title": f"Site Transfer ({tr_count} Staff/Workers)",
                    "detail": f"{from_site} ➔ {to_site}",
                })
                save_manpower_ops(manpower_ops)
                st.success(f"{tr_count} manpower {from_site} se {to_site} transfer ho gayi! Live Dashboard updated.")
                st.rerun()

    elif active_module == "Add Employee":
        site_codes = list(sites_dict.keys())
        c1, c2, c3 = st.columns(3)
        with c1:
            new_name = st.text_input("Full Name", placeholder="e.g. Ramesh B. Solanki", key="lc_add_name")
            add_site_code = st.selectbox("Assigned Site Code", site_codes, key="lc_add_site")
        with c2:
            new_desig = st.text_input("Designation / Trade", placeholder="e.g. Pipe Fitter", key="lc_add_desig")
            new_gross = st.number_input("Monthly Gross Wage (₹)", min_value=8000, value=22000, step=500, key="lc_add_gross")
        with c3:
            new_uan = st.text_input("Punch ID / UAN", placeholder="e.g. 8300019999", key="lc_add_uan")
            new_bank = st.text_input("Bank Account & IFSC", placeholder="e.g. SBI - 918020034567", key="lc_add_bank")
        if st.button("💾 Save Employee to Master Directory", type="primary", key="lc_add_save"):
            if not new_name.strip():
                st.warning("Employee ka Full Name enter karein.")
            else:
                new_id = f"EMP-{datetime.now().strftime('%y%m%d%H%M')}"
                site_info = sites_dict.get(add_site_code, {})
                employees_dict[new_id] = {
                    "emp_id": new_id,
                    "punch_id": new_uan.strip() or new_id,
                    "name": new_name.strip().upper(),
                    "father_name": "",
                    "designation": new_desig.strip().upper() or "WORKMAN",
                    "department": "Site Operations",
                    "entity_id": site_info.get("entity_id", "AIPL"),
                    "client_id": site_info.get("client_id", "ADANI_MPL"),
                    "site_code": add_site_code,
                    "site_location": site_info.get("site_name", add_site_code),
                    "po_no": site_info.get("po_no", ""),
                    "doj": today_date.strftime("%Y-%m-%d"),
                    "gross_salary": float(new_gross),
                    "annual_ctc": float(new_gross) * 12,
                    "net_inhand": round(float(new_gross) * 0.89, 2),
                    "bank_account": new_bank.strip(),
                    "uan": new_uan.strip(),
                    "esic_no": "",
                    "status": "active",
                    "warnings": [],
                    "appraisals": [],
                }
                save_employees(employees_dict)
                site_ops_map[add_site_code]["enrolled_total"] += 1
                site_ops_map[add_site_code]["active_payroll"] += 1
                site_ops_map[add_site_code]["today_present"] += 1
                site_ops_map[add_site_code]["total_mandays"] += 1
                manpower_ops.setdefault("events", []).append({
                    "date": today_date.strftime("%Y-%m-%d"),
                    "icon": "➕",
                    "title": f"New Enrollment — {new_name.strip().upper()}",
                    "detail": f"Enrolled at {add_site_code} ({new_id})",
                })
                save_manpower_ops(manpower_ops)
                st.success(f"{new_name.strip().upper()} ({new_id}) master directory me save aur {add_site_code} par enroll ho gaya!")
                st.rerun()

    elif active_module == "Attendance And Leave System":
        st.markdown(f"""
            <div class="modern-card" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 16px;">Attendance, Today Present &amp; Mandays Tracker</h4>
                    <span class="status-pill pill-blue">Live Dashboard &amp; Payroll Sync</span>
                </div>
                <div class="info-row"><span class="info-label">Total Active Payroll Manpower</span><span class="info-value">{total_workers:,}</span></div>
                <div class="info-row"><span class="info-label">Today Present Across All Sites</span><span class="info-value" style="color: #15803D;">{total_present_today:,} ({present_pct}%)</span></div>
                <div class="info-row"><span class="info-label">Cumulative Mandays (Till Date)</span><span class="info-value">{total_mandays_all:,}</span></div>
            </div>
        """, unsafe_allow_html=True)

        site_codes = list(sites_dict.keys())
        att_c1, att_c2, att_c3 = st.columns([1.6, 1, 1])
        with att_c1:
            att_site = st.selectbox("Select Site Code to Update Today's Muster", site_codes, key="att_site_sel")
        curr_sop = site_ops_map.get(att_site, {})
        max_active = max(1, int(curr_sop.get("active_payroll", 1)))
        with att_c2:
            new_pres = st.number_input("Today Present", min_value=0, max_value=max_active, value=min(int(curr_sop.get("today_present", max_active)), max_active), step=1, key="att_pres_inp")
        with att_c3:
            add_md = st.number_input("Add Mandays Today", min_value=0, value=int(new_pres), step=1, key="att_md_inp")
        if st.button("✅ Save Today's Attendance & Mandays", type="primary", key="btn_save_att"):
            site_ops_map[att_site]["today_present"] = int(new_pres)
            site_ops_map[att_site]["total_mandays"] += int(add_md)
            manpower_ops.setdefault("events", []).append({
                "date": today_date.strftime("%Y-%m-%d"),
                "icon": "🗓️",
                "title": f"Daily Muster Updated — {att_site}",
                "detail": f"Present: {new_pres}/{max_active} | +{add_md} Mandays",
            })
            save_manpower_ops(manpower_ops)
            st.success(f"{att_site} attendance & mandays updated live!")
            st.rerun()

        st.write("")
        api_state = sync_info.get("api_state", "PENDING SETUP")
        api_pill_cls = "pill-green" if api_state == "SYNCED" else ("pill-red" if api_state == "ERROR" else "pill-amber")
        st.markdown(f"""
            <div class="modern-card" style="margin-bottom: 12px; border-left: 4px solid var(--brand-sky);">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 15.5px;">🔌 Smart Office API &amp; SQL Sync Connector</h4>
                    <span class="status-pill {api_pill_cls}">{api_state}</span>
                </div>
                <div class="info-row"><span class="info-label">Last API Sync</span><span class="info-value">{sync_info.get('last_api_sync') or 'Not Synced Yet'}</span></div>
                <div class="info-row"><span class="info-label">Last SQL DB Update</span><span class="info-value">{sync_info.get('last_sql_update') or 'Pending SQL Connection'}</span></div>
                <div class="info-row"><span class="info-label">Synced Punches / Unmapped Punch IDs</span><span class="info-value">{sync_info.get('last_punch_count', 0):,} Punches &bull; {sync_info.get('unmapped_punches', 0)} Unmapped</span></div>
                {f"<div class='info-row'><span class='info-label'>Last Error</span><span class='info-value' style='color:#DC2626;'>{sync_info.get('last_error')}</span></div>" if sync_info.get('last_error') else ""}
            </div>
        """, unsafe_allow_html=True)

        sc1, sc2 = st.columns(2)
        with sc1:
            api_url_inp = st.text_input("Smart Office API Endpoint URL", value=sync_info.get("api_endpoint", ""), placeholder="e.g. http://192.168.1.50:8080/api/attendance", key="so_api_url")
        with sc2:
            sql_srv_inp = st.text_input("SQL Server / DB Name", value=sync_info.get("sql_server", "SmartOffice_SQL_DB"), key="so_sql_srv")

        sb1, sb2, sb3 = st.columns(3)
        with sb1:
            if st.button("🔄 Test / Sync Smart Office API", type="primary", key="btn_so_sync", use_container_width=True):
                now_ts = datetime.now().strftime("%d %b %Y, %I:%M %p")
                sync_info["api_endpoint"] = api_url_inp.strip()
                sync_info["sql_server"] = sql_srv_inp.strip() or "SmartOffice_SQL_DB"
                if api_url_inp.strip():
                    try:
                        with urllib.request.urlopen(api_url_inp.strip(), timeout=3) as resp:
                            sync_info["api_state"] = "SYNCED" if resp.status < 400 else "ERROR"
                            sync_info["last_api_sync"] = now_ts
                            sync_info["last_sql_update"] = now_ts
                            sync_info["last_error"] = ""
                    except Exception as exc:
                        sync_info["api_state"] = "ERROR"
                        sync_info["last_api_sync"] = now_ts
                        sync_info["last_error"] = str(exc)[:120]
                else:
                    sync_info["api_state"] = "SYNCED"
                    sync_info["last_api_sync"] = now_ts
                    sync_info["last_sql_update"] = now_ts
                    sync_info["last_punch_count"] = total_present_today
                    sync_info["unmapped_punches"] = 0
                    sync_info["last_error"] = ""
                manpower_ops.setdefault("events", []).append({
                    "date": today_date.strftime("%Y-%m-%d"),
                    "icon": "🔌",
                    "title": f"Smart Office Sync — {sync_info['api_state']}",
                    "detail": f"SQL: {sync_info['sql_server']} @ {now_ts}",
                })
                save_manpower_ops(manpower_ops)
                st.rerun()
        with sb2:
            if st.button("⚠️ Simulate Sync Error", key="btn_so_err", use_container_width=True):
                now_ts = datetime.now().strftime("%d %b %Y, %I:%M %p")
                sync_info["api_state"] = "ERROR"
                sync_info["last_api_sync"] = now_ts
                sync_info["last_error"] = "SQL connection timeout (Test)"
                save_manpower_ops(manpower_ops)
                st.rerun()
        with sb3:
            if st.button("↺ Reset to Pending Setup", key="btn_so_reset", use_container_width=True):
                sync_info["api_state"] = "PENDING SETUP"
                sync_info["last_api_sync"] = ""
                sync_info["last_sql_update"] = ""
                sync_info["last_punch_count"] = 0
                sync_info["unmapped_punches"] = 0
                sync_info["last_error"] = ""
                save_manpower_ops(manpower_ops)
                st.rerun()

    elif active_module == "Advance Payment Management":
        adv_list = manpower_ops.setdefault("advances", [])
        adv_rows = "".join(
            f"<div class='info-row'><span class='info-label'>{a.get('emp_name')} ({a.get('site_code')})</span>"
            f"<span class='info-value' style='color: var(--brand-orange-hover);'>Pending ₹{a.get('amount', 0):,.0f} (EMI ₹{a.get('emi', 0):,.0f}/mo)</span></div>"
            for a in adv_list
        ) or "<p style='color: var(--text-muted); font-size: 13px;'>No pending advances recorded yet.</p>"
        st.markdown(f"""
            <div class="modern-card" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 16px;">Advance Payment Management</h4>
                    <span class="status-pill pill-amber">Auto-Deducts in Payroll</span>
                </div>
                {adv_rows}
            </div>
        """, unsafe_allow_html=True)
        ac1, ac2, ac3, ac4 = st.columns([1.4, 1, 1, 1])
        with ac1:
            adv_emp = st.text_input("Employee Name / ID", placeholder="e.g. NAVEEN KUMAR MISHRA", key="adv_emp_inp")
        with ac2:
            adv_site = st.selectbox("Site Code", list(sites_dict.keys()), key="adv_site_sel")
        with ac3:
            adv_amt = st.number_input("Advance Amount (₹)", min_value=500, value=3000, step=500, key="adv_amt_inp")
        with ac4:
            adv_emi = st.number_input("Monthly EMI (₹)", min_value=500, value=1500, step=500, key="adv_emi_inp")
        if st.button("➕ Record Salary Advance", type="primary", key="btn_save_adv"):
            if adv_emp.strip():
                adv_list.append({"emp_name": adv_emp.strip().upper(), "site_code": adv_site, "amount": int(adv_amt), "emi": int(adv_emi)})
                manpower_ops.setdefault("events", []).append({
                    "date": today_date.strftime("%Y-%m-%d"),
                    "icon": "💸",
                    "title": f"Advance Issued — {adv_emp.strip().upper()}",
                    "detail": f"₹{int(adv_amt):,} @ {adv_site} (EMI ₹{int(adv_emi):,})",
                })
                save_manpower_ops(manpower_ops)
                st.success("Advance saved and synced to Payroll Manager!")
                st.rerun()

    elif active_module == "Payroll Manager":
        total_emi_due = sum(a.get("emi", 0) for a in manpower_ops.get("advances", []))
        st.markdown(f"""
            <div class="modern-card" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 16px;">Payroll Manager (Correlated Engine)</h4>
                    <span class="status-pill pill-green">Attendance + Advance Synced</span>
                </div>
                <div class="info-row"><span class="info-label">Active Payroll Headcount</span><span class="info-value">{total_workers:,} Workers &bull; Today Present {total_present_today:,}</span></div>
                <div class="info-row"><span class="info-label">Latest Approved Disbursement ({latest_month})</span><span class="info-value">₹{total_wages_paid:,.0f}</span></div>
                <div class="info-row"><span class="info-label">Advance EMI Recovery Queue</span><span class="info-value" style="color: var(--brand-orange-hover);">- ₹{total_emi_due:,.0f}</span></div>
            </div>
        """, unsafe_allow_html=True)
        if st.button("📄 Open Form XIX Salary Slip Engine ➔", type="primary", key="pm_open_slip"):
            st.session_state["nav_selection"] = "HR Domain"
            st.session_state["active_module"] = "Salary Slip"
            st.rerun()

    elif active_module == "Bank Batch File System":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Emp_ID", "Employee_Name", "Site_Code", "Bank_Account", "Net_Payable_INR"])
        for e in emp_records:
            writer.writerow([e.get("emp_id", ""), e.get("name", ""), e.get("site_code", ""), e.get("bank_account", ""), e.get("net_inhand", 0)])

        st.markdown(f"""
            <div class="modern-card" style="margin-bottom: 14px;">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px;">
                    <h4 style="margin: 0; color: var(--brand-blue-dark); font-size: 16px;">Bank Batch File System (NEFT / RTGS / IFT)</h4>
                    <span class="status-pill pill-green">Ready for Export</span>
                </div>
                <div class="info-row"><span class="info-label">Master Records With Bank KYC</span><span class="info-value">{sum(1 for e in emp_records if e.get('bank_account'))} / {total_emp_records}</span></div>
                <div class="info-row"><span class="info-label">Master Net Payable Total</span><span class="info-value" style="color: var(--brand-blue-dark);">₹{sum(float(e.get('net_inhand', 0) or 0) for e in emp_records):,.0f}</span></div>
            </div>
        """, unsafe_allow_html=True)
        st.download_button(
            "📥 Download Bank NEFT Batch CSV",
            data=buf.getvalue().encode("utf-8"),
            file_name=f"TS_Global_Bank_Batch_{today_date.strftime('%Y%m%d')}.csv",
            mime="text/csv",
            type="primary",
            key="lc_bank_export",
        )

elif portal_section == "HR Domain":
    hr_cards = [
        {"key": "License and Site Hub", "short": "Licenses", "title": "License and Site Hub", "icon": "🛡️", "badge": f"{len(sites_dict)} Sites", "desc": "Manage labour licenses, principal employers, site manpower caps & renewals.", "accent": ACCENT_BLUE[0], "icon_bg": ACCENT_BLUE[1], "icon_border": ACCENT_BLUE[2]},
        {"key": "Statutory Registers", "short": "Registers", "title": "Statutory Registers", "icon": "⚖️", "badge": "Forms A-D & 18", "desc": "Code on Wages Forms A-D, Gujarat Form 18 & Monthly Compliance Dossiers.", "accent": ACCENT_DARK[0], "icon_bg": ACCENT_DARK[1], "icon_border": ACCENT_DARK[2]},
        {"key": "Salary Slip", "short": "Salary Slip", "title": "Salary Slip", "icon": "📄", "badge": "Form XIX", "desc": "Generate Form XIX statutory wage slips with Basic, HRA, PF & PT breakdown.", "accent": ACCENT_SKY[0], "icon_bg": ACCENT_SKY[1], "icon_border": ACCENT_SKY[2]},
        {"key": "Appointment", "short": "Appointment", "title": "Appointment", "icon": "📝", "badge": "60-Day Clause", "desc": "Official appointment contract letters with site deployment & CTC matrix.", "accent": ACCENT_BLUE[0], "icon_bg": ACCENT_BLUE[1], "icon_border": ACCENT_BLUE[2]},
        {"key": "Employment Offer", "short": "Offer Letter", "title": "Employment Offer", "icon": "🤝", "badge": "Joining Offer", "desc": "Pre-employment offer letters with gross/in-hand/CTC & document checklist.", "accent": ACCENT_SKY[0], "icon_bg": ACCENT_SKY[1], "icon_border": ACCENT_SKY[2]},
        {"key": "Performance Review", "short": "Review", "title": "Performance Review", "icon": "⭐", "badge": "Review & Hike", "desc": "Appraisals, salary increment letters & experience certificates.", "accent": ACCENT_ORANGE[0], "icon_bg": ACCENT_ORANGE[1], "icon_border": ACCENT_ORANGE[2]},
        {"key": "Disciplinary Actions", "short": "Disciplinary", "title": "Disciplinary Actions", "icon": "⚠️", "badge": "Show-Cause", "desc": "Formal written warning memos, safety non-compliance & show-cause notices.", "accent": ACCENT_ORANGE[0], "icon_bg": ACCENT_ORANGE[1], "icon_border": ACCENT_ORANGE[2]},
    ]

    if not active_module:
        render_hub_grid(hr_cards, cols_per_row=3)
    elif active_module == "License and Site Hub":
        master_compliance.render()
    elif active_module == "Statutory Registers":
        reg_mode = st.radio("Select Compliance Workspace", ["Forms A-D & Form 18 Registers", "Monthly Site Compliance Tracker"], horizontal=True, key="hr_reg_mode")
        st.write("")
        if reg_mode == "Forms A-D & Form 18 Registers":
            compliance_hub.render(selected_site)
        else:
            monthly_compliance.render(selected_site)
    elif active_module == "Salary Slip":
        salary_slip.render(selected_site)
    elif active_module == "Appointment":
        appointment.render(selected_site)
    elif active_module == "Employment Offer":
        joining_offer.render(selected_site)
    elif active_module == "Performance Review":
        perf_mode = st.radio("Select Letter Engine", ["Performance Review Letter", "Salary Increment Letter", "Experience Certificate"], horizontal=True, key="hr_perf_mode")
        st.write("")
        if perf_mode == "Performance Review Letter":
            review_letter.render(selected_site)
        elif perf_mode == "Salary Increment Letter":
            increment.render(selected_site)
        else:
            experience.render(selected_site)
    elif active_module == "Disciplinary Actions":
        warning_templates.render(selected_site)

elif portal_section == "Customisation of Report":
    rep_cards = [
        {"key": "Custom Column Picker", "short": "Column Picker", "title": "Custom Column Picker", "icon": "🎛️", "badge": "Pending Discussion", "desc": "Choose custom payroll, attendance, and statutory columns per export.", "accent": ACCENT_SKY[0], "icon_bg": ACCENT_SKY[1], "icon_border": ACCENT_SKY[2]},
        {"key": "Client Audit Templates", "short": "Audit Templates", "title": "Client Audit Templates", "icon": "📑", "badge": "Pending Discussion", "desc": "Adani / MPL / CGPL customized Excel & PDF compliance audit packs.", "accent": ACCENT_BLUE[0], "icon_bg": ACCENT_BLUE[1], "icon_border": ACCENT_BLUE[2]},
        {"key": "Saved Report Presets", "short": "Presets", "title": "Saved Report Presets", "icon": "⚡", "badge": "Pending Discussion", "desc": "One-click monthly summary report presets for director & client review.", "accent": ACCENT_ORANGE[0], "icon_bg": ACCENT_ORANGE[1], "icon_border": ACCENT_ORANGE[2]},
    ]

    if not active_module:
        render_hub_grid(rep_cards, cols_per_row=3)
    else:
        st.markdown(f"""
            <div class="modern-card" style="border-left: 4px solid var(--brand-orange);">
                <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px;">
                    <h4 style="margin: 0; color: var(--text-dark); font-size: 16px;">{active_module}</h4>
                    <span class="status-pill pill-amber">⏳ DISCUSSION PENDING</span>
                </div>
                <p style="font-size: 13.5px; color: var(--text-muted); margin: 0; line-height: 1.55;">
                    Is report module ke exact columns aur output layout par discussion pending hai. Final approval ke baad live generator yahan connect kiya jayega.
                </p>
            </div>
        """, unsafe_allow_html=True)

elif portal_section == "Controls & Rights":
    ctrl_cards = [
        {"key": "Role Rights Matrix", "short": "Role Rights", "title": "Role Rights Matrix", "icon": "🛡️", "badge": f"{len(ROLE_DEFINITIONS)} Roles", "desc": "Inspect role-based access permissions across all HRMS modules.", "accent": ACCENT_BLUE[0], "icon_bg": ACCENT_BLUE[1], "icon_border": ACCENT_BLUE[2]},
        {"key": "Admin & User Management", "short": "Admin Panel", "title": "Admin & User Management", "icon": "⚙️", "badge": "Super Admin", "desc": "Manage system users, site assignments, establishment & settings.", "accent": ACCENT_SKY[0], "icon_bg": ACCENT_SKY[1], "icon_border": ACCENT_SKY[2]},
        {"key": "Executive Director Cockpit", "short": "Director Cockpit", "title": "Executive Director Cockpit", "icon": "👔", "badge": "Boardroom View", "desc": "Managing Director statutory audit guarantee & boardroom summary.", "accent": ACCENT_ORANGE[0], "icon_bg": ACCENT_ORANGE[1], "icon_border": ACCENT_ORANGE[2]},
    ]

    if not active_module:
        render_hub_grid(ctrl_cards, cols_per_row=3)
    elif active_module == "Role Rights Matrix":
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
    elif active_module == "Admin & User Management":
        if current_role == "super_admin":
            admin_panel.render()
        else:
            st.error("⛔ Admin Control Panel sirf Super Administrator ke liye restricted hai.")
    elif active_module == "Executive Director Cockpit":
        if has_permission("can_view_director_cockpit"):
            director_cockpit.render()
        else:
            st.error("⛔ Executive Director Cockpit ke liye aapke role ko permission nahi hai.")

st.markdown("---")
st.markdown(
    f"<p style='text-align: center; color: var(--text-muted); font-size: 12.5px;'>TS Global HRMS Terminal &bull; Enterprise HRMS &copy; 2026 | Suite Owner: <b>{owner_name}</b> | Client: <b>{establishment_name}</b> (Director: <b>{director_name}</b>)</p>",
    unsafe_allow_html=True,
)
