import streamlit as st
import os
import json
import base64
import hashlib

SETTINGS_FILE = os.path.join("data", "settings.json")
MASTER_REGISTRY_FILE = os.path.join("data", "master_registry.json")
MONTHLY_COMPLIANCE_FILE = os.path.join("data", "monthly_compliance.json")
USERS_FILE = os.path.join("data", "users.json")
MANPOWER_OPS_FILE = os.path.join("data", "manpower_ops.json")

ROLE_DEFINITIONS = {
    "super_admin": {
        "title": "Super Administrator & MD",
        "badge_color": "#DC2626",
        "allowed_nav": [
            "🏠 Dashboard Overview",
            "👔 Executive Director Cockpit",
            "🛡️ Master License & Site Hub",
            "📊 Monthly Site Compliance",
            "⚖️ Statutory Registers (Forms A-D)",
            "📄 1. Salary Slip Generator",
            "📝 2. Appointment Letter",
            "📈 3. Salary Increment Letter",
            "🤝 4. Joining Offer Letter",
            "⭐ 5. Performance Review Letter",
            "📜 6. Experience Certificate",
            "⚠️ 7. Disciplinary Notice",
            "⚙️ Admin Control Panel"
        ],
        "permissions": {
            "can_view_director_cockpit": True,
            "can_generate_salary_slips": True,
            "can_issue_appointment_letters": True,
            "can_issue_offer_letters": True,
            "can_issue_increment_letters": True,
            "can_issue_experience_certificates": True,
            "can_issue_disciplinary_notices": True,
            "can_manage_master_licenses": True,
            "can_delete_master_entities": True,
            "can_approve_monthly_compliance": True,
            "can_upload_compliance_challans": True,
            "can_manage_statutory_registers": True,
            "can_manage_users": True,
        }
    },
    "compliance_head": {
        "title": "Site Compliance Head & In-Charge",
        "badge_color": "#2563EB",
        "allowed_nav": [
            "🏠 Dashboard Overview",
            "👔 Executive Director Cockpit",
            "🛡️ Master License & Site Hub",
            "📊 Monthly Site Compliance",
            "⚖️ Statutory Registers (Forms A-D)",
            "📄 1. Salary Slip Generator",
            "📝 2. Appointment Letter",
            "📜 6. Experience Certificate"
        ],
        "permissions": {
            "can_view_director_cockpit": True,
            "can_generate_salary_slips": True,
            "can_issue_appointment_letters": True,
            "can_issue_offer_letters": False,
            "can_issue_increment_letters": False,
            "can_issue_experience_certificates": True,
            "can_issue_disciplinary_notices": False,
            "can_manage_master_licenses": True,
            "can_delete_master_entities": False,
            "can_approve_monthly_compliance": True,
            "can_upload_compliance_challans": True,
            "can_manage_statutory_registers": True,
            "can_manage_users": False,
        }
    },
    "hr_manager": {
        "title": "HR Operations Executive",
        "badge_color": "#059669",
        "allowed_nav": [
            "🏠 Dashboard Overview",
            "📄 1. Salary Slip Generator",
            "📝 2. Appointment Letter",
            "📈 3. Salary Increment Letter",
            "🤝 4. Joining Offer Letter",
            "⭐ 5. Performance Review Letter",
            "📜 6. Experience Certificate",
            "⚠️ 7. Disciplinary Notice"
        ],
        "permissions": {
            "can_view_director_cockpit": False,
            "can_generate_salary_slips": True,
            "can_issue_appointment_letters": True,
            "can_issue_offer_letters": True,
            "can_issue_increment_letters": True,
            "can_issue_experience_certificates": True,
            "can_issue_disciplinary_notices": True,
            "can_manage_master_licenses": False,
            "can_delete_master_entities": False,
            "can_approve_monthly_compliance": False,
            "can_upload_compliance_challans": False,
            "can_manage_statutory_registers": False,
            "can_manage_users": False,
        }
    },
    "site_supervisor": {
        "title": "Site Supervisor & Timekeeper",
        "badge_color": "#D97706",
        "allowed_nav": [
            "🏠 Dashboard Overview",
            "📊 Monthly Site Compliance",
            "⚖️ Statutory Registers (Forms A-D)"
        ],
        "permissions": {
            "can_view_director_cockpit": False,
            "can_generate_salary_slips": False,
            "can_issue_appointment_letters": False,
            "can_issue_offer_letters": False,
            "can_issue_increment_letters": False,
            "can_issue_experience_certificates": False,
            "can_issue_disciplinary_notices": False,
            "can_manage_master_licenses": False,
            "can_delete_master_entities": False,
            "can_approve_monthly_compliance": False,
            "can_upload_compliance_challans": True,
            "can_manage_statutory_registers": True,
            "can_manage_users": False,
        }
    },
    "auditor_readonly": {
        "title": "Client Compliance Auditor (Read-Only)",
        "badge_color": "#6B7280",
        "allowed_nav": [
            "🏠 Dashboard Overview",
            "📊 Monthly Site Compliance",
            "⚖️ Statutory Registers (Forms A-D)"
        ],
        "permissions": {
            "can_view_director_cockpit": False,
            "can_generate_salary_slips": False,
            "can_issue_appointment_letters": False,
            "can_issue_offer_letters": False,
            "can_issue_increment_letters": False,
            "can_issue_experience_certificates": False,
            "can_issue_disciplinary_notices": False,
            "can_manage_master_licenses": False,
            "can_delete_master_entities": False,
            "can_approve_monthly_compliance": False,
            "can_upload_compliance_challans": False,
            "can_manage_statutory_registers": False,
            "can_manage_users": False,
        }
    }
}

PERMISSION_LABELS = {
    "can_view_director_cockpit": "Executive Director / Boardroom Cockpit",
    "can_generate_salary_slips": "Form XIX Salary Slip Generation",
    "can_issue_appointment_letters": "Appointment Letter Generation",
    "can_issue_offer_letters": "Candidate Joining Offer Letters",
    "can_issue_increment_letters": "Salary Increment Letters",
    "can_issue_experience_certificates": "Experience Certificates",
    "can_issue_disciplinary_notices": "Disciplinary & Warning Notices",
    "can_manage_master_licenses": "Master Licenses, Sites & PO Management",
    "can_delete_master_entities": "Delete Root Master Entities & Sites",
    "can_approve_monthly_compliance": "Sign Form 21(4) & Approve Bill Release",
    "can_upload_compliance_challans": "Upload Site Attendance & Challan Receipts",
    "can_manage_statutory_registers": "Forms A-D Muster & Statutory Registers",
    "can_manage_users": "Admin User Management & Role Assignment"
}

def has_permission(permission_key: str, role: str = None) -> bool:
    """Checks whether the currently logged-in user or specified role has the requested permission."""
    if not role:
        role = st.session_state.get('user_role', 'auditor_readonly')
    role_info = ROLE_DEFINITIONS.get(role, {})
    permissions = role_info.get("permissions", {})
    return permissions.get(permission_key, False)

def render_permission_guard(permission_key: str, action_title: str = None) -> bool:
    """Renders a visual read-only banner if the current user lacks the requested permission.
    Returns True if user has permission, False otherwise."""
    current_role = st.session_state.get('user_role', 'auditor_readonly')
    role_title = st.session_state.get('user_role_title', ROLE_DEFINITIONS.get(current_role, {}).get('title', 'User'))
    
    if has_permission(permission_key, current_role):
        return True
    
    label = action_title or PERMISSION_LABELS.get(permission_key, permission_key)
    st.markdown(f"""
        <div style="background: #F8FAFC; border-left: 4px solid #F59E0B; border: 1px solid #E2E8F0; padding: 12px 18px; border-radius: 10px; margin-bottom: 16px;">
            <div style="display: flex; align-items: center; justify-content: space-between;">
                <div>
                    <strong style="color: #92400E; font-size: 13.5px;">🔒 Read-Only Inspection Mode ({role_title})</strong>
                    <p style="margin: 3px 0 0 0; color: #64748B; font-size: 12px;">
                        Your assigned role has read-only access for <b>{label}</b>. Document creation, modifications, and statutory sign-offs are restricted.
                    </p>
                </div>
                <span style="background: #FEF3C7; color: #B45309; padding: 4px 12px; border-radius: 16px; font-weight: 700; font-size: 11px; border: 1px solid #FCD34D;">
                    READ ONLY
                </span>
            </div>
        </div>
    """, unsafe_allow_html=True)
    return False

def hash_password(password: str) -> str:
    """Computes salted SHA-256 hash of a password."""
    return hashlib.sha256(f"ts_salt_{password}".encode("utf-8")).hexdigest()

def load_users():
    """Loads all system users from persistent storage."""
    os.makedirs("data", exist_ok=True)
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading users: {e}")
    return {}

def save_users(users_data):
    """Saves system users to persistent storage."""
    os.makedirs("data", exist_ok=True)
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(users_data, f, indent=2)
        return True
    except Exception as e:
        print(f"Error saving users: {e}")
        return False


DEFAULT_SETTINGS = {
    "establishment_name": "AAIKRUPA INFRATECH PVT. LTD.",
    "principal_employer": "M/S. MUNDRA PETROCHEM LIMITED, MUNDRA, KACHCHH",
    "license_no": "1199597230",
    "signatory_name": "Tarun Swami",
    "signatory_title": "Authorized Signatory / Managing Director",
    "company_address": "Shop No. 18, Ashok Vatika, Dhrab, Mundra, Kutch, Gujarat - 370421",
    "company_phone": "+91 98250 12345",
    "company_email": "hr@aaikrupainfra.com",
    "sites": [
        "M/S. MUNDRA PETROCHEM LIMITED (Mundra)",
        "ANIL Project Site",
        "Aaikrupa Registered Office (Mundra)",
        "Other Client Site"
    ]
}

def load_master_registry():
    """Loads master registry data containing entities, clients, POs, and sites."""
    os.makedirs("data", exist_ok=True)
    if os.path.exists(MASTER_REGISTRY_FILE):
        try:
            with open(MASTER_REGISTRY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading master registry: {e}")
            return {}
    return {}

def save_master_registry(data):
    """Saves master registry data."""
    os.makedirs("data", exist_ok=True)
    try:
        with open(MASTER_REGISTRY_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        print(f"Error saving master registry: {e}")
        return False

def load_monthly_compliance():
    """Loads monthly compliance tracking records."""
    os.makedirs("data", exist_ok=True)
    if os.path.exists(MONTHLY_COMPLIANCE_FILE):
        try:
            with open(MONTHLY_COMPLIANCE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_monthly_compliance(data):
    """Saves monthly compliance tracking records."""
    os.makedirs("data", exist_ok=True)
    try:
        with open(MONTHLY_COMPLIANCE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        print(f"Error saving monthly compliance: {e}")
        return False

def save_manpower_ops(data):
    """Persists site-wise manpower, transfers, daily attendance & Smart Office sync state."""
    os.makedirs("data", exist_ok=True)
    try:
        with open(MANPOWER_OPS_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    except Exception as e:
        print(f"Error saving manpower ops: {e}")
        return False

def load_manpower_ops(sites_registry=None):
    """Loads site-wise manpower operations & Smart Office API sync telemetry."""
    if sites_registry is None:
        sites_registry = load_master_registry().get("sites", {})

    seed_defaults = {
        "MPL-PIPE-01": {"enrolled_total": 228, "transfer_in": 14, "transfer_out": 8, "exited": 24, "today_present": 202, "total_mandays": 5240},
        "MPL-STRUC-02": {"enrolled_total": 152, "transfer_in": 10, "transfer_out": 6, "exited": 10, "today_present": 139, "total_mandays": 3680},
        "LINDE-SOL-01": {"enrolled_total": 102, "transfer_in": 4, "transfer_out": 5, "exited": 6, "today_present": 91, "total_mandays": 2410},
        "TATA-CGPL-01": {"enrolled_total": 126, "transfer_in": 6, "transfer_out": 4, "exited": 8, "today_present": 114, "total_mandays": 2980},
        "FAB-MUNDRA-00": {"enrolled_total": 92, "transfer_in": 3, "transfer_out": 14, "exited": 1, "today_present": 77, "total_mandays": 2040},
    }

    if os.path.exists(MANPOWER_OPS_FILE):
        try:
            with open(MANPOWER_OPS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {"sites": {}, "events": []}
    else:
        data = {"sites": {}, "events": []}

    site_ops = data.setdefault("sites", {})
    changed = False
    for scode, sinfo in sites_registry.items():
        if scode not in site_ops:
            active_hc = int(sinfo.get("active_headcount", 0) or 0)
            preset = seed_defaults.get(scode)
            if preset:
                site_ops[scode] = {**preset, "active_payroll": active_hc}
            else:
                site_ops[scode] = {
                    "enrolled_total": active_hc,
                    "transfer_in": 0,
                    "transfer_out": 0,
                    "exited": 0,
                    "active_payroll": active_hc,
                    "today_present": max(0, int(round(active_hc * 0.95))),
                    "total_mandays": active_hc * 25,
                }
            changed = True

    sync_defaults = {
        "api_state": "PENDING SETUP",
        "api_endpoint": "",
        "sql_server": "SmartOffice_SQL_DB (Pending Link)",
        "last_api_sync": "",
        "last_sql_update": "",
        "last_punch_count": 0,
        "unmapped_punches": 0,
        "last_error": "",
    }
    sync_cfg = data.setdefault("smart_office_sync", {})
    for sk, sv in sync_defaults.items():
        if sk not in sync_cfg:
            sync_cfg[sk] = sv
            changed = True

    if changed or not os.path.exists(MANPOWER_OPS_FILE):
        save_manpower_ops(data)
    return data

def load_settings():
    """Loads configuration from persistent JSON file or returns defaults."""
    os.makedirs("data", exist_ok=True)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                merged = {**DEFAULT_SETTINGS, **saved}
                return merged
        except Exception:
            return DEFAULT_SETTINGS.copy()
    else:
        save_settings(DEFAULT_SETTINGS)
        return DEFAULT_SETTINGS.copy()

def save_settings(new_settings):
    """Saves configuration to persistent JSON file."""
    os.makedirs("data", exist_ok=True)
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(new_settings, f, indent=4)
        return True
    except Exception as e:
        print(f"Error saving settings: {e}")
        return False

def get_base64_image(image_path):
    """Returns base64 encoded string of an image file."""
    if os.path.exists(image_path):
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    return ""

def load_page_config():
    st.set_page_config(
        page_title="TS Global Trading & HRMS Terminal",
        page_icon="⚡",
        layout="wide"
    )

    logo_path = os.path.join("assets", "ts_global_logo.webp")
    logo_b64 = get_base64_image(logo_path)

    bg_watermark_css = ""
    if logo_b64:
        bg_watermark_css = f"""
        .fixed-bg-watermark {{
            position: fixed;
            top: 52%;
            left: 55%;
            transform: translate(-50%, -50%);
            width: 580px;
            height: 520px;
            background-image: url('data:image/webp;base64,{logo_b64}');
            background-size: contain;
            background-repeat: no-repeat;
            background-position: center;
            opacity: 0.048;
            pointer-events: none;
            z-index: 0;
        }}
        """

    st.markdown(f"""
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&family=Space+Grotesk:wght@500;700&display=swap');

        :root {{
            --brand-blue: #0072CE;
            --brand-blue-dark: #00569E;
            --brand-sky: #29B6F6;
            --brand-orange: #F57C00;
            --brand-orange-hover: #E65100;
            --text-dark: #1E293B;
            --text-muted: #757575;
            --bg-main: #FFFFFF;
            --bg-light: #F8FAFC;
            --border-light: #E2E8F0;
        }}

        html, body, [class*="css"], .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], section.main {{
            font-family: 'Plus Jakarta Sans', sans-serif !important;
            background-color: var(--bg-light) !important;
            color: var(--text-dark) !important;
        }}

        [data-testid="stHeader"] {{
            background: rgba(248, 250, 252, 0.90) !important;
            backdrop-filter: blur(8px) !important;
            border-bottom: 1px solid var(--border-light) !important;
            height: 3.1rem !important;
        }}

        [data-testid="stMainBlockContainer"],
        .main .block-container {{
            padding-top: 3.8rem !important;
            padding-bottom: 5rem !important;
            padding-left: 2rem !important;
            padding-right: 2rem !important;
            max-width: 1420px !important;
        }}

        /* Sidebar Style */
        [data-testid="stSidebar"] {{
            background-color: var(--text-dark) !important;
            border-right: 1px solid #334155 !important;
        }}
        [data-testid="stSidebar"] > div:first-child {{
            padding-top: 1.2rem !important;
        }}
        [data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3,
        [data-testid="stSidebar"] h4, [data-testid="stSidebar"] p, [data-testid="stSidebar"] span {{
            color: var(--bg-light) !important;
        }}
        [data-testid="stSidebar"] .stSelectbox label {{
            color: #94A3B8 !important;
            font-weight: 600 !important;
            font-size: 12px !important;
        }}
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{
            gap: 0.38rem !important;
        }}

        /* Sidebar Navigation Buttons */
        [data-testid="stSidebar"] .stButton > button {{
            transition: all 0.16s ease !important;
            text-align: left !important;
            justify-content: flex-start !important;
            font-size: 12.5px !important;
            padding: 9px 11px !important;
            min-height: 42px !important;
            white-space: nowrap !important;
            overflow: hidden !important;
            text-overflow: ellipsis !important;
            outline: none !important;
        }}
        [data-testid="stSidebar"] .stButton > button > div,
        [data-testid="stSidebar"] .stButton > button [data-testid="stMarkdownContainer"] {{
            width: 100% !important;
            display: flex !important;
            justify-content: flex-start !important;
            text-align: left !important;
        }}
        [data-testid="stSidebar"] .stButton > button:focus,
        [data-testid="stSidebar"] .stButton > button:focus-visible {{
            outline: none !important;
            box-shadow: none !important;
        }}

        /* ACTIVE NAV ITEM: Brand Orange Pill */
        [data-testid="stSidebar"] .stButton > button[kind="primary"],
        [data-testid="stSidebar"] button[data-testid="baseButton-primary"] {{
            background: var(--brand-orange) !important;
            color: var(--text-dark) !important;
            font-weight: 700 !important;
            border-radius: 10px !important;
            border: none !important;
            box-shadow: 0 4px 12px rgba(245, 124, 0, 0.32) !important;
        }}
        [data-testid="stSidebar"] .stButton > button[kind="primary"] p,
        [data-testid="stSidebar"] button[data-testid="baseButton-primary"] p {{
            color: var(--text-dark) !important;
            font-weight: 700 !important;
        }}
        [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover,
        [data-testid="stSidebar"] button[data-testid="baseButton-primary"]:hover {{
            background: var(--brand-orange-hover) !important;
            color: #FFFFFF !important;
        }}
        [data-testid="stSidebar"] .stButton > button[kind="primary"]:hover p,
        [data-testid="stSidebar"] button[data-testid="baseButton-primary"]:hover p {{
            color: #FFFFFF !important;
        }}

        /* INACTIVE NAV ITEMS */
        [data-testid="stSidebar"] .stButton > button[kind="secondary"],
        [data-testid="stSidebar"] button[data-testid="baseButton-secondary"] {{
            background: transparent !important;
            color: #CBD5E1 !important;
            font-weight: 500 !important;
            border-radius: 10px !important;
            border: 1px solid transparent !important;
        }}
        [data-testid="stSidebar"] .stButton > button[kind="secondary"]:hover,
        [data-testid="stSidebar"] button[data-testid="baseButton-secondary"]:hover {{
            background: rgba(41, 182, 246, 0.14) !important;
            color: #FFFFFF !important;
            border-color: rgba(41, 182, 246, 0.32) !important;
            transform: translateX(4px) !important;
        }}
        [data-testid="stSidebar"] .stButton > button:active {{
            transform: scale(0.97) !important;
        }}

        /* Global Snappy GPU Animations */
        @keyframes headerSlideIn {{
            0% {{ opacity: 0; transform: translateY(-10px); }}
            100% {{ opacity: 1; transform: translateY(0); }}
        }}
        @keyframes panelReveal {{
            0% {{ opacity: 0; transform: translateY(14px); }}
            100% {{ opacity: 1; transform: translateY(0); }}
        }}
        @keyframes kpiPopIn {{
            0% {{ opacity: 0; transform: translateY(16px) scale(0.97); }}
            100% {{ opacity: 1; transform: translateY(0) scale(1); }}
        }}
        @keyframes livePulse {{
            0% {{ box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.55); }}
            70% {{ box-shadow: 0 0 0 8px rgba(16, 185, 129, 0); }}
            100% {{ box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); }}
        }}
        @keyframes amberPulse {{
            0% {{ box-shadow: 0 0 0 0 rgba(245, 124, 0, 0.55); }}
            70% {{ box-shadow: 0 0 0 8px rgba(245, 124, 0, 0); }}
            100% {{ box-shadow: 0 0 0 0 rgba(245, 124, 0, 0); }}
        }}
        @keyframes errorPulse {{
            0% {{ box-shadow: 0 0 0 0 rgba(220, 38, 38, 0.55); }}
            70% {{ box-shadow: 0 0 0 8px rgba(220, 38, 38, 0); }}
            100% {{ box-shadow: 0 0 0 0 rgba(220, 38, 38, 0); }}
        }}
        @keyframes barSlideRight {{
            0% {{ transform: scaleX(0); }}
            100% {{ transform: scaleX(1); }}
        }}
        @keyframes shimmerSweep {{
            0% {{ transform: translateX(-100%); }}
            100% {{ transform: translateX(220%); }}
        }}
        @keyframes cardFadeUp {{
            0% {{ opacity: 0; transform: translateY(16px) scale(0.97); }}
            100% {{ opacity: 1; transform: translateY(0) scale(1); }}
        }}

        .live-beacon {{
            width: 9px;
            height: 9px;
            border-radius: 50%;
            display: inline-block;
            flex-shrink: 0;
        }}
        .beacon-green {{ background: #10B981; animation: livePulse 1.8s infinite; }}
        .beacon-amber {{ background: var(--brand-orange); animation: amberPulse 1.8s infinite; }}
        .beacon-red {{ background: #DC2626; animation: errorPulse 1.5s infinite; }}

        .anim-bar-fill {{
            transform-origin: left center;
            animation: barSlideRight 0.55s cubic-bezier(0.22, 1, 0.36, 1) both;
        }}

        .manpower-table tbody tr {{
            transition: background-color 0.16s ease, transform 0.16s ease;
        }}
        .manpower-table tbody tr:hover {{
            background-color: rgba(41, 182, 246, 0.08) !important;
        }}

        h1, h2, h3, h4, h5, h6 {{
            color: var(--text-dark) !important;
            font-weight: 700;
        }}
        p, label {{
            color: var(--text-dark);
        }}

        /* Cockpit Dark Banner Overrides */
        .cockpit-header, .cockpit-header *, .cockpit-header div, .cockpit-header h1, .cockpit-header h2, .cockpit-header h3, .cockpit-header p, .cockpit-header span, .cockpit-header b {{
            color: #FFFFFF !important;
        }}
        .cockpit-header .text-gold, .cockpit-header .text-gold * {{
            color: var(--brand-orange) !important;
        }}
        .cockpit-header .text-muted, .cockpit-header .text-muted * {{
            color: #94A3B8 !important;
        }}

        /* Streamlit elements overrides */
        .stSelectbox label, .stTextInput label, .stNumberInput label, .stDateInput label {{
            color: var(--text-dark) !important;
            font-weight: 600 !important;
            font-size: 13px !important;
        }}
        .stTextInput input, .stSelectbox [data-baseweb="select"], .stNumberInput input, .stDateInput input {{
            background-color: var(--bg-main) !important;
            color: var(--text-dark) !important;
            border: 1.5px solid var(--border-light) !important;
            border-radius: 10px !important;
            font-size: 13px !important;
        }}
        .stTextInput input:focus, .stSelectbox [data-baseweb="select"]:focus-within {{
            border-color: var(--brand-blue) !important;
            box-shadow: 0 0 0 3px rgba(0, 114, 206, 0.14) !important;
        }}

        {bg_watermark_css}

        /* Modern Enterprise Top Header */
        .main-header {{
            background: var(--bg-main);
            padding: 16px 22px;
            border-radius: 14px;
            color: var(--text-dark);
            box-shadow: 0 2px 8px rgba(30, 41, 59, 0.05);
            border: 1px solid var(--border-light);
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 14px;
            margin-bottom: 18px;
            animation: headerSlideIn 0.26s cubic-bezier(0.22, 1, 0.36, 1) both;
        }}

        /* Modern Bento Surface Card */
        .modern-card {{
            background: var(--bg-main);
            border-radius: 14px;
            border: 1px solid var(--border-light);
            box-shadow: 0 2px 8px rgba(30, 41, 59, 0.04);
            padding: 20px;
            transition: transform 0.20s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.20s ease, box-shadow 0.20s ease;
            position: relative;
            overflow: hidden;
            color: var(--text-dark);
            box-sizing: border-box;
            animation: panelReveal 0.30s cubic-bezier(0.22, 1, 0.36, 1) both;
        }}
        .modern-card:hover {{
            transform: translateY(-3px);
            border-color: var(--brand-sky);
            box-shadow: 0 10px 24px rgba(0, 114, 206, 0.10);
        }}

        .kpi-grid {{
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 16px;
            margin-bottom: 16px;
        }}
        .kpi-grid > .modern-card {{
            animation: kpiPopIn 0.32s cubic-bezier(0.22, 1, 0.36, 1) both;
        }}
        .kpi-grid > .modern-card:nth-child(1) {{ animation-delay: 0.02s; }}
        .kpi-grid > .modern-card:nth-child(2) {{ animation-delay: 0.06s; }}
        .kpi-grid > .modern-card:nth-child(3) {{ animation-delay: 0.10s; }}
        .kpi-grid > .modern-card:nth-child(4) {{ animation-delay: 0.14s; }}
        @media (max-width: 1120px) {{
            .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
        }}
        @media (max-width: 640px) {{
            .kpi-grid {{ grid-template-columns: 1fr; }}
        }}

        /* Section Classification Badge */
        .section-badge {{
            display: inline-flex;
            align-items: center;
            gap: 8px;
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 1.1px;
            text-transform: uppercase;
            padding: 4px 12px;
            border-radius: 30px;
            background: rgba(0, 114, 206, 0.08);
            color: var(--brand-blue-dark);
            border: 1px solid rgba(0, 114, 206, 0.28);
            margin-bottom: 8px;
        }}

        /* Status Pills */
        .status-pill {{
            font-size: 11px;
            font-weight: 600;
            padding: 4px 11px;
            border-radius: 20px;
            display: inline-flex;
            align-items: center;
            white-space: nowrap;
            flex-shrink: 0;
            line-height: 1.3;
        }}
        .pill-green {{ background: #DCFCE7; color: #15803D; border: 1px solid #86EFAC; }}
        .pill-blue {{ background: rgba(41, 182, 246, 0.16); color: var(--brand-blue-dark); border: 1px solid rgba(0, 114, 206, 0.30); }}
        .pill-purple {{ background: #F3E8FF; color: #6B21A8; border: 1px solid #D8B4FE; }}
        .pill-amber {{ background: rgba(245, 124, 0, 0.14); color: var(--text-dark); border: 1px solid rgba(245, 124, 0, 0.42); }}
        .pill-red {{ background: #FEE2E2; color: #DC2626; border: 1px solid #FCA5A5; }}

        /* Unified Section Header Banner */
        .section-header-banner {{
            background: var(--bg-main);
            border-left: 4px solid var(--brand-blue);
            border-radius: 0 12px 12px 0;
            padding: 14px 20px;
            margin-top: 22px;
            margin-bottom: 14px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 12px;
            border-top: 1px solid var(--border-light);
            border-bottom: 1px solid var(--border-light);
            border-right: 1px solid var(--border-light);
            box-shadow: 0 1px 3px rgba(30, 41, 59, 0.04);
        }}

        /* Subtle Inner List / Info Row */
        .info-row {{
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 14px;
            padding: 10px 0;
            border-bottom: 1px solid var(--border-light);
            font-size: 13px;
        }}
        .info-row:last-child {{
            border-bottom: none;
            padding-bottom: 0;
        }}
        .info-label {{
            color: var(--text-muted);
            font-weight: 500;
            flex-shrink: 0;
            white-space: nowrap;
        }}
        .info-value {{
            color: var(--text-dark);
            font-weight: 600;
            text-align: right;
            word-break: break-word;
        }}

        /* Activity Feed Rows */
        .task-row {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            padding: 9px 12px;
            border-radius: 9px;
            background: var(--bg-light);
            border: 1px solid var(--border-light);
            font-size: 12.5px;
            transition: transform 0.16s ease, border-color 0.16s ease, background-color 0.16s ease;
        }}
        .task-row:hover {{
            transform: translateX(4px);
            border-color: var(--brand-sky);
            background: var(--bg-main);
        }}
        .task-row-left {{
            display: flex;
            align-items: center;
            gap: 8px;
            min-width: 0;
        }}
        .task-text {{
            color: var(--text-dark);
            font-weight: 500;
            line-height: 1.35;
        }}
        .task-time {{
            font-size: 11px;
            color: var(--text-muted);
            font-weight: 600;
            white-space: nowrap;
            flex-shrink: 0;
            background: var(--bg-main);
            padding: 2px 8px;
            border-radius: 6px;
            border: 1px solid var(--border-light);
        }}

        /* Main Area Primary & Secondary Buttons */
        [data-testid="stMain"] .stButton > button[kind="primary"],
        [data-testid="stMain"] button[data-testid="baseButton-primary"] {{
            background: linear-gradient(135deg, var(--brand-blue) 0%, var(--brand-blue-dark) 100%) !important;
            color: #FFFFFF !important;
            border-radius: 10px !important;
            font-weight: 600 !important;
            font-size: 13px !important;
            border: none !important;
            padding: 9px 16px !important;
            box-shadow: 0 4px 12px rgba(0, 114, 206, 0.24) !important;
            position: relative !important;
            overflow: hidden !important;
            transition: transform 0.16s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.16s ease, background 0.16s ease !important;
        }}
        [data-testid="stMain"] .stButton > button[kind="primary"]::after,
        [data-testid="stMain"] button[data-testid="baseButton-primary"]::after {{
            content: "" !important;
            position: absolute !important;
            top: 0; left: 0; width: 45%; height: 100%;
            background: linear-gradient(90deg, transparent, rgba(255,255,255,0.22), transparent) !important;
            transform: translateX(-120%) !important;
            pointer-events: none !important;
        }}
        [data-testid="stMain"] .stButton > button[kind="primary"]:hover::after,
        [data-testid="stMain"] button[data-testid="baseButton-primary"]:hover::after {{
            animation: shimmerSweep 0.55s ease forwards !important;
        }}
        [data-testid="stMain"] .stButton > button[kind="primary"]:hover,
        [data-testid="stMain"] button[data-testid="baseButton-primary"]:hover {{
            background: var(--brand-blue-dark) !important;
            box-shadow: 0 6px 16px rgba(0, 86, 158, 0.32) !important;
            transform: translateY(-2px) !important;
        }}
        [data-testid="stMain"] .stButton > button:active {{
            transform: scale(0.97) !important;
        }}
        [data-testid="stMain"] .stButton > button[kind="primary"] p {{
            color: #FFFFFF !important;
        }}
        [data-testid="stMain"] .stButton > button[kind="secondary"],
        [data-testid="stMain"] button[data-testid="baseButton-secondary"] {{
            background: var(--bg-main) !important;
            color: var(--text-dark) !important;
            border: 1px solid var(--border-light) !important;
            border-radius: 10px !important;
            font-weight: 600 !important;
            font-size: 13px !important;
            padding: 9px 16px !important;
            box-shadow: 0 1px 3px rgba(30, 41, 59, 0.04) !important;
            transition: transform 0.16s ease, border-color 0.16s ease, background-color 0.16s ease, color 0.16s ease !important;
        }}
        [data-testid="stMain"] .stButton > button[kind="secondary"]:hover {{
            background: var(--bg-light) !important;
            border-color: var(--brand-blue) !important;
            color: var(--brand-blue-dark) !important;
            transform: translateY(-1px) !important;
        }}

        /* Stylish Animated Hub Launcher Boxes */
        .hub-tile {{
            background: var(--bg-main);
            border: 1.5px solid var(--border-light);
            border-bottom: none;
            border-radius: 16px 16px 0 0;
            padding: 22px 22px 18px 22px;
            min-height: 178px;
            display: flex;
            flex-direction: column;
            justify-content: space-between;
            position: relative;
            overflow: hidden;
            transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.22s ease, box-shadow 0.22s ease;
            animation: cardFadeUp 0.32s cubic-bezier(0.22, 1, 0.36, 1) both;
        }}
        .hub-tile::after {{
            content: "";
            position: absolute;
            inset: 0;
            background: radial-gradient(circle at top right, rgba(41, 182, 246, 0.10), transparent 60%);
            opacity: 0;
            transition: opacity 0.22s ease;
            pointer-events: none;
        }}
        [data-testid="stColumn"]:has(.hub-tile):hover .hub-tile::after {{
            opacity: 1;
        }}
        .hub-tile::before {{
            content: "";
            position: absolute;
            top: 0; left: 0; right: 0;
            height: 4px;
            background: var(--tile-accent, var(--brand-blue));
            transition: height 0.20s ease;
        }}
        .hub-delay-0 {{ animation-delay: 0.02s; }}
        .hub-delay-1 {{ animation-delay: 0.05s; }}
        .hub-delay-2 {{ animation-delay: 0.08s; }}
        .hub-delay-3 {{ animation-delay: 0.11s; }}
        .hub-delay-4 {{ animation-delay: 0.14s; }}
        .hub-delay-5 {{ animation-delay: 0.17s; }}
        .hub-delay-6 {{ animation-delay: 0.20s; }}

        .hub-tile-top {{
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 12px;
            margin-bottom: 14px;
        }}
        .hub-icon {{
            width: 48px;
            height: 48px;
            border-radius: 13px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 23px;
            flex-shrink: 0;
            background: var(--tile-icon-bg, rgba(0, 114, 206, 0.10));
            border: 1px solid var(--tile-icon-border, rgba(0, 114, 206, 0.22));
            transition: transform 0.28s cubic-bezier(0.22, 1, 0.36, 1);
        }}
        .hub-badge {{
            font-size: 11px;
            font-weight: 700;
            padding: 4px 10px;
            border-radius: 20px;
            background: var(--bg-light);
            color: var(--brand-blue-dark);
            border: 1px solid var(--border-light);
            white-space: nowrap;
        }}
        .hub-title {{
            font-size: 16.5px;
            font-weight: 800;
            color: var(--text-dark);
            margin: 0 0 6px 0;
            letter-spacing: -0.25px;
        }}
        .hub-desc {{
            font-size: 12.8px;
            color: var(--text-muted);
            line-height: 1.5;
            margin: 0;
        }}

        [data-testid="stColumn"]:has(.hub-tile) {{
            transition: transform 0.28s cubic-bezier(0.22, 1, 0.36, 1);
            margin-bottom: 10px;
        }}
        [data-testid="stColumn"]:has(.hub-tile) [data-testid="stVerticalBlock"] {{
            gap: 0 !important;
        }}
        [data-testid="stColumn"]:has(.hub-tile) .stElementContainer {{
            margin-bottom: 0 !important;
        }}
        [data-testid="stColumn"]:has(.hub-tile) .stButton > button {{
            border-radius: 0 0 16px 16px !important;
            border: 1.5px solid var(--border-light) !important;
            border-top: 1px solid var(--border-light) !important;
            background: var(--bg-light) !important;
            color: var(--brand-blue-dark) !important;
            font-weight: 700 !important;
            font-size: 13px !important;
            padding: 11px 18px !important;
            box-shadow: 0 4px 12px rgba(30, 41, 59, 0.04) !important;
            transition: all 0.25s ease !important;
            animation: cardFadeUp 0.32s cubic-bezier(0.22, 1, 0.36, 1) both;
        }}
        [data-testid="stColumn"]:has(.hub-tile):hover {{
            transform: translateY(-6px);
        }}
        [data-testid="stColumn"]:has(.hub-tile):hover .hub-tile {{
            border-color: var(--brand-blue);
            box-shadow: 0 14px 28px rgba(0, 114, 206, 0.13);
        }}
        [data-testid="stColumn"]:has(.hub-tile):hover .hub-tile::before {{
            height: 6px;
        }}
        [data-testid="stColumn"]:has(.hub-tile):hover .hub-icon {{
            transform: scale(1.12) rotate(-4deg);
        }}
        [data-testid="stColumn"]:has(.hub-tile):hover .stButton > button {{
            background: linear-gradient(135deg, var(--brand-blue) 0%, var(--brand-blue-dark) 100%) !important;
            color: #FFFFFF !important;
            border-color: var(--brand-blue) !important;
            box-shadow: 0 12px 24px rgba(0, 114, 206, 0.22) !important;
        }}
        [data-testid="stColumn"]:has(.hub-tile):hover .stButton > button p {{
            color: #FFFFFF !important;
        }}

        @media (prefers-reduced-motion: reduce) {{
            *, *::before, *::after {{
                animation-duration: 0.01ms !important;
                animation-iteration-count: 1 !important;
                transition-duration: 0.01ms !important;
            }}
        }}

        /* Document Preview Box */
        .letter-preview-box {{
            background-color: var(--bg-main);
            color: var(--text-dark);
            padding: 28px;
            border-radius: 12px;
            font-family: 'Aptos Narrow', 'Calibri', serif;
            line-height: 1.6;
            border: 1px solid var(--border-light);
            box-shadow: 0 4px 20px rgba(30, 41, 59, 0.06);
            margin-top: 15px;
            margin-bottom: 15px;
        }}

        /* Video Transition Modal */
        .transition-box {{
            background: var(--bg-main);
            border: 2px solid var(--brand-blue);
            box-shadow: 0 10px 30px rgba(0, 114, 206, 0.15);
            border-radius: 16px;
            padding: 24px;
            text-align: center;
            margin-top: 15px;
        }}
        </style>
    """, unsafe_allow_html=True)

MONTH_ORDER = {
    'JAN': 1, 'FEB': 2, 'FAB': 2, 'MAR': 3, 'MARCH': 3, 
    'APR': 4, 'APRIL': 4, 'MAY': 5, 'JUN': 6, 'JUNE': 6, 
    'JUL': 7, 'JULY': 7, 'AUG': 8, 'SEP': 9, 'SEPT': 9, 
    'OCT': 10, 'NOV': 11, 'DEC': 12
}

MONTH_DISPLAY = {
    1: 'Jan', 2: 'Feb', 3: 'Mar', 4: 'Apr', 5: 'May', 6: 'Jun', 
    7: 'Jul', 8: 'Aug', 9: 'Sep', 10: 'Oct', 11: 'Nov', 12: 'Dec'
}
