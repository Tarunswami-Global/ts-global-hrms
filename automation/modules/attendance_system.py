import calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

from automation.config import load_manpower_ops, load_master_registry, save_manpower_ops
from automation.utils.org_context import invalidate_org_snapshot
from automation.utils.attendance_excel import build_master_attendance_workbook
from automation.utils.attendance_portal_html import build_attendance_portal_html
from automation.utils.supabase_client import (
    call_smartoffice_admin,
    fetch_attendance_dataset,
    get_supabase_client,
    recalculate_attendance,
    sign_in_supabase,
    sign_out_supabase,
    sign_up_supabase,
    sync_manpower_ops_from_supabase,
    trigger_smartoffice_sync,
)

IST = ZoneInfo("Asia/Kolkata")


def _today_ist_date():
    return datetime.now(IST).date()


def _render_supabase_auth_box():
    st.markdown("""
        <div class="modern-card" style="margin-bottom: 14px; border-left: 4px solid var(--brand-blue);">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                <h4 style="margin:0; color:var(--brand-blue-dark); font-size:15.5px;">🔐 Connect Attendance Module to Supabase</h4>
                <span class="status-pill pill-amber">AUTH REQUIRED</span>
            </div>
            <p style="font-size:13px; color:var(--text-muted); margin:0;">
                Live biometric punches (<code>http://103.145.9.201:89</code>) aur 68 employees ka data Supabase (<code>ykrminwwcxpijgdiookw</code>) par store hai.
                Access ke liye apna Supabase Admin account sign in / sign up karein, ya Secrets mein valid <code>SUPABASE_SERVICE_ROLE_KEY</code> add karein.
            </p>
        </div>
    """, unsafe_allow_html=True)

    c1, c2 = st.columns(2)
    with c1:
        sb_email = st.text_input("Supabase Admin Email", key="sb_login_email", placeholder="tarunaaikrupa@gmail.com")
    with c2:
        sb_pass = st.text_input("Password (min 6 chars)", type="password", key="sb_login_pass")

    b1, b2 = st.columns(2)
    with b1:
        if st.button("Sign In to Supabase", type="primary", key="sb_btn_signin", use_container_width=True):
            try:
                res = sign_in_supabase(sb_email, sb_pass)
                if res.session:
                    st.success("Supabase connected!")
                    st.rerun()
                else:
                    st.warning("Sign in did not return a session.")
            except Exception as exc:
                st.error(f"Sign in failed: {exc}")
    with b2:
        if st.button("First Admin Sign Up", key="sb_btn_signup", use_container_width=True):
            try:
                res = sign_up_supabase(sb_email, sb_pass)
                if res.session:
                    st.success("First Admin created & connected!")
                    st.rerun()
                else:
                    st.info("Account created — confirm email or approve user in Supabase Dashboard -> Authentication -> Users.")
            except Exception as exc:
                st.error(f"Sign up failed: {exc}")


def render(selected_site=None):
    """Renders the exact localhost-style Tailwind Attendance Portal inside Streamlit with zero-rerun tabs."""
    client, mode, _, _ = get_supabase_client()
    if mode == "unauthenticated":
        _render_supabase_auth_box()
        return

    t_portal, t_cloud_att = st.tabs([
        "📡 Live SmartOffice Biometric Portal",
        "☁️ Cloud Stage 2: Payroll Matrix, Split & Leaves Sync",
    ])
    with t_cloud_att:
        from automation.modules.lifecycle_cloud import get_cloud_store, render_cloud_attendance_subpanel

        cstore = get_cloud_store()
        if cstore:
            render_cloud_attendance_subpanel(cstore)

    with t_portal:
        _render_live_biometric_portal(client, mode)


def _render_live_biometric_portal(client, mode):

    today_dt = _today_ist_date()
    base_ym = today_dt.year * 12 + today_dt.month - 1
    month_options = [
        f"{(base_ym - i) // 12:04d}-{(base_ym - i) % 12 + 1:02d}"
        for i in range(6)
    ]

    # Top Compact Control Strip (Server Sync, Recalculate, Excel & Month)
    c_m, c_sync, c_recalc, c_xl, c_auth = st.columns([1.0, 1.3, 1.3, 1.3, 0.7])
    with c_m:
        selected_month = st.selectbox("Month", month_options, index=0, key="so_att_month")

    year_i, month_i = map(int, selected_month.split("-"))
    days_in_month = calendar.monthrange(year_i, month_i)[1]
    min_d = datetime(year_i, month_i, 1).date()
    max_d = datetime(year_i, month_i, days_in_month).date()
    default_d = today_dt if min_d <= today_dt <= max_d else max_d
    selected_date = default_d.strftime("%Y-%m-%d")

    try:
        dataset = fetch_attendance_dataset(selected_month)
    except Exception as exc:
        st.error(
            "❌ Supabase connection error (401 Invalid API Key ya Network error). "
            "Check karein ki `.streamlit/secrets.toml` / Streamlit Cloud Secrets mein `SUPABASE_SERVICE_ROLE_KEY` sahi real Secret Key (`sb_secret_...` ya `eyJ...`) ho — placeholder text nahi. "
            "Ya `SUPABASE_SERVICE_ROLE_KEY` hata kar neeche apni email (`tarunaaikrupa@gmail.com`) se Sign In karein."
        )
        st.caption(f"Details: {exc}")
        _render_supabase_auth_box()
        return

    if dataset is None:
        st.warning("Unable to load Supabase dataset.")
        return

    # Keep ts-global-hrms manpower_ops telemetry synced
    reg = load_master_registry()
    manpower_ops = load_manpower_ops(reg.get("sites", {}))
    sync_manpower_ops_from_supabase(manpower_ops, save_manpower_ops, dataset, selected_date)

    with c_sync:
        st.write("")
        if st.button("🔄 Sync Smart Office Now", type="primary", key="so_sync_now", width="stretch"):
            from_d = (default_d - timedelta(days=1)).strftime("%Y-%m-%d")
            to_d = today_dt.strftime("%Y-%m-%d") if (month_i == today_dt.month and year_i == today_dt.year) else selected_date
            with st.spinner("Fetching punches from 103.145.9.201:89..."):
                ok, res = trigger_smartoffice_sync(from_d, to_d, recalculate=True)
            if ok and isinstance(res, dict) and res.get("success"):
                invalidate_org_snapshot()
                st.success(f"Synced {res.get('recordsFetched', 0)} punches & recalculated {res.get('dailyAttendanceRecalculated', 0)} rows!")
                st.rerun()
            else:
                st.error(f"Sync failed: {res}")

    with c_recalc:
        st.write("")
        if st.button("⚡ Recalculate 12h OT", key="so_recalc_month", width="stretch"):
            with st.spinner("Recalculating month..."):
                ok, res = recalculate_attendance(min_d.strftime("%Y-%m-%d"), max_d.strftime("%Y-%m-%d"))
            if ok:
                invalidate_org_snapshot()
                st.success(f"Recalculated {res} rows.")
                st.rerun()
            else:
                st.error(f"Recalculate failed: {res}")

    with c_xl:
        st.write("")
        xlsx_bytes = build_master_attendance_workbook(
            year=year_i,
            month=month_i,
            selected_date=selected_date,
            employees=dataset["employees"],
            daily_rows=dataset["daily_attendance"],
            leave_balances=dataset["leave_balances"],
            site_name="MPL",
        )
        st.download_button(
            "📥 Master 5-Sheet Excel",
            data=xlsx_bytes,
            file_name=f"AAIKRUPA_Attendance_{year_i}_{month_i:02d}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="so_export_xlsx",
            width="stretch",
        )

    with c_auth:
        st.write("")
        if mode == "user":
            if st.button("Sign Out", key="sb_btn_signout", width="stretch"):
                sign_out_supabase()
                st.rerun()
        else:
            st.caption("🔐 Live Connected")

    # Embedded Exact Tailwind + SheetJS UI (Zero tab-shift / instant client-side filters & modals)
    portal_html = build_attendance_portal_html(dataset, selected_month, selected_date)
    st.iframe(portal_html, width="stretch", height=960, alt="Live SmartOffice Biometric Attendance Portal")

    # Server-Side Write Actions Drawer (keeps service_role strictly on server)
    all_emps = dataset["employees"]
    with st.expander("🛠️ Manage Actions (Regularize IN/OUT, Absentee Notes, Shift Assign, Smart Office Push/Exit, Holidays & Leaves)"):
        act_t1, act_t2, act_t3, act_t4 = st.tabs([
            "✏️ Regularize / Absentee Note",
            "🔄 Shift / Smart Office / Exit",
            "⏱️ Shifts & Biometric Devices",
            "🌴 Holidays & Leaves",
        ])

        with act_t1:
            if all_emps:
                sel_d_act = st.date_input("Date", value=default_d, min_value=min_d, max_value=max_d, key="act_reg_date")
                sel_d_str = sel_d_act.strftime("%Y-%m-%d")
                reg_emp = st.selectbox(
                    "Employee",
                    all_emps,
                    format_func=lambda x: f"{x['full_name']} ({x.get('gate_pass_no') or x['employee_code']})",
                    key="so_reg_emp",
                )
                rc1, rc2, rc3 = st.columns(3)
                with rc1:
                    r_in = st.text_input("In Time (HH:MM IST)", value="08:30", key="so_reg_in")
                with rc2:
                    r_out = st.text_input("Out Time (HH:MM IST)", value="20:30", key="so_reg_out")
                with rc3:
                    r_status = st.selectbox("Status", ["PRESENT", "HALF_DAY", "WOP", "ON_LEAVE", "ABSENT"], key="so_reg_status")
                rc_rem, rc_sol = st.columns(2)
                with rc_rem:
                    r_reason = st.text_input("Remark / Reason", placeholder="Missed evening punch / site verified", key="so_reg_reason")
                with rc_sol:
                    r_sol = st.text_input("Solution", placeholder="Regularized by HR", key="so_reg_sol")
                b_reg, b_note = st.columns(2)
                with b_reg:
                    if st.button("✅ Regularize IN/OUT & Mark Status", type="primary", key="so_reg_save", use_container_width=True):
                        try:
                            first_in_iso = f"{sel_d_str}T{r_in.strip()}:00+05:30"
                            out_dt = sel_d_act + (timedelta(days=1) if r_out.strip() < r_in.strip() else timedelta(days=0))
                            last_out_iso = f"{out_dt.strftime('%Y-%m-%d')}T{r_out.strip()}:00+05:30"
                            w_mins = max(0, int((datetime.fromisoformat(last_out_iso) - datetime.fromisoformat(first_in_iso)).total_seconds() // 60))
                            ot_mins = max(0, w_mins - 720)
                            client.table("attendance_regularizations").insert({
                                "employee_id": reg_emp["id"],
                                "attendance_date": sel_d_str,
                                "request_type": "MANUAL_CORRECTION",
                                "requested_in": first_in_iso,
                                "requested_out": last_out_iso,
                                "reason": r_reason.strip() or "Manual Regularization",
                                "status": "APPROVED",
                                "reviewed_at": datetime.now(IST).isoformat(),
                            }).execute()
                            client.table("daily_attendance").upsert({
                                "employee_id": reg_emp["id"],
                                "attendance_date": sel_d_str,
                                "first_in": first_in_iso,
                                "last_out": last_out_iso,
                                "work_minutes": w_mins,
                                "overtime_minutes": ot_mins,
                                "status": r_status,
                                "is_regularized": True,
                                "remark": r_reason.strip() or "Manual Regularization",
                                "solution": r_sol.strip() or "Regularized via TS Global HRMS",
                            }, on_conflict="employee_id,attendance_date").execute()
                            st.success("Regularization saved!")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Error: {exc}")
                with b_note:
                    if st.button("💾 Save Only Remark & Solution", key="so_note_only", use_container_width=True):
                        client.table("daily_attendance").upsert({
                            "employee_id": reg_emp["id"],
                            "attendance_date": sel_d_str,
                            "remark": r_reason.strip(),
                            "solution": r_sol.strip(),
                        }, on_conflict="employee_id,attendance_date").execute()
                        st.success("Remark & Solution saved!")
                        st.rerun()

        with act_t2:
            if all_emps:
                lc_emp = st.selectbox(
                    "Select Employee",
                    all_emps,
                    format_func=lambda x: f"{x['full_name']} ({x.get('gate_pass_no') or x['employee_code']})",
                    key="so_lc_emp",
                )
                sa1, sa2 = st.columns(2)
                with sa1:
                    assign_shift = st.selectbox(
                        "Assign Shift",
                        dataset["shifts"],
                        format_func=lambda s: f"{s.get('code', '')} — {s.get('name', '')}",
                        key="so_assign_shift_sel",
                    )
                with sa2:
                    assign_from = st.date_input("Effective From", value=default_d, key="so_assign_shift_from")
                if st.button("Save Shift Assignment", key="so_btn_assign_shift"):
                    client.table("employee_shift_assignments").upsert({
                        "employee_id": lc_emp["id"],
                        "shift_id": assign_shift["id"],
                        "effective_from": assign_from.strftime("%Y-%m-%d"),
                        "weekly_off_days": [0],
                    }, on_conflict="employee_id,effective_from").execute()
                    st.success(f"Shift {assign_shift.get('code')} assigned!")
                    st.rerun()

                b_push, b_exit = st.columns(2)
                with b_push:
                    if st.button("📤 Push Employee to Smart Office", key="so_btn_push_emp", use_container_width=True):
                        ok, res = call_smartoffice_admin("add_employee", {
                            "StaffCode": lc_emp.get("employee_code", ""),
                            "StaffName": lc_emp.get("full_name", ""),
                            "Gender": lc_emp.get("gender") or "Male",
                            "Status": "Working" if lc_emp.get("employment_status") == "ACTIVE" else "Resigned",
                            "CompanySName": "Default",
                            "DepartmentSName": lc_emp.get("department_name") or "Default",
                            "Location": lc_emp.get("site_code") or "MPL",
                            "Designation": lc_emp.get("designation_name") or "Default",
                            "Grade": "Default",
                            "Team": "Default",
                            "DOJ": lc_emp.get("doj") or "2025-01-01",
                        })
                        if ok:
                            st.success(f"Smart Office response: {res.get('data')}")
                        else:
                            st.error(f"Push error: {res}")
                with b_exit:
                    exit_dor = st.date_input("Exit Date (DOR)", value=today_dt, key="so_exit_dor")
                    if st.button("🚪 Mark Exited & Expire Biometric", key="so_btn_exit_emp", use_container_width=True):
                        dor_s = exit_dor.strftime("%Y-%m-%d")
                        client.table("employees").update({"dor": dor_s, "employment_status": "EXITED"}).eq("id", lc_emp["id"]).execute()
                        client.table("employee_lifecycle_events").insert({
                            "employee_id": lc_emp["id"],
                            "event_type": "EXIT",
                            "effective_date": dor_s,
                            "remarks": "Exited via Attendance Portal",
                        }).execute()
                        call_smartoffice_admin("set_user_expiration", {
                            "SerialNumber": "0",
                            "EmployeeCode": lc_emp.get("employee_code", ""),
                            "ExpirationDate": dor_s,
                        })
                        st.success(f"{lc_emp['full_name']} marked EXITED ({dor_s})!")
                        st.rerun()

        with act_t3:
            c_sh, c_dev = st.columns(2)
            with c_sh:
                for sh in dataset["shifts"]:
                    with st.form(key=f"sh_form_{sh['id']}"):
                        st.markdown(f"**{sh.get('code', '')} — {sh.get('name', '')}**")
                        s_start = st.text_input("Start (HH:MM:SS)", value=str(sh.get("start_time")))
                        s_end = st.text_input("End (HH:MM:SS)", value=str(sh.get("end_time")))
                        s_grace = st.number_input("Grace (mins)", min_value=0, value=int(sh.get("grace_minutes") or 15))
                        s_ot = st.number_input("OT After (mins, 12h=720)", min_value=60, value=int(sh.get("ot_after_minutes") or 720))
                        if st.form_submit_button("Update Shift"):
                            client.table("shifts").update({
                                "start_time": s_start,
                                "end_time": s_end,
                                "grace_minutes": int(s_grace),
                                "ot_after_minutes": int(s_ot),
                            }).eq("id", sh["id"]).execute()
                            st.success("Shift updated!")
                            st.rerun()
            with c_dev:
                if dataset["devices"]:
                    sel_dev = st.selectbox(
                        "Fetch Live Users from Device",
                        dataset["devices"],
                        format_func=lambda d: f"{d['device_name']} ({d['serial_number']})",
                        key="so_live_dev",
                    )
                    if st.button("Fetch Live Biometric Users", key="so_btn_live_users"):
                        ok, res = call_smartoffice_admin("fetch_live_users", {"SerialNumber": sel_dev["serial_number"]})
                        if ok and isinstance(res, dict):
                            users = res.get("data") if isinstance(res.get("data"), list) else []
                            st.write(f"Found {len(users)} users on device:")
                            if users:
                                st.dataframe(pd.DataFrame(users[:100]), use_container_width=True, hide_index=True)
                        else:
                            st.error(f"Device fetch error: {res}")
                with st.form("so_add_dev_form"):
                    dn = st.text_input("New Device Name", placeholder="MPL Gate 2")
                    ds = st.text_input("Serial Number", placeholder="E03C1CB4...")
                    push_so_dev = st.checkbox("Also push to Smart Office (AddBiometric)", value=True)
                    if st.form_submit_button("Add Device") and dn.strip() and ds.strip():
                        client.table("biometric_devices").insert({
                            "device_name": dn.strip(),
                            "serial_number": ds.strip(),
                            "location_id": dataset["locations"][0]["id"] if dataset["locations"] else None,
                        }).execute()
                        if push_so_dev:
                            call_smartoffice_admin("add_biometric", {"DeviceName": dn.strip(), "SerialNumber": ds.strip()})
                        st.success("Device registered!")
                        st.rerun()

        with act_t4:
            hl1, hl2 = st.columns(2)
            with hl1:
                with st.form("so_add_holiday_form"):
                    h_name = st.text_input("Holiday Name", placeholder="e.g. Republic Day")
                    h_date = st.date_input("Holiday Date", value=default_d)
                    if st.form_submit_button("Add Holiday") and h_name.strip():
                        client.table("holidays").insert({
                            "name": h_name.strip(),
                            "holiday_date": h_date.strftime("%Y-%m-%d"),
                            "location_id": dataset["locations"][0]["id"] if dataset["locations"] else None,
                        }).execute()
                        st.success("Holiday added!")
                        st.rerun()
            with hl2:
                with st.form("so_apply_leave_form"):
                    if all_emps and dataset["leave_types"]:
                        l_emp = st.selectbox("Employee", all_emps, format_func=lambda x: f"{x['full_name']} ({x['employee_code']})")
                        l_type = st.selectbox("Leave Type", dataset["leave_types"], format_func=lambda t: f"{t['code']} — {t['name']}")
                        lc_a, lc_b, lc_c = st.columns(3)
                        with lc_a:
                            l_from = st.date_input("From", value=default_d)
                        with lc_b:
                            l_to = st.date_input("To", value=default_d)
                        with lc_c:
                            l_day = st.selectbox("Day Type", ["FULL", "FIRST_HALF", "SECOND_HALF"])
                        l_reason = st.text_input("Reason", placeholder="Approved site leave")
                        if st.form_submit_button("Submit & Approve Leave"):
                            ins_res = client.table("leave_requests").insert({
                                "employee_id": l_emp["id"],
                                "leave_type_id": l_type["id"],
                                "from_date": l_from.strftime("%Y-%m-%d"),
                                "to_date": l_to.strftime("%Y-%m-%d"),
                                "day_type": l_day,
                                "reason": l_reason.strip(),
                                "status": "APPROVED",
                            }).execute()
                            if ins_res.data:
                                from automation.modules.lifecycle_cloud import get_cloud_store
                                cstore = get_cloud_store()
                                if cstore:
                                    cstore._apply_approved_leave_days(ins_res.data[0], l_type.get("code") or "EL")
                            st.success("Leave recorded, approved & synced to attendance/payroll!")
                            st.rerun()
