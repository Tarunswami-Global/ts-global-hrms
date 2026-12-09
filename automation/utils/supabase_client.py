import os
from datetime import datetime
from zoneinfo import ZoneInfo
import requests
import streamlit as st
from supabase import create_client

DEFAULT_SUPABASE_URL = "https://ykrminwwcxpijgdiookw.supabase.co"
DEFAULT_SUPABASE_KEY = "sb_publishable_gOyi-vi9kQKO_vZyzTX-kQ__VGuQFQL"
IST = ZoneInfo("Asia/Kolkata")


def get_supabase_config():
    """Reads Supabase URL, publishable key, and optional service_role key from secrets/env."""
    url = os.environ.get("SUPABASE_URL", "").strip()
    pub_key = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "").strip() or os.environ.get("SUPABASE_ANON_KEY", "").strip()
    svc_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()

    try:
        secrets = st.secrets
        url = url or str(secrets.get("SUPABASE_URL", "")).strip()
        pub_key = pub_key or str(secrets.get("SUPABASE_PUBLISHABLE_KEY", "") or secrets.get("SUPABASE_ANON_KEY", "")).strip()
        svc_key = svc_key or str(secrets.get("SUPABASE_SERVICE_ROLE_KEY", "")).strip()
    except Exception:
        pass

    return (
        url or DEFAULT_SUPABASE_URL,
        pub_key or DEFAULT_SUPABASE_KEY,
        svc_key,
    )


def get_supabase_client():
    """
    Returns an authenticated Supabase client plus mode ('service_role' | 'user' | 'unauthenticated').
    Never exposes or writes service_role key to non-ignored files.
    """
    url, pub_key, svc_key = get_supabase_config()
    if svc_key:
        client = create_client(url, svc_key)
        return client, "service_role", url, svc_key

    client = create_client(url, pub_key)
    access_token = st.session_state.get("sb_access_token")
    refresh_token = st.session_state.get("sb_refresh_token")
    if access_token:
        try:
            client.auth.set_session(access_token, refresh_token or "")
            return client, "user", url, access_token
        except Exception:
            st.session_state.pop("sb_access_token", None)
            st.session_state.pop("sb_refresh_token", None)

    return client, "unauthenticated", url, pub_key


def sign_in_supabase(email: str, password: str):
    """Signs in against Supabase Auth and bootstraps first admin if needed."""
    url, pub_key, _ = get_supabase_config()
    client = create_client(url, pub_key)
    res = client.auth.sign_in_with_password({"email": email.strip(), "password": password})
    if res.session:
        st.session_state["sb_access_token"] = res.session.access_token
        st.session_state["sb_refresh_token"] = res.session.refresh_token
        st.session_state["sb_user_email"] = res.user.email if res.user else email.strip()
        try:
            client.rpc("bootstrap_first_admin", {}).execute()
        except Exception:
            pass
    return res


def sign_up_supabase(email: str, password: str):
    """Creates a Supabase Auth account (first account becomes admin+hr via bootstrap_first_admin)."""
    url, pub_key, _ = get_supabase_config()
    client = create_client(url, pub_key)
    res = client.auth.sign_up({"email": email.strip(), "password": password})
    if res.session:
        st.session_state["sb_access_token"] = res.session.access_token
        st.session_state["sb_refresh_token"] = res.session.refresh_token
        st.session_state["sb_user_email"] = res.user.email if res.user else email.strip()
        try:
            client.rpc("bootstrap_first_admin", {}).execute()
        except Exception:
            pass
    return res


def sign_out_supabase():
    st.session_state.pop("sb_access_token", None)
    st.session_state.pop("sb_refresh_token", None)
    st.session_state.pop("sb_user_email", None)


def invoke_edge_function(fn_name: str, payload: dict):
    """Invokes a Supabase Edge Function using the active service_role or user JWT."""
    _, mode, url, token = get_supabase_client()
    if mode == "unauthenticated":
        return False, {"error": "Please sign in to Supabase or configure SUPABASE_SERVICE_ROLE_KEY."}

    endpoint = f"{url.rstrip('/')}/functions/v1/{fn_name}"
    _, pub_key, _ = get_supabase_config()
    headers = {
        "Authorization": f"Bearer {token}",
        "apikey": pub_key,
        "Content-Type": "application/json",
    }
    try:
        resp = requests.post(endpoint, json=payload or {}, headers=headers, timeout=35)
        try:
            data = resp.json()
        except Exception:
            data = {"raw": resp.text}
        return resp.ok, data
    except Exception as exc:
        return False, {"error": str(exc)}


def trigger_smartoffice_sync(from_date: str, to_date: str, recalculate: bool = True):
    """Triggers sync-smartoffice-logs Edge Function."""
    return invoke_edge_function(
        "sync-smartoffice-logs",
        {"fromDate": from_date, "toDate": to_date, "recalculate": recalculate},
    )


def call_smartoffice_admin(action: str, payload: dict):
    """Calls smartoffice-admin Edge Function proxy."""
    return invoke_edge_function(
        "smartoffice-admin",
        {"action": action, "payload": payload},
    )


def recalculate_attendance(from_date: str, to_date: str, employee_id=None):
    """Runs public.recalculate_daily_attendance RPC in Supabase."""
    client, mode, _, _ = get_supabase_client()
    if mode == "unauthenticated":
        return False, "Not authenticated with Supabase."
    params = {"p_from_date": from_date, "p_to_date": to_date}
    if employee_id is not None:
        params["p_employee_id"] = int(employee_id)
    try:
        res = client.rpc("recalculate_daily_attendance", params).execute()
        return True, res.data
    except Exception as exc:
        return False, str(exc)


def _paginated_fetch(query_builder, page_size: int = 1000, max_rows: int = 10000) -> list[dict]:
    """Fetches all matching rows across PostgREST 1000-row pages cleanly."""
    rows: list[dict] = []
    offset = 0
    while offset < max_rows:
        batch = query_builder().range(offset, offset + page_size - 1).execute().data or []
        rows.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size
    return rows


def fetch_attendance_dataset(month_str: str):
    """Fetches employees, month daily_attendance, shifts, devices, leaves, holidays, and sync_logs."""
    client, mode, _, _ = get_supabase_client()
    if mode == "unauthenticated":
        return None

    year_s, mon_s = month_str.split("-")
    year, month = int(year_s), int(mon_s)
    if month == 12:
        next_m = f"{year + 1}-01-01"
    else:
        next_m = f"{year}-{month + 1:02d}-01"
    month_start = f"{month_str}-01"

    emps = _paginated_fetch(
        lambda: client.table("employees")
        .select("*, departments(short_name), designations(designation_name), locations(location_code)")
        .order("id")
    )
    daily = _paginated_fetch(
        lambda: client.table("daily_attendance")
        .select("*")
        .gte("attendance_date", month_start)
        .lt("attendance_date", next_m)
        .order("attendance_date", desc=True)
        .order("employee_id")
    )
    shifts = client.table("shifts").select("*").order("id").execute().data or []
    shift_assigns = _paginated_fetch(
        lambda: client.table("employee_shift_assignments")
        .select("employee_id, shift_id, effective_from, shifts(code, name)")
        .order("effective_from", desc=True)
    )
    devices = (
        client.table("biometric_devices")
        .select("*, locations(location_code)")
        .order("id")
        .execute()
        .data
        or []
    )
    departments = client.table("departments").select("*").order("short_name").execute().data or []
    designations = client.table("designations").select("*").order("designation_name").execute().data or []
    locations = client.table("locations").select("*").order("location_code").execute().data or []
    companies = client.table("companies").select("*").order("short_name").execute().data or []
    holidays = client.table("holidays").select("*").order("holiday_date").execute().data or []
    leave_types = client.table("leave_types").select("*").order("id").execute().data or []
    leave_balances = _paginated_fetch(
        lambda: client.table("leave_balances")
        .select("*, leave_types(code)")
        .eq("year", year)
        .order("id")
    )
    leave_requests = (
        client.table("leave_requests")
        .select("*, employees!leave_requests_employee_id_fkey(full_name, employee_code), leave_types(code)")
        .order("created_at", desc=True)
        .limit(50)
        .execute()
        .data
        or []
    )
    sync_logs = (
        client.table("sync_logs")
        .select("*")
        .order("started_at", desc=True)
        .limit(20)
        .execute()
        .data
        or []
    )
    raw_logs = _paginated_fetch(
        lambda: client.table("attendance_logs")
        .select("employee_id, employee_code, log_date, serial_number, punch_direction")
        .gte("log_date", f"{month_start}T00:00:00+05:30")
        .lt("log_date", f"{next_m}T00:00:00+05:30")
        .order("log_date", desc=True),
        max_rows=5000,
    )

    latest_shift = {}
    for a in shift_assigns:
        eid = a.get("employee_id")
        if eid not in latest_shift:
            latest_shift[eid] = (a.get("shifts") or {}).get("code", "GS")

    for e in emps:
        e["department_name"] = (e.get("departments") or {}).get("short_name", "")
        e["designation_name"] = (e.get("designations") or {}).get("designation_name", "")
        e["location_code"] = (e.get("locations") or {}).get("location_code", "MPL")
        e["default_shift_code"] = latest_shift.get(e["id"], "GS")

    return {
        "employees": emps,
        "daily_attendance": daily,
        "shifts": shifts,
        "devices": devices,
        "departments": departments,
        "designations": designations,
        "locations": locations,
        "companies": companies,
        "holidays": holidays,
        "leave_types": leave_types,
        "leave_balances": leave_balances,
        "leave_requests": leave_requests,
        "sync_logs": sync_logs,
        "raw_logs": raw_logs,
    }


def upsert_employee_in_supabase(record: dict, shift_id: int = None, event_type: str = None):
    """Creates or updates an employee in Supabase (used by Add Employee & Attendance Lifecycle)."""
    client, mode, _, _ = get_supabase_client()
    if mode == "unauthenticated":
        return False, "Not authenticated with Supabase."
    try:
        res = (
            client.table("employees")
            .upsert(record, on_conflict="employee_code")
            .execute()
        )
        rows = res.data or []
        emp_id = rows[0]["id"] if rows else None
        if emp_id and shift_id:
            client.table("employee_shift_assignments").upsert(
                {
                    "employee_id": emp_id,
                    "shift_id": int(shift_id),
                    "effective_from": record.get("doj") or datetime.now(IST).strftime("%Y-%m-%d"),
                    "weekly_off_days": [0],
                },
                on_conflict="employee_id,effective_from",
            ).execute()
        if emp_id and event_type:
            client.table("employee_lifecycle_events").insert(
                {
                    "employee_id": emp_id,
                    "event_type": event_type,
                    "effective_date": record.get("dor") or record.get("doj") or datetime.now(IST).strftime("%Y-%m-%d"),
                    "new_data": record,
                    "remarks": "Synced from TS Global HRMS",
                }
            ).execute()
        return True, emp_id
    except Exception as exc:
        return False, str(exc)


def sync_manpower_ops_from_supabase(manpower_ops: dict, save_fn, dataset: dict, selected_date: str):
    """Updates manpower_ops['smart_office_sync'] telemetry from live Supabase sync_logs & daily_attendance."""
    if not dataset:
        return
    sync_logs = dataset.get("sync_logs", [])
    last = sync_logs[0] if sync_logs else None
    daily = dataset.get("daily_attendance", [])
    today_rows = [r for r in daily if r.get("attendance_date") == selected_date]
    present_cnt = sum(1 for r in today_rows if r.get("status") in ("PRESENT", "LATE", "WOP", "ON_DUTY"))

    sync_info = manpower_ops.setdefault("smart_office_sync", {})
    sync_info["api_endpoint"] = "http://103.145.9.201:89/api/v2/WebAPI/GetDeviceLogs"
    sync_info["sql_server"] = "Supabase Postgres (ykrminwwcxpijgdiookw)"
    if last:
        sync_info["api_state"] = "SYNCED" if last.get("status") == "SUCCESS" else "ERROR"
        ts_raw = last.get("completed_at") or last.get("started_at") or ""
        try:
            dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")).astimezone(IST)
            ts_fmt = dt.strftime("%d %b %Y, %I:%M %p")
        except Exception:
            ts_fmt = ts_raw
        sync_info["last_api_sync"] = ts_fmt
        sync_info["last_sql_update"] = ts_fmt
        sync_info["last_punch_count"] = int(last.get("records_fetched") or 0)
        sync_info["last_error"] = last.get("error_message") or ""
    sync_info["live_present_68"] = present_cnt
    save_fn(manpower_ops)


def get_monthly_payroll_summary(month_str: str, monthly_working_days: int | None = None):
    """Computes live monthly Paid Days & OT hours from Supabase for Payroll Manager (Mon-Sat dynamic + WOP->OT)."""
    dataset = fetch_attendance_dataset(month_str)
    if not dataset:
        return None
    if monthly_working_days is None:
        import calendar
        y_s, m_s = month_str.split("-")
        y_i, m_i = int(y_s), int(m_s)
        dim = calendar.monthrange(y_i, m_i)[1]
        sundays = sum(1 for d in range(1, dim + 1) if datetime(y_i, m_i, d).weekday() == 6)
        monthly_working_days = max(1, dim - sundays)
    emps = dataset["employees"]
    daily_map = {}
    for r in dataset["daily_attendance"]:
        daily_map.setdefault(r["employee_id"], []).append(r)

    rows = []
    total_ot_hrs = 0.0
    total_paid_days = 0.0
    for e in emps:
        recs = daily_map.get(e["id"], [])
        pres = sum(1 for r in recs if r.get("status") in ("PRESENT", "LATE"))
        half = sum(1 for r in recs if r.get("status") == "HALF_DAY")
        wop = sum(1 for r in recs if r.get("status") == "WOP")
        hol = sum(1 for r in recs if r.get("status") == "HOLIDAY")
        lv = sum(1 for r in recs if r.get("status") == "ON_LEAVE")
        abst = sum(1 for r in recs if r.get("status") == "ABSENT")
        ot_h = round(sum(int(r.get("overtime_minutes") or 0) for r in recs) / 60.0, 2)
        night_d = sum(1 for r in recs if r.get("is_night_manday"))
        paid_days = (
            max(0.0, monthly_working_days - abst - half * 0.5)
            if e.get("employee_category") == "STAFF"
            else pres + hol + lv + half * 0.5
        )
        total_ot_hrs += ot_h
        total_paid_days += paid_days
        rows.append({
            "Punch Code": e.get("employee_code", ""),
            "EP No": e.get("gate_pass_no") or "",
            "Name": e.get("full_name", ""),
            "Category": e.get("employee_category", ""),
            "Present": pres,
            "WOP": wop,
            "HalfDay": half,
            "Absent": abst,
            "Paid Days": paid_days,
            "Night Mandays": night_d,
            "OT (hrs)": ot_h,
        })
    return {
        "rows": rows,
        "employee_count": len(emps),
        "total_paid_days": round(total_paid_days, 1),
        "total_ot_hrs": round(total_ot_hrs, 2),
    }

