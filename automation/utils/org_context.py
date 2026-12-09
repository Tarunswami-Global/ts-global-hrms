"""
Unified Global Organization Context (Entity -> Client -> Site -> Workforce: Manpower/Staff)
for TS Global HRMS. Bridges live Supabase Cloud governance with local entity metadata.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from automation.config import load_master_registry
from automation.utils.supabase_client import get_supabase_config

IST = ZoneInfo("Asia/Kolkata")

ENTITY_DEFAULTS = {
    "AIPL": {"name": "AAIKRUPA INFRATECH PVT. LTD.", "signatory": "Karman Gadhvi", "title": "Director"},
    "ASHAPURA": {"name": "ASHAPURA ENTERPRISES / INFRATECH", "signatory": "Tarun Swami", "title": "Authorized Signatory"},
    "PMT": {"name": "PM TRADERS", "signatory": "Tarun Swami", "title": "Proprietor / Director"},
    "GBBS": {"name": "GBBS (GUJARAT BULK BARITE & SOLUTIONS)", "signatory": "Tarun Swami", "title": "Managing Director"},
}


def get_entity_meta(entity_code: str | None) -> dict:
    code = (entity_code or "AIPL").strip().upper()
    reg = load_master_registry()
    entities = reg.get("entities", {})
    if code in entities:
        e = dict(entities[code])
        if code == "AIPL":
            e.setdefault("signatory_name", "Karman Gadhvi")
            e.setdefault("signatory_title", "Director")
        return e
    d = ENTITY_DEFAULTS.get(code, ENTITY_DEFAULTS["AIPL"])
    return {
        "id": code,
        "name": d["name"],
        "signatory_name": d["signatory"],
        "signatory_title": d["title"],
        "address": "Shop No. 18, Ashok Vatika, Dhrab Road, Mundra, Kutch, Gujarat - 370421",
        "cin": "N/A",
    }


def _month_options() -> list[str]:
    today = datetime.now(IST).date()
    base_ym = today.year * 12 + today.month - 1
    opts = [f"{(base_ym - i) // 12:04d}-{(base_ym - i) % 12 + 1:02d}" for i in range(-1, 12)]
    for fixed in ("2026-12", "2026-11"):
        if fixed not in opts:
            opts.append(fixed)
    return sorted(set(opts), reverse=True)


def get_active_cloud_store():
    """Returns CloudStore silently if authenticated (session JWT or service key), else None."""
    from automation.payroll.supabase_store import CloudStore

    _, _, svc_key = get_supabase_config()
    token = st.session_state.get("sb_access_token") or svc_key
    if not token:
        return None
    email = st.session_state.get("sb_user_email") or st.session_state.get("username") or "HR_ADMIN"
    try:
        return CloudStore(token, user_email=email)
    except Exception:
        return None


def get_live_snapshot_cached(month_year: str) -> dict | None:
    """Loads enterprise live Supabase snapshot once per session/rerun cycle or refresh."""
    store = get_active_cloud_store()
    if not store:
        return None
    cache_key = f"_org_snapshot_{month_year}_{st.session_state.get('_org_snap_ver', 0)}"
    if cache_key not in st.session_state:
        try:
            st.session_state[cache_key] = store.get_enterprise_live_snapshot(
                month_year,
                date_str=datetime.now(IST).strftime("%Y-%m-%d"),
            )
        except Exception:
            return None
    return st.session_state.get(cache_key)


def invalidate_org_snapshot():
    st.session_state["_org_snap_ver"] = int(st.session_state.get("_org_snap_ver", 0)) + 1


def drill_into_site(
    *,
    entity_code: str | None = None,
    client_id: int | None = None,
    site_id: int | None = None,
    workforce: str | None = None,
    nav_section: str = "Employee Lifecycle System",
    active_module: str | None = "View Master Employees",
):
    """Updates global scope & jumps directly into the target module."""
    if entity_code:
        st.session_state["scope_entity"] = entity_code
    if client_id is not None:
        st.session_state["scope_client_id"] = client_id
        st.session_state["lc_client_id"] = client_id
    if site_id is not None:
        st.session_state["scope_site_id"] = site_id
        st.session_state["lc_site_id"] = site_id
    if workforce:
        st.session_state["scope_workforce"] = workforce
        st.session_state["lc_workforce"] = workforce
    st.session_state["nav_selection"] = nav_section
    st.session_state["active_module"] = active_module
    st.rerun()


def get_global_scope() -> dict:
    """Returns current coordinated global scope dictionary."""
    return {
        "entity_code": st.session_state.get("scope_entity", "ALL"),
        "client_id": st.session_state.get("scope_client_id", "ALL"),
        "site_id": st.session_state.get("scope_site_id", "ALL"),
        "workforce": st.session_state.get("scope_workforce", "ALL"),
        "month_year": st.session_state.get("scope_month_year", "2026-12"),
    }


def render_global_scope_bar(allowed_sites: list[str] | None = None) -> dict:
    """
    Renders the unified Enterprise Global Scope Bar (Entity -> Client -> Site -> Workforce -> Month)
    using live Supabase data when signed in, falling back smoothly to registry metadata.
    """
    m_opts = _month_options()
    cur_month = st.session_state.get("scope_month_year")
    if cur_month not in m_opts:
        cur_month = "2026-12" if "2026-12" in m_opts else m_opts[0]
        st.session_state["scope_month_year"] = cur_month

    snap = get_live_snapshot_cached(cur_month)
    if snap:
        clients = snap["clients"]
        sites = snap["sites"]
    else:
        reg = load_master_registry()
        reg_clients = reg.get("clients") or {}
        reg_sites = reg.get("sites") or {}
        clients = [
            {
                "client_id": cid,
                "client_code": cid,
                "client_name": c.get("name", cid),
                "entity_code": c.get("entity_id", "AIPL"),
            }
            for cid, c in reg_clients.items()
        ]
        sites = [
            {
                "site_id": sc,
                "site_code": sc,
                "site_name": s.get("site_name", sc),
                "client_id": s.get("client_id", "ADANI_MPL"),
                "entity_code": s.get("entity_id", "AIPL"),
            }
            for sc, s in reg_sites.items()
        ]

    if allowed_sites and "ALL" not in allowed_sites and sites:
        allowed_upper = {x.upper() for x in allowed_sites}
        restricted = [s for s in sites if s["site_code"].upper() in allowed_upper or s["site_name"].upper() in allowed_upper]
        if restricted:
            sites = restricted

    entity_codes = ["ALL"] + sorted({
        *(ENTITY_DEFAULTS.keys()),
        *(s.get("entity_code") or "AIPL" for s in sites),
    })

    with st.container(border=True):
        c_ent, c_cli, c_site, c_wf, c_mon, c_ref = st.columns([0.9, 1.3, 1.5, 1.0, 0.9, 0.45], vertical_alignment="bottom")

        with c_ent:
            cur_ent = st.session_state.get("scope_entity", "ALL")
            if cur_ent not in entity_codes:
                cur_ent = "ALL"
            sel_ent = st.selectbox("Entity", entity_codes, index=entity_codes.index(cur_ent), key="g_scope_ent")
            st.session_state["scope_entity"] = sel_ent

        # Filter clients by selected entity if sites/clients exist
        if sel_ent != "ALL":
            ent_cids = {s["client_id"] for s in sites if (s.get("entity_code") or "AIPL") == sel_ent} | {
                c["client_id"] for c in clients if (c.get("entity_code") or "AIPL") == sel_ent
            }
            scoped_clients = [c for c in clients if c["client_id"] in ent_cids]
        else:
            scoped_clients = clients

        cli_opts = ["ALL"] + [c["client_id"] for c in scoped_clients]
        cli_map = {c["client_id"]: f"{c['client_code']} — {c['client_name']}" for c in scoped_clients}
        with c_cli:
            cur_cid = st.session_state.get("scope_client_id", "ALL")
            if cur_cid not in cli_opts:
                cur_cid = "ALL"
            sel_cid = st.selectbox(
                "Client",
                cli_opts,
                index=cli_opts.index(cur_cid),
                format_func=lambda v: "All Clients" if v == "ALL" else cli_map.get(v, str(v)),
                key="g_scope_cli",
            )
            st.session_state["scope_client_id"] = sel_cid

        # Filter sites by Entity & Client
        scoped_sites = [
            s for s in sites
            if (sel_ent == "ALL" or (s.get("entity_code") or "AIPL") == sel_ent)
            and (sel_cid == "ALL" or s["client_id"] == sel_cid)
        ]
        site_opts = ["ALL"] + [s["site_id"] for s in scoped_sites]
        site_map = {s["site_id"]: f"{s['site_code']} ({s.get('entity_code', 'AIPL')})" for s in scoped_sites}
        with c_site:
            cur_sid = st.session_state.get("scope_site_id", "ALL")
            if cur_sid not in site_opts:
                cur_sid = "ALL"
            sel_sid = st.selectbox(
                "Site / Project",
                site_opts,
                index=site_opts.index(cur_sid),
                format_func=lambda v: f"All Sites ({len(scoped_sites)})" if v == "ALL" else site_map.get(v, str(v)),
                key="g_scope_site",
            )
            st.session_state["scope_site_id"] = sel_sid

        wf_opts = ["ALL", "MANPOWER", "STAFF"]
        with c_wf:
            cur_wf = st.session_state.get("scope_workforce", "ALL")
            if cur_wf not in wf_opts:
                cur_wf = "ALL"
            sel_wf = st.selectbox(
                "Workforce",
                wf_opts,
                index=wf_opts.index(cur_wf),
                format_func=lambda w: {"ALL": "All (Manpower + Staff)", "MANPOWER": "Manpower (Workers)", "STAFF": "Staff (Salaried)"}[w],
                key="g_scope_wf",
            )
            st.session_state["scope_workforce"] = sel_wf
            st.session_state["lc_workforce"] = sel_wf

        with c_mon:
            sel_mon = st.selectbox(
                "Month",
                m_opts,
                index=m_opts.index(cur_month),
                key="g_scope_mon",
            )
            st.session_state["scope_month_year"] = sel_mon
            st.session_state["lc_month_year"] = sel_mon

        with c_ref:
            if st.button(":material/refresh:", key="g_scope_refresh", help="Refresh live Supabase snapshot", width="stretch"):
                invalidate_org_snapshot()
                st.rerun()

    # Keep lifecycle context aligned with chosen concrete Client/Site if single chosen
    if sel_cid != "ALL":
        st.session_state["lc_client_id"] = sel_cid
    if sel_sid != "ALL":
        s_obj = next((x for x in sites if x["site_id"] == sel_sid), None)
        if s_obj:
            st.session_state["lc_client_id"] = s_obj["client_id"]
            st.session_state["lc_site_id"] = sel_sid

    return {
        "entity_code": sel_ent,
        "client_id": sel_cid,
        "site_id": sel_sid,
        "workforce": sel_wf,
        "month_year": sel_mon,
        "snapshot": snap,
        "scoped_sites": scoped_sites,
    }
