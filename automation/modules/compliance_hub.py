import streamlit as st
import pandas as pd
import io
from automation.config import load_settings
from automation.utils.excel_helpers import (
    parse_sheet_month_year, scan_and_validate_data, clean_num, format_doj, create_blank_template, safe_get
)
from automation.utils.word_generators import generate_form18_docx
from automation.utils.pdf_generators import generate_form18_pdf

def render(selected_site, cal_year=2026):
    settings = load_settings()
    st.subheader(f"📑 Statutory Compliance Hub & Registers (Site: {selected_site})")

    # Resolve live Global Scope defaults when connected to Supabase
    scope_est = settings.get('establishment_name', "AAIKRUPA INFRATECH PVT. LTD.")
    scope_pe = settings.get('principal_employer', f"M/S. MUNDRA PETROCHEM LIMITED, MUNDRA, KACHCHH" if "MUNDRA" in selected_site.upper() else f"{selected_site}, KUTCH")
    scope_lic = settings.get('license_no', "1199597230")
    scope_client_id = None
    scope_site_id = None
    scope_site_code = selected_site
    scope_store = None
    try:
        from automation.utils.org_context import get_active_cloud_store, get_entity_meta, get_global_scope, get_live_snapshot_cached
        _g_scope = get_global_scope()
        _g_snap = get_live_snapshot_cached(_g_scope.get("month_year") or f"{cal_year}-12")
        if _g_snap:
            _c_by_id = {c["client_id"]: c for c in (_g_snap.get("clients") or [])}
            _s_by_id = {s["site_id"]: s for s in (_g_snap.get("sites") or [])}
            _raw_cid = _g_scope.get("client_id")
            _raw_sid = _g_scope.get("site_id")
            scope_client_id = _raw_cid if isinstance(_raw_cid, int) else None
            scope_site_id = _raw_sid if isinstance(_raw_sid, int) else None
            if not scope_site_id and _g_snap.get("sites"):
                scope_site_id = _g_snap["sites"][0]["site_id"]
                scope_client_id = _g_snap["sites"][0]["client_id"]
            if scope_site_id and scope_site_id in _s_by_id:
                _srow = _s_by_id[scope_site_id]
                _crow = _c_by_id.get(_srow.get("client_id")) or {}
                _emeta = get_entity_meta(_srow.get("entity_code") or _crow.get("entity_code"))
                scope_est = _emeta.get("name", scope_est)
                scope_pe = _crow.get("client_name") or scope_pe
                scope_lic = _srow.get("clra_license_no") or scope_lic
                scope_site_code = _srow.get("site_code") or scope_site_code
        scope_store = get_active_cloud_store()
    except Exception:
        scope_store = None

    tabs = st.tabs([
        "📄 Form 18 (Leave with Wages)", 
        "📥 Download Blank Compliance Templates", 
        "ℹ️ Statutory Rules & Guidelines"
    ])

    with tabs[0]:
        st.markdown("#### Form 18 — Register of Leave with Wages (Rule 94, Gujarat Factories Rules, 1963)")
        
        col1, col2 = st.columns(2)
        with col1:
            contractor_name = st.text_input("Contractor / Establishment Name", value=scope_est, key="form18_est")
            license_no = st.text_input("License No.", value=scope_lic, key="form18_lic")
        with col2:
            principal_employer = st.text_input("Principal Employer Name & Address", value=scope_pe, key="form18_pe")

        st.markdown("---")
        src_mode = st.segmented_control(
            "Form 18 Data Source",
            ["☁️ Pull from Live Supabase Cloud", "📂 Upload Consolidated Excel (.xlsx)"],
            default="☁️ Pull from Live Supabase Cloud" if scope_store and scope_site_id else "📂 Upload Consolidated Excel (.xlsx)",
            key="form18_src_mode",
        ) or "📂 Upload Consolidated Excel (.xlsx)"

        master_df = None
        sheet_info = []
        uploaded_excel = None
        if src_mode == "☁️ Pull from Live Supabase Cloud":
            if not (scope_store and scope_client_id and scope_site_id):
                st.info("Select an active Client & Site in the Global Organization Scope Bar above (or authenticate Supabase) to build Form 18 directly from Cloud attendance.")
            else:
                from automation.payroll.service import get_attendance_matrix_view
                st.caption(f"Cloud Target Site: **{scope_site_code}** | Year: **{cal_year}** (pulls monthly attendance & leave ledger directly from Supabase)")
                month_nums = st.multiselect(
                    "Include Months from Supabase Cloud",
                    list(range(1, 13)),
                    default=[11, 12],
                    format_func=lambda m: f"{pd.Timestamp(cal_year, m, 1).strftime('%B %Y')}",
                    key="form18_cloud_months",
                )
                if month_nums:
                    cloud_records = []
                    bundles = scope_store.list_employees_bundle(scope_client_id, scope_site_id)
                    bundle_by_code = {(b.get("profile") or b)["employee_code"]: b for b in bundles}
                    for m_num in sorted(month_nums):
                        ym = f"{cal_year:04d}-{m_num:02d}"
                        m_lbl = pd.Timestamp(cal_year, m_num, 1).strftime("%b-%Y").upper()
                        att = get_attendance_matrix_view(scope_store, scope_client_id, scope_site_id, ym)
                        if not att["rows"]:
                            continue
                        sheet_info.append((cal_year, m_num, m_lbl, f"CLOUD_{ym}"))
                        for r in att["rows"]:
                            b = bundle_by_code.get(r["employee_code"]) or {}
                            prof = b.get("profile") or {}
                            sal = b.get("salary") or {}
                            name = (r.get("full_name") or "").upper()
                            father = (prof.get("father_name") or "").upper()
                            emp_key = f"{name} (S/O {father})" if father else name
                            days_worked = float(r.get("present_days") or 0.0)
                            leave_adj = float(r.get("leave_adjusted") or 0.0)
                            gross = float(sal.get("gross_salary") or prof.get("gross_salary") or 0.0)
                            normal_rate = round(gross / 26.0, 2) if gross > 0 else 0.0
                            cloud_records.append({
                                "EmpKey": emp_key, "Year": cal_year, "MonthNum": m_num, "MonthLabel": m_lbl,
                                "SheetName": f"CLOUD_{ym}", "Name": name, "Fathername": father,
                                "Department": prof.get("department") or scope_site_code,
                                "Designation": (prof.get("designation") or "").upper(),
                                "DOJ": prof.get("doj") or "",
                                "PrincipalEmployer": principal_employer,
                                "DaysWorked": int(round(days_worked)),
                                "Layoff": 0, "Maternity": 0,
                                "LeaveEnjoyed": int(round(leave_adj)),
                                "Total9to12": int(round(days_worked)),
                                "RegLeaveEarned": round(days_worked / 20.0, 1),
                                "Refused": 0,
                                "RegularCol": float(r.get("open_el") or 0.0) + round(days_worked / 20.0, 1),
                                "LeavePeriod": int(round(days_worked)),
                                "NormalRate": normal_rate, "CashEquiv": 0.0, "RateLeaveWages": normal_rate,
                                "TotalLeaveWages": int(round(normal_rate * days_worked * 0.0833)),
                            })
                    if cloud_records:
                        master_df = pd.DataFrame(cloud_records)
                        st.success(f"Synced {len(master_df['EmpKey'].unique())} employees across {len(sheet_info)} Cloud monthly cycle(s).")
        else:
            uploaded_excel = st.file_uploader(
                f"📂 Upload Consolidated Leave Register Excel File (.xlsx)", 
                type=["xlsx"], 
                key="form18_excel"
            )
        if uploaded_excel:
            try:
                xls = pd.ExcelFile(uploaded_excel)
                # Parse valid sheets using the improved regex parser
                valid_sheets = [s for s in xls.sheet_names if parse_sheet_month_year(s, cal_year)[1] != 99]
                sheet_info = sorted([parse_sheet_month_year(s, cal_year) for s in valid_sheets], key=lambda x: (x[0], x[1]))
                
                if not sheet_info:
                    st.warning("⚠️ No valid monthly sheets recognized. Please ensure sheet names include a month (e.g. 'JAN', 'FEB', 'MARCH 2026').")

                all_records = []
                for yr, m_num, period_label, s_name in sheet_info:
                    df = pd.read_excel(uploaded_excel, sheet_name=s_name).dropna(how='all')
                    
                    errs, warns = scan_and_validate_data(df, s_name)
                    if errs:
                        st.markdown(f'<div class="error-box"><b>⚠️ Error Scan in Sheet [{s_name}]:</b><br/>' + "<br/>".join(errs) + '</div>', unsafe_allow_html=True)
                    if warns:
                        st.markdown(f'<div class="error-box" style="background-color: #FEF3C7; border-color: #F59E0B; color: #92400E;"><b>⚠️ Warning Scan in Sheet [{s_name}]:</b><br/>' + "<br/>".join(warns) + '</div>', unsafe_allow_html=True)
                    if not errs and not warns:
                        st.markdown(f'<div class="success-box">✅ Sheet [{s_name}] successfully scanned and synced!</div>', unsafe_allow_html=True)

                    # Safe column inspection: Form 18 template has 17 columns (indices 0 to 16)
                    if df.shape[1] >= 7:
                        for _, row in df.iterrows():
                            name = safe_get(row, 0).upper()
                            if not name or name == 'NAN': 
                                continue
                            father = safe_get(row, 1).upper()
                            if father in ['0', 'NAN', 'NONE', 'FATHER']: 
                                father = ""
                            emp_key = f"{name} (S/O {father})" if father else name
                            
                            days_worked = clean_num(safe_get(row, 6, 0))
                            normal_rate = clean_num(safe_get(row, 15, 0), is_float=True)
                            cash_equiv = clean_num(safe_get(row, 16, 0), is_float=True)
                            rate_leave = round(normal_rate + cash_equiv, 2)
                            
                            dept = safe_get(row, 2, selected_site)
                            desig = safe_get(row, 3, "").upper()
                            doj = format_doj(safe_get(row, 4, ""))
                            
                            layoff = clean_num(safe_get(row, 7, 0))
                            maternity = clean_num(safe_get(row, 8, 0))
                            leave_enjoyed = clean_num(safe_get(row, 9, 0))
                            total_9to12 = days_worked + layoff
                            reg_earned = clean_num(safe_get(row, 11, 0))
                            refused = clean_num(safe_get(row, 12, 0))
                            regular_bal = clean_num(safe_get(row, 13, 0))
                            leave_period = clean_num(safe_get(row, 14, 0))

                            all_records.append({
                                'EmpKey': emp_key, 'Year': yr, 'MonthNum': m_num, 'MonthLabel': period_label,
                                'SheetName': s_name, 'Name': name, 'Fathername': father,
                                'Department': dept,
                                'Designation': desig,
                                'DOJ': doj,
                                'PrincipalEmployer': principal_employer,
                                'DaysWorked': days_worked,
                                'Layoff': layoff,
                                'Maternity': maternity,
                                'LeaveEnjoyed': leave_enjoyed,
                                'Total9to12': total_9to12,
                                'RegLeaveEarned': reg_earned,
                                'Refused': refused,
                                'RegularCol': regular_bal,
                                'LeavePeriod': leave_period,
                                'NormalRate': normal_rate, 'CashEquiv': cash_equiv, 'RateLeaveWages': rate_leave,
                                'TotalLeaveWages': int(round(rate_leave * days_worked * 0.0833))
                            })
                if all_records:
                    master_df = pd.DataFrame(all_records)
            except Exception as e:
                st.error(f"❌ Error reading Excel file: {e}")

        # Form 18 Export Controls
        st.markdown("---")
        if master_df is not None and not master_df.empty:
            st.success(f"📊 Loaded {len(master_df['EmpKey'].unique())} unique employees across {len(sheet_info)} monthly sheets.")
            c1, c2 = st.columns(2)
            with c1:
                page_orient = st.selectbox("Page Layout", ["Landscape", "Portrait"], index=0, key="form18_orient")
            with c2:
                font_choice = st.selectbox("Font Style", ["Times New Roman", "Calibri", "Arial"], index=0, key="form18_font")
                
            avail_months = [(m[1], m[2], m[3]) for m in sheet_info]
            sel_m = st.selectbox("Select Target Month", options=avail_months, format_func=lambda x: f"{x[1]} (Sheet: {x[2]})", index=len(avail_months)-1, key="form18_sel_m")
            
            emp_list = master_df[master_df['MonthNum'] <= sel_m[0]]['EmpKey'].unique().tolist()
            sel_emps = st.multiselect("Select Employees for Form 18", options=emp_list, default=emp_list, key="form18_sel_emps")
            
            st.markdown("### 📥 Document Generation & Download")
            
            # Persistent generation caching to prevent download button disappearance
            b1, b2 = st.columns(2)
            with b1:
                if st.button("⚙️ Generate Word Document (.docx)", type="primary", width="stretch"):
                    with st.spinner("Generating Word (.docx) document..."):
                        docx_buf = generate_form18_docx(master_df, sel_emps, contractor_name, sel_m[0], font_choice, page_orient, True)
                        st.session_state['form18_docx_bytes'] = docx_buf.getvalue()
                        st.session_state['form18_docx_name'] = f"Form18_{sel_m[1]}_{selected_site[:10]}.docx"
                
                if st.session_state.get('form18_docx_bytes'):
                    st.download_button(
                        "⬇️ Download Form 18 (.docx)", 
                        data=st.session_state['form18_docx_bytes'], 
                        file_name=st.session_state.get('form18_docx_name', 'Form18.docx'),
                        mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        width="stretch"
                    )
            
            with b2:
                if st.button("⚙️ Generate A4 PDF Document (.pdf)", width="stretch"):
                    with st.spinner("Generating A4 PDF document..."):
                        pdf_buf = generate_form18_pdf(master_df, sel_emps, contractor_name, sel_m[0], page_orient, True)
                        st.session_state['form18_pdf_bytes'] = pdf_buf.getvalue()
                        st.session_state['form18_pdf_name'] = f"Form18_{sel_m[1]}_{selected_site[:10]}.pdf"

                if st.session_state.get('form18_pdf_bytes'):
                    st.download_button(
                        "⬇️ Download Form 18 (.pdf)", 
                        data=st.session_state['form18_pdf_bytes'], 
                        file_name=st.session_state.get('form18_pdf_name', 'Form18.pdf'),
                        mime="application/pdf",
                        width="stretch"
                    )
        else:
            st.info("📂 Load from Live Supabase Cloud or upload your consolidated Excel file above to generate Form 18.")

    with tabs[1]:
        st.markdown("### 📥 Download Pre-Formatted Blank Excel Templates")
        st.write("Download ready-to-use statutory templates with pre-configured headers for your site:")
        
        c_t1, c_t2, c_t3 = st.columns(3)
        with c_t1:
            st.markdown("#### Form 18 (Leave with Wages)")
            st.download_button("⬇️ Download Form 18 Template", data=create_blank_template("Form 18"), file_name="Template_Form_18.xlsx", width="stretch")
            st.markdown("#### Form C (Loan & Advances)")
            st.download_button("⬇️ Download Form C Template", data=create_blank_template("Form C"), file_name="Template_Form_C.xlsx", width="stretch")

        with c_t2:
            st.markdown("#### Form A (Employee Register)")
            st.download_button("⬇️ Download Form A Template", data=create_blank_template("Form A"), file_name="Template_Form_A.xlsx", width="stretch")
            st.markdown("#### Form D (Attendance Register)")
            st.download_button("⬇️ Download Form D Template", data=create_blank_template("Form D"), file_name="Template_Form_D.xlsx", width="stretch")

        with c_t3:
            st.markdown("#### Form B (Wage Register)")
            st.download_button("⬇️ Download Form B Template", data=create_blank_template("Form B"), file_name="Template_Form_B.xlsx", width="stretch")
            st.markdown("#### Salary Slip Consolidated Sheet")
            st.download_button("⬇️ Download Salary Sheet Template", data=create_blank_template("Salary Sheet"), file_name="Template_Salary_Sheet.xlsx", width="stretch")

    with tabs[2]:
        st.markdown("### 📜 Statutory Compliance Reference Guide")
        st.markdown("""
        * **Form 18 — Gujarat Factories Rules, 1963 (Rule 94):**
          * Required to be maintained for every adult worker employed in the factory/contract site.
          * Calculates leave with wages earned (1 day for every 20 days worked).
        * **Form A — Employee Register (Code on Wages, 2019):**
          * Captures KYC details, Date of Joining, Father's Name, Aadhaar, Bank Details, and UAN.
        * **Form B — Wage Register:**
          * Mandatory record of Basic wages, DA, Overtime, Gross earnings, Deductions (PF, ESIC, PT), and Net wages paid.
        * **Form D — Muster Roll / Attendance Register:**
          * Daily 31-day presence register showing Present (P), Absent (A), Weekly Off (WO), and Paid Holidays (PH).
        """)
