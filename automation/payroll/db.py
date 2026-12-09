"""
Pure business rules, attendance matrix adapters, and Mid-Month Site Transfer
split-payroll calculation helpers for TS Global Payroll & Compliance System.
"""

import calendar
import json
from datetime import datetime, timedelta

DOC_CHECKLIST_MASTER = [
    (1, "Aadhaar Card Copy (Self - Front & Back with DOB)", "Mandatory (All)"),
    (2, "Family Members Aadhaar Copies (For ESIC / PF Nominee)", "Mandatory (If Married)"),
    (3, "PAN Card Copy (Linked with Aadhaar)", "Mandatory (All)"),
    (4, "Bank Passbook Front Page / Cancelled Cheque", "Mandatory (All)"),
    (5, "Recent Colour Passport Size Photographs (4 Nos.)", "Mandatory (All)"),
    (6, "Educational Certificates (10th / 12th Marksheet)", "Mandatory (Staff/Tech)"),
    (7, "Technical / ITI / Trade / Degree Certificates", "If Applicable"),
    (8, "Previous Company Experience / Relieving / Last Payslip", "If Experienced"),
    (9, "UAN Card / Previous PF Member ID & ESIC Pehchan Card", "If Already Registered"),
    (10, "Police Clearance Certificate (PCC) / Character Cert.", "Mandatory (Gate Pass)"),
    (11, "Pre-Employment Medical Fitness Certificate (Form-O)", "Mandatory (Site Safety)"),
    (12, "Safety Induction & Gate Pass Undertaking Form", "Mandatory (Site Entry)"),
]

STATUS_TO_CODE = {
    "PRESENT": "P",
    "ON_DUTY": "P",
    "LATE": "P",
    "ABSENT": "A",
    "HALF_DAY": "HD",
    "HOLIDAY": "PH",
    "WEEK_OFF": "WO",
    "WOP": "WOP",
    "MISSED_PUNCH": "MP",
    "ON_LEAVE": "EL",
}

CODE_TO_STATUS = {
    "P": ("PRESENT", False),
    "A": ("ABSENT", False),
    "HD": ("HALF_DAY", False),
    "PH": ("HOLIDAY", False),
    "WO": ("WEEK_OFF", False),
    "WOP": ("WOP", True),
    "MP": ("MISSED_PUNCH", False),
    "EL": ("ON_LEAVE", False),
    "L": ("ON_LEAVE", False),
}


def normalize_gender(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip().lower()
    if s in ("m", "male"):
        return "Male"
    if s in ("f", "female"):
        return "Female"
    if s in ("o", "other"):
        return "Other"
    return None


def to_db_employee_category(manpower_type: str | None) -> str:
    s = (manpower_type or "MANPOWER").strip().upper()
    if s == "STAFF":
        return "STAFF"
    if s in ("WORKER", "MANPOWER"):
        return "WORKER"
    return "OTHER"


def to_ui_manpower_type(employee_category: str | None) -> str:
    s = (employee_category or "WORKER").strip().upper()
    return "STAFF" if s == "STAFF" else "MANPOWER"


def _parse_json_field(val, default):
    if val is None:
        return default
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return default


def month_bounds(month_year: str) -> tuple[str, str, int]:
    year_s, month_s = month_year.split("-")
    year, month = int(year_s), int(month_s)
    _, total_days = calendar.monthrange(year, month)
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{total_days:02d}", total_days


def compute_month_calendar_stats(month_year: str) -> dict:
    """Given 'YYYY-MM', compute total calendar days, Sundays, and Mon-Sat working days."""
    year_s, month_s = month_year.split("-")
    year, month = int(year_s), int(month_s)
    _, total_days = calendar.monthrange(year, month)
    sunday_days = [
        d for d in range(1, total_days + 1) if datetime(year, month, d).weekday() == 6
    ]
    sunday_count = len(sunday_days)
    standard_working_days = total_days - sunday_count
    return {
        "month_year": month_year,
        "total_calendar_days": total_days,
        "sunday_count": sunday_count,
        "sunday_days": sunday_days,
        "standard_working_days": standard_working_days,
    }


def compute_salary_breakdown(gross_salary: float, skill_category: str, site_rule: dict) -> dict:
    """
    Rule 1 & Verified Excel Component Logic:
    - Basic+VDA = MAX(skill_floor, gross * basic_vda_pct / 100)
    - HRA, Bonus, Leave = % of Basic+VDA
    - Other Earnings = MAX(0, Gross - Component_Total)
    - Floor Variance = MAX(0, Component_Total - Gross)
    """
    gross = float(gross_salary or 0.0)
    floors = _parse_json_field(
        site_rule.get("skill_floors") if "skill_floors" in site_rule else site_rule.get("skill_floors_json"),
        {},
    )
    skill_key = (skill_category or "").strip().upper()
    floor_val = float(floors.get(skill_key, 0.0))

    pct_basic = float(site_rule.get("basic_vda_pct", 50.0)) / 100.0
    pct_hra = float(site_rule.get("hra_pct_of_basic", 40.0)) / 100.0
    pct_bonus = float(site_rule.get("bonus_pct_of_basic", 8.33)) / 100.0
    pct_leave = float(site_rule.get("leave_pct_of_basic", 5.0)) / 100.0

    basic_vda = round(max(floor_val, gross * pct_basic))
    hra = round(basic_vda * pct_hra)
    bonus = round(basic_vda * pct_bonus)
    leave_amt = round(basic_vda * pct_leave)

    component_total = basic_vda + hra + bonus + leave_amt
    other_earnings = max(0.0, round(gross - component_total, 2))
    floor_variance_amt = max(0.0, round(component_total - gross, 2))
    floor_variance_flag = 1 if component_total > gross else 0

    return {
        "gross_salary": round(gross, 2),
        "basic_vda": float(basic_vda),
        "hra": float(hra),
        "bonus": float(bonus),
        "leave_amt": float(leave_amt),
        "other_earnings": float(other_earnings),
        "component_total": float(component_total),
        "floor_variance_amt": float(floor_variance_amt),
        "floor_variance_flag": floor_variance_flag,
    }


def compute_provisional_deadline(doj: str | None) -> str | None:
    if not doj:
        return None
    try:
        dt = datetime.strptime(str(doj).strip()[:10], "%Y-%m-%d")
        return (dt + timedelta(days=7)).strftime("%Y-%m-%d")
    except ValueError:
        return None


def prev_date_str(date_str: str) -> str:
    dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
    return (dt - timedelta(days=1)).strftime("%Y-%m-%d")


def allocate_month_segments(allocations: list[dict], month_year: str, fallback_site: dict | None = None) -> list[dict]:
    """
    Clips an employee's site allocations to [month_start, month_end] chronologically.
    Guarantees sorted non-overlapping segments for Mid-Month Site Transfer splitting.
    """
    m_start, m_end, _ = month_bounds(month_year)
    clipped = []
    for a in sorted(allocations or [], key=lambda x: (x.get("from_date") or "1900-01-01", x.get("id") or 0)):
        f_date = (a.get("from_date") or m_start)[:10]
        t_date = (a.get("to_date") or m_end)[:10]
        if t_date < m_start or f_date > m_end:
            continue
        seg_start = max(f_date, m_start)
        seg_end = min(t_date, m_end)
        if seg_start <= seg_end:
            clipped.append(
                {
                    "allocation_id": a.get("id"),
                    "client_id": a.get("client_id"),
                    "site_id": a.get("site_id"),
                    "from_date": seg_start,
                    "to_date": seg_end,
                    "transfer_reason": a.get("transfer_reason"),
                }
            )
    if not clipped and fallback_site:
        clipped.append(
            {
                "allocation_id": None,
                "client_id": fallback_site.get("client_id"),
                "site_id": fallback_site.get("site_id"),
                "from_date": m_start,
                "to_date": m_end,
                "transfer_reason": None,
            }
        )
    return clipped


def _allocate_integers(total_amount: int, weights: list[float]) -> list[float]:
    """Largest-Remainder integer allocation so segment statutory parts sum EXACTLY to monthly cap."""
    n = len(weights)
    if n == 0:
        return []
    if total_amount <= 0:
        return [0.0] * n
    w_sum = sum(max(0.0, w) for w in weights)
    if w_sum <= 0:
        out = [0.0] * n
        out[0] = float(total_amount)
        return out
    raw = [(max(0.0, w) / w_sum) * total_amount for w in weights]
    floors = [int(x) for x in raw]
    rem = int(total_amount) - sum(floors)
    order = sorted(range(n), key=lambda i: raw[i] - floors[i], reverse=True)
    for idx in order[:rem]:
        floors[idx] += 1
    return [float(x) for x in floors]


def _pick_salary_for_segment(seg_from: str, seg_to: str, salary_history: list[dict], fallback_salary: dict | None) -> dict:
    for s in sorted(salary_history or [], key=lambda x: (x.get("effective_from") or "", x.get("id") or 0), reverse=True):
        ef = (s.get("effective_from") or "1900-01-01")[:10]
        et = (s.get("effective_to") or "9999-12-31")[:10]
        if ef <= seg_to and et >= seg_from:
            return s
    return fallback_salary or {}


def daily_rows_to_matrix(att_rows: list[dict], month_year: str, active_site_ranges: list[tuple[str, str]] | None = None) -> dict:
    """
    Converts normalized Supabase daily_attendance rows for one employee in month_year
    into day_01..day_31 / night_01..night_31 + active site mask + OT/remarks.
    """
    _, _, total_days = month_bounds(month_year)
    by_date = {str(r["attendance_date"])[:10]: r for r in att_rows}
    days = {}
    nights = {}
    in_site = {}
    ot_minutes_total = 0
    hr_remark = None

    for d in range(1, 32):
        dk = f"day_{d:02d}"
        nk = f"night_{d:02d}"
        if d > total_days:
            days[dk] = None
            nights[nk] = None
            in_site[dk] = False
            continue
        date_str = f"{month_year}-{d:02d}"
        belongs = True
        if active_site_ranges is not None:
            belongs = any(s <= date_str <= e for s, e in active_site_ranges)
        in_site[dk] = belongs
        row = by_date.get(date_str)
        if not row:
            days[dk] = None
            nights[nk] = None
            continue
        if row.get("is_week_off_present"):
            days[dk] = "WOP"
        else:
            days[dk] = STATUS_TO_CODE.get((row.get("status") or "").upper(), None)
        nights[nk] = "N" if row.get("is_night_manday") else None
        if belongs:
            ot_minutes_total += int(row.get("overtime_minutes") or 0)
            if row.get("remark"):
                hr_remark = row.get("remark")

    return {
        "days": days,
        "nights": nights,
        "in_site_mask": in_site,
        "ot_hours": round(ot_minutes_total / 60.0, 2),
        "hr_remark": hr_remark,
    }


def matrix_to_daily_upserts(
    employee_id: int,
    month_year: str,
    day_codes: list[str | None],
    night_codes: list[str | None],
    allowed_ranges: list[tuple[str, str]] | None = None,
    ot_hours: float | None = None,
    hr_remark: str | None = None,
) -> list[dict]:
    """Builds daily_attendance upsert dicts for allowed dates in month_year."""
    _, _, total_days = month_bounds(month_year)
    upserts = []
    allowed_dates = []
    for d in range(1, total_days + 1):
        date_str = f"{month_year}-{d:02d}"
        if allowed_ranges is not None and not any(s <= date_str <= e for s, e in allowed_ranges):
            continue
        allowed_dates.append((d, date_str))

    last_date = allowed_dates[-1][1] if allowed_dates else None
    for d, date_str in allowed_dates:
        idx = d - 1
        code = (day_codes[idx] or "").strip().upper() if idx < len(day_codes) else ""
        night = (night_codes[idx] or "").strip().upper() == "N" if idx < len(night_codes) else False
        if not code and not night and date_str != last_date:
            continue
        status, is_wop = CODE_TO_STATUS.get(code, ("ABSENT", False))
        payload = {
            "employee_id": employee_id,
            "attendance_date": date_str,
            "status": status,
            "is_week_off_present": is_wop,
            "is_night_manday": night,
        }
        if ot_hours is not None:
            payload["overtime_minutes"] = int(round(float(ot_hours) * 60)) if date_str == last_date else 0
        if hr_remark is not None and date_str == last_date:
            payload["remark"] = hr_remark
        upserts.append(payload)
    return upserts


def compute_split_site_cycle_summary(
    month_year: str,
    segments: list[dict],
    daily_att_rows: list[dict],
    site_rules_by_id: dict[int, dict],
    cycle_by_site_id: dict[int, dict],
    emp_kyc: dict,
    emp_salary: dict,
    salary_history: list[dict] | None = None,
    leave_adjusted: float = 0.0,
) -> dict:
    """
    Core Mid-Month Site Transfer Split Engine:
    - Aggregates attendance per site segment inside month_year
    - Caps Mon-Sat regular paid days once across combined segments against monthly divisor
    - Calculates site-wise earnings & OT
    - Deducts PF (₹25k wage cap), ESIC, and PT (₹200 threshold) ONCE per employee-month
      across combined earnings and reconciles exact integer rupees back to segments.
    """
    cal_stats = compute_month_calendar_stats(month_year)
    sunday_set = set(cal_stats["sunday_days"])
    by_date = {str(r["attendance_date"])[:10]: r for r in daily_att_rows}

    if not segments:
        return {"segments": [], "totals": {}, "is_split": False}

    primary_site_id = segments[-1]["site_id"]
    primary_cycle = cycle_by_site_id.get(primary_site_id) or next(iter(cycle_by_site_id.values()), {})
    monthly_std_wd = float(primary_cycle.get("editable_working_days") or cal_stats["standard_working_days"])
    rem_regular_cap = monthly_std_wd

    seg_results = []
    for i, seg in enumerate(segments):
        sid = seg["site_id"]
        rule = site_rules_by_id.get(sid) or {}
        cyc = cycle_by_site_id.get(sid) or primary_cycle
        seg_std_wd = float(cyc.get("editable_working_days") or monthly_std_wd)

        present = absent = half = ph = wo = wop = night_md = el_days = 0.0
        ot_mins = 0
        s_day = int(seg["from_date"][8:10])
        e_day = int(seg["to_date"][8:10])

        for day_num in range(s_day, e_day + 1):
            date_str = f"{month_year}-{day_num:02d}"
            row = by_date.get(date_str)
            if not row:
                continue
            code = "WOP" if row.get("is_week_off_present") else STATUS_TO_CODE.get((row.get("status") or "").upper(), "")
            is_sun = day_num in sunday_set
            if code == "WOP" or (is_sun and code in ("P", "WOP")):
                wop += 1.0
            elif code == "P":
                present += 1.0
            elif code in ("A", "MP"):
                absent += 1.0
            elif code == "HD":
                half += 1.0
            elif code == "PH":
                ph += 1.0
            elif code == "WO":
                wo += 1.0
            elif code == "EL":
                el_days += 1.0
            if row.get("is_night_manday"):
                night_md += 1.0
            ot_mins += int(row.get("overtime_minutes") or 0)

        raw_mon_sat = present + ph + (0.5 * half)
        seg_regular = min(rem_regular_cap, raw_mon_sat)
        seg_extra = max(0.0, raw_mon_sat - seg_regular)
        rem_regular_cap = max(0.0, rem_regular_cap - seg_regular)
        seg_sunday_wop = wop + seg_extra
        base_lv = float(leave_adjusted or 0.0) if i == len(segments) - 1 else 0.0
        seg_leave_adj = max(base_lv, el_days)
        seg_paid_days = round(seg_regular + seg_leave_adj, 2)
        ot_hours = round(ot_mins / 60.0, 2)

        sal = _pick_salary_for_segment(seg["from_date"], seg["to_date"], salary_history or [], emp_salary)
        gross = float(sal.get("gross_salary") or 0.0)
        basic = float(sal.get("basic_vda") or 0.0)
        hra = float(sal.get("hra") or 0.0)
        bonus = float(sal.get("bonus") or 0.0)
        leave_amt = float(sal.get("leave_amt") or 0.0)
        other_e = float(sal.get("other_earnings") or 0.0)
        pay_basis = (sal.get("pay_basis") or "MONTHLY").upper()
        ot_rule = (sal.get("ot_rule") or "SINGLE").upper()

        if pay_basis == "PER_DAY":
            per_day = float(sal.get("per_day_contract_rate") or gross)
            ratio = (seg_paid_days / seg_std_wd) if seg_std_wd > 0 else 0.0
            earn_gross = float(round(per_day * seg_paid_days))
        else:
            per_day = (gross / seg_std_wd) if seg_std_wd > 0 else 0.0
            ratio = (seg_paid_days / seg_std_wd) if seg_std_wd > 0 else 0.0
            earn_gross = float(round(gross * ratio))

        earn_basic = float(round(basic * ratio))
        earn_hra = float(round(hra * ratio))
        earn_bonus = float(round(bonus * ratio))
        earn_leave = float(round(leave_amt * ratio))
        earn_other = float(round(other_e * ratio))

        shift_hrs = float(rule.get("default_shift_hrs") or 8.0)
        ot_mult = float(rule.get("ot_multiplier") or 1.0)
        if ot_rule == "NA":
            ot_pay = 0.0
        else:
            ot_pay = float(round((seg_sunday_wop + night_md) * per_day + (ot_hours * (per_day / shift_hrs if shift_hrs else 0.0) * ot_mult)))

        seg_results.append(
            {
                "site_id": sid,
                "site_code": rule.get("site_code") or seg.get("site_code"),
                "site_name": rule.get("site_name") or seg.get("site_name"),
                "allocation_from": seg["from_date"],
                "allocation_to": seg["to_date"],
                "present_days": present,
                "absent_days": absent,
                "half_days": half,
                "paid_holidays": ph,
                "wo_days": wo,
                "sunday_wop_days": seg_sunday_wop,
                "night_mandays": night_md,
                "ot_hours": ot_hours,
                "regular_paid_days": seg_regular,
                "leave_adjusted_days": seg_leave_adj,
                "final_paid_days": seg_paid_days,
                "per_day_rate": round(per_day, 2),
                "gross_salary": gross,
                "earn_basic": earn_basic,
                "earn_hra": earn_hra,
                "earn_bonus": earn_bonus,
                "earn_leave": earn_leave,
                "earn_other": earn_other,
                "earn_gross": earn_gross,
                "ot_pay": ot_pay,
                "total_earnings": round(earn_gross + ot_pay, 2),
                "floor_variance_flag": bool(sal.get("floor_variance_flag")),
            }
        )

    # Combined Monthly Statutory Deductions (Capped ONCE per employee-month)
    prim_rule = site_rules_by_id.get(primary_site_id) or {}
    total_earn_basic = sum(s["earn_basic"] for s in seg_results)
    total_earn_gross = sum(s["earn_gross"] for s in seg_results)
    total_earnings_all = sum(s["total_earnings"] for s in seg_results)

    uan = str(emp_kyc.get("uan_no") or "").strip()
    pf_eligible = (emp_kyc.get("pf_applicable") == "YES") and (len(uan) == 12 and uan.isdigit())
    monthly_pf_emp = 0
    monthly_pf_empr = 0
    if pf_eligible:
        pf_cap = float(prim_rule.get("pf_wage_cap") or 25000.0)
        pf_base = min(total_earn_basic, pf_cap)
        monthly_pf_emp = int(round(pf_base * (float(prim_rule.get("pf_emp_pct") or 12.0) / 100.0)))
        monthly_pf_empr = int(round(pf_base * (float(prim_rule.get("pf_empr_pct") or 13.0) / 100.0)))

    esic_ip = str(emp_kyc.get("esic_ip_no") or "").strip()
    ref_gross = float((emp_salary or {}).get("gross_salary") or (seg_results[-1]["gross_salary"] if seg_results else 0.0))
    esic_cap = float(prim_rule.get("esic_wage_cap") or 21000.0)
    esic_eligible = (emp_kyc.get("esic_applicable") == "YES") and bool(esic_ip) and (ref_gross <= esic_cap)
    monthly_esic_emp = 0
    monthly_esic_empr = 0
    if esic_eligible:
        monthly_esic_emp = int(round(total_earnings_all * (float(prim_rule.get("esic_emp_pct") or 0.75) / 100.0)))
        monthly_esic_empr = int(round(total_earnings_all * (float(prim_rule.get("esic_empr_pct") or 3.25) / 100.0)))

    pt_slabs = _parse_json_field(
        prim_rule.get("pt_slabs") if "pt_slabs" in prim_rule else prim_rule.get("pt_slab_json"),
        [{"min_gross": 12000, "pt_amount": 200}],
    )
    monthly_pt = 0.0
    for slab in pt_slabs:
        if total_earn_gross >= float(slab.get("min_gross", 12000)):
            monthly_pt = max(monthly_pt, float(slab.get("pt_amount", 200)))

    basic_weights = [s["earn_basic"] for s in seg_results]
    earn_weights = [s["total_earnings"] for s in seg_results]
    pf_emp_alloc = _allocate_integers(monthly_pf_emp, basic_weights)
    pf_empr_alloc = _allocate_integers(monthly_pf_empr, basic_weights)
    esic_emp_alloc = _allocate_integers(monthly_esic_emp, earn_weights)
    esic_empr_alloc = _allocate_integers(monthly_esic_empr, earn_weights)

    pt_idx = max(range(len(seg_results)), key=lambda i: (seg_results[i]["earn_gross"], -i))

    for i, s in enumerate(seg_results):
        s["pf_emp"] = pf_emp_alloc[i]
        s["pf_empr"] = pf_empr_alloc[i]
        s["esic_emp"] = esic_emp_alloc[i]
        s["esic_empr"] = esic_empr_alloc[i]
        s["pt_ded"] = monthly_pt if i == pt_idx else 0.0
        s["statutory_deductions"] = round(s["pf_emp"] + s["esic_emp"] + s["pt_ded"], 2)
        s["employer_ctc"] = round(s["total_earnings"] + s["pf_empr"] + s["esic_empr"], 2)

    totals = {
        "present_days": sum(s["present_days"] for s in seg_results),
        "absent_days": sum(s["absent_days"] for s in seg_results),
        "half_days": sum(s["half_days"] for s in seg_results),
        "paid_holidays": sum(s["paid_holidays"] for s in seg_results),
        "wo_days": sum(s["wo_days"] for s in seg_results),
        "sunday_wop_days": sum(s["sunday_wop_days"] for s in seg_results),
        "night_mandays": sum(s["night_mandays"] for s in seg_results),
        "ot_hours": round(sum(s["ot_hours"] for s in seg_results), 2),
        "regular_paid_days": round(sum(s["regular_paid_days"] for s in seg_results), 2),
        "leave_adjusted_days": round(sum(s["leave_adjusted_days"] for s in seg_results), 2),
        "final_paid_days": round(sum(s["final_paid_days"] for s in seg_results), 2),
        "earn_basic": round(total_earn_basic, 2),
        "earn_hra": round(sum(s["earn_hra"] for s in seg_results), 2),
        "earn_bonus": round(sum(s["earn_bonus"] for s in seg_results), 2),
        "earn_leave": round(sum(s["earn_leave"] for s in seg_results), 2),
        "earn_other": round(sum(s["earn_other"] for s in seg_results), 2),
        "earn_gross": round(total_earn_gross, 2),
        "ot_pay": round(sum(s["ot_pay"] for s in seg_results), 2),
        "total_earnings": round(total_earnings_all, 2),
        "pf_emp": float(monthly_pf_emp),
        "pf_empr": float(monthly_pf_empr),
        "esic_emp": float(monthly_esic_emp),
        "esic_empr": float(monthly_esic_empr),
        "pt_ded": float(monthly_pt),
        "statutory_deductions": round(monthly_pf_emp + monthly_esic_emp + monthly_pt, 2),
        "employer_ctc": round(total_earnings_all + monthly_pf_empr + monthly_esic_empr, 2),
        "pf_compliance_track": "COMPLIANCE_PF" if pf_eligible else "NON_COMPLIANCE",
    }

    return {"segments": seg_results, "totals": totals, "is_split": len(seg_results) > 1}


# ---------------------------------------------------------------------------
# STAGE 4: PRE-PAYROLL CLEARANCE GATE
# ---------------------------------------------------------------------------

def evaluate_employee_hold_reasons(
    profile: dict,
    kyc: dict,
    unresolved_exc_count: int = 0,
    today_str: str | None = None,
) -> list[str]:
    """Determines deterministic auto-hold flags for an employee in a payroll cycle."""
    today = today_str or datetime.now().strftime("%Y-%m-%d")
    reasons: list[str] = []

    if not profile.get("doj"):
        reasons.append("MISSING_DOJ")
    if not (kyc.get("account_no") and kyc.get("ifsc_code")):
        reasons.append("MISSING_BANK_OR_IFSC")
    if kyc.get("pf_applicable") == "YES":
        uan = str(kyc.get("uan_no") or "").strip()
        if not (len(uan) == 12 and uan.isdigit()):
            reasons.append("INVALID_UAN")

    deadline = profile.get("provisional_deadline") or compute_provisional_deadline(profile.get("doj"))
    if profile.get("dossier_status") == "PROVISIONAL":
        if deadline and today > str(deadline)[:10]:
            reasons.append("PROVISIONAL_OVERDUE_7D")
        elif profile.get("l3_approval_status") != "APPROVED":
            reasons.append("PENDING_L3_AND_FRM01_DOSSIER")
    elif profile.get("l3_approval_status") != "APPROVED":
        reasons.append("PENDING_L3_APPROVAL")

    if unresolved_exc_count > 0:
        reasons.append("UNRESOLVED_ATT_EXCEPTION")
    return reasons


def resolve_clearance_status(auto_reasons: list[str], manual_override_status: str | None) -> str:
    if manual_override_status == "FORCE_CLEAR":
        return "CLEARED"
    if manual_override_status == "MANUAL_HOLD":
        return "ON_HOLD"
    return "ON_HOLD" if auto_reasons else "CLEARED"


# ---------------------------------------------------------------------------
# STAGE 5 & 6: ANNEXURE-1 & CONFIGURABLE BANK BATCH TEMPLATE
# ---------------------------------------------------------------------------

DEFAULT_BANK_TEMPLATE = [
    {"key": "sr_no", "header": "Sr. No.", "enabled": True},
    {"key": "employee_code", "header": "Employee Code", "enabled": True},
    {"key": "beneficiary_name", "header": "Beneficiary Name", "enabled": True},
    {"key": "bank_name", "header": "Bank Name", "enabled": True},
    {"key": "branch_name", "header": "Branch", "enabled": True},
    {"key": "account_no", "header": "Account Number", "enabled": True},
    {"key": "ifsc_code", "header": "IFSC Code", "enabled": True},
    {"key": "net_payable", "header": "Transfer Amount (INR)", "enabled": True},
    {"key": "pf_compliance_track", "header": "Compliance Track", "enabled": True},
    {"key": "site_code", "header": "Site", "enabled": True},
    {"key": "remarks", "header": "Payment Narration / Remarks", "enabled": True},
]


def build_annexure1_summary(lines: list[dict], site_rules_by_id: dict[int, dict] | None = None) -> list[dict]:
    """Rolls up Payroll Line Items into Annexure-1 Client Billing & Mandays Summary."""
    groups: dict[tuple, dict] = {}
    for ln in lines:
        sid = ln.get("site_id")
        site_meta = (site_rules_by_id or {}).get(sid) or {}
        sc = ln.get("site_code") or site_meta.get("site_code") or str(sid)
        sn = ln.get("site_name") or site_meta.get("site_name") or sc
        mt = ln.get("manpower_type") or "MANPOWER"
        track = ln.get("pf_compliance_track") or "NON_COMPLIANCE"
        key = (sc, mt, track)
        g = groups.setdefault(
            key,
            {
                "site_code": sc,
                "site_name": sn,
                "manpower_type": mt,
                "pf_compliance_track": track,
                "headcount": 0,
                "cleared_count": 0,
                "hold_count": 0,
                "paid_days": 0.0,
                "sunday_wop_days": 0.0,
                "night_mandays": 0.0,
                "total_mandays": 0.0,
                "ot_hours": 0.0,
                "earn_gross": 0.0,
                "ot_pay": 0.0,
                "total_earnings": 0.0,
                "pf_emp": 0.0,
                "pf_empr": 0.0,
                "esic_emp": 0.0,
                "esic_empr": 0.0,
                "pt_ded": 0.0,
                "advance_ded": 0.0,
                "other_ded_total": 0.0,
                "net_payable": 0.0,
                "cleared_net_payable": 0.0,
                "hold_net_payable": 0.0,
                "employer_ctc": 0.0,
            },
        )
        g["headcount"] += 1
        net = float(ln.get("net_payable") or 0.0)
        if ln.get("clearance_status") == "CLEARED" and not ln.get("hold_flag"):
            g["cleared_count"] += 1
            g["cleared_net_payable"] += net
        else:
            g["hold_count"] += 1
            g["hold_net_payable"] += net
        for fld in (
            "paid_days", "sunday_wop_days", "night_mandays", "ot_hours",
            "earn_gross", "ot_pay", "total_earnings",
            "pf_emp", "pf_empr", "esic_emp", "esic_empr", "pt_ded",
            "advance_ded", "other_ded_total", "net_payable", "employer_ctc",
        ):
            g[fld] += float(ln.get(fld) or 0.0)

    out = []
    for g in sorted(groups.values(), key=lambda x: (x["site_code"], x["manpower_type"], x["pf_compliance_track"])):
        g["total_mandays"] = round(g["paid_days"] + g["sunday_wop_days"] + g["night_mandays"], 2)
        for k, v in list(g.items()):
            if isinstance(v, float):
                g[k] = round(v, 2)
        out.append(g)
    return out


REPORT_ALIAS_LABELS = {
    "payroll_code": "Emp Code",
    "gate_pass_no": "Gate Pass No",
    "paid_days": "Paid Days",
    "site_name": "Site Name",
    "total_mandays": "Total Mandays",
    "day_count": "Day Count",
    "night_count": "Night Count",
    "ot_count": "OT / Sun Days",
    "gross_salary": "Master Gross (INR)",
    "pf_applicable": "PF App",
    "closing_balance": "Closing Bal (INR)",
    "bank_verified_flag": "Bank Verified",
}


# ---------------------------------------------------------------------------
# PRESET & CUSTOM REPORT BUILDER ENGINE
# ---------------------------------------------------------------------------

REPORT_DATASET_COLUMNS = {
    "EMPLOYEE_MASTER": [
        ("employee_code", "Emp Code"), ("full_name", "Full Name"), ("site_code", "Site"),
        ("manpower_type", "Category"), ("designation", "Trade / Designation"), ("doj", "DOJ"),
        ("gate_pass_id", "Gate Pass No"), ("mobile_primary", "Mobile"), ("aadhaar_no", "Aadhaar"),
        ("pf_applicable", "PF App"), ("uan_no", "UAN"), ("esic_applicable", "ESIC App"),
        ("bank_name", "Bank"), ("account_no", "Account No"), ("ifsc_code", "IFSC"),
        ("gross_salary", "Gross (INR)"), ("dossier_status", "Dossier"), ("provisional_deadline", "7-Day Deadline"),
        ("provisional_overdue", "Overdue"), ("docs_submitted", "Docs OK"), ("l3_approval_status", "L3 Status"),
        ("clearance_status", "Clearance"), ("hold_reasons", "Hold Reasons"),
    ],
    "ATTENDANCE_MATRIX": [
        ("employee_code", "Emp Code"), ("full_name", "Full Name"), ("site_code", "Site"),
        ("manpower_type", "Category"), ("designation", "Designation"), ("gate_pass_id", "Gate Pass"),
        ("present_days", "Present"), ("absent_days", "Absent"), ("half_days", "Half Day"),
        ("paid_holidays", "Holiday"), ("wo_days", "Week Off"), ("sunday_wop_days", "Sun/WOP"),
        ("night_mandays", "Night"), ("ot_hours", "OT Hrs"), ("regular_paid_days", "Reg Paid"),
        ("leave_adjusted_days", "Leave Adj"), ("final_paid_days", "Final Paid"), ("is_split", "Split Site"),
        ("split_badge", "Split Window"), ("hr_remark", "Remark"),
    ],
    "PAYROLL_REGISTER": [
        ("employee_code", "Emp Code"), ("full_name", "Full Name"), ("site_code", "Site"),
        ("manpower_type", "Category"), ("designation", "Designation"), ("pf_compliance_track", "Track"),
        ("clearance_status", "Clearance"), ("paid_days", "Paid Days"), ("per_day_rate", "Day Rate"),
        ("earn_basic", "Earned Basic+VDA"), ("earn_hra", "Earned HRA"), ("earn_bonus", "Earned Bonus"),
        ("earn_leave", "Earned Leave"), ("earn_other", "Other Earn"), ("earn_gross", "Earned Gross"),
        ("night_mandays", "Night"), ("sunday_wop_days", "Sun/WOP"), ("ot_pay", "OT Pay"),
        ("total_earnings", "Total Earnings"), ("pf_emp", "PF (Emp)"), ("pf_empr", "PF (Empr)"),
        ("esic_emp", "ESIC (Emp)"), ("esic_empr", "ESIC (Empr)"), ("pt_ded", "PT"),
        ("advance_ded", "Advance Ded"), ("other_ded_total", "Other Ded"), ("total_deductions", "Total Ded"),
        ("net_payable", "Net Payable"), ("employer_ctc", "Employer CTC"),
        ("account_no", "Account No"), ("ifsc_code", "IFSC"), ("uan_no", "UAN"),
    ],
    "ANNEXURE_1": [
        ("site_code", "Site"), ("manpower_type", "Category"), ("pf_compliance_track", "Compliance Track"),
        ("headcount", "Headcount"), ("cleared_count", "Cleared"), ("hold_count", "On Hold"),
        ("paid_days", "Total Paid Days"), ("sunday_wop_days", "Sun/WOP"), ("night_mandays", "Night Mandays"),
        ("earn_gross", "Earned Gross (INR)"), ("ot_pay", "OT Pay (INR)"), ("total_earnings", "Total Earnings"),
        ("pf_emp", "PF Emp"), ("pf_empr", "PF Empr"), ("esic_emp", "ESIC Emp"), ("esic_empr", "ESIC Empr"),
        ("pt_ded", "PT"), ("advance_ded", "Advance"), ("other_ded_total", "Other Ded"),
        ("cleared_net_payable", "Cleared Net Pay"), ("hold_net_payable", "Hold Net Pay"),
        ("net_payable", "Total Net Pay"), ("employer_ctc", "Employer CTC"),
    ],
    "TRADE_HEADCOUNT": [
        ("site_code", "Site"), ("manpower_type", "Category"), ("designation", "Trade / Designation"),
        ("headcount", "Active Count"), ("present_days", "Present Days"), ("absent_days", "Absent Days"),
        ("sunday_wop_days", "Sun/WOP Days"), ("night_mandays", "Night Mandays"), ("ot_hours", "OT Hrs"),
        ("final_paid_days", "Final Paid Days"), ("gross_monthly_sum", "Master Gross Sum"),
        ("earn_gross_sum", "Earned Gross Sum"),
    ],
    "ABSENT_CHECKER": [
        ("employee_code", "Emp Code"), ("full_name", "Full Name"), ("site_code", "Site"),
        ("manpower_type", "Category"), ("designation", "Designation"), ("attendance_date", "Date"),
        ("status", "Status"), ("remark", "HR Remark"), ("solution", "Solution / Follow-up"),
        ("lifecycle_status", "Lifecycle Status"),
    ],
}


def apply_dynamic_filters_and_projection(
    rows: list[dict],
    base_dataset: str,
    filters: dict | list | None = None,
    selected_columns: list[str] | None = None,
    sort_by: str | None = None,
) -> dict:
    """
    Filters report rows on any combination of quick filter keys OR rule conditions
    [{"field": ..., "op": "eq|neq|contains|gte|lte|in", "value": ...}], then
    projects requested columns cleanly.
    """
    all_cols = REPORT_DATASET_COLUMNS.get(base_dataset) or []
    # Extend ATTENDANCE_MATRIX dynamically with day_01..day_31 if requested
    if base_dataset == "ATTENDANCE_MATRIX" and rows:
        day_cols = [(f"day_{d:02d}", f"D{d:02d}") for d in range(1, 32) if f"day_{d:02d}" in rows[0]]
        all_cols = all_cols[:6] + day_cols + all_cols[6:]
    col_label_map = {**REPORT_ALIAS_LABELS, **dict(all_cols)}

    filtered = list(rows)
    if isinstance(filters, dict):
        rules = filters.get("rules") or []
        quick = {k: v for k, v in filters.items() if k != "rules" and v not in (None, "", [])}
    elif isinstance(filters, list):
        rules = filters
        quick = {}
    else:
        rules = []
        quick = {}

    for k, v in quick.items():
        if k == "search":
            q = str(v).strip().lower()
            filtered = [r for r in filtered if q in " ".join(str(val or "") for val in r.values()).lower()]
        elif k == "site_id":
            filtered = [r for r in filtered if str(r.get("site_id")) == str(v)]
        elif k == "provisional_overdue":
            want = str(v).lower() in ("1", "true", "yes")
            filtered = [r for r in filtered if bool(r.get("provisional_overdue")) == want]
        elif k == "clearance_or_overdue":
            if str(v).lower() in ("1", "true", "yes"):
                filtered = [r for r in filtered if r.get("clearance_status") == "ON_HOLD" or bool(r.get("provisional_overdue"))]
        elif k == "status_in" and isinstance(v, list):
            want_set = {str(x).upper() for x in v}
            filtered = [r for r in filtered if str(r.get("status") or "").upper() in want_set]
        elif k == "min_absent":
            filtered = [r for r in filtered if float(r.get("absent_days") or 0) >= float(v)]
        else:
            filtered = [r for r in filtered if str(r.get(k) or "").strip().upper() == str(v).strip().upper()]

    for rule in rules:
        fld = rule.get("field")
        op = (rule.get("op") or "eq").lower()
        val = rule.get("value")
        if not fld or val in (None, ""):
            continue
        next_rows = []
        for r in filtered:
            rv = r.get(fld)
            if op == "eq" and str(rv or "").strip().lower() == str(val).strip().lower():
                next_rows.append(r)
            elif op == "neq" and str(rv or "").strip().lower() != str(val).strip().lower():
                next_rows.append(r)
            elif op == "contains" and str(val).strip().lower() in str(rv or "").lower():
                next_rows.append(r)
            elif op in ("gte", "lte"):
                try:
                    num_rv = float(rv or 0)
                    num_val = float(val)
                    if (op == "gte" and num_rv >= num_val) or (op == "lte" and num_rv <= num_val):
                        next_rows.append(r)
                except (TypeError, ValueError):
                    if (op == "gte" and str(rv or "") >= str(val)) or (op == "lte" and str(rv or "") <= str(val)):
                        next_rows.append(r)
            elif op == "in":
                choices = val if isinstance(val, list) else [x.strip() for x in str(val).split(",")]
                if str(rv or "").strip().upper() in {c.upper() for c in choices}:
                    next_rows.append(r)
        filtered = next_rows

    if sort_by:
        desc = sort_by.startswith("-")
        s_col = sort_by[1:] if desc else sort_by
        filtered.sort(key=lambda r: (r.get(s_col) is None, str(r.get(s_col) or "")), reverse=desc)

    chosen = [c for c in (selected_columns or []) if c in col_label_map or (filtered and c in filtered[0])]
    if not chosen:
        chosen = [c[0] for c in all_cols]
        if not chosen and filtered:
            chosen = list(filtered[0].keys())

    columns_meta = [{"key": c, "label": col_label_map.get(c, c.replace("_", " ").title())} for c in chosen]
    projected = [{c: r.get(c) for c in chosen} for r in filtered]
    available_cols = [{"key": k, "label": lbl} for k, lbl in all_cols]
    return {"columns": columns_meta, "available_columns": available_cols, "rows": projected, "row_count": len(projected)}


def export_table_to_xlsx_bytes(title: str, columns: list[dict], rows: list[dict]) -> bytes:
    """Builds a formatted OpenPyXL .xlsx workbook in memory."""
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = (title or "Export")[:31]

    hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True, size=10)
    title_font = Font(bold=True, size=12, color="0F172A")

    ws.cell(row=1, column=1, value=title).font = title_font
    headers = [c["label"] for c in columns]
    keys = [c["key"] for c in columns]

    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=3, column=c_idx, value=h)
        cell.fill = hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for r_idx, row in enumerate(rows, start=4):
        for c_idx, k in enumerate(keys, start=1):
            val = row.get(k)
            if isinstance(val, (list, dict)):
                val = json.dumps(val)
            ws.cell(row=r_idx, column=c_idx, value=val)

    for c_idx, h in enumerate(headers, start=1):
        col_letter = ws.cell(row=3, column=c_idx).column_letter
        max_len = max([len(str(h))] + [len(str(r.get(keys[c_idx - 1]) or "")) for r in rows[:200]])
        ws.column_dimensions[col_letter].width = min(42, max(12, max_len + 3))

    ws.freeze_panes = "A4"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

