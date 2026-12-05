import streamlit as st
import time
import os
import base64
from automation.config import load_users, hash_password


def get_base64_file(file_path):
    if os.path.exists(file_path):
        with open(file_path, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    return ""


def render_login_transition():
    """Renders the sleek video animation transition from login to dashboard."""
    video_path = os.path.join("assets", "login_transition.webm")
    video_b64 = get_base64_file(video_path)

    st.markdown("<br>", unsafe_allow_html=True)
    _, c_center, _ = st.columns([1, 2.2, 1])

    with c_center:
        st.markdown("""<div class="transition-box">
<div style="display: inline-flex; align-items: center; gap: 8px; background: rgba(0, 114, 206, 0.10); color: var(--brand-blue); padding: 4px 12px; border-radius: 20px; font-size: 11.5px; font-weight: 700; margin-bottom: 8px;">
⚡ AUTHORIZING SECURE SESSION
</div>
<h2 style="margin: 4px 0 6px 0; color: var(--text-dark); font-size: 22px; font-weight: 800;">
TS Global HRMS Terminal
</h2>
<p style="margin: 0 0 16px 0; color: var(--text-muted); font-size: 13px;">
Initializing Enterprise Compliance &amp; Operations Engines...
</p>
</div>""", unsafe_allow_html=True)

        if video_b64:
            st.markdown(f"""<div style="text-align: center; margin-top: 15px; border-radius: 14px; overflow: hidden; box-shadow: 0 10px 25px rgba(0, 114, 206, 0.22); border: 1.5px solid var(--brand-blue);">
<video width="100%" autoplay muted playsinline loop style="display: block; border-radius: 14px;">
<source src="data:video/webm;base64,{video_b64}" type="video/webm">
</video>
</div>""", unsafe_allow_html=True)
        else:
            st.info("🚀 Launching TS Global Workspace...")

        st.markdown("""<div style="text-align: center; margin: 18px 0 12px 0;">
<p style="color: #10B981; font-weight: 700; font-size: 14px; margin: 0;">
✅ Verification Complete | Loading Live Operations...
</p>
</div>""", unsafe_allow_html=True)

        if st.button("Enter Dashboard ➔", type="primary", use_container_width=True):
            st.session_state["in_transition"] = False
            st.session_state["authenticated"] = True
            st.session_state["username"] = st.session_state.get("pending_username", "Admin")
            st.rerun()

    time.sleep(3.2)
    st.session_state["in_transition"] = False
    st.session_state["authenticated"] = True
    st.session_state["username"] = st.session_state.get("pending_username", "Admin")
    st.rerun()


def render_login_form():
    """Renders the executive TS Global HRMS login portal."""
    logo_path = os.path.join("assets", "ts_global_logo.webp")
    logo_b64 = get_base64_file(logo_path)

    st.markdown("""
<style>
[data-testid="stSidebar"] { display: none !important; }
[data-testid="collapsedControl"] { display: none !important; }
[data-testid="stHeader"] { background: transparent !important; border-bottom: none !important; height: 3rem !important; }

[data-testid="stMainBlockContainer"], .main .block-container {
    padding-top: 3.6rem !important;
    padding-bottom: 2.5rem !important;
    max-width: 1080px !important;
}

.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], section.main {
    background:
        radial-gradient(circle at 0% 0%, rgba(0, 114, 206, 0.07), transparent 45%),
        radial-gradient(circle at 100% 100%, rgba(41, 182, 246, 0.08), transparent 42%),
        var(--bg-light) !important;
}

@keyframes corpReveal {
    0% { opacity: 0; transform: translateY(14px); }
    100% { opacity: 1; transform: translateY(0); }
}
@keyframes btnSweep {
    0% { transform: translateX(-120%); }
    100% { transform: translateX(220%); }
}
@keyframes statusBeacon {
    0% { box-shadow: 0 0 0 0 rgba(41, 182, 246, 0.55); }
    70% { box-shadow: 0 0 0 7px rgba(41, 182, 246, 0); }
    100% { box-shadow: 0 0 0 0 rgba(41, 182, 246, 0); }
}

.exec-hero {
    background:
        linear-gradient(rgba(255, 255, 255, 0.03) 1px, transparent 1px),
        linear-gradient(90deg, rgba(255, 255, 255, 0.03) 1px, transparent 1px),
        linear-gradient(155deg, #1E293B 0%, #0F2744 52%, #00569E 100%);
    background-size: 28px 28px, 28px 28px, 100% 100%;
    border-radius: 18px;
    padding: 36px 34px;
    position: relative;
    overflow: hidden;
    border: 1px solid rgba(255, 255, 255, 0.10);
    box-shadow: 0 24px 48px rgba(15, 23, 42, 0.16);
    animation: corpReveal 0.34s cubic-bezier(0.22, 1, 0.36, 1) both;
}
.exec-hero::after {
    content: "";
    position: absolute;
    top: -80px; right: -80px;
    width: 240px; height: 240px;
    border-radius: 50%;
    background: radial-gradient(circle, rgba(41, 182, 246, 0.20), transparent 70%);
    pointer-events: none;
}
.exec-hero, .exec-hero h1, .exec-hero h2, .exec-hero h3, .exec-hero p, .exec-hero span, .exec-hero strong, .exec-hero div {
    color: #FFFFFF !important;
}
.exec-eyebrow {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
    text-transform: uppercase;
    color: #E2E8F0 !important;
    background: rgba(255, 255, 255, 0.08);
    border: 1px solid rgba(41, 182, 246, 0.32);
    padding: 5px 12px;
    border-radius: 999px;
    margin-bottom: 18px;
}
.exec-dot {
    width: 7px; height: 7px; border-radius: 50%;
    background: var(--brand-sky);
    animation: statusBeacon 2s infinite;
}
.exec-feature-row {
    display: flex;
    align-items: flex-start;
    gap: 13px;
    padding: 12px 14px;
    border-radius: 12px;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.09);
    margin-bottom: 10px;
    transition: transform 0.18s ease, background-color 0.18s ease, border-color 0.18s ease;
}
.exec-feature-row:hover {
    transform: translateX(4px);
    background: rgba(255, 255, 255, 0.09);
    border-color: rgba(41, 182, 246, 0.36);
}
.exec-icon-box {
    width: 34px;
    height: 34px;
    border-radius: 9px;
    background: rgba(41, 182, 246, 0.14);
    border: 1px solid rgba(41, 182, 246, 0.30);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    color: var(--brand-sky) !important;
}

.auth-card-top {
    background: var(--bg-main);
    border: 1px solid var(--border-light);
    border-top: 4px solid var(--brand-blue);
    border-bottom: none;
    border-radius: 18px 18px 0 0;
    padding: 30px 30px 14px 30px;
    animation: corpReveal 0.34s cubic-bezier(0.22, 1, 0.36, 1) both;
}
[data-testid="stForm"] {
    background: var(--bg-main) !important;
    border: 1px solid var(--border-light) !important;
    border-top: none !important;
    border-radius: 0 0 18px 18px !important;
    padding: 6px 30px 26px 30px !important;
    box-shadow: 0 20px 42px rgba(30, 41, 59, 0.07) !important;
    animation: corpReveal 0.34s cubic-bezier(0.22, 1, 0.36, 1) both;
}
[data-testid="stColumn"]:has(.auth-card-top) [data-testid="stVerticalBlock"] {
    gap: 0 !important;
}

.stTextInput input {
    background: var(--bg-light) !important;
    color: var(--text-dark) !important;
    border: 1.5px solid var(--border-light) !important;
    border-radius: 10px !important;
    padding: 11px 13px !important;
    font-size: 13.5px !important;
}
.stTextInput input:focus {
    background: var(--bg-main) !important;
    border-color: var(--brand-blue) !important;
    box-shadow: 0 0 0 3px rgba(0, 114, 206, 0.14) !important;
}

button[kind="primaryFormSubmit"],
button[data-testid="stBaseButton-primaryFormSubmit"],
button[data-testid="baseButton-primaryFormSubmit"],
[data-testid="stFormSubmitButton"] > button {
    background: linear-gradient(135deg, var(--brand-blue) 0%, var(--brand-blue-dark) 100%) !important;
    color: #FFFFFF !important;
    border: none !important;
    border-radius: 10px !important;
    padding: 12px 18px !important;
    font-size: 14px !important;
    font-weight: 700 !important;
    letter-spacing: 0.2px !important;
    box-shadow: 0 8px 18px rgba(0, 114, 206, 0.24) !important;
    position: relative !important;
    overflow: hidden !important;
    transition: transform 0.16s ease, box-shadow 0.16s ease !important;
}
[data-testid="stFormSubmitButton"] > button p,
button[kind="primaryFormSubmit"] p,
button[data-testid="stBaseButton-primaryFormSubmit"] p {
    color: #FFFFFF !important;
    font-weight: 700 !important;
}
[data-testid="stFormSubmitButton"] > button:hover {
    transform: translateY(-2px) !important;
    box-shadow: 0 12px 24px rgba(0, 86, 158, 0.30) !important;
}
[data-testid="stFormSubmitButton"] > button:active {
    transform: scale(0.98) !important;
}
[data-testid="stFormSubmitButton"] > button::after {
    content: "";
    position: absolute;
    top: 0; left: 0; width: 45%; height: 100%;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.22), transparent);
    transform: translateX(-120%);
    pointer-events: none;
}
[data-testid="stFormSubmitButton"] > button:hover::after {
    animation: btnSweep 0.55s ease forwards;
}
</style>
""", unsafe_allow_html=True)

    svg_users = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>'
    svg_shield = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>'
    svg_sync = '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/><path d="M16 16h5v5"/></svg>'
    svg_lock = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>'

    col_left, col_right = st.columns([1.12, 1], gap="large")

    with col_left:
        logo_html = (
            f'<div style="width: 44px; height: 44px; border-radius: 11px; background: #FFFFFF; padding: 4px; display:flex; align-items:center; justify-content:center; box-shadow: 0 4px 12px rgba(0,0,0,0.18);"><img src="data:image/webp;base64,{logo_b64}" width="34" style="display:block;" /></div>'
            if logo_b64
            else '<div style="width: 44px; height: 44px; border-radius: 11px; background: var(--brand-orange); color: #1E293B; display:flex; align-items:center; justify-content:center; font-weight:800; font-size:18px;">TS</div>'
        )

        st.markdown(f"""<div class="exec-hero">
<div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 24px; gap: 10px;">
<div style="display: flex; align-items: center; gap: 12px;">
{logo_html}
<div>
<div style="font-size: 17px; font-weight: 800; letter-spacing: -0.3px;">TS Global HRMS</div>
<div style="font-size: 11px; color: #CBD5E1 !important; font-weight: 500;">Enterprise Workforce &amp; Compliance Suite</div>
</div>
</div>
<span style="font-size: 10.5px; font-weight: 700; letter-spacing: 0.7px; color: #FFFFFF !important; border: 1px solid rgba(255,255,255,0.22); background: rgba(255,255,255,0.08); padding: 4px 10px; border-radius: 6px; white-space: nowrap;">ENTERPRISE</span>
</div>
<div class="exec-eyebrow"><span class="exec-dot"></span>Workforce &amp; Statutory Terminal</div>
<h2 style="font-size: 25px; font-weight: 800; line-height: 1.25; margin: 0 0 12px 0; letter-spacing: -0.4px;">Centralized HR Operations, Payroll &amp; Compliance Control.</h2>
<p style="font-size: 13px; color: #CBD5E1 !important; line-height: 1.6; margin: 0 0 22px 0;">Designed for industrial site execution, unified attendance synchronization, and statutory audit readiness across all client locations.</p>
<div class="exec-feature-row">
<div class="exec-icon-box">{svg_users}</div>
<div>
<div style="font-size: 13px; font-weight: 700;">Employee Lifecycle &amp; Payroll</div>
<div style="font-size: 11.5px; color: #CBD5E1 !important; margin-top: 2px;">Master onboarding, site-to-site transfers, advances, payroll &amp; bank batch exports.</div>
</div>
</div>
<div class="exec-feature-row">
<div class="exec-icon-box">{svg_shield}</div>
<div>
<div style="font-size: 13px; font-weight: 700;">HR Domain &amp; Statutory Compliance</div>
<div style="font-size: 11.5px; color: #CBD5E1 !important; margin-top: 2px;">Licenses, Forms A-D, Form 18, Form XIX salary slips, offers &amp; appointment letters.</div>
</div>
</div>
<div class="exec-feature-row" style="margin-bottom: 0;">
<div class="exec-icon-box">{svg_sync}</div>
<div>
<div style="font-size: 13px; font-weight: 700;">Biometric Attendance &amp; Role Governance</div>
<div style="font-size: 11.5px; color: #CBD5E1 !important; margin-top: 2px;">Smart Office SQL sync monitoring and role-enforced operational rights.</div>
</div>
</div>
<div style="margin-top: 22px; padding-top: 14px; border-top: 1px solid rgba(255,255,255,0.12); display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: #CBD5E1 !important;">
<span style="display:inline-flex; align-items:center; gap:6px;">{svg_lock} SHA-256 &amp; RBAC Enforced</span>
<span>Multi-Site Enterprise Operations</span>
</div>
</div>""", unsafe_allow_html=True)

    with col_right:
        st.markdown(f"""<div class="auth-card-top">
<div style="display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px;">
<span style="font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.9px; color: var(--brand-blue);">Authorized Access</span>
<span style="display: inline-flex; align-items: center; gap: 5px; font-size: 11px; color: var(--text-muted); font-weight: 600;">{svg_lock} Encrypted Session</span>
</div>
<h1 style="font-size: 25px; font-weight: 800; color: var(--text-dark); margin: 0 0 6px 0; letter-spacing: -0.4px;">Sign in to your account</h1>
<p style="font-size: 13px; color: var(--text-muted); margin: 0; line-height: 1.5;">Enter your assigned operator credentials to continue to the operations terminal.</p>
</div>""", unsafe_allow_html=True)

        with st.form("sellora_login_form"):
            username_input = st.text_input("Operator Username", placeholder="Enter username (e.g. admin)")
            password_input = st.text_input("Password", type="password", placeholder="Enter password")

            r1, r2 = st.columns([1.25, 1])
            with r1:
                st.checkbox("Keep signed in", value=True)
            with r2:
                st.markdown("<div style='text-align: right; font-size: 11.5px; color: var(--text-muted); padding-top: 9px;'>Role-audited login</div>", unsafe_allow_html=True)

            st.write("")
            submit_login = st.form_submit_button("Sign In", type="primary", use_container_width=True)

            if submit_login:
                u = username_input.strip().lower()
                p = password_input.strip()

                if not u or not p:
                    st.error("⚠️ Please enter both Operator Username and Password.")
                else:
                    users = load_users()
                    if u in users:
                        user = users[u]
                        if not user.get("active", True):
                            st.error("⛔ Account Suspended: Your access has been deactivated by Super Administrator.")
                        else:
                            expected_hash = user.get("password_hash")
                            given_hash = hash_password(p)

                            if given_hash == expected_hash or p == user.get("password"):
                                st.session_state["pending_username"] = user.get("username", u)
                                st.session_state["user_role"] = user.get("role", "super_admin")
                                st.session_state["user_display_name"] = user.get("full_name", u)
                                st.session_state["user_role_title"] = user.get("role_title", "Staff")
                                st.session_state["allowed_sites"] = user.get("allowed_sites", ["ALL"])
                                st.session_state["in_transition"] = True
                                st.rerun()
                            else:
                                st.error("❌ Invalid Password. Access Denied.")
                    else:
                        st.error("❌ Username not recognized. Please contact Super Administrator.")

        st.markdown("""
            <div style="margin-top: 14px; padding: 0 6px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 11.5px; color: var(--text-muted);">
                <span>&copy; 2026 TS Global HRMS &bull; All Rights Reserved</span>
                <span style="color: var(--brand-orange-hover); font-weight: 600;">Authorized Personnel Only</span>
            </div>
        """, unsafe_allow_html=True)

    st.markdown("""
<div style="margin-top: 34px; padding-top: 16px; border-top: 1px solid var(--border-light); text-align: center; line-height: 1.55;">
<div style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.9px; color: var(--text-muted); font-weight: 600;">Designed and Developed by</div>
<div style="font-size: 13.5px; font-weight: 800; color: var(--text-dark); margin-top: 2px;">Tarun Swami</div>
<div style="font-size: 11.5px; font-weight: 700; color: var(--brand-blue-dark);">Director of TS Global Services</div>
</div>
""", unsafe_allow_html=True)


def check_authentication():
    """Handles secure login, video transition animation, and session state validation."""
    if "authenticated" not in st.session_state:
        st.session_state["authenticated"] = False
        st.session_state["username"] = ""
        st.session_state["in_transition"] = False

    if st.session_state.get("in_transition"):
        render_login_transition()
        return False

    if not st.session_state["authenticated"]:
        render_login_form()
        return False

    return True
