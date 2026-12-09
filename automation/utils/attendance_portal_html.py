import json


def build_attendance_portal_html(dataset: dict, selected_month: str, selected_date: str) -> str:
    """
    Renders the exact Tailwind + SheetJS interactive Attendance & Lifecycle Portal
    embedded inside Streamlit with zero-rerun client-side tab switching.
    Note: Contains only fetched display data; never embeds service_role keys.
    """
    safe_payload = {
        "month": selected_month,
        "selectedDate": selected_date,
        "employees": dataset.get("employees", []),
        "dailyRows": dataset.get("daily_attendance", []),
        "shifts": dataset.get("shifts", []),
        "devices": dataset.get("devices", []),
        "holidays": dataset.get("holidays", []),
        "leaveTypes": dataset.get("leave_types", []),
        "leaveBalances": dataset.get("leave_balances", []),
        "leaveRequests": dataset.get("leave_requests", []),
        "syncLogs": dataset.get("sync_logs", []),
        "rawLogs": dataset.get("raw_logs", []),
    }
    json_blob = json.dumps(safe_payload, default=str).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<script src="https://cdn.tailwindcss.com"></script>
<script src="https://cdn.jsdelivr.net/npm/xlsx@0.18.5/dist/xlsx.full.min.js"></script>
<style>
  body {{
    font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background-color: #f8fafc;
    color: #0f172a;
    margin: 0;
  }}
  .table-scroll {{ overflow-x: auto; max-width: 100%; }}
  .sticky-col-1 {{ position: sticky; left: 0; z-index: 10; background: inherit; }}
  .sticky-col-2 {{ position: sticky; left: 44px; z-index: 10; background: inherit; }}
  .status-pill {{
    display: inline-flex; align-items: center; padding: 2px 8px;
    border-radius: 9999px; font-size: 11px; font-weight: 600;
    letter-spacing: 0.02em; white-space: nowrap;
  }}
  .status-PRESENT {{ background: #dcfce7; color: #166534; }}
  .status-ON_DUTY {{ background: #e0f2fe; color: #0369a1; }}
  .status-LATE {{ background: #fef3c7; color: #92400e; }}
  .status-HALF_DAY {{ background: #ffedd5; color: #9a3412; }}
  .status-MISSED_PUNCH {{ background: #fae8ff; color: #86198f; }}
  .status-ABSENT {{ background: #fee2e2; color: #991b1b; }}
  .status-WEEK_OFF {{ background: #e2e8f0; color: #334155; }}
  .status-WOP {{ background: #dbeafe; color: #1e40af; }}
  .status-HOLIDAY {{ background: #e0e7ff; color: #3730a3; }}
  .status-ON_LEAVE {{ background: #cffafe; color: #155e75; }}
  .matrix-cell {{
    min-width: 42px; text-align: center; font-size: 11px; font-weight: 600;
    padding: 5px 3px; border-right: 1px solid #e2e8f0;
  }}
</style>
</head>
<body class="bg-slate-50 text-slate-900">
<div class="min-h-screen flex flex-col">
  <!-- Header -->
  <header class="bg-white border-b border-slate-200 sticky top-0 z-30">
    <div class="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
      <div class="flex items-center gap-3">
        <div class="h-9 w-9 rounded-lg bg-indigo-600 text-white font-bold flex items-center justify-center text-sm">AI</div>
        <div>
          <h1 class="text-sm font-bold text-slate-900 leading-tight">AAIKRUPA INFRATECH PVT LTD</h1>
          <p class="text-[11px] text-slate-500">Smart Office Biometric Sync (103.145.9.201:89) &bull; 12h Duty + OT Engine</p>
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <span id="last-sync-badge" class="text-xs px-2.5 py-1 rounded-full border font-medium bg-slate-100 text-slate-600 border-slate-200"></span>
        <button id="btn-export-excel"
          class="inline-flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold px-3.5 py-2 rounded-lg transition cursor-pointer">
          Export Excel (.xlsx)
        </button>
      </div>
    </div>

    <!-- Primary Nav Tabs (Zero-Rerun Instant Switching) -->
    <div class="px-4 flex gap-6 border-t border-slate-100 text-xs sm:text-sm overflow-x-auto">
      <button data-nav="attendance" class="nav-tab py-2.5 font-semibold border-b-2 border-indigo-600 text-indigo-600 whitespace-nowrap cursor-pointer">
        Attendance &amp; Reports
      </button>
      <button data-nav="employees" class="nav-tab py-2.5 font-medium border-b-2 border-transparent text-slate-500 hover:text-slate-800 whitespace-nowrap cursor-pointer">
        Employee Lifecycle
      </button>
      <button data-nav="devices" class="nav-tab py-2.5 font-medium border-b-2 border-transparent text-slate-500 hover:text-slate-800 whitespace-nowrap cursor-pointer">
        Biometric Devices &amp; Sync Logs
      </button>
      <button data-nav="policies" class="nav-tab py-2.5 font-medium border-b-2 border-transparent text-slate-500 hover:text-slate-800 whitespace-nowrap cursor-pointer">
        Shifts, Holidays &amp; Leaves
      </button>
    </div>
  </header>

  <main class="flex-1 p-4 space-y-4">
    <!-- SECTION 1: ATTENDANCE -->
    <section id="section-attendance" class="space-y-4">
      <div class="bg-white rounded-xl border border-slate-200 p-3.5 space-y-2.5 shadow-xs">
        <div class="flex flex-wrap items-end gap-2.5">
          <div>
            <label class="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Daily Date</label>
            <input id="filter-date" type="date" class="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs sm:text-sm" />
          </div>
          <div>
            <label class="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Category</label>
            <select id="filter-category" class="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs sm:text-sm bg-white">
              <option value="ALL">All (Staff + Worker)</option>
              <option value="STAFF">STAFF</option>
              <option value="WORKER">WORKER</option>
              <option value="OTHER">OTHER</option>
            </select>
          </div>
          <div>
            <label class="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Trade / Designation</label>
            <select id="filter-designation" class="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs sm:text-sm bg-white max-w-[180px]">
              <option value="ALL">All Trades / Designations</option>
            </select>
          </div>
          <div>
            <label class="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Shift</label>
            <select id="filter-shift" class="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs sm:text-sm bg-white">
              <option value="ALL">All Shifts</option>
              <option value="GS">GS (Day)</option>
              <option value="NS">NS (Night)</option>
              <option value="WO">WO (Week Off)</option>
            </select>
          </div>
          <div>
            <label class="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Status Filter</label>
            <select id="filter-status" class="px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs sm:text-sm bg-white">
              <option value="ALL">All Statuses</option>
              <option value="CHECKED_IN">Checked IN (All TBT Present)</option>
              <option value="ON_DUTY">ON DUTY / IN (Active)</option>
              <option value="PRESENT">PRESENT (Full)</option>
              <option value="LATE">LATE</option>
              <option value="HALF_DAY">HALF DAY (&lt; 8h)</option>
              <option value="MISSED_PUNCH">MISSED PUNCH</option>
              <option value="ABSENT">ABSENT / Not IN</option>
              <option value="WOP">WOP (Week Off Present)</option>
            </select>
          </div>
          <div class="flex-1 min-w-[180px]">
            <label class="block text-[11px] font-semibold uppercase text-slate-500 mb-1">Search Name / EP No / Punch</label>
            <input id="filter-search" type="text" placeholder="Name, AMPCW..., Aadhar..."
              class="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs sm:text-sm" />
          </div>
          <div class="flex items-center gap-2">
            <button id="btn-reset-filters" type="button"
              class="px-3 py-1.5 rounded-lg border border-slate-300 bg-slate-50 hover:bg-slate-100 text-xs font-semibold text-slate-700 cursor-pointer">
              Reset
            </button>
            <span id="filter-count-badge"
              class="px-3 py-1.5 rounded-lg bg-indigo-50 border border-indigo-200 text-indigo-800 text-xs font-bold whitespace-nowrap">
              Showing 0 / 0
            </span>
          </div>
        </div>
      </div>

      <!-- 8 KPI Cards -->
      <div id="kpi-strip" class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5"></div>

      <!-- 5 Report Sub-Tabs -->
      <div class="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-xs">
        <div class="border-b border-slate-200 px-3 flex flex-wrap gap-1.5 bg-slate-50/80">
          <button data-subtab="daily" class="sub-tab px-3 py-2.5 text-xs font-semibold border-b-2 border-indigo-600 text-indigo-600 cursor-pointer">
            1. Daily Register
          </button>
          <button data-subtab="summary" class="sub-tab px-3 py-2.5 text-xs font-medium border-b-2 border-transparent text-slate-600 hover:text-slate-900 cursor-pointer">
            2. Monthly Master Summary
          </button>
          <button data-subtab="matrix" class="sub-tab px-3 py-2.5 text-xs font-medium border-b-2 border-transparent text-slate-600 hover:text-slate-900 cursor-pointer">
            3. Daily Matrix (1&ndash;31 &amp; N1&ndash;N31)
          </button>
          <button data-subtab="headcount" class="sub-tab px-3 py-2.5 text-xs font-medium border-b-2 border-transparent text-slate-600 hover:text-slate-900 cursor-pointer">
            4. Trade &amp; Staff Headcount
          </button>
          <button data-subtab="absentees" class="sub-tab px-3 py-2.5 text-xs font-medium border-b-2 border-transparent text-slate-600 hover:text-slate-900 cursor-pointer">
            5. Absentees &amp; Missed Punch
          </button>
          <button data-subtab="tbt" class="sub-tab px-3 py-2.5 text-xs font-medium border-b-2 border-transparent text-slate-600 hover:text-slate-900 cursor-pointer">
            6. Morning TBT Headcount
          </button>
        </div>
        <div id="attendance-view-container"></div>
      </div>
    </section>

    <!-- SECTION 2: EMPLOYEE LIFECYCLE -->
    <section id="section-employees" class="hidden space-y-4">
      <div class="bg-white rounded-xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-sm font-bold text-slate-900">Employee Lifecycle Directory</h2>
          <p class="text-xs text-slate-500">Gate Pass, Aadhar, Punch Code mapping, Shift Assignment (GS/NS) &amp; Status (use Manage/Edit controls above to modify)</p>
        </div>
        <span id="emp-lifecycle-count" class="px-3 py-1 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-800 text-xs font-bold">0 / 0</span>
      </div>
      <div class="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div id="employees-table-container" class="table-scroll"></div>
      </div>
    </section>

    <!-- SECTION 3: DEVICES & SYNC LOGS -->
    <section id="section-devices" class="hidden space-y-4">
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div class="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <h2 class="text-sm font-bold text-slate-900">Registered Biometric Devices (Smart Office)</h2>
          <div id="devices-list" class="space-y-2"></div>
        </div>
        <div class="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <h2 class="text-sm font-bold text-slate-900">Smart Office Sync History</h2>
          <div id="sync-logs-list" class="table-scroll"></div>
        </div>
      </div>
    </section>

    <!-- SECTION 4: SHIFTS, HOLIDAYS & LEAVES -->
    <section id="section-policies" class="hidden space-y-4">
      <div class="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div class="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <h2 class="text-sm font-bold text-slate-900">Shifts (12h Duty + OT Threshold)</h2>
          <div id="shifts-list" class="space-y-2"></div>
        </div>
        <div class="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <h2 class="text-sm font-bold text-slate-900">Holidays</h2>
          <div id="holidays-list" class="space-y-2"></div>
        </div>
        <div class="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <h2 class="text-sm font-bold text-slate-900">Leave Requests (EL / CL / SL / CO)</h2>
          <div id="leaves-list" class="space-y-2"></div>
        </div>
      </div>
    </section>
  </main>
</div>

<!-- Employee Detailed Card Modal -->
<div id="modal-overlay" class="hidden fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
  <div id="modal-card" class="bg-white rounded-2xl shadow-2xl border border-slate-200 w-full max-w-2xl max-h-[88vh] overflow-y-auto p-6"></div>
</div>

<script>
(function () {{
  const DATA = {json_blob};
  const state = {{
    activeNav: "attendance",
    activeSubtab: "daily",
    month: DATA.month,
    selectedDate: DATA.selectedDate,
    categoryFilter: "ALL",
    designationFilter: "ALL",
    shiftFilter: "ALL",
    statusFilter: "ALL",
    search: "",
  }};

  const dailyMap = new Map();
  (DATA.dailyRows || []).forEach((r) => {{
    if (!dailyMap.has(r.employee_id)) dailyMap.set(r.employee_id, new Map());
    dailyMap.get(r.employee_id).set(r.attendance_date, r);
  }});

  const rawByEmp = new Map();
  (DATA.rawLogs || []).forEach((l) => {{
    if (!rawByEmp.has(l.employee_id)) rawByEmp.set(l.employee_id, []);
    rawByEmp.get(l.employee_id).push(l);
  }});

  const leaveBalMap = new Map();
  (DATA.leaveBalances || []).forEach((b) => {{
    if (!leaveBalMap.has(b.employee_id)) leaveBalMap.set(b.employee_id, {{ elOpen: 0, elUsed: 0, coUsed: 0 }});
    const cur = leaveBalMap.get(b.employee_id);
    const code = b.leave_types && b.leave_types.code;
    if (code === "EL") {{ cur.elOpen = Number(b.allocated || 0); cur.elUsed = Number(b.used || 0); }}
    else if (code === "CO") {{ cur.coUsed = Number(b.used || 0); }}
  }});

  function esc(val) {{
    return String(val ?? "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }}

  function fmtTimeIST(isoStr) {{
    if (!isoStr) return "—";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return "—";
    return new Intl.DateTimeFormat("en-GB", {{ timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false }}).format(d);
  }}

  function fmtDateTimeIST(isoStr) {{
    if (!isoStr) return "—";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return "—";
    return new Intl.DateTimeFormat("en-GB", {{ timeZone: "Asia/Kolkata", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }}).format(d);
  }}

  function fmtHHMM(mins) {{
    const m = Math.max(0, Math.round(Number(mins || 0)));
    return String(Math.floor(m / 60)).padStart(2, "0") + ":" + String(m % 60).padStart(2, "0");
  }}

  function updateSyncBadge() {{
    const badge = document.getElementById("last-sync-badge");
    const last = (DATA.syncLogs || [])[0];
    if (!last) {{ badge.textContent = "No sync runs yet"; return; }}
    const ok = last.status === "SUCCESS";
    badge.className = "text-xs px-2.5 py-1 rounded-full border font-medium " +
      (ok ? "bg-emerald-50 text-emerald-700 border-emerald-200" : "bg-amber-50 text-amber-800 border-amber-200");
    badge.textContent = "Last sync: " + last.status + " (" + (last.records_fetched ?? 0) + " logs @ " + fmtDateTimeIST(last.started_at) + ")";
  }}

  function populateDesignationFilter() {{
    const sel = document.getElementById("filter-designation");
    const uniqueDesigs = Array.from(new Set(
      (DATA.employees || []).map((e) => (e.designation_name || "OTHER").toUpperCase())
    )).sort();
    sel.innerHTML = `<option value="ALL">All Trades / Designations</option>` +
      uniqueDesigs.map((d) => `<option value="${{esc(d)}}">${{esc(d)}}</option>`).join("");
  }}

  function matchesStatusFilter(emp) {{
    if (state.statusFilter === "ALL") return true;
    const rec = (dailyMap.get(emp.id) || new Map()).get(state.selectedDate);
    const st = rec ? rec.status : "ABSENT";
    if (state.statusFilter === "CHECKED_IN") {{
      return ["ON_DUTY", "PRESENT", "LATE", "WOP", "HALF_DAY"].includes(st);
    }}
    return st === state.statusFilter;
  }}

  function getBaseFilteredEmployees() {{
    const q = state.search.trim().toLowerCase();
    return (DATA.employees || []).filter((e) => {{
      if (state.categoryFilter !== "ALL" && e.employee_category !== state.categoryFilter) return false;
      const desig = (e.designation_name || "OTHER").toUpperCase();
      if (state.designationFilter !== "ALL" && desig !== state.designationFilter) return false;
      const rec = (dailyMap.get(e.id) || new Map()).get(state.selectedDate);
      const empShift = (rec && rec.shift_code) || e.default_shift_code || "GS";
      if (state.shiftFilter !== "ALL" && empShift !== state.shiftFilter) return false;
      if (q) {{
        const hay = [e.full_name, e.employee_code, e.gate_pass_no, e.aadhar_no, e.designation_name].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }}
      return true;
    }});
  }}

  function getFilteredEmployees() {{
    return getBaseFilteredEmployees().filter(matchesStatusFilter);
  }}

  function renderActive() {{
    ["attendance", "employees", "devices", "policies"].forEach((s) => {{
      document.getElementById("section-" + s).classList.toggle("hidden", state.activeNav !== s);
    }});
    if (state.activeNav === "attendance") renderAttendance();
    else if (state.activeNav === "employees") renderEmployees();
    else if (state.activeNav === "devices") renderDevices();
    else if (state.activeNav === "policies") renderPolicies();
  }}

  function renderAttendance() {{
    const baseEmps = getBaseFilteredEmployees();
    const emps = baseEmps.filter(matchesStatusFilter);
    const totalAll = (DATA.employees || []).length;
    const selDate = state.selectedDate;

    const badgeEl = document.getElementById("filter-count-badge");
    if (badgeEl) badgeEl.textContent = "Showing " + emps.length + " / " + totalAll;

    const counts = {{ base: baseEmps.length, filtered: emps.length, ON_SITE: 0, PRESENT: 0, LATE: 0, HALF_DAY: 0, MISSED_PUNCH: 0, ABSENT: 0, OT_HRS: 0, NIGHT: 0 }};

    baseEmps.forEach((e) => {{
      const rec = (dailyMap.get(e.id) || new Map()).get(selDate);
      if (!rec) {{ counts.ABSENT += 1; return; }}
      if (counts[rec.status] !== undefined) counts[rec.status] += 1;
      if (["ON_DUTY", "PRESENT", "LATE", "WOP", "HALF_DAY"].includes(rec.status)) counts.ON_SITE += 1;
      if (state.statusFilter === "ALL" || matchesStatusFilter(e)) {{
        counts.OT_HRS += Number(rec.overtime_minutes || 0) / 60;
      }}
      if (rec.is_night_manday) counts.NIGHT += 1;
    }});

    const rosterDisplay = (emps.length !== totalAll) ? (emps.length + " / " + totalAll) : String(totalAll);
    const kpiData = [
      {{ label: "Showing / Roster", val: rosterDisplay, filterVal: "ALL", cls: "bg-white border-slate-200 text-slate-900" }},
      {{ label: "Checked IN (TBT)", val: counts.ON_SITE, filterVal: "CHECKED_IN", cls: "bg-sky-50 border-sky-200 text-sky-900" }},
      {{ label: "Present (Full)", val: counts.PRESENT, filterVal: "PRESENT", cls: "bg-emerald-50 border-emerald-200 text-emerald-800" }},
      {{ label: "Late", val: counts.LATE, filterVal: "LATE", cls: "bg-amber-50 border-amber-200 text-amber-800" }},
      {{ label: "Half Day (<8h)", val: counts.HALF_DAY, filterVal: "HALF_DAY", cls: "bg-orange-50 border-orange-200 text-orange-800" }},
      {{ label: "Missed Punch", val: counts.MISSED_PUNCH, filterVal: "MISSED_PUNCH", cls: "bg-fuchsia-50 border-fuchsia-200 text-fuchsia-800" }},
      {{ label: "Absent / Not IN", val: counts.ABSENT, filterVal: "ABSENT", cls: "bg-red-50 border-red-200 text-red-800" }},
      {{ label: "OT Hours (>12h)", val: counts.OT_HRS.toFixed(1), filterVal: null, cls: "bg-indigo-50 border-indigo-200 text-indigo-800" }},
    ];

    document.getElementById("kpi-strip").innerHTML = kpiData.map((k) => {{
      const isSelected = k.filterVal && state.statusFilter === k.filterVal && k.filterVal !== "ALL";
      const ringCls = isSelected ? "ring-2 ring-indigo-600 shadow-sm" : "";
      const clickCls = k.filterVal ? "cursor-pointer hover:shadow-sm transition" : "";
      return `<div class="kpi-card rounded-xl border p-3 ${{k.cls}} ${{ringCls}} ${{clickCls}}" data-kpi-filter="${{k.filterVal || ""}}">
        <div class="text-[10px] font-semibold uppercase opacity-75">${{esc(k.label)}}</div>
        <div class="text-xl font-bold mt-0.5">${{esc(k.val)}}</div>
      </div>`;
    }}).join("");

    document.querySelectorAll(".kpi-card").forEach((card) => {{
      const fVal = card.dataset.kpiFilter;
      if (!fVal) return;
      card.addEventListener("click", () => {{
        state.statusFilter = (state.statusFilter === fVal && fVal !== "ALL") ? "ALL" : fVal;
        document.getElementById("filter-status").value = state.statusFilter;
        renderAttendance();
      }});
    }});

    const c = document.getElementById("attendance-view-container");
    if (state.activeSubtab === "daily") renderDaily(c, emps);
    else if (state.activeSubtab === "summary") renderSummary(c, emps);
    else if (state.activeSubtab === "matrix") renderMatrix(c, emps);
    else if (state.activeSubtab === "headcount") renderHeadcount(c, emps);
    else if (state.activeSubtab === "absentees") renderAbsentees(c, emps);
    else if (state.activeSubtab === "tbt") renderMorningTBT(c, emps);
  }}

  function renderDaily(container, emps) {{
    const selDate = state.selectedDate;
    const rows = emps.filter((e) => {{
      if (state.statusFilter === "ALL") return true;
      const rec = (dailyMap.get(e.id) || new Map()).get(selDate);
      return (rec ? rec.status : "ABSENT") === state.statusFilter;
    }});
    if (!rows.length) {{
      container.innerHTML = `<div class="p-8 text-center text-sm text-slate-500">No attendance records match this filter for ${{esc(selDate)}}.</div>`;
      return;
    }}
    container.innerHTML = `
      <div class="table-scroll">
        <table class="w-full text-left text-xs">
          <thead class="bg-slate-50 text-slate-600 uppercase border-b border-slate-200">
            <tr>
              <th class="px-3 py-2.5">Sr</th><th class="px-3 py-2.5">Employee</th><th class="px-3 py-2.5">Cat</th>
              <th class="px-3 py-2.5">Designation</th><th class="px-3 py-2.5">EP No / Punch</th><th class="px-3 py-2.5">Shift</th>
              <th class="px-3 py-2.5">In</th><th class="px-3 py-2.5">Out</th><th class="px-3 py-2.5">Duration</th>
              <th class="px-3 py-2.5">OT (&gt;12h)</th><th class="px-3 py-2.5">Status</th><th class="px-3 py-2.5">Remark</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            ${{rows.map((e, i) => {{
              const rec = (dailyMap.get(e.id) || new Map()).get(selDate);
              const status = rec?.status || "ABSENT";
              const mins = Number(rec?.work_minutes || 0);
              const otMins = Number(rec?.overtime_minutes || 0);
              const shortWarn = mins > 0 && mins < 300 ? `<span class="ml-1 text-[10px] font-semibold text-orange-700 bg-orange-100 px-1.5 py-0.5 rounded">&lt;5h</span>` : "";
              return `<tr class="hover:bg-slate-50">
                <td class="px-3 py-2 text-slate-400">${{i + 1}}</td>
                <td class="px-3 py-2"><button class="emp-card-btn font-semibold text-indigo-700 hover:underline text-left cursor-pointer" data-emp-id="${{e.id}}">${{esc(e.full_name)}}</button></td>
                <td class="px-3 py-2">${{esc(e.employee_category)}}</td>
                <td class="px-3 py-2 text-slate-600">${{esc(e.designation_name)}}</td>
                <td class="px-3 py-2 font-mono text-[11px]"><div>${{esc(e.gate_pass_no || "—")}}</div><div class="text-slate-400">${{esc(e.employee_code)}}</div></td>
                <td class="px-3 py-2 font-semibold">${{esc(rec?.shift_code || e.default_shift_code || "GS")}}</td>
                <td class="px-3 py-2 font-mono">${{esc(fmtTimeIST(rec?.first_in))}}</td>
                <td class="px-3 py-2 font-mono">${{esc(fmtTimeIST(rec?.last_out))}}</td>
                <td class="px-3 py-2 font-mono">${{esc(fmtHHMM(mins))}}${{shortWarn}}</td>
                <td class="px-3 py-2 font-mono ${{otMins > 0 ? "text-indigo-700 font-bold" : "text-slate-400"}}">${{otMins > 0 ? esc(fmtHHMM(otMins)) : "00:00"}}</td>
                <td class="px-3 py-2"><span class="status-pill status-${{esc(status)}}">${{esc(status)}}</span></td>
                <td class="px-3 py-2 text-slate-500">${{esc(rec?.remark || "")}}</td>
              </tr>`;
            }}).join("")}}
          </tbody>
        </table>
      </div>`;
    bindCardButtons(container);
  }}

  function getMonSatDays(yStr, mStr) {{
    const y = Number(yStr), m = Number(mStr);
    const dim = new Date(y, m, 0).getDate();
    let sun = 0;
    for (let d = 1; d <= dim; d++) if (new Date(y, m - 1, d).getDay() === 0) sun++;
    return Math.max(1, dim - sun);
  }}

  function renderSummary(container, emps) {{
    const [yStr, mStr] = state.month.split("-");
    const daysInMonth = new Date(Number(yStr), Number(mStr), 0).getDate();
    const monthlyWorkingDays = getMonSatDays(yStr, mStr);
    container.innerHTML = `
      <div class="table-scroll">
        <table class="w-full text-left text-xs">
          <thead class="bg-slate-50 text-slate-600 uppercase border-b border-slate-200">
            <tr>
              <th class="px-3 py-2.5">Sr</th><th class="px-3 py-2.5">Employee Name</th><th class="px-3 py-2.5">Cat</th>
              <th class="px-3 py-2.5">Designation</th><th class="px-3 py-2.5">EP No</th><th class="px-3 py-2.5">Punch Code</th>
              <th class="px-3 py-2.5 text-right">Open EL</th><th class="px-3 py-2.5 text-right">EL Used</th><th class="px-3 py-2.5 text-right">Comm.Off</th>
              <th class="px-3 py-2.5 text-right">Present</th><th class="px-3 py-2.5 text-right">HalfDay</th><th class="px-3 py-2.5 text-right">Missed</th>
              <th class="px-3 py-2.5 text-right">Absent</th><th class="px-3 py-2.5 text-right">Paid Days</th><th class="px-3 py-2.5 text-right">WOP</th>
              <th class="px-3 py-2.5 text-right">Night</th><th class="px-3 py-2.5 text-right">OT (hrs)</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            ${{emps.map((e, idx) => {{
              const empDays = dailyMap.get(e.id) || new Map();
              const bal = leaveBalMap.get(e.id) || {{ elOpen: 0, elUsed: 0, coUsed: 0 }};
              let present = 0, halfDay = 0, missed = 0, absent = 0, wop = 0, hol = 0, leave = 0, night = 0, otMin = 0;
              for (let d = 1; d <= daysInMonth; d++) {{
                const rec = empDays.get(state.month + "-" + String(d).padStart(2, "0"));
                if (!rec) continue;
                otMin += Number(rec.overtime_minutes || 0);
                if (rec.is_night_manday) night += 1;
                if (rec.status === "PRESENT" || rec.status === "LATE") present += 1;
                else if (rec.status === "HALF_DAY") halfDay += 1;
                else if (rec.status === "MISSED_PUNCH") missed += 1;
                else if (rec.status === "WOP") wop += 1;
                else if (rec.status === "HOLIDAY") hol += 1;
                else if (rec.status === "ON_LEAVE") leave += 1;
                else if (rec.status === "ABSENT") absent += 1;
              }}
              const paidDays = e.employee_category === "STAFF"
                ? Math.max(0, monthlyWorkingDays - absent - halfDay * 0.5)
                : present + hol + leave + halfDay * 0.5;
              return `<tr class="hover:bg-slate-50">
                <td class="px-3 py-2 text-slate-400">${{idx + 1}}</td>
                <td class="px-3 py-2"><button class="emp-card-btn font-semibold text-indigo-700 hover:underline text-left cursor-pointer" data-emp-id="${{e.id}}">${{esc(e.full_name)}}</button></td>
                <td class="px-3 py-2">${{esc(e.employee_category)}}</td>
                <td class="px-3 py-2 text-slate-600">${{esc(e.designation_name)}}</td>
                <td class="px-3 py-2 font-mono text-[11px]">${{esc(e.gate_pass_no || "—")}}</td>
                <td class="px-3 py-2 font-mono text-[11px]">${{esc(e.employee_code)}}</td>
                <td class="px-3 py-2 text-right">${{bal.elOpen}}</td>
                <td class="px-3 py-2 text-right">${{bal.elUsed}}</td>
                <td class="px-3 py-2 text-right">${{bal.coUsed}}</td>
                <td class="px-3 py-2 text-right font-semibold text-emerald-700">${{present}}</td>
                <td class="px-3 py-2 text-right text-orange-700">${{halfDay}}</td>
                <td class="px-3 py-2 text-right text-fuchsia-700 font-semibold">${{missed}}</td>
                <td class="px-3 py-2 text-right text-red-700">${{absent}}</td>
                <td class="px-3 py-2 text-right font-bold text-slate-900">${{paidDays}}</td>
                <td class="px-3 py-2 text-right text-blue-700">${{wop}}</td>
                <td class="px-3 py-2 text-right">${{night}}</td>
                <td class="px-3 py-2 text-right font-mono font-semibold text-indigo-700">${{(otMin / 60).toFixed(2)}}</td>
              </tr>`;
            }}).join("")}}
          </tbody>
        </table>
      </div>`;
    bindCardButtons(container);
  }}

  function renderMatrix(container, emps) {{
    const [yStr, mStr] = state.month.split("-");
    const daysInMonth = new Date(Number(yStr), Number(mStr), 0).getDate();
    const dayNums = Array.from({{ length: daysInMonth }}, (_, i) => i + 1);
    function cellBadge(rec) {{
      if (!rec) return `<span class="text-slate-300">&middot;</span>`;
      if (rec.status === "PRESENT") return `<span class="text-emerald-700">P</span>`;
      if (rec.status === "ON_DUTY") return `<span class="text-sky-700">IN</span>`;
      if (rec.status === "LATE") return `<span class="text-amber-700">L</span>`;
      if (rec.status === "HALF_DAY") return rec.work_minutes > 0 && rec.work_minutes < 300 ? `<span class="text-orange-700">${{esc(fmtHHMM(rec.work_minutes))}}</span>` : `<span class="text-orange-700">HD</span>`;
      if (rec.status === "MISSED_PUNCH") return `<span class="text-fuchsia-700">MP</span>`;
      if (rec.status === "WOP") return `<span class="text-blue-700">WOP</span>`;
      if (rec.status === "WEEK_OFF") return `<span class="text-slate-400">WO</span>`;
      if (rec.status === "HOLIDAY") return `<span class="text-indigo-700">PH</span>`;
      if (rec.status === "ON_LEAVE") return `<span class="text-cyan-700">EL</span>`;
      if (rec.status === "ABSENT") return `<span class="text-red-500">A</span>`;
      return esc(rec.status);
    }}
    container.innerHTML = `
      <div class="px-4 py-2 bg-slate-50 border-b border-slate-200 text-[11px] text-slate-600 flex flex-wrap gap-3">
        <span><b class="text-emerald-700">P</b> Present</span>
        <span><b class="text-amber-700">L</b> Late</span>
        <span><b class="text-orange-700">HD / HH:MM</b> &lt; 8h / &lt; 5h Duration</span>
        <span><b class="text-fuchsia-700">MP</b> Missed Punch</span>
        <span><b class="text-blue-700">WOP</b> Week-off Present</span>
        <span><b class="text-slate-500">WO</b> Week-off</span>
        <span><b class="text-red-500">A</b> Absent</span>
      </div>
      <div class="table-scroll">
        <table class="w-full text-left text-xs">
          <thead class="bg-slate-50 text-slate-600 uppercase border-b border-slate-200">
            <tr>
              <th class="px-2 py-2 sticky-col-1 bg-slate-50 w-11">Sr</th>
              <th class="px-3 py-2 sticky-col-2 bg-slate-50 min-w-[180px] border-r border-slate-200">EP Name</th>
              <th class="px-2 py-2">EP No</th>
              ${{dayNums.map((d) => `<th class="matrix-cell">${{d}}</th>`).join("")}}
              <th class="px-2 py-2 text-right">Full</th>
              <th class="px-2 py-2 text-right">OT(h)</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            ${{emps.map((e, idx) => {{
              const empDays = dailyMap.get(e.id) || new Map();
              let fullCount = 0, otMin = 0;
              const cells = dayNums.map((d) => {{
                const rec = empDays.get(state.month + "-" + String(d).padStart(2, "0"));
                if (rec && ["PRESENT", "LATE", "WOP"].includes(rec.status)) fullCount += 1;
                if (rec) otMin += Number(rec.overtime_minutes || 0);
                return `<td class="matrix-cell">${{cellBadge(rec)}}</td>`;
              }}).join("");
              return `<tr class="bg-white hover:bg-slate-50">
                <td class="px-2 py-1.5 sticky-col-1 text-slate-400">${{idx + 1}}</td>
                <td class="px-3 py-1.5 sticky-col-2 border-r border-slate-200 font-semibold whitespace-nowrap">
                  <button class="emp-card-btn text-indigo-700 hover:underline cursor-pointer" data-emp-id="${{e.id}}">${{esc(e.full_name)}}</button>
                </td>
                <td class="px-2 py-1.5 font-mono text-[11px] whitespace-nowrap">${{esc(e.gate_pass_no || e.employee_code)}}</td>
                ${{cells}}
                <td class="px-2 py-1.5 text-right font-bold">${{fullCount}}</td>
                <td class="px-2 py-1.5 text-right font-mono text-indigo-700">${{(otMin / 60).toFixed(1)}}</td>
              </tr>`;
            }}).join("")}}
          </tbody>
        </table>
      </div>`;
    bindCardButtons(container);
  }}

  function renderHeadcount(container, emps) {{
    const [yStr, mStr] = state.month.split("-");
    const daysInMonth = new Date(Number(yStr), Number(mStr), 0).getDate();
    const dayNums = Array.from({{ length: daysInMonth }}, (_, i) => i + 1);
    const workerMap = {{}}, staffMap = {{}};
    emps.forEach((e) => {{
      const empDays = dailyMap.get(e.id) || new Map();
      const desig = (e.designation_name || "OTHER").toUpperCase();
      const bucket = e.employee_category === "STAFF" ? staffMap : workerMap;
      if (!bucket[desig]) bucket[desig] = Array(daysInMonth).fill(0);
      for (let d = 1; d <= daysInMonth; d++) {{
        const rec = empDays.get(state.month + "-" + String(d).padStart(2, "0"));
        if (rec && ["PRESENT", "LATE", "WOP", "HALF_DAY", "ON_DUTY"].includes(rec.status)) bucket[desig][d - 1] += 1;
      }}
    }});
    function buildSec(title, mapObj) {{
      const entries = Object.entries(mapObj).sort((a, b) => a[0].localeCompare(b[0]));
      if (!entries.length) return `<p class="p-4 text-xs text-slate-400">No data for ${{esc(title)}}.</p>`;
      const totals = Array(daysInMonth).fill(0);
      entries.forEach(([, arr]) => arr.forEach((v, i) => (totals[i] += v)));
      return `<div class="border-b border-slate-200 last:border-b-0">
        <div class="px-4 py-2.5 bg-slate-50 font-bold text-xs uppercase text-slate-700">${{esc(title)}}</div>
        <div class="table-scroll"><table class="w-full text-left text-xs">
          <thead class="bg-white border-b border-slate-200 text-slate-500"><tr>
            <th class="px-3 py-2 min-w-[180px] sticky-col-1 bg-white">Trade / Designation</th>
            ${{dayNums.map((d) => `<th class="matrix-cell">${{d}}</th>`).join("")}}
            <th class="px-3 py-2 text-right font-bold">Total</th>
          </tr></thead>
          <tbody class="divide-y divide-slate-100">
            ${{entries.map(([name, arr]) => `<tr class="bg-white hover:bg-slate-50">
              <td class="px-3 py-1.5 sticky-col-1 font-semibold whitespace-nowrap">${{esc(name)}}</td>
              ${{arr.map((v) => `<td class="matrix-cell ${{v > 0 ? "text-slate-900" : "text-slate-300"}}">${{v}}</td>`).join("")}}
              <td class="px-3 py-1.5 text-right font-bold">${{arr.reduce((a, b) => a + b, 0)}}</td>
            </tr>`).join("")}}
            <tr class="bg-indigo-50/60 font-bold text-indigo-900">
              <td class="px-3 py-2 sticky-col-1 bg-indigo-50">DAYWISE HEAD COUNT</td>
              ${{totals.map((v) => `<td class="matrix-cell">${{v}}</td>`).join("")}}
              <td class="px-3 py-2 text-right">${{totals.reduce((a, b) => a + b, 0)}}</td>
            </tr>
          </tbody></table></div></div>`;
    }}
    container.innerHTML = buildSec("Worker Trade-wise Headcount", workerMap) + buildSec("Staff Designation-wise Headcount", staffMap);
  }}

  function renderAbsentees(container, emps) {{
    const selDate = state.selectedDate;
    const rows = emps.filter((e) => {{
      const rec = (dailyMap.get(e.id) || new Map()).get(selDate);
      return !rec || rec.status === "ABSENT" || rec.status === "MISSED_PUNCH";
    }});
    if (!rows.length) {{
      container.innerHTML = `<div class="p-8 text-center text-sm text-emerald-700 font-medium">No absentees or missed punches on ${{esc(selDate)}}!</div>`;
      return;
    }}
    container.innerHTML = `
      <div class="px-4 py-2.5 bg-amber-50 border-b border-amber-200 text-xs text-amber-900">
        Showing <b>${{rows.length}}</b> employees with <b>ABSENT</b> or <b>MISSED_PUNCH</b> on <b>${{esc(selDate)}}</b>. (Use <b>Regularize / Absentee Note</b> bar above to update Supabase.)
      </div>
      <div class="table-scroll"><table class="w-full text-left text-xs">
        <thead class="bg-slate-50 text-slate-600 uppercase border-b border-slate-200"><tr>
          <th class="px-3 py-2.5">Sr</th><th class="px-3 py-2.5">Name</th><th class="px-3 py-2.5">Designation</th>
          <th class="px-3 py-2.5">EP No</th><th class="px-3 py-2.5">Status</th><th class="px-3 py-2.5">Recorded Punch</th>
          <th class="px-3 py-2.5">Remark</th><th class="px-3 py-2.5">Solution</th>
        </tr></thead>
        <tbody class="divide-y divide-slate-100">
          ${{rows.map((e, i) => {{
            const rec = (dailyMap.get(e.id) || new Map()).get(selDate);
            const status = rec?.status || "ABSENT";
            return `<tr class="hover:bg-slate-50">
              <td class="px-3 py-2 text-slate-400">${{i + 1}}</td>
              <td class="px-3 py-2"><button class="emp-card-btn font-semibold text-indigo-700 hover:underline cursor-pointer" data-emp-id="${{e.id}}">${{esc(e.full_name)}}</button></td>
              <td class="px-3 py-2 text-slate-600">${{esc(e.designation_name)}}</td>
              <td class="px-3 py-2 font-mono text-[11px]">${{esc(e.gate_pass_no || e.employee_code)}}</td>
              <td class="px-3 py-2"><span class="status-pill status-${{esc(status)}}">${{esc(status)}}</span></td>
              <td class="px-3 py-2 font-mono">${{rec?.first_in ? esc(fmtTimeIST(rec.first_in)) : "No punch"}}</td>
              <td class="px-3 py-2 text-slate-600">${{esc(rec?.remark || "—")}}</td>
              <td class="px-3 py-2 text-slate-600">${{esc(rec?.solution || "—")}}</td>
            </tr>`;
          }}).join("")}}
        </tbody>
      </table></div>`;
    bindCardButtons(container);
  }}

  function renderMorningTBT(container, emps) {{
    const selDate = state.selectedDate;
    const activeEmps = emps.filter((e) => ["ACTIVE", "PROBATION", "NOTICE_PERIOD"].includes(e.employment_status));
    const tradeSummary = {{}};
    const checkedInList = [];

    activeEmps.forEach((e) => {{
      const rec = (dailyMap.get(e.id) || new Map()).get(selDate);
      const st = rec ? rec.status : "ABSENT";
      const isIn = ["ON_DUTY", "PRESENT", "LATE", "WOP", "HALF_DAY"].includes(st);
      const key = (e.designation_name || "OTHER").toUpperCase() + "|" + (e.employee_category || "WORKER");
      if (!tradeSummary[key]) tradeSummary[key] = {{ desig: (e.designation_name || "OTHER").toUpperCase(), cat: e.employee_category || "WORKER", total: 0, inCount: 0, notInCount: 0 }};
      tradeSummary[key].total += 1;
      if (isIn) {{
        tradeSummary[key].inCount += 1;
        checkedInList.push({{ emp: e, rec, status: st }});
      }} else {{
        tradeSummary[key].notInCount += 1;
      }}
    }});

    const summaryRows = Object.values(tradeSummary).sort((a, b) => a.cat.localeCompare(b.cat) || a.desig.localeCompare(b.desig));
    const totActive = summaryRows.reduce((s, r) => s + r.total, 0);
    const totIn = summaryRows.reduce((s, r) => s + r.inCount, 0);
    const totOut = summaryRows.reduce((s, r) => s + r.notInCount, 0);

    container.innerHTML = `
      <div class="px-4 py-3 bg-sky-50 border-b border-sky-200 flex flex-wrap items-center justify-between gap-2 text-xs text-sky-950">
        <div>
          <b>Morning TBT Physical Cross-Check (${{esc(selDate)}}):</b>
          <b>${{totIn}}</b> Active Members Checked-IN (Synced via Punch Code; EP No &amp; Aadhar shown for reference) out of <b>${{totActive}}</b> Active Roster.
        </div>
        <span class="status-pill status-ON_DUTY">Checked IN: ${{totIn}} &bull; Not Punched: ${{totOut}}</span>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-12 divide-y lg:divide-y-0 lg:divide-x divide-slate-200">
        <div class="lg:col-span-5">
          <div class="px-4 py-2.5 bg-slate-50 border-b border-slate-200 font-bold text-xs uppercase text-slate-700">
            Trade / Designation Morning Headcount
          </div>
          <div class="table-scroll">
            <table class="w-full text-left text-xs">
              <thead class="bg-white border-b border-slate-200 text-slate-500 uppercase">
                <tr><th class="px-3 py-2">Designation / Trade</th><th class="px-2 py-2">Cat</th><th class="px-2 py-2 text-right">Active</th><th class="px-2 py-2 text-right text-sky-700">IN (TBT)</th><th class="px-2 py-2 text-right text-red-600">Not IN</th></tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                ${{summaryRows.map((r) => `<tr class="hover:bg-slate-50">
                  <td class="px-3 py-1.5 font-semibold">${{esc(r.desig)}}</td>
                  <td class="px-2 py-1.5 text-slate-500">${{esc(r.cat)}}</td>
                  <td class="px-2 py-1.5 text-right">${{r.total}}</td>
                  <td class="px-2 py-1.5 text-right font-bold text-sky-700">${{r.inCount}}</td>
                  <td class="px-2 py-1.5 text-right ${{r.notInCount > 0 ? "text-red-600" : "text-slate-300"}}">${{r.notInCount}}</td>
                </tr>`).join("")}}
                <tr class="bg-sky-50 font-bold text-sky-950">
                  <td class="px-3 py-2">TOTAL MORNING HEADCOUNT</td><td></td>
                  <td class="px-2 py-2 text-right">${{totActive}}</td>
                  <td class="px-2 py-2 text-right">${{totIn}}</td>
                  <td class="px-2 py-2 text-right">${{totOut}}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="lg:col-span-7">
          <div class="px-4 py-2.5 bg-slate-50 border-b border-slate-200 font-bold text-xs uppercase text-slate-700">
            Checked-IN Roster for TBT Cross-Check (${{checkedInList.length}})
          </div>
          <div class="table-scroll max-h-[540px]">
            <table class="w-full text-left text-xs">
              <thead class="bg-white border-b border-slate-200 text-slate-500 uppercase sticky top-0">
                <tr><th class="px-2 py-2">Sr</th><th class="px-3 py-2">Name</th><th class="px-2 py-2">Trade</th><th class="px-2 py-2">EP No (Ref)</th><th class="px-2 py-2">Punch Code</th><th class="px-2 py-2">In Time</th><th class="px-2 py-2">Status</th></tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                ${{checkedInList.map((item, idx) => `<tr class="hover:bg-slate-50">
                  <td class="px-2 py-1.5 text-slate-400">${{idx + 1}}</td>
                  <td class="px-3 py-1.5"><button class="emp-card-btn font-semibold text-indigo-700 hover:underline text-left cursor-pointer" data-emp-id="${{item.emp.id}}">${{esc(item.emp.full_name)}}</button></td>
                  <td class="px-2 py-1.5 text-slate-600">${{esc(item.emp.designation_name)}}</td>
                  <td class="px-2 py-1.5 font-mono text-[11px]">${{esc(item.emp.gate_pass_no || "—")}}</td>
                  <td class="px-2 py-1.5 font-mono text-[11px]">${{esc(item.emp.employee_code)}}</td>
                  <td class="px-2 py-1.5 font-mono font-semibold">${{esc(fmtTimeIST(item.rec?.first_in))}}</td>
                  <td class="px-2 py-1.5"><span class="status-pill status-${{esc(item.status)}}">${{esc(item.status)}}</span></td>
                </tr>`).join("") || `<tr><td colspan="7" class="p-6 text-center text-slate-400">No morning check-ins found for ${{esc(selDate)}}.</td></tr>`}}
              </tbody>
            </table>
          </div>
        </div>
      </div>`;
    bindCardButtons(container);
  }}

  function renderEmployees() {{
    const emps = getFilteredEmployees();
    const lcCount = document.getElementById("emp-lifecycle-count");
    if (lcCount) lcCount.textContent = "Showing " + emps.length + " / " + (DATA.employees || []).length;
    document.getElementById("employees-table-container").innerHTML = `
      <table class="w-full text-left text-xs">
        <thead class="bg-slate-50 text-slate-600 uppercase border-b border-slate-200"><tr>
          <th class="px-3 py-2.5">Sr</th><th class="px-3 py-2.5">Name</th><th class="px-3 py-2.5">Category</th>
          <th class="px-3 py-2.5">Designation</th><th class="px-3 py-2.5">Gate Pass (EP No)</th><th class="px-3 py-2.5">Punch Code</th>
          <th class="px-3 py-2.5">DOJ</th><th class="px-3 py-2.5">Shift</th><th class="px-3 py-2.5">Status</th>
        </tr></thead>
        <tbody class="divide-y divide-slate-100">
          ${{emps.map((e, idx) => `<tr class="hover:bg-slate-50">
            <td class="px-3 py-2 text-slate-400">${{idx + 1}}</td>
            <td class="px-3 py-2"><button class="emp-card-btn font-semibold text-indigo-700 hover:underline cursor-pointer" data-emp-id="${{e.id}}">${{esc(e.full_name)}}</button></td>
            <td class="px-3 py-2">${{esc(e.employee_category)}}</td>
            <td class="px-3 py-2 text-slate-600">${{esc(e.designation_name)}}</td>
            <td class="px-3 py-2 font-mono text-[11px]">${{esc(e.gate_pass_no || "—")}}</td>
            <td class="px-3 py-2 font-mono text-[11px]">${{esc(e.employee_code)}}</td>
            <td class="px-3 py-2">${{esc(e.doj)}}</td>
            <td class="px-3 py-2 font-semibold">${{esc(e.default_shift_code || "GS")}}</td>
            <td class="px-3 py-2"><span class="px-2 py-0.5 rounded-full text-[11px] font-semibold ${{e.employment_status === "ACTIVE" ? "bg-emerald-50 text-emerald-700" : "bg-slate-200 text-slate-700"}}">${{esc(e.employment_status)}}</span></td>
          </tr>`).join("")}}
        </tbody>
      </table>`;
    bindCardButtons(document.getElementById("employees-table-container"));
  }}

  function renderDevices() {{
    document.getElementById("devices-list").innerHTML = (DATA.devices || []).map((d) =>
      `<div class="border border-slate-200 rounded-lg p-3 flex items-center justify-between text-xs">
        <div>
          <div class="font-bold text-slate-900">${{esc(d.device_name)}}</div>
          <div class="font-mono text-slate-500">Serial: ${{esc(d.serial_number)}} &bull; Site: ${{esc((d.locations && d.locations.location_code) || "MPL")}}</div>
        </div>
        <span class="status-pill status-PRESENT">ACTIVE</span>
      </div>`
    ).join("") || `<p class="text-xs text-slate-400">No devices registered.</p>`;

    document.getElementById("sync-logs-list").innerHTML = `
      <table class="w-full text-left text-xs">
        <thead class="bg-slate-50 text-slate-600 uppercase border-b border-slate-200">
          <tr><th class="px-2 py-2">When</th><th class="px-2 py-2">Range</th><th class="px-2 py-2">Fetched</th><th class="px-2 py-2">Status</th></tr>
        </thead>
        <tbody class="divide-y divide-slate-100">
          ${{(DATA.syncLogs || []).map((s) => `<tr>
            <td class="px-2 py-1.5 whitespace-nowrap">${{esc(fmtDateTimeIST(s.started_at))}}</td>
            <td class="px-2 py-1.5 font-mono text-[11px]">${{esc(s.from_date)}}..${{esc(s.to_date)}}</td>
            <td class="px-2 py-1.5">${{esc(s.records_fetched)}}</td>
            <td class="px-2 py-1.5"><span class="font-semibold ${{s.status === "SUCCESS" ? "text-emerald-700" : "text-red-600"}}">${{esc(s.status)}}</span></td>
          </tr>`).join("")}}
        </tbody>
      </table>`;
  }}

  function renderPolicies() {{
    document.getElementById("shifts-list").innerHTML = (DATA.shifts || []).map((s) =>
      `<div class="border border-slate-200 rounded-lg p-3 text-xs space-y-1">
        <div class="flex justify-between font-bold"><span>${{esc(s.code || "")}} &mdash; ${{esc(s.name)}}</span><span>${{esc(s.start_time)}} &ndash; ${{esc(s.end_time)}}</span></div>
        <div class="text-slate-500">Grace: ${{s.grace_minutes}}m &bull; Half Day: ${{s.half_day_minutes / 60}}h &bull; Full Day: ${{s.full_day_minutes / 60}}h &bull; OT After: ${{(s.ot_after_minutes || 720) / 60}}h</div>
      </div>`
    ).join("");
    document.getElementById("holidays-list").innerHTML = (DATA.holidays || []).map((h) =>
      `<div class="border border-slate-200 rounded-lg p-2.5 flex justify-between text-xs">
        <span class="font-semibold">${{esc(h.name)}}</span><span class="font-mono text-slate-500">${{esc(h.holiday_date)}}</span>
      </div>`
    ).join("") || `<p class="text-xs text-slate-400">No holidays added yet.</p>`;
    document.getElementById("leaves-list").innerHTML = (DATA.leaveRequests || []).map((l) =>
      `<div class="border border-slate-200 rounded-lg p-2.5 text-xs space-y-1">
        <div class="flex justify-between font-semibold">
          <span>${{esc((l.employees && l.employees.full_name) || "")}} (${{esc((l.leave_types && l.leave_types.code) || "")}})</span>
          <span>${{esc(l.status)}}</span>
        </div>
        <div class="text-slate-500">${{esc(l.from_date)}} to ${{esc(l.to_date)}} (${{esc(l.day_type)}})</div>
      </div>`
    ).join("") || `<p class="text-xs text-slate-400">No leave requests yet.</p>`;
  }}

  function bindCardButtons(root) {{
    root.querySelectorAll(".emp-card-btn").forEach((btn) =>
      btn.addEventListener("click", () => openEmployeeCard(Number(btn.dataset.empId)))
    );
  }}

  function openEmployeeCard(empId) {{
    const emp = (DATA.employees || []).find((e) => e.id === empId);
    if (!emp) return;
    const [yStr, mStr] = state.month.split("-");
    const daysInMonth = new Date(Number(yStr), Number(mStr), 0).getDate();
    const empDays = dailyMap.get(empId) || new Map();
    const rawLogs = (rawByEmp.get(empId) || []).slice(0, 30);

    const rowsHtml = Array.from({{ length: daysInMonth }}, (_, i) => i + 1).map((d) => {{
      const iso = state.month + "-" + String(d).padStart(2, "0");
      const rec = empDays.get(iso);
      return `<tr class="border-b border-slate-100 text-xs">
        <td class="px-2 py-1.5 font-mono">${{iso}}</td>
        <td class="px-2 py-1.5 font-semibold">${{esc(rec?.shift_code || "—")}}</td>
        <td class="px-2 py-1.5 font-mono">${{esc(fmtTimeIST(rec?.first_in))}}</td>
        <td class="px-2 py-1.5 font-mono">${{esc(fmtTimeIST(rec?.last_out))}}</td>
        <td class="px-2 py-1.5 font-mono">${{rec ? esc(fmtHHMM(rec.work_minutes)) : "—"}}</td>
        <td class="px-2 py-1.5 font-mono">${{rec?.overtime_minutes ? esc(fmtHHMM(rec.overtime_minutes)) : "00:00"}}</td>
        <td class="px-2 py-1.5">${{rec ? `<span class="status-pill status-${{esc(rec.status)}}">${{esc(rec.status)}}</span>` : "—"}}</td>
      </tr>`;
    }}).join("");

    document.getElementById("modal-card").innerHTML = `
      <div class="flex items-start justify-between mb-4">
        <div>
          <h3 class="text-lg font-bold text-slate-900">${{esc(emp.full_name)}}</h3>
          <p class="text-xs text-slate-500">EP No: ${{esc(emp.gate_pass_no || "—")}} &bull; Punch Code: ${{esc(emp.employee_code)}} &bull; ${{esc(emp.designation_name)}} (${{esc(emp.employee_category)}})</p>
        </div>
        <button id="modal-close" class="text-slate-400 hover:text-slate-700 font-bold text-xl cursor-pointer">&times;</button>
      </div>
      <div class="max-h-[44vh] overflow-y-auto border border-slate-200 rounded-lg mb-4">
        <table class="w-full text-left">
          <thead class="bg-slate-50 text-[11px] uppercase text-slate-600 sticky top-0">
            <tr><th class="px-2 py-2">Date</th><th class="px-2 py-2">Shift</th><th class="px-2 py-2">In</th><th class="px-2 py-2">Out</th><th class="px-2 py-2">Duration</th><th class="px-2 py-2">OT</th><th class="px-2 py-2">Status</th></tr>
          </thead>
          <tbody>${{rowsHtml}}</tbody>
        </table>
      </div>
      <h4 class="text-xs font-bold uppercase text-slate-600 mb-2">Recent Raw Smart Office Punches</h4>
      <div class="max-h-32 overflow-y-auto bg-slate-50 rounded-lg p-2 text-[11px] font-mono space-y-1">
        ${{rawLogs.length ? rawLogs.map((l) => `<div>${{esc(fmtDateTimeIST(l.log_date))}} &bull; Device: ${{esc(l.serial_number)}}</div>`).join("") : "<div>No punches in selected month.</div>"}}
      </div>`;
    document.getElementById("modal-overlay").classList.remove("hidden");
    document.getElementById("modal-close").addEventListener("click", () => document.getElementById("modal-overlay").classList.add("hidden"));
  }}

  document.getElementById("modal-overlay").addEventListener("click", (e) => {{
    if (e.target.id === "modal-overlay") document.getElementById("modal-overlay").classList.add("hidden");
  }});

  // Client-side Excel Export
  document.getElementById("btn-export-excel").addEventListener("click", () => {{
    if (typeof XLSX === "undefined") {{ alert("Excel library still loading, please retry in a second."); return; }}
    const [yStr, mStr] = state.month.split("-");
    const year = Number(yStr), month = Number(mStr);
    const daysInMonth = new Date(year, month, 0).getDate();
    const emps = getFilteredEmployees();
    const wb = XLSX.utils.book_new();
    const dayHeaders = Array.from({{ length: 31 }}, (_, i) => String(i + 1));
    const nHeaders = Array.from({{ length: 31 }}, (_, i) => "N" + String(i + 1));
    const monSatDays = getMonSatDays(year, month);
    const sumRows = [
      ["SITE NAME :", "MPL", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "MONTH WORKING DAYS", monSatDays],
      ["Sr", "Employee Name", "Department", "Site", "Designation", "Issue Date", "Gate Pass No.", "Aadhar No.", "Punch code", "Leave Balance (Open)", "EARN LEAVE", "COMM. OFF", "PRESENT", "ABSENT", "CLOSING BALANCE", "PAID DAYS", "SUNDAY", "NIGHT MANDAYS", "OT DURATION"]
    ];
    const matRows = [[
      "SR No", "EP Name", "DEPARTMENT", "TYPE OF EMP", "Designation", "DOJ", "EP No", "Adhar Card No.", "Punching Code", "Status",
      ...dayHeaders, "PRESENT", "WOP", "ABSENT", "HALFDAY", "PAID HOLIDAY", "PAYABLE DAYS", ...nHeaders,
      "FULLDAY", "OT", "DURATION", "SHIFT", "UDP", "shifted", "Total OT"
    ]];
    emps.forEach((emp, idx) => {{
      const empDays = dailyMap.get(emp.id) || new Map();
      const bal = leaveBalMap.get(emp.id) || {{ elOpen: 0, elUsed: 0, coUsed: 0 }};
      let pres = 0, half = 0, abst = 0, wop = 0, hol = 0, lv = 0, night = 0, otMin = 0, workMin = 0;
      const codes = [], nFlags = [];
      for (let d = 1; d <= 31; d++) {{
        if (d > daysInMonth) {{ codes.push(""); nFlags.push(""); continue; }}
        const rec = empDays.get(state.month + "-" + String(d).padStart(2, "0"));
        let code = "";
        if (rec) {{
          workMin += Number(rec.work_minutes || 0);
          otMin += Number(rec.overtime_minutes || 0);
          if (rec.is_night_manday) night += 1;
          if (rec.status === "PRESENT") {{ pres += 1; code = rec.work_minutes > 0 && rec.work_minutes < 300 ? fmtHHMM(rec.work_minutes) : "P"; }}
          else if (rec.status === "ON_DUTY") code = "IN";
          else if (rec.status === "LATE") {{ pres += 1; code = "L"; }}
          else if (rec.status === "HALF_DAY") {{ half += 1; code = rec.work_minutes > 0 && rec.work_minutes < 300 ? fmtHHMM(rec.work_minutes) : "HD"; }}
          else if (rec.status === "MISSED_PUNCH") code = "MP";
          else if (rec.status === "WOP") {{ wop += 1; code = "WOP"; }}
          else if (rec.status === "WEEK_OFF") code = "WO";
          else if (rec.status === "HOLIDAY") {{ hol += 1; code = "PH"; }}
          else if (rec.status === "ON_LEAVE") {{ lv += 1; code = "EL"; }}
          else if (rec.status === "ABSENT") {{ abst += 1; code = "A"; }}
        }}
        codes.push(code);
        nFlags.push(rec && rec.is_night_manday ? 1 : "");
      }}
      const paid = emp.employee_category === "STAFF" ? Math.max(0, monSatDays - abst - half * 0.5) : pres + hol + lv + half * 0.5;
      const otH = (otMin / 60).toFixed(2);
      sumRows.push([idx + 1, emp.full_name, emp.department_name || "", emp.employee_category || "", emp.designation_name || "", emp.gate_pass_issue_date || "", emp.gate_pass_no || "", emp.aadhar_no || "", emp.employee_code, bal.elOpen, bal.elUsed, bal.coUsed, pres, abst, Math.max(0, bal.elOpen - bal.elUsed), paid, wop, night, otH]);
      matRows.push([idx + 1, emp.full_name, emp.department_name || "", emp.employee_category || "", emp.designation_name || "", emp.doj || "", emp.gate_pass_no || "", emp.aadhar_no || "", emp.employee_code, emp.employment_status, ...codes, pres, wop, abst, half, hol, paid, ...nFlags, pres, otH, fmtHHMM(workMin), emp.default_shift_code || "GS", emp.site_code || "", emp.site_code || "MPL", otH]);
    }});
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(sumRows), "Monthly Summary");
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(matRows), "Daily Matrix 1-31");
    XLSX.writeFile(wb, "AAIKRUPA_Attendance_" + state.month + ".xlsx");
  }});

  // Listeners
  populateDesignationFilter();
  document.getElementById("filter-date").value = state.selectedDate;
  document.getElementById("filter-date").addEventListener("change", (e) => {{ state.selectedDate = e.target.value; renderActive(); }});
  document.getElementById("filter-category").addEventListener("change", (e) => {{ state.categoryFilter = e.target.value; renderActive(); }});
  document.getElementById("filter-designation").addEventListener("change", (e) => {{ state.designationFilter = e.target.value; renderActive(); }});
  document.getElementById("filter-shift").addEventListener("change", (e) => {{ state.shiftFilter = e.target.value; renderActive(); }});
  document.getElementById("filter-status").addEventListener("change", (e) => {{ state.statusFilter = e.target.value; renderActive(); }});
  document.getElementById("filter-search").addEventListener("input", (e) => {{ state.search = e.target.value; renderActive(); }});
  document.getElementById("btn-reset-filters").addEventListener("click", () => {{
    state.categoryFilter = "ALL";
    state.designationFilter = "ALL";
    state.shiftFilter = "ALL";
    state.statusFilter = "ALL";
    state.search = "";
    document.getElementById("filter-category").value = "ALL";
    document.getElementById("filter-designation").value = "ALL";
    document.getElementById("filter-shift").value = "ALL";
    document.getElementById("filter-status").value = "ALL";
    document.getElementById("filter-search").value = "";
    renderActive();
  }});

  document.querySelectorAll(".nav-tab").forEach((btn) =>
    btn.addEventListener("click", () => {{
      state.activeNav = btn.dataset.nav;
      document.querySelectorAll(".nav-tab").forEach((b) => {{
        const active = b.dataset.nav === state.activeNav;
        b.className = "nav-tab py-2.5 whitespace-nowrap border-b-2 cursor-pointer " +
          (active ? "font-semibold border-indigo-600 text-indigo-600" : "font-medium border-transparent text-slate-500 hover:text-slate-800");
      }});
      renderActive();
    }})
  );

  document.querySelectorAll(".sub-tab").forEach((btn) =>
    btn.addEventListener("click", () => {{
      state.activeSubtab = btn.dataset.subtab;
      document.querySelectorAll(".sub-tab").forEach((b) => {{
        const active = b.dataset.subtab === state.activeSubtab;
        b.className = "sub-tab px-3 py-2.5 text-xs border-b-2 cursor-pointer " +
          (active ? "font-semibold border-indigo-600 text-indigo-600" : "font-medium border-transparent text-slate-600 hover:text-slate-900");
      }});
      renderAttendance();
    }})
  );

  updateSyncBadge();
  renderActive();
}})();
</script>
</body>
</html>"""
