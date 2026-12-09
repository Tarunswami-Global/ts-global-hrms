import calendar
import io
from datetime import datetime
from zoneinfo import ZoneInfo
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

IST = ZoneInfo("Asia/Kolkata")

WORKER_TRADES = [
    "FABRICATOR",
    "FITTER",
    "WELDER",
    "GRINDER",
    "RIGGER",
    "HELPER",
    "GASCUTTER",
    "DRILLER",
    "ELECTRICIAN",
]


def fmt_time_ist(iso_str: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).astimezone(IST)
        return dt.strftime("%H:%M")
    except Exception:
        return ""


def fmt_hhmm(minutes) -> str:
    m = max(0, int(round(float(minutes or 0))))
    return f"{m // 60:02d}:{m % 60:02d}"


def matrix_cell_code(rec: dict) -> str:
    if not rec:
        return ""
    st = rec.get("status", "")
    mins = int(rec.get("work_minutes") or 0)
    if st == "PRESENT":
        return fmt_hhmm(mins) if 0 < mins < 300 else "P"
    if st == "LATE":
        return "L"
    if st == "HALF_DAY":
        return fmt_hhmm(mins) if 0 < mins < 300 else "HD"
    if st == "ON_DUTY":
        return "IN"
    if st == "MISSED_PUNCH":
        return "MP"
    if st == "WEEK_OFF":
        return "WO"
    if st == "WOP":
        return "WOP"
    if st == "HOLIDAY":
        return "PH"
    if st == "ON_LEAVE":
        return "EL"
    if st == "ABSENT":
        return "A"
    return st


def build_master_attendance_workbook(
    year: int,
    month: int,
    selected_date: str,
    employees: list,
    daily_rows: list,
    leave_balances: list,
    site_name: str = "MPL",
    monthly_working_days: int | None = None,
    company_name: str = "AAIKRUPA INFRATECH PVT LTD",
) -> bytes:
    """Builds a 5-sheet styled .xlsx workbook matching the AAIKRUPA INFRATECH master template."""
    days_in_month = calendar.monthrange(year, month)[1]
    if monthly_working_days is None:
        sundays = sum(1 for d in range(1, days_in_month + 1) if datetime(year, month, d).weekday() == 6)
        monthly_working_days = max(1, days_in_month - sundays)
    daily_map = {}
    for r in daily_rows:
        daily_map.setdefault(r["employee_id"], {})[r["attendance_date"]] = r

    bal_map = {}
    for b in leave_balances:
        eid = b["employee_id"]
        bal_map.setdefault(eid, {"el_open": 0.0, "el_used": 0.0, "co_used": 0.0})
        code = (b.get("leave_types") or {}).get("code", "")
        if code == "EL":
            bal_map[eid]["el_open"] = float(b.get("allocated") or 0)
            bal_map[eid]["el_used"] = float(b.get("used") or 0)
        elif code == "CO":
            bal_map[eid]["co_used"] = float(b.get("used") or 0)

    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="1E3A8A")
    sub_fill = PatternFill("solid", fgColor="EFF6FF")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def style_header_row(ws, row_idx):
        for cell in ws[row_idx]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = border

    # ---------------- SHEET 1: Monthly Summary ----------------
    ws1 = wb.active
    ws1.title = "Monthly Summary"
    ws1.append(["SITE NAME :", site_name] + [""] * 15 + ["MONTH WORKING DAYS", monthly_working_days])
    ws1.append([
        "Sr", "Employee Name", "Department", "Site", "Designation",
        "Issue Date", "Gate Pass No.", "Aadhar No.", "Punch code",
        "Leave Balance (Open)", "EARN LEAVE", "COMM. OFF", "PRESENT",
        "ABSENT", "CLOSING BALANCE", "PAID DAYS", "SUNDAY", "NIGHT MANDAYS", "OT DURATION",
    ])
    style_header_row(ws1, 2)

    # ---------------- SHEET 2: Daily Matrix 1-31 ----------------
    ws2 = wb.create_sheet("Daily Matrix 1-31")
    day_cols = [str(d) for d in range(1, 32)]
    n_cols = [f"N{d}" for d in range(1, 32)]
    ws2.append([
        "SR No", "EP Name", "DEPARTMENT", "TYPE OF EMP", "Designation",
        "DOJ", "EP No", "Adhar Card No.", "Punching Code", "Status",
        *day_cols,
        "PRESENT", "WOP", "ABSENT", "HALFDAY", "PAID HOLIDAY", "PAYABLE DAYS",
        *n_cols,
        "FULLDAY", "OT", "DURATION", "SHIFT", "UDP", "shifted", "Total OT",
    ])
    style_header_row(ws2, 1)

    worker_counts = {t: [0] * 31 for t in WORKER_TRADES}
    staff_counts = {}

    for idx, emp in enumerate(employees, start=1):
        eid = emp["id"]
        emp_days = daily_map.get(eid, {})
        bal = bal_map.get(eid, {"el_open": 0.0, "el_used": 0.0, "co_used": 0.0})

        present = late = half_day = absent = wop = holiday = on_leave = night_mandays = 0
        ot_minutes = work_minutes = 0
        day_codes = []
        n_flags = []

        for d in range(1, 32):
            if d > days_in_month:
                day_codes.append("")
                n_flags.append("")
                continue
            iso_date = f"{year:04d}-{month:02d}-{d:02d}"
            rec = emp_days.get(iso_date)
            day_codes.append(matrix_cell_code(rec))
            n_flags.append(1 if (rec and rec.get("is_night_manday")) else "")

            if rec:
                work_minutes += int(rec.get("work_minutes") or 0)
                ot_minutes += int(rec.get("overtime_minutes") or 0)
                if rec.get("is_night_manday"):
                    night_mandays += 1
                st = rec.get("status", "")
                if st == "PRESENT":
                    present += 1
                elif st == "LATE":
                    present += 1
                    late += 1
                elif st == "HALF_DAY":
                    half_day += 1
                elif st == "WOP":
                    wop += 1
                elif st == "HOLIDAY":
                    holiday += 1
                elif st == "ON_LEAVE":
                    on_leave += 1
                elif st == "ABSENT":
                    absent += 1

                if st in ("PRESENT", "LATE", "WOP", "HALF_DAY", "ON_DUTY"):
                    desig = (emp.get("designation_name") or "OTHER").upper()
                    if emp.get("employee_category") == "STAFF":
                        staff_counts.setdefault(desig, [0] * 31)
                        staff_counts[desig][d - 1] += 1
                    else:
                        worker_counts.setdefault(desig, [0] * 31)
                        worker_counts[desig][d - 1] += 1

        if emp.get("employee_category") == "STAFF":
            paid_days = max(0.0, monthly_working_days - absent - half_day * 0.5)
        else:
            paid_days = present + holiday + on_leave + half_day * 0.5

        closing_bal = max(0.0, bal["el_open"] - bal["el_used"])
        ot_hrs = round(ot_minutes / 60.0, 2)

        ws1.append([
            idx,
            emp.get("full_name", ""),
            emp.get("department_name", ""),
            emp.get("employee_category", ""),
            emp.get("designation_name", ""),
            emp.get("gate_pass_issue_date") or "",
            emp.get("gate_pass_no") or "",
            emp.get("aadhar_no") or "",
            emp.get("employee_code", ""),
            bal["el_open"],
            bal["el_used"],
            bal["co_used"],
            present,
            absent,
            closing_bal,
            paid_days,
            wop,
            night_mandays,
            ot_hrs,
        ])

        ws2.append([
            idx,
            emp.get("full_name", ""),
            emp.get("department_name", ""),
            emp.get("employee_category", ""),
            emp.get("designation_name", ""),
            emp.get("doj") or "",
            emp.get("gate_pass_no") or "",
            emp.get("aadhar_no") or "",
            emp.get("employee_code", ""),
            emp.get("employment_status", "ACTIVE"),
            *day_codes,
            present,
            wop,
            absent,
            half_day,
            holiday,
            paid_days,
            *n_flags,
            present,
            ot_hrs,
            fmt_hhmm(work_minutes),
            emp.get("default_shift_code", "GS"),
            emp.get("site_code") or "",
            emp.get("site_code") or site_name,
            ot_hrs,
        ])

    # ---------------- SHEET 3: Daywise Headcount ----------------
    ws3 = wb.create_sheet("Daywise Headcount")
    ws3.append(["SITE NAME", site_name, "MONTH", month, "YEAR", year])
    ws3.append(["DAY SHIFT - WORKER TRADE HEADCOUNT"])
    ws3.append(["Sr", "Trade", *day_cols, "Total"])
    style_header_row(ws3, 3)

    for idx, (trade, arr) in enumerate(sorted(worker_counts.items()), start=1):
        ws3.append([idx, trade, *arr, sum(arr)])
    ws3.append(["", "DAYWISE HEAD COUNT", *[sum(worker_counts[t][i] for t in worker_counts) for i in range(31)], sum(sum(a) for a in worker_counts.values())])
    for c in ws3[ws3.max_row]:
        c.fill = sub_fill
        c.font = bold_font

    ws3.append([])
    ws3.append(["DAY SHIFT - STAFF DESIGNATION HEADCOUNT"])
    hdr_row = ws3.max_row + 1
    ws3.append(["Sr", "Designation", *day_cols, "Total"])
    style_header_row(ws3, hdr_row)
    for idx, (desig, arr) in enumerate(sorted(staff_counts.items()), start=1):
        ws3.append([idx, desig, *arr, sum(arr)])

    # ---------------- SHEET 4: Absentees & Missed Punch ----------------
    ws4 = wb.create_sheet("Absentees & Missed Punch")
    ws4.append(["NO PUNCH / MISSED PUNCH DAILY DATA", "Date:", selected_date])
    ws4.append(["Sr", "Name", "Designation", "EP No", "Punch Code", "Status", "In Time", "Out Time", "Remark", "Solution"])
    style_header_row(ws4, 2)
    abs_sr = 1
    for emp in employees:
        rec = daily_map.get(emp["id"], {}).get(selected_date)
        st = rec.get("status") if rec else "ABSENT"
        if st in ("ABSENT", "MISSED_PUNCH"):
            ws4.append([
                abs_sr,
                emp.get("full_name", ""),
                emp.get("designation_name", ""),
                emp.get("gate_pass_no") or "",
                emp.get("employee_code", ""),
                st,
                fmt_time_ist(rec.get("first_in")) if rec else "",
                fmt_time_ist(rec.get("last_out")) if rec else "",
                (rec or {}).get("remark") or "",
                (rec or {}).get("solution") or "",
            ])
            abs_sr += 1

    # ---------------- SHEET 5: Detailed Attendance ----------------
    ws5 = wb.create_sheet("Detailed Attendance")
    ws5.append([f"Monthly Detailed Attendance Report ({company_name})"])
    ws5.append(["Employee Code", "Employee Name", "Site", "Department", "Date", "Shift", "In Time", "Out Time", "Duration", "OT (hrs)", "Status", "Remark"])
    style_header_row(ws5, 2)
    for emp in employees:
        emp_days = daily_map.get(emp["id"], {})
        for d in range(1, days_in_month + 1):
            iso_date = f"{year:04d}-{month:02d}-{d:02d}"
            rec = emp_days.get(iso_date)
            if not rec:
                continue
            ws5.append([
                emp.get("employee_code", ""),
                emp.get("full_name", ""),
                emp.get("site_code") or site_name,
                emp.get("department_name") or "",
                iso_date,
                rec.get("shift_code") or "GS",
                fmt_time_ist(rec.get("first_in")),
                fmt_time_ist(rec.get("last_out")),
                fmt_hhmm(rec.get("work_minutes")),
                round(int(rec.get("overtime_minutes") or 0) / 60.0, 2),
                rec.get("status", ""),
                rec.get("remark") or "",
            ])

    # ---------------- SHEET 6: Morning TBT Headcount (Selected Date) ----------------
    ws6 = wb.create_sheet("Morning TBT Headcount")
    ws6.append(["MORNING TBT PHYSICAL CROSS-CHECK REPORT", "Site:", site_name, "Date:", selected_date])
    ws6.append(["Trade / Designation", "Category", "Active Roster", "Checked IN (TBT)", "Not Punched / Absent"])
    style_header_row(ws6, 2)
    tbt_summary = {}
    tbt_checked_in = []
    for emp in employees:
        rec = daily_map.get(emp["id"], {}).get(selected_date)
        st_val = rec.get("status") if rec else "ABSENT"
        is_in = st_val in ("ON_DUTY", "PRESENT", "LATE", "WOP", "HALF_DAY")
        key = ((emp.get("designation_name") or "OTHER").upper(), emp.get("employee_category", "WORKER"))
        tbt_summary.setdefault(key, [0, 0, 0])
        tbt_summary[key][0] += 1
        if is_in:
            tbt_summary[key][1] += 1
            tbt_checked_in.append((emp, rec, st_val))
        else:
            tbt_summary[key][2] += 1

    for (desig, cat), vals in sorted(tbt_summary.items()):
        ws6.append([desig, cat, vals[0], vals[1], vals[2]])
    ws6.append(["TOTAL", "", sum(v[0] for v in tbt_summary.values()), sum(v[1] for v in tbt_summary.values()), sum(v[2] for v in tbt_summary.values())])
    for c in ws6[ws6.max_row]:
        c.fill = sub_fill
        c.font = bold_font

    ws6.append([])
    ws6.append(["CHECKED-IN MORNING ROSTER (SYNCED VIA PUNCH CODE)"])
    tbt_hdr = ws6.max_row + 1
    ws6.append(["Sr", "Employee Name", "Category", "Designation / Trade", "EP No (Ref)", "Punch Code (Sync)", "Aadhar No (Ref)", "In Time (IST)", "Status", "TBT Physical Check"])
    style_header_row(ws6, tbt_hdr)
    for idx, (emp, rec, st_val) in enumerate(tbt_checked_in, start=1):
        ws6.append([
            idx,
            emp.get("full_name", ""),
            emp.get("employee_category", ""),
            emp.get("designation_name", ""),
            emp.get("gate_pass_no") or "",
            emp.get("employee_code", ""),
            emp.get("aadhar_no") or "",
            fmt_time_ist((rec or {}).get("first_in")),
            st_val,
            "",
        ])

    for ws in wb.worksheets:
        for col in ws.columns:
            col_letter = get_column_letter(col[0].column)
            max_len = max((len(str(c.value or "")) for c in col), default=8)
            ws.column_dimensions[col_letter].width = min(max(max_len + 3, 6), 30)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
