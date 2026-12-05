import calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

from automation.config import load_manpower_ops, load_master_registry, save_manpower_ops
from automation.utils.attendance_excel import (
    WORKER_TRADES,
    build_master_attendance_workbook,
    fmt_hhmm,
    fmt_time_ist,
    matrix_cell_code,
)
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


def _fmt_ts(iso_str: str) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).astimezone(IST)
        return dt.strftime("%d %b %Y, %I:%M %p")
    except Exception:
        return str(iso_str)


def _render_supabase_auth_box():
    st.markdown("""
        <div class="modern-card" style="margin-bottom: 14px; border-left: 4px solid var(--brand-blue);">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                <h4 style="margin:0; color:var(--brand-blue-dark); font-size:15.5px;">🔐 Connect Attendance Module to Supabase</h4>
                <span class="status-pill pill-amber">AUTH REQUIRED</span>
            </div>
            <p style="font-size:13px; color:var(--text-muted); margin:0;">
                Live biometric punches (<code>http://103.145.9.201:89</code>) aur 68 employees ka data Supabase (<code>ykrminwwcxpijgdiookw</code>) par store hai.
                Access ke liye apna Supabase Admin account sign in / sign up karein, ya <code>.streamlit/secrets.toml</code> mein <code>SUPABASE_SERVICE_ROLE_KEY</code> add karein.
            </p>
        </div>
    """, unsafe_allow_html=True)

    c1, c2 = st.columns(2)
    with c1:
        sb_email = st.text_input("Supabase Admin Email", key="sb_login_email", placeholder="hr@aaikrupa.com")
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
    """Renders the live Smart Office + Supabase Attendance & Leave Management workspace."""
    client, mode, _, _ = get_supabase_client()
    if mode == "unauthenticated":
        _render_supabase_auth_box()
        return

    today_dt = _today_ist_date()
    default_month = today_dt.strftime("%Y-%m")

    # Top Filters
    fc1, fc2, fc3, fc4, fc5 = st.columns([1.0, 1.1, 1.0, 1.4, 0.8])
    with fc1:
        base_ym = today_dt.year * 12 + today_dt.month - 1
        month_options = [
            f"{(base_ym - i) // 12:04d}-{(base_ym - i) % 12 + 1:02d}"
            for i in range(6)
        ]
        selected_month = st.selectbox("Month", month_options, index=0, key="so_att_month")
    year_i, month_i = map(int, selected_month.split("-"))
    days_in_month = calendar.monthrange(year_i, month_i)[1]
    min_d = datetime(year_i, month_i, 1).date()
    max_d = datetime(year_i, month_i, days_in_month).date()
    def_d = today_dt if min_d <= today_dt <= max_d else max_d

    with fc2:
        sel_date_obj = st.date_input("Daily Date", value=def_d, min_value=min_d, max_value=max_d, key="so_att_date")
        selected_date = sel_date_obj.strftime("%Y-%m-%d")
    with fc3:
        cat_filter = st.selectbox("Category", ["ALL", "STAFF", "WORKER", "OTHER"], key="so_att_cat")
    with fc4:
        search_q = st.text_input("Search Name / EP No / Punch Code", key="so_att_search", placeholder="e.g. RUPESH, AMPCW...").strip().upper()
    with fc5:
        st.write("")
        if mode == "user":
            if st.button("Sign Out SB", key="sb_btn_signout", use_container_width=True):
                sign_out_supabase()
                st.rerun()
        else:
            st.caption("🔐 Service Role")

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

    # Keep ts-global-hrms manpower_ops telemetry synced with live Supabase stats
    reg = load_master_registry()
    manpower_ops = load_manpower_ops(reg.get("sites", {}))
    sync_manpower_ops_from_supabase(manpower_ops, save_manpower_ops, dataset, selected_date)

    sync_logs = dataset["sync_logs"]
    last_sync = sync_logs[0] if sync_logs else None
    sync_status = last_sync.get("status", "PENDING") if last_sync else "PENDING"
    sync_pill = "pill-green" if sync_status == "SUCCESS" else ("pill-red" if sync_status == "FAILED" else "pill-amber")

    # Sync Status Card + Action Buttons
    st.markdown(f"""
        <div class="modern-card" style="margin-bottom: 12px; border-left: 4px solid var(--brand-sky);">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                <h4 style="margin:0; color:var(--brand-blue-dark); font-size:15.5px;">🔌 Smart Office Live Connector (<code>103.145.9.201:89</code> &harr; Supabase)</h4>
                <span class="status-pill {sync_pill}">{sync_status}</span>
            </div>
            <div class="info-row">
                <span class="info-label">Auto-Sync Schedule</span>
                <span class="info-value">Every 10 mins (pg_cron) &bull; 12h Duty / OT &gt; 12h</span>
            </div>
            <div class="info-row">
                <span class="info-label">Last Sync Run</span>
                <span class="info-value">{_fmt_ts(last_sync.get('started_at') if last_sync else '')} &bull; {last_sync.get('records_fetched', 0) if last_sync else 0} Punches Fetched</span>
            </div>
        </div>
    """, unsafe_allow_html=True)

    all_emps = dataset["employees"]
    filtered_emps = [
        e for e in all_emps
        if (cat_filter == "ALL" or e.get("employee_category") == cat_filter)
        and (
            not search_q
            or search_q in str(e.get("full_name", "")).upper()
            or search_q in str(e.get("employee_code", "")).upper()
            or search_q in str(e.get("gate_pass_no") or "").upper()
            or search_q in str(e.get("aadhar_no") or "").upper()
            or search_q in str(e.get("designation_name") or "").upper()
        )
    ]

    daily_rows = dataset["daily_attendance"]
    daily_map = {}
    for r in daily_rows:
        daily_map.setdefault(r["employee_id"], {})[r["attendance_date"]] = r

    ac1, ac2, ac3 = st.columns([1.2, 1.1, 1.2])
    with ac1:
        if st.button("🔄 Sync Smart Office Now", type="primary", key="so_sync_now", use_container_width=True):
            from_d = (sel_date_obj - timedelta(days=1)).strftime("%Y-%m-%d")
            to_d = max(selected_date, today_dt.strftime("%Y-%m-%d")) if month_i == today_dt.month and year_i == today_dt.year else selected_date
            with st.spinner("Fetching punches from 103.145.9.201:89 and updating Supabase..."):
                ok, res = trigger_smartoffice_sync(from_d, to_d, recalculate=True)
            if ok and isinstance(res, dict) and res.get("success"):
                st.success(f"Synced {res.get('recordsFetched', 0)} punches & recalculated {res.get('dailyAttendanceRecalculated', 0)} rows!")
                st.rerun()
            else:
                st.error(f"Sync failed: {res}")
    with ac2:
        if st.button("⚡ Recalculate Selected Month", key="so_recalc_month", use_container_width=True):
            with st.spinner("Recalculating 12h duty, OT, WOP & missed punches..."):
                ok, res = recalculate_attendance(min_d.strftime("%Y-%m-%d"), max_d.strftime("%Y-%m-%d"))
            if ok:
                st.success(f"Recalculated {res} employee-day rows.")
                st.rerun()
            else:
                st.error(f"Recalculate failed: {res}")
    with ac3:
        xlsx_bytes = build_master_attendance_workbook(
            year=year_i,
            month=month_i,
            selected_date=selected_date,
            employees=filtered_emps,
            daily_rows=daily_rows,
            leave_balances=dataset["leave_balances"],
            site_name="MPL",
        )
        st.download_button(
            "📥 Export Master Excel (.xlsx)",
            data=xlsx_bytes,
            file_name=f"AAIKRUPA_Attendance_{year_i}_{month_i:02d}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="so_export_xlsx",
            use_container_width=True,
        )

    # KPI Summary for Selected Date
    sel_records = [daily_map.get(e["id"], {}).get(selected_date) for e in filtered_emps]
    cnt_present = sum(1 for r in sel_records if r and r.get("status") == "PRESENT")
    cnt_late = sum(1 for r in sel_records if r and r.get("status") == "LATE")
    cnt_half = sum(1 for r in sel_records if r and r.get("status") == "HALF_DAY")
    cnt_missed = sum(1 for r in sel_records if r and r.get("status") == "MISSED_PUNCH")
    cnt_absent = sum(1 for r in sel_records if not r or r.get("status") == "ABSENT")
    ot_hrs_day = sum(int(r.get("overtime_minutes") or 0) for r in sel_records if r) / 60.0

    k1, k2, k3, k4, k5, k6, k7 = st.columns(7)
    k1.metric("Roster", len(filtered_emps))
    k2.metric("Present", cnt_present)
    k3.metric("Late", cnt_late)
    k4.metric("Half Day (<8h)", cnt_half)
    k5.metric("Missed Punch", cnt_missed)
    k6.metric("Absent", cnt_absent)
    k7.metric("OT (>12h)", f"{ot_hrs_day:.1f}h")

    t1, t2, t3, t4, t5, t6, t7 = st.tabs([
        "📅 Daily Register",
        "📊 Monthly Summary",
        "🗓️ Matrix (1–31 & N1–N31)",
        "👷 Trade & Staff Headcount",
        "⚠️ Absentees & Missed Punch",
        "🪪 Employee Card, Devices & Shifts",
        "🌴 Holidays & Leaves",
    ])

    # ---------------- TAB 1: DAILY REGISTER ----------------
    with t1:
        st_filter = st.selectbox(
            "Filter by Status",
            ["ALL", "PRESENT", "LATE", "HALF_DAY", "MISSED_PUNCH", "ABSENT", "WOP", "ON_LEAVE"],
            key="so_daily_st_filter",
        )
        reg_rows = []
        for idx, e in enumerate(filtered_emps, start=1):
            rec = daily_map.get(e["id"], {}).get(selected_date)
            status = rec.get("status") if rec else "ABSENT"
            if st_filter != "ALL" and status != st_filter:
                continue
            mins = int(rec.get("work_minutes") or 0) if rec else 0
            ot_mins = int(rec.get("overtime_minutes") or 0) if rec else 0
            dur_str = fmt_hhmm(mins)
            if 0 < mins < 300:
                dur_str += " (<5h)"
            reg_rows.append({
                "Sr": idx,
                "Employee Name": e.get("full_name", ""),
                "Category": e.get("employee_category", ""),
                "Designation": e.get("designation_name", ""),
                "EP No": e.get("gate_pass_no") or "",
                "Punch Code": e.get("employee_code", ""),
                "Shift": (rec or {}).get("shift_code") or e.get("default_shift_code", "GS"),
                "In (IST)": fmt_time_ist((rec or {}).get("first_in")),
                "Out (IST)": fmt_time_ist((rec or {}).get("last_out")),
                "Duration": dur_str,
                "OT (>12h)": fmt_hhmm(ot_mins) if ot_mins > 0 else "00:00",
                "Status": status,
                "Remark": (rec or {}).get("remark") or "",
            })

        if reg_rows:
            st.dataframe(pd.DataFrame(reg_rows), use_container_width=True, hide_index=True)
        else:
            st.info(f"No records for {selected_date} matching this filter.")

        with st.expander("✏️ Regularize Attendance (Fix Missed Punch / Manual IN-OUT)"):
            if filtered_emps:
                reg_emp = st.selectbox(
                    "Select Employee",
                    filtered_emps,
                    format_func=lambda x: f"{x['full_name']} ({x.get('gate_pass_no') or x['employee_code']})",
                    key="so_reg_emp",
                )
                rc1, rc2, rc3 = st.columns(3)
                with rc1:
                    r_in = st.text_input("In Time (HH:MM, 24h IST)", value="08:30", key="so_reg_in")
                with rc2:
                    r_out = st.text_input("Out Time (HH:MM, 24h IST)", value="20:30", key="so_reg_out")
                with rc3:
                    r_status = st.selectbox("Status", ["PRESENT", "HALF_DAY", "WOP", "ON_LEAVE", "ABSENT"], key="so_reg_status")
                r_reason = st.text_input("Reason / Solution", placeholder="e.g. Missed evening punch, verified by site engineer", key="so_reg_reason")
                if st.button("Save Regularization", type="primary", key="so_reg_save"):
                    try:
                        first_in_iso = f"{selected_date}T{r_in.strip()}:00+05:30"
                        out_dt = sel_date_obj + (timedelta(days=1) if r_out.strip() < r_in.strip() else timedelta(days=0))
                        last_out_iso = f"{out_dt.strftime('%Y-%m-%d')}T{r_out.strip()}:00+05:30"
                        t1_dt = datetime.fromisoformat(first_in_iso)
                        t2_dt = datetime.fromisoformat(last_out_iso)
                        w_mins = max(0, int((t2_dt - t1_dt).total_seconds() // 60))
                        ot_mins = max(0, w_mins - 720)
                        client.table("attendance_regularizations").insert({
                            "employee_id": reg_emp["id"],
                            "attendance_date": selected_date,
                            "request_type": "MANUAL_CORRECTION",
                            "requested_in": first_in_iso,
                            "requested_out": last_out_iso,
                            "reason": r_reason.strip() or "Manual Regularization",
                            "status": "APPROVED",
                            "reviewed_at": datetime.now(IST).isoformat(),
                        }).execute()
                        client.table("daily_attendance").upsert({
                            "employee_id": reg_emp["id"],
                            "attendance_date": selected_date,
                            "first_in": first_in_iso,
                            "last_out": last_out_iso,
                            "work_minutes": w_mins,
                            "overtime_minutes": ot_mins,
                            "status": r_status,
                            "is_regularized": True,
                            "remark": r_reason.strip() or "Manual Regularization",
                            "solution": "Regularized via TS Global HRMS",
                        }, on_conflict="employee_id,attendance_date").execute()
                        st.success("Regularization saved & protected from auto-overwrite.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Invalid time or DB error: {exc}")

    # ---------------- TAB 2: MONTHLY SUMMARY ----------------
    with t2:
        bal_map = {}
        for b in dataset["leave_balances"]:
            eid = b["employee_id"]
            bal_map.setdefault(eid, {"el_open": 0.0, "el_used": 0.0, "co_used": 0.0})
            code = (b.get("leave_types") or {}).get("code", "")
            if code == "EL":
                bal_map[eid]["el_open"] = float(b.get("allocated") or 0)
                bal_map[eid]["el_used"] = float(b.get("used") or 0)
            elif code == "CO":
                bal_map[eid]["co_used"] = float(b.get("used") or 0)

        month_work_days = st.number_input("Month Working Days (for STAFF Paid Days)", min_value=20, max_value=31, value=26, key="so_mwd")
        sum_rows = []
        for idx, e in enumerate(filtered_emps, start=1):
            emp_days = daily_map.get(e["id"], {})
            bal = bal_map.get(e["id"], {"el_open": 0.0, "el_used": 0.0, "co_used": 0.0})
            pres = half = missed = abst = wop = hol = lv = night = ot_m = 0
            for d in range(1, days_in_month + 1):
                rec = emp_days.get(f"{year_i:04d}-{month_i:02d}-{d:02d}")
                if not rec:
                    continue
                ot_m += int(rec.get("overtime_minutes") or 0)
                if rec.get("is_night_manday"):
                    night += 1
                st_val = rec.get("status", "")
                if st_val in ("PRESENT", "LATE"):
                    pres += 1
                elif st_val == "HALF_DAY":
                    half += 1
                elif st_val == "MISSED_PUNCH":
                    missed += 1
                elif st_val == "WOP":
                    wop += 1
                elif st_val == "HOLIDAY":
                    hol += 1
                elif st_val == "ON_LEAVE":
                    lv += 1
                elif st_val == "ABSENT":
                    abst += 1

            paid_days = (
                max(0.0, month_work_days - abst - half * 0.5)
                if e.get("employee_category") == "STAFF"
                else pres + wop + hol + lv + half * 0.5
            )
            sum_rows.append({
                "Sr": idx,
                "Employee Name": e.get("full_name", ""),
                "Dept": e.get("department_name", ""),
                "Site/Cat": e.get("employee_category", ""),
                "Designation": e.get("designation_name", ""),
                "Gate Pass No.": e.get("gate_pass_no") or "",
                "Punch Code": e.get("employee_code", ""),
                "Open EL": bal["el_open"],
                "Earn Leave": bal["el_used"],
                "Comm. Off": bal["co_used"],
                "Present": pres,
                "HalfDay": half,
                "Missed": missed,
                "Absent": abst,
                "Closing EL": max(0.0, bal["el_open"] - bal["el_used"]),
                "Paid Days": paid_days,
                "WOP/Sun": wop,
                "Night Mandays": night,
                "OT (hrs)": round(ot_m / 60.0, 2),
            })
        st.dataframe(pd.DataFrame(sum_rows), use_container_width=True, hide_index=True)

    # ---------------- TAB 3: MATRIX 1-31 ----------------
    with t3:
        st.caption("Legend: P = Present | L = Late | HD or HH:MM = < 8h / < 5h Duration | MP = Missed Punch | WOP = Week-off Present | WO = Week-off | A = Absent")
        mat_rows = []
        for idx, e in enumerate(filtered_emps, start=1):
            emp_days = daily_map.get(e["id"], {})
            row = {
                "Sr": idx,
                "EP Name": e.get("full_name", ""),
                "EP No": e.get("gate_pass_no") or e.get("employee_code", ""),
            }
            full_c = 0
            ot_m = 0
            for d in range(1, days_in_month + 1):
                rec = emp_days.get(f"{year_i:04d}-{month_i:02d}-{d:02d}")
                row[str(d)] = matrix_cell_code(rec)
                if rec:
                    ot_m += int(rec.get("overtime_minutes") or 0)
                    if rec.get("status") in ("PRESENT", "LATE", "WOP"):
                        full_c += 1
            row["Full"] = full_c
            row["OT(h)"] = round(ot_m / 60.0, 1)
            mat_rows.append(row)
        st.dataframe(pd.DataFrame(mat_rows), use_container_width=True, hide_index=True)

    # ---------------- TAB 4: TRADE & STAFF HEADCOUNT ----------------
    with t4:
        worker_hc = {t: [0] * days_in_month for t in WORKER_TRADES}
        staff_hc = {}
        for e in filtered_emps:
            emp_days = daily_map.get(e["id"], {})
            desig = (e.get("designation_name") or "OTHER").upper()
            bucket = staff_hc if e.get("employee_category") == "STAFF" else worker_hc
            bucket.setdefault(desig, [0] * days_in_month)
            for d in range(1, days_in_month + 1):
                rec = emp_days.get(f"{year_i:04d}-{month_i:02d}-{d:02d}")
                if rec and rec.get("status") in ("PRESENT", "LATE", "WOP", "HALF_DAY"):
                    bucket[desig][d - 1] += 1

        st.markdown("**Worker Trade-wise Daywise Headcount**")
        w_df = pd.DataFrame([
            {"Trade": k, **{str(d): v[d - 1] for d in range(1, days_in_month + 1)}, "Total": sum(v)}
            for k, v in sorted(worker_hc.items())
        ])
        st.dataframe(w_df, use_container_width=True, hide_index=True)

        st.markdown("**Staff Designation-wise Daywise Headcount**")
        s_df = pd.DataFrame([
            {"Designation": k, **{str(d): v[d - 1] for d in range(1, days_in_month + 1)}, "Total": sum(v)}
            for k, v in sorted(staff_hc.items())
        ])
        st.dataframe(s_df, use_container_width=True, hide_index=True)

    # ---------------- TAB 5: ABSENTEES & MISSED PUNCH ----------------
    with t5:
        abs_rows = []
        for idx, e in enumerate(filtered_emps, start=1):
            rec = daily_map.get(e["id"], {}).get(selected_date)
            st_val = rec.get("status") if rec else "ABSENT"
            if st_val in ("ABSENT", "MISSED_PUNCH"):
                abs_rows.append({
                    "emp_id": e["id"],
                    "Sr": idx,
                    "Name": e.get("full_name", ""),
                    "Designation": e.get("designation_name", ""),
                    "EP No": e.get("gate_pass_no") or e.get("employee_code", ""),
                    "Status": st_val,
                    "In Punch": fmt_time_ist((rec or {}).get("first_in")),
                    "Remark": (rec or {}).get("remark") or "",
                    "Solution": (rec or {}).get("solution") or "",
                })
        if not abs_rows:
            st.success(f"Zero absentees or missed punches on {selected_date}!")
        else:
            st.info(f"{len(abs_rows)} employees with ABSENT or MISSED_PUNCH on {selected_date}. Edit Remark & Solution below and click Save.")
            abs_df = pd.DataFrame(abs_rows)
            edited_abs = st.data_editor(
                abs_df,
                column_config={"emp_id": None},
                disabled=["Sr", "Name", "Designation", "EP No", "Status", "In Punch"],
                use_container_width=True,
                hide_index=True,
                key="so_abs_editor",
            )
            if st.button("💾 Save Remarks & Solutions", type="primary", key="so_save_abs_notes"):
                for _, row in edited_abs.iterrows():
                    client.table("daily_attendance").upsert({
                        "employee_id": int(row["emp_id"]),
                        "attendance_date": selected_date,
                        "remark": str(row["Remark"] or "").strip(),
                        "solution": str(row["Solution"] or "").strip(),
                    }, on_conflict="employee_id,attendance_date").execute()
                st.success("Absentee remarks & solutions saved to Supabase!")
                st.rerun()

    # ---------------- TAB 6: EMPLOYEE CARD, DEVICES & SHIFTS ----------------
    with t6:
        sub_c1, sub_c2 = st.columns([1.4, 1.0])
        with sub_c1:
            st.markdown("**🪪 Employee Monthly Detailed Report Card**")
            if filtered_emps:
                card_emp = st.selectbox(
                    "Choose Employee",
                    filtered_emps,
                    format_func=lambda x: f"{x['full_name']} — {x.get('gate_pass_no') or x['employee_code']}",
                    key="so_card_emp",
                )
                emp_days = daily_map.get(card_emp["id"], {})
                card_rows = []
                for d in range(1, days_in_month + 1):
                    iso_d = f"{year_i:04d}-{month_i:02d}-{d:02d}"
                    rec = emp_days.get(iso_d)
                    card_rows.append({
                        "Date": iso_d,
                        "Shift": (rec or {}).get("shift_code") or "—",
                        "In Time": fmt_time_ist((rec or {}).get("first_in")),
                        "Out Time": fmt_time_ist((rec or {}).get("last_out")),
                        "Duration": fmt_hhmm((rec or {}).get("work_minutes")) if rec else "—",
                        "OT (>12h)": fmt_hhmm((rec or {}).get("overtime_minutes")) if (rec and rec.get("overtime_minutes")) else "00:00",
                        "Status": (rec or {}).get("status") or "—",
                    })
                st.dataframe(pd.DataFrame(card_rows), use_container_width=True, hide_index=True, height=320)

                raw_punches = (
                    client.table("attendance_logs")
                    .select("log_date, serial_number, punch_direction")
                    .eq("employee_id", card_emp["id"])
                    .gte("log_date", f"{selected_month}-01T00:00:00+05:30")
                    .order("log_date", desc=True)
                    .limit(20)
                    .execute()
                    .data
                    or []
                )
                with st.expander(f"🕒 Raw Smart Office Punches ({len(raw_punches)} recent)"):
                    if raw_punches:
                        st.dataframe(
                            pd.DataFrame([
                                {
                                    "Timestamp (IST)": _fmt_ts(p.get("log_date")),
                                    "Device Serial": p.get("serial_number", ""),
                                    "Direction": p.get("punch_direction") or "AUTO",
                                }
                                for p in raw_punches
                            ]),
                            use_container_width=True,
                            hide_index=True,
                        )
                    else:
                        st.caption("No punches in this month.")

                with st.expander("🔄 Shift Assignment, Smart Office Push & Offboarding"):
                    sa1, sa2 = st.columns(2)
                    with sa1:
                        assign_shift = st.selectbox(
                            "Assign Shift",
                            dataset["shifts"],
                            format_func=lambda s: f"{s.get('code', '')} — {s.get('name', '')}",
                            key="so_assign_shift_sel",
                        )
                    with sa2:
                        assign_from = st.date_input("Effective From", value=sel_date_obj, key="so_assign_shift_from")
                    if st.button("Save Shift Assignment", key="so_btn_assign_shift"):
                        client.table("employee_shift_assignments").upsert({
                            "employee_id": card_emp["id"],
                            "shift_id": assign_shift["id"],
                            "effective_from": assign_from.strftime("%Y-%m-%d"),
                            "weekly_off_days": [0],
                        }, on_conflict="employee_id,effective_from").execute()
                        st.success(f"Shift {assign_shift.get('code')} assigned from {assign_from}!")
                        st.rerun()

                    b_push, b_exit = st.columns(2)
                    with b_push:
                        if st.button("📤 Push Employee to Smart Office", key="so_btn_push_emp", use_container_width=True):
                            ok, res = call_smartoffice_admin("add_employee", {
                                "StaffCode": card_emp.get("employee_code", ""),
                                "StaffName": card_emp.get("full_name", ""),
                                "Gender": card_emp.get("gender") or "Male",
                                "Status": "Working" if card_emp.get("employment_status") == "ACTIVE" else "Resigned",
                                "CompanySName": "Default",
                                "DepartmentSName": card_emp.get("department_name") or "Default",
                                "Location": card_emp.get("site_code") or "MPL",
                                "Designation": card_emp.get("designation_name") or "Default",
                                "Grade": "Default",
                                "Team": "Default",
                                "DOJ": card_emp.get("doj") or "2025-01-01",
                            })
                            if ok:
                                st.success(f"Smart Office response: {res.get('data')}")
                            else:
                                st.error(f"Push error: {res}")
                    with b_exit:
                        exit_dor = st.date_input("Exit Date (DOR)", value=today_dt, key="so_exit_dor")
                        if st.button("🚪 Mark Exited & Expire Biometric", key="so_btn_exit_emp", use_container_width=True):
                            dor_s = exit_dor.strftime("%Y-%m-%d")
                            client.table("employees").update({
                                "dor": dor_s,
                                "employment_status": "EXITED",
                            }).eq("id", card_emp["id"]).execute()
                            client.table("employee_lifecycle_events").insert({
                                "employee_id": card_emp["id"],
                                "event_type": "EXIT",
                                "effective_date": dor_s,
                                "remarks": "Exited via Attendance Portal",
                            }).execute()
                            call_smartoffice_admin("set_user_expiration", {
                                "SerialNumber": "0",
                                "EmployeeCode": card_emp.get("employee_code", ""),
                                "ExpirationDate": dor_s,
                            })
                            st.success(f"{card_emp['full_name']} marked EXITED ({dor_s})!")
                            st.rerun()

        with sub_c2:
            st.markdown("**⏱️ Shift & OT Configuration**")
            for sh in dataset["shifts"]:
                with st.expander(f"{sh.get('code', '')} — {sh.get('name', '')} ({sh.get('start_time')}–{sh.get('end_time')})"):
                    with st.form(key=f"sh_form_{sh['id']}"):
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

            st.markdown("**📟 Registered Smart Office Biometric Devices**")
            for dev in dataset["devices"]:
                st.caption(f"• {dev['device_name']} (`{dev['serial_number']}`)")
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

            with st.expander("➕ Register New Biometric Device"):
                with st.form("so_add_dev_form"):
                    dn = st.text_input("Device Name", placeholder="MPL Gate 2")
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

            with st.expander("📜 Smart Office Sync Logs"):
                if sync_logs:
                    st.dataframe(
                        pd.DataFrame([
                            {
                                "Started": _fmt_ts(s.get("started_at")),
                                "Range": f"{s.get('from_date')}..{s.get('to_date')}",
                                "Fetched": s.get("records_fetched", 0),
                                "Status": s.get("status", ""),
                                "Error": s.get("error_message") or "",
                            }
                            for s in sync_logs
                        ]),
                        use_container_width=True,
                        hide_index=True,
                    )

    # ---------------- TAB 7: HOLIDAYS & LEAVES ----------------
    with t7:
        hl1, hl2 = st.columns(2)
        with hl1:
            st.markdown("**📅 Site / Company Holidays**")
            if dataset["holidays"]:
                st.dataframe(
                    pd.DataFrame([
                        {"Date": h.get("holiday_date"), "Holiday": h.get("name"), "Optional": h.get("is_optional", False)}
                        for h in dataset["holidays"]
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.caption("No holidays added yet.")
            with st.form("so_add_holiday_form"):
                h_name = st.text_input("Holiday Name", placeholder="e.g. Republic Day")
                h_date = st.date_input("Holiday Date", value=sel_date_obj)
                if st.form_submit_button("Add Holiday") and h_name.strip():
                    client.table("holidays").insert({
                        "name": h_name.strip(),
                        "holiday_date": h_date.strftime("%Y-%m-%d"),
                        "location_id": dataset["locations"][0]["id"] if dataset["locations"] else None,
                    }).execute()
                    st.success("Holiday added!")
                    st.rerun()

        with hl2:
            st.markdown("**🌴 Leave Requests (EL / CL / SL / CO)**")
            with st.form("so_apply_leave_form"):
                if filtered_emps and dataset["leave_types"]:
                    l_emp = st.selectbox(
                        "Employee",
                        filtered_emps,
                        format_func=lambda x: f"{x['full_name']} ({x['employee_code']})",
                    )
                    l_type = st.selectbox(
                        "Leave Type",
                        dataset["leave_types"],
                        format_func=lambda t: f"{t['code']} — {t['name']}",
                    )
                    lc_a, lc_b, lc_c = st.columns(3)
                    with lc_a:
                        l_from = st.date_input("From", value=sel_date_obj)
                    with lc_b:
                        l_to = st.date_input("To", value=sel_date_obj)
                    with lc_c:
                        l_day = st.selectbox("Day Type", ["FULL", "FIRST_HALF", "SECOND_HALF"])
                    l_reason = st.text_input("Reason", placeholder="Approved site leave")
                    if st.form_submit_button("Submit & Approve Leave"):
                        client.table("leave_requests").insert({
                            "employee_id": l_emp["id"],
                            "leave_type_id": l_type["id"],
                            "from_date": l_from.strftime("%Y-%m-%d"),
                            "to_date": l_to.strftime("%Y-%m-%d"),
                            "day_type": l_day,
                            "reason": l_reason.strip(),
                            "status": "APPROVED",
                        }).execute()
                        st.success("Leave recorded & approved!")
                        st.rerun()

            if dataset["leave_requests"]:
                st.dataframe(
                    pd.DataFrame([
                        {
                            "Employee": (lr.get("employees") or {}).get("full_name", ""),
                            "Type": (lr.get("leave_types") or {}).get("code", ""),
                            "From": lr.get("from_date"),
                            "To": lr.get("to_date"),
                            "Day": lr.get("day_type"),
                            "Status": lr.get("status"),
                        }
                        for lr in dataset["leave_requests"]
                    ]),
                    use_container_width=True,
                    hide_index=True,
                )
