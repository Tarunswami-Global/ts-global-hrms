import streamlit as st
from automation.config import load_master_registry
from automation.utils.org_context import get_entity_meta, get_global_scope, get_live_snapshot_cached


def _load_live_org_maps():
    """Fetches Supabase client/site maps merged cleanly over master_registry.json."""
    reg = load_master_registry()
    reg_entities = dict(reg.get("entities") or {})
    reg_clients = dict(reg.get("clients") or {})
    reg_sites = dict(reg.get("sites") or {})
    scope = get_global_scope()

    try:
        snap = get_live_snapshot_cached(scope.get("month_year") or "2026-12")
    except Exception:
        snap = None

    if not snap:
        return reg_entities, reg_clients, reg_sites, scope, None

    sb_clients = {c["client_id"]: c for c in (snap.get("clients") or [])}
    raw_stats = snap.get("site_stats") or []
    sb_stats = {b["site_id"]: b for b in raw_stats} if isinstance(raw_stats, list) else raw_stats

    merged_clients = dict(reg_clients)
    for cid, c in sb_clients.items():
        ccode = c.get("client_code") or f"CLIENT-{cid}"
        prev = dict(merged_clients.get(ccode) or {})
        prev.update({
            "client_id": cid,
            "client_code": ccode,
            "name": c.get("client_name") or prev.get("name") or ccode,
            "short_name": ccode,
            "rc_no": c.get("rc_no") or prev.get("rc_no", ""),
            "entity_code": c.get("entity_code") or prev.get("entity_code", "AIPL"),
        })
        merged_clients[ccode] = prev

    merged_sites = dict(reg_sites)
    for s in (snap.get("sites") or []):
        scode = s.get("site_code")
        if not scode:
            continue
        cid = s.get("client_id")
        c_row = sb_clients.get(cid) or {}
        ccode = c_row.get("client_code") or "ADANI_MPL"
        st_stat = sb_stats.get(s.get("site_id")) or {}
        prev = dict(merged_sites.get(scode) or {})
        cap = int(s.get("labour_cap") or prev.get("labour_cap") or 250)
        active = int(st_stat.get("active_total", prev.get("active_headcount") or 0))
        prev.update({
            "site_id": s.get("site_id"),
            "supabase_client_id": cid,
            "site_code": scode,
            "site_name": s.get("site_name") or prev.get("site_name") or scode,
            "site_location": s.get("site_location") or prev.get("site_location") or s.get("site_name") or scode,
            "nature_of_work": s.get("nature_of_work") or prev.get("nature_of_work") or "Mechanical & Structural Execution",
            "entity_id": s.get("entity_code") or c_row.get("entity_code") or prev.get("entity_id") or "AIPL",
            "client_id": ccode,
            "po_no": s.get("po_no") or prev.get("po_no") or "N/A",
            "clra_license_no": s.get("clra_license_no") or prev.get("clra_license_no") or "N/A",
            "labour_cap": cap,
            "active_headcount": active,
            "manpower_active": int(st_stat.get("manpower_active", 0)),
            "staff_active": int(st_stat.get("staff_active", 0)),
        })
        merged_sites[scode] = prev

    return reg_entities, merged_clients, merged_sites, scope, snap


def render_entity_site_selector(key_prefix="global", selected_site_default=None):
    """
    Unified selector for Issuing Entity and Operating Project Site backed by
    live Supabase Cloud governance + master_registry.json fallback.
    """
    entities, clients, sites, scope, snap = _load_live_org_maps()

    # Filter sites cleanly when Global Scope Entity/Client/Site is pinned
    scoped_site_keys = list(sites.keys()) if sites else ["POCKET-4-PIPING"]
    if scope.get("entity_code") and scope["entity_code"] != "ALL":
        by_ent = [k for k in scoped_site_keys if (sites[k].get("entity_id") or "AIPL").upper() == scope["entity_code"]]
        if by_ent:
            scoped_site_keys = by_ent
    if scope.get("client_id") not in (None, "", "ALL"):
        by_cli = [k for k in scoped_site_keys if sites[k].get("supabase_client_id") == scope["client_id"]]
        if by_cli:
            scoped_site_keys = by_cli

    st.markdown("""
        <div style="background: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 12px; padding: 14px 18px; margin-bottom: 16px;">
            <div style="font-size: 11px; text-transform: uppercase; letter-spacing: 1px; color: #64748B; font-weight: 700; margin-bottom: 6px;">
                🏢 Issuing Company Entity & Client Project Site (Live Cloud Registry)
            </div>
    """, unsafe_allow_html=True)

    c1, c2 = st.columns(2)

    with c1:
        entity_keys = list(entities.keys()) if entities else ["AIPL"]
        ent_default_idx = 0
        if scope.get("entity_code") and scope["entity_code"] in entity_keys:
            ent_default_idx = entity_keys.index(scope["entity_code"])

        def format_entity(k):
            ent = get_entity_meta(k)
            return f"{ent.get('name', k)} ({ent.get('signatory_name', 'Authorized Signatory')})"

        selected_ent_key = st.selectbox(
            "Issuing Company Entity",
            entity_keys,
            index=ent_default_idx,
            format_func=format_entity,
            key=f"{key_prefix}_entity_sel",
        )
        ent_obj = get_entity_meta(selected_ent_key)
        sig_name = ent_obj.get("signatory_name", "Karman Gadhvi" if selected_ent_key == "AIPL" else "Tarun Swami")
        sig_title = ent_obj.get("signatory_title", "Director" if selected_ent_key == "AIPL" else "Authorized Signatory / Managing Director")
        st.caption(f"✍️ Signatory: **{sig_name}** ({sig_title}) • CIN: <code>{ent_obj.get('cin', 'N/A')}</code>", unsafe_allow_html=True)

    with c2:
        site_keys = scoped_site_keys
        default_idx = 0
        if scope.get("site_id") not in (None, "", "ALL"):
            for i, k in enumerate(site_keys):
                if sites[k].get("site_id") == scope["site_id"]:
                    default_idx = i
                    break
        if default_idx == 0 and selected_site_default:
            for i, k in enumerate(site_keys):
                if selected_site_default.upper() in k.upper() or selected_site_default.upper() in sites[k].get("site_name", "").upper():
                    default_idx = i
                    break

        def format_site(k):
            s = sites.get(k, {})
            c_obj = clients.get(s.get("client_id", ""), {})
            c_name = c_obj.get("short_name", s.get("client_id", ""))
            return f"{k} — {s.get('site_name', k)[:38]} ({c_name})"

        selected_site_code = st.selectbox(
            "Operating Project Site",
            site_keys,
            index=default_idx,
            format_func=format_site,
            key=f"{key_prefix}_site_sel",
        )
        site_obj = sites.get(selected_site_code, {})
        client_obj = clients.get(site_obj.get("client_id", ""), {})

        cap = int(site_obj.get("labour_cap", 250))
        active = int(site_obj.get("active_headcount", 0))
        headroom = cap - active

        cap_color = "#10B981" if headroom > 10 else ("#F59E0B" if headroom > 0 else "#EF4444")
        mp_st_note = (
            f" [{site_obj.get('manpower_active', 0)} MP / {site_obj.get('staff_active', 0)} Staff]"
            if snap else ""
        )
        st.caption(
            f"🛡️ Client: **{client_obj.get('name', 'Adani MPL')}** • CLRA Cap: **{active}/{cap}**{mp_st_note} "
            f"(<span style='color:{cap_color}; font-weight:700;'>{headroom:+d} slots</span>)",
            unsafe_allow_html=True,
        )

    st.markdown("</div>", unsafe_allow_html=True)

    return {
        "entity_id": selected_ent_key,
        "company_name": ent_obj.get("name", "AAIKRUPA INFRATECH PVT. LTD."),
        "company_address": ent_obj.get("address", "Shop No. 18, Ashok Vatika, Dhrab Road, Mundra, Kutch, Gujarat - 370421"),
        "cin": ent_obj.get("cin", "U45201GJ2020PTC114920"),
        "gstin": ent_obj.get("gstin", ""),
        "pf_code": ent_obj.get("pf_code", ""),
        "esic_code": ent_obj.get("esic_code", ""),
        "signatory_name": sig_name,
        "signatory_title": sig_title,
        "site_code": selected_site_code,
        "site_name": site_obj.get("site_name", selected_site_code),
        "site_location": site_obj.get("site_location", "Mundra Petrochem Complex, Adani Port SEZ, Mundra, Kutch"),
        "nature_of_work": site_obj.get("nature_of_work", "Mechanical & Structural Execution"),
        "client_id": site_obj.get("client_id", "ADANI_MPL"),
        "client_name": client_obj.get("name", "M/S. MUNDRA PETROCHEM LIMITED"),
        "client_rc": client_obj.get("rc_no", ""),
        "po_no": site_obj.get("po_no", "PO-ADANI-MPL-2026-881"),
        "clra_license_no": site_obj.get("clra_license_no", "1199597230"),
        "headroom": headroom,
        "supabase_client_id": site_obj.get("supabase_client_id"),
        "supabase_site_id": site_obj.get("site_id"),
        "active_headcount": active,
        "labour_cap": cap,
    }

def _cloud_bundle_to_legacy_dict(b: dict, clients_by_id: dict, sites_by_id: dict) -> dict:
    """Normalizes a Supabase flat profile or bundle for all HR Letter and Registry widgets."""
    p = b.get("profile") or b
    k = b.get("kyc") or b
    s = b.get("salary") or b
    sid = p.get("site_id")
    cid = p.get("client_id")
    s_row = sites_by_id.get(sid) or {}
    c_row = clients_by_id.get(cid) or {}
    mtype = (p.get("manpower_type") or "WORKER").upper()
    wf_track = "STAFF" if mtype == "STAFF" else "MANPOWER"
    lc_status = str(p.get("lifecycle_status") or "ACTIVE").upper()
    norm_status = "exited" if lc_status in ("EXITED", "INACTIVE", "TERMINATED") else ("offered" if lc_status == "ONBOARDING" else "active")
    bank_label = f"{str(k.get('bank_name') or '').strip()} - {str(k.get('account_no') or '').strip()}".strip(" -")
    code = p.get("employee_code", "")
    return {
        "emp_id": code,
        "employee_id": p.get("employee_id"),
        "punch_id": p.get("punch_code") or p.get("gate_pass_id") or code,
        "name": str(p.get("full_name") or "").strip().upper(),
        "father_name": str(p.get("father_name") or "").strip().upper(),
        "designation": str(p.get("designation") or "FITTER").strip().upper(),
        "department": p.get("department") or "Projects & Execution",
        "doj": p.get("doj") or "",
        "dor": p.get("dor") or "",
        "gross_salary": float(s.get("gross_salary") or p.get("gross_salary") or 0.0),
        "basic": float(s.get("basic_vda") or s.get("basic") or 0.0),
        "hra": float(s.get("hra") or 0.0),
        "special_allowance": float(s.get("other_earnings") or s.get("special_allowance") or 0.0),
        "bank_account": bank_label,
        "account_no": k.get("account_no") or "",
        "ifsc_code": k.get("ifsc_code") or "",
        "uan": k.get("uan_no") or "",
        "esic_no": k.get("esic_ip_no") or "",
        "aadhar_no": k.get("aadhaar_no") or "",
        "pan_no": k.get("pan_no") or "",
        "entity_id": s_row.get("entity_code") or c_row.get("entity_code") or "AIPL",
        "client_id": c_row.get("client_code") or cid,
        "supabase_client_id": cid,
        "site_id": sid,
        "site_code": s_row.get("site_code") or "",
        "site_name": s_row.get("site_name") or "",
        "site_location": s_row.get("site_location") or s_row.get("site_name") or "",
        "manpower_type": mtype,
        "workforce_track": wf_track,
        "status": norm_status,
        "lifecycle_status": lc_status,
        "source": "supabase_cloud",
    }


def render_employee_selector_widget(filter_status=None, filter_site=None, key_prefix="emp"):
    """
    Reusable dropdown widget backed by Live Supabase Cloud Roster (filtered by Global Scope
    Entity / Client / Site / Workforce) with seamless fallback to local Employee Master.
    """
    from automation.utils.employee_master import load_employees

    scope = get_global_scope()
    try:
        snap = get_live_snapshot_cached(scope.get("month_year") or "2026-12")
    except Exception:
        snap = None

    emps = {}
    if snap and snap.get("employees"):
        c_by_id = {c["client_id"]: c for c in (snap.get("clients") or [])}
        s_by_id = {s["site_id"]: s for s in (snap.get("sites") or [])}
        for b in snap["employees"]:
            rec = _cloud_bundle_to_legacy_dict(b, c_by_id, s_by_id)
            if rec.get("emp_id"):
                emps[rec["emp_id"]] = rec
        # Include any local-only 'offered' candidates when requested by Appointment workflow
        req_statuses = filter_status if isinstance(filter_status, list) else ([filter_status] if filter_status else [])
        if not req_statuses or "offered" in req_statuses:
            for lk, lv in (load_employees() or {}).items():
                if lv.get("status") == "offered" and lk not in emps:
                    emps[lk] = lv
    else:
        emps = load_employees()

    if not emps:
        return None

    def _matches(v: dict) -> bool:
        if filter_status and v.get("status") not in (filter_status if isinstance(filter_status, list) else [filter_status]):
            return False
        if scope.get("entity_code") and scope["entity_code"] != "ALL":
            if str(v.get("entity_id") or "").upper() != scope["entity_code"]:
                return False
        if scope.get("client_id") not in (None, "", "ALL") and v.get("supabase_client_id") is not None:
            if v.get("supabase_client_id") != scope["client_id"]:
                return False
        if scope.get("site_id") not in (None, "", "ALL") and v.get("site_id") is not None:
            if v.get("site_id") != scope["site_id"]:
                return False
        wf = (scope.get("workforce") or "ALL").upper()
        if wf in ("MANPOWER", "STAFF"):
            rec_wf = v.get("workforce_track") or ("STAFF" if str(v.get("employee_category") or "").upper() == "STAFF" else "MANPOWER")
            if rec_wf != wf:
                return False
        if filter_site:
            sc_u = str(v.get("site_code", "")).upper()
            sl_u = str(v.get("site_location", "")).upper()
            if filter_site.upper() not in sc_u and filter_site.upper() not in sl_u:
                return False
        return True

    filtered_emps = {k: v for k, v in emps.items() if _matches(v)}
    if not filtered_emps:
        # Broaden by dropping site/workforce lock if caller-strict status still has candidates
        filtered_emps = {
            k: v for k, v in emps.items()
            if not filter_status or v.get("status") in (filter_status if isinstance(filter_status, list) else [filter_status])
        } or emps

    options = ["-- Select from Live Supabase Employee Roster --"] + list(filtered_emps.keys())

    def format_emp(k):
        if k == options[0]:
            return k
        e = filtered_emps[k]
        status_badge = "🟢" if e.get("status") == "active" else ("🟡" if e.get("status") == "offered" else ("🔵" if e.get("status") == "confirmed" else "⚪"))
        wf_tag = "STAFF" if (e.get("workforce_track") == "STAFF" or str(e.get("manpower_type") or "").upper() == "STAFF") else "MP"
        site_tag = e.get("site_code") or "SITE"
        return f"{status_badge} [{wf_tag} • {site_tag}] {e.get('name', '')} ({e.get('designation', '')} • Code: {e.get('emp_id', k)} • ₹{e.get('gross_salary', 0):,.0f})"

    sel_key = st.selectbox(
        "⚡ Fast-Fill from Live Cloud Employee Master",
        options,
        format_func=format_emp,
        key=f"{key_prefix}_master_dropdown",
    )

    if sel_key != options[0]:
        return filtered_emps[sel_key]
    return None
