import frappe
from frappe.utils import getdate, add_days, formatdate
from datetime import datetime
import calendar
import re
from sipl_hrms.utils import get_all_shift_details

def execute(filters=None):
    if not filters:
        filters = {}

    from_date = getdate(filters.get("from_date"))
    to_date = getdate(filters.get("to_date"))
    company = filters.get("company") or "SIMPLE INTEGRAL PVT. LTD."
    
    # Generate list of dates
    dates = []
    curr = from_date
    while curr <= to_date:
        dates.append(curr)
        curr = add_days(curr, 1)

    columns = [
        {"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 110},
        {"label": "Employee Number", "fieldname": "employee_number", "fieldtype": "Data", "width": 125},
        {"label": "Employee Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 150},
        {"label": "Metric", "fieldname": "metric", "fieldtype": "Data", "width": 95}
    ]

    for d in dates:
        col_label = formatdate(d, "dd-MMM")
        col_name = str(d)
        columns.append({
            "label": col_label,
            "fieldname": col_name,
            "fieldtype": "Data",
            "width": 75
        })

    # Total column
    columns.append({
        "label": "Total",
        "fieldname": "total_value",
        "fieldtype": "Data",
        "width": 80
    })

    # Summary columns added after Total as requested (W/O, H/D, CL, SL, EL, C/OFF, G. Total, Total OT, Att. Bonus)
    columns.extend([
        {"label": "W/O", "fieldname": "total_wo", "fieldtype": "Int", "width": 45},
        {"label": "H/D", "fieldname": "total_h", "fieldtype": "Int", "width": 45},
        {"label": "CL", "fieldname": "total_cl", "fieldtype": "Float", "width": 45},
        {"label": "SL", "fieldname": "total_sl", "fieldtype": "Float", "width": 45},
        {"label": "EL", "fieldname": "total_el", "fieldtype": "Float", "width": 45},
        {"label": "C/OFF", "fieldname": "total_coff", "fieldtype": "Float", "width": 55},
        {"label": "G. Total", "fieldname": "g_total", "fieldtype": "Float", "width": 65},
        {"label": "Total OT (Hrs)", "fieldname": "total_ot", "fieldtype": "Float", "width": 100},
        {"label": "Att. Bonus (₹)", "fieldname": "attendance_bonus", "fieldtype": "Currency", "width": 105}
    ])

    # Fetch holidays for the company (including extended buffer for adjacent working days check)
    holiday_list = frappe.db.get_value("Company", company, "default_holiday_list") or "Holiday List 2026"
    holidays = frappe.get_all("Holiday", filters={
        "parent": holiday_list,
        "holiday_date": ["between", [add_days(from_date, -15), add_days(to_date, 15)]]
    }, fields=["holiday_date", "weekly_off", "description"])

    holiday_map = {str(h.holiday_date): ("W/O" if h.weekly_off else "H/D") for h in holidays}

    # Add all Sundays to holiday_map if not already present
    scan_d = getdate(add_days(from_date, -15))
    end_scan_d = getdate(add_days(to_date, 15))
    while scan_d <= end_scan_d:
        if scan_d.weekday() == 6:
            holiday_map[str(scan_d)] = "W/O"
        scan_d = getdate(add_days(scan_d, 1))

    # Role-based access check: only HR Manager, Director, and System Manager see all employees
    user_roles = set(frappe.get_roles(frappe.session.user))
    is_privileged = bool(user_roles & {"HR Manager", "Director", "System Manager"})

    # Fetch active employees
    emp_filters = {"status": "Active"}
    if company: emp_filters["company"] = company

    if is_privileged:
        if filters.get("department"): emp_filters["department"] = filters.get("department")
        if filters.get("employee"): emp_filters["name"] = filters.get("employee")
    else:
        user_emp = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "name")
        if not user_emp:
            return columns, []
        emp_filters["name"] = user_emp

    employees = frappe.get_all(
        "Employee",
        filters=emp_filters,
        fields=["name", "employee_name", "employee_number", "custom_overtime_applicable", "default_shift", "date_of_joining", "relieving_date"]
    )

    # Order according to Employee Number (natural sort)
    def natural_sort_key(emp):
        emp_num = emp.get("employee_number") or ""
        digits = re.findall(r'\d+', emp_num)
        num_part = int(digits[0]) if digits else 999999
        return (num_part, emp_num, emp.get("name") or "")

    employees.sort(key=natural_sort_key)

    # Fetch dynamic shift details
    shift_map = get_all_shift_details()

    emp_ids = [e.name for e in employees]

    # Fetch attendance records (with buffer for adjacent working day checks)
    att_filters = {
        "attendance_date": ["between", [add_days(from_date, -15), add_days(to_date, 15)]],
        "docstatus": ["!=", 2]
    }
    if company: att_filters["company"] = company
    if not is_privileged:
        att_filters["employee"] = emp_filters["name"]
    elif filters.get("employee"):
        att_filters["employee"] = filters.get("employee")

    attendances = frappe.get_all("Attendance", filters=att_filters, fields=[
        "employee", "attendance_date", "status", "leave_type", "custom_half_day_session", "in_time", "out_time", 
        "working_hours", "custom_overtime_hours", "custom_late_stay_hours", 
        "custom_gate_pass_linked", "late_entry", "shift"
    ])

    att_map = {}
    for a in attendances:
        key = (a.employee, str(a.attendance_date))
        att_map[key] = a

    # Fetch approved leave applications (CL, SL, EL, C/OFF, LWP)
    leave_applications = frappe.get_all(
        "Leave Application",
        filters={
            "employee": ["in", emp_ids],
            "docstatus": 1,
            "status": "Approved",
            "to_date": [">=", add_days(from_date, -15)],
            "from_date": ["<=", add_days(to_date, 15)]
        },
        fields=["employee", "leave_type", "from_date", "to_date", "half_day", "half_day_date", "custom_half_day_session"]
    )

    # Fetch Employee Checkins for Punch Source (Biometric vs Web) and Location (Address)
    checkin_map = {}
    if emp_ids:
        checkins = frappe.get_all(
            "Employee Checkin",
            filters={
                "employee": ["in", emp_ids],
                "time": ["between", [f"{from_date} 00:00:00", f"{to_date} 23:59:59"]],
                "docstatus": ["<", 2]
            },
            fields=["employee", "time", "device_id", "owner", "custom_address", "latitude", "longitude"],
            order_by="time asc"
        )
        for ck in checkins:
            ck_date = str(ck.time)[:10]
            checkin_map.setdefault((ck.employee, ck_date), []).append(ck)

    import math
    def calc_dist_km(lat, lon):
        try:
            f_lat = float(lat or 0.0)
            f_lon = float(lon or 0.0)
            if not f_lat or not f_lon:
                return None
            r = 6371.0
            dlat = math.radians(f_lat - 28.4788)
            dlon = math.radians(f_lon - 76.9882)
            a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(28.4788)) * math.cos(math.radians(f_lat)) * math.sin(dlon / 2) ** 2
            return round(2 * r * math.asin(math.sqrt(a)), 1)
        except Exception:
            return None

    def is_outside_company(addr, lat, lon):
        try:
            f_lat = float(lat or 0.0)
            f_lon = float(lon or 0.0)
            if f_lat and f_lon:
                return abs(f_lat - 28.4788) >= 0.02 or abs(f_lon - 76.9882) >= 0.02
        except Exception:
            pass
        if addr:
            low = addr.lower()
            if "gurgaon" not in low and "gurugram" not in low and "122006" not in low:
                return True
        return False

    def find_working_days_around(target_date, h_map):
        prev_d = getdate(add_days(target_date, -1))
        while str(prev_d) in h_map or prev_d.weekday() == 6:
            prev_d = getdate(add_days(prev_d, -1))
        next_d = getdate(add_days(target_date, 1))
        while str(next_d) in h_map or next_d.weekday() == 6:
            next_d = getdate(add_days(next_d, 1))
        return str(prev_d), str(next_d)

    def is_emp_qualified(emp_id, d_str):
        rec = att_map.get((emp_id, d_str))
        la = leave_app_map.get((emp_id, d_str))
        if la or (rec and rec.leave_type):
            return True
        if rec:
            wh = float(rec.working_hours or 0.0)
            st = rec.status
            if rec.in_time and rec.out_time and 0.0 < wh < 4.0:
                return False
            if st in ["Present", "Half Day"]:
                return True
            if rec.in_time and not rec.out_time:
                return True
        return False

    leave_app_map = {}
    for la in leave_applications:
        cur_d = getdate(la.from_date)
        end_d = getdate(la.to_date)
        while cur_d <= end_d:
            if from_date <= cur_d <= to_date:
                key = (la.employee, str(cur_d))
                leave_app_map[key] = la
            cur_d = add_days(cur_d, 1)

    data = []

    for emp in employees:
        emp_id = emp.name
        emp_num = emp.employee_number or ""
        emp_name = emp.employee_name
        is_ot_applicable = (emp.get("custom_overtime_applicable") == "OT Applicable")

        # 9 Metric rows per employee
        row_in = {"employee": emp_id, "employee_number": emp_num, "employee_name": emp_name, "metric": "in", "_meta": {}}
        row_out = {"employee": "", "employee_number": "", "employee_name": "", "metric": "out", "_meta": {}}
        row_status = {"employee": "", "employee_number": "", "employee_name": "", "metric": "Status"}
        row_thrs = {"employee": "", "employee_number": "", "employee_name": "", "metric": "T Hrs."}
        row_late = {"employee": "", "employee_number": "", "employee_name": "", "metric": "Late Coming"}
        row_gp = {"employee": "", "employee_number": "", "employee_name": "", "metric": "Gate Pass"}
        row_ot = {"employee": "", "employee_number": "", "employee_name": "", "metric": "OT Hours"}
        row_cpl_hrs = {"employee": "", "employee_number": "", "employee_name": "", "metric": "CPL Hours"}
        row_cpl = {"employee": "", "employee_number": "", "employee_name": "", "metric": "CPL"}

        p_count = 0.0
        tot_work_hours = 0.0
        tot_late_count = 0
        tot_gp_count = 0
        tot_ot_hours = 0.0
        tot_cpl_hours = 0.0
        tot_sunday_cpl = 0.0

        wo_count = 0
        h_count = 0
        cl_count = 0.0
        sl_count = 0.0
        el_count = 0.0
        coff_count = 0.0
        absent_count = 0

        # Month tracking for gate passes & late grace (<=30 mins)
        gate_pass_used = 0
        late_grace_used = 0

        doj = getdate(emp.date_of_joining) if emp.get("date_of_joining") else None
        dor = getdate(emp.relieving_date) if emp.get("relieving_date") else None

        for d in dates:
            d_str = str(d)
            if (doj and d < doj) or (dor and d > dor):
                row_in[d_str] = ""
                row_out[d_str] = ""
                row_status[d_str] = ""
                row_thrs[d_str] = ""
                row_late[d_str] = ""
                row_gp[d_str] = ""
                row_ot[d_str] = ""
                row_cpl_hrs[d_str] = ""
                row_cpl[d_str] = ""
                continue
            rec = att_map.get((emp_id, d_str))
            la_rec = leave_app_map.get((emp_id, d_str))

            # Dynamic shift resolution for this employee / day
            shift_name = rec.shift if (rec and rec.shift) else (emp.get("default_shift") or "General")
            shift_info = shift_map.get(shift_name) or shift_map.get("General") or {
                "start_time": "09:30", "end_time": "18:30", "grace_cutoff": "10:00", "gp_max_cutoff": "11:30"
            }
            shift_start_str = shift_info["start_time"]
            late_cutoff_str = shift_info.get("late_cutoff") or "09:35"
            shift_end_str = shift_info["end_time"]
            grace_cutoff = shift_info["grace_cutoff"]
            gp_max_cutoff = shift_info["gp_max_cutoff"]

            is_sunday = (d.weekday() == 6)
            h_type = holiday_map.get(d_str)

            in_val = ""
            out_val = ""
            st_val = ""
            thrs_val = ""
            late_val = ""
            gp_val = ""
            ot_val = ""
            cpl_hrs_val = ""
            cpl_val = ""

            has_in = bool(rec and rec.in_time)
            has_out = bool(rec and rec.out_time)

            if has_in:
                in_val = str(rec.in_time)[11:16]
            if has_out:
                out_val = str(rec.out_time)[11:16]

            # Punch source (Biometric vs Web) and Location metadata for HR Manager / Director
            if is_privileged:
                day_cks = checkin_map.get((emp_id, d_str), [])
                if day_cks:
                    first_ck = day_cks[0]
                    in_bio = bool(first_ck.device_id or first_ck.owner == "Guest")
                    in_addr = first_ck.custom_address or ""
                    in_out_flag = is_outside_company(in_addr, first_ck.latitude, first_ck.longitude)
                    if has_in:
                        row_in["_meta"][d_str] = {
                            "src": "B" if in_bio else "W",
                            "addr": in_addr,
                            "outside": in_out_flag,
                            "lat": first_ck.latitude,
                            "lon": first_ck.longitude,
                            "dist_km": calc_dist_km(first_ck.latitude, first_ck.longitude) if in_out_flag else None
                        }
                    if len(day_cks) > 1 and has_out:
                        last_ck = day_cks[-1]
                        out_bio = bool(last_ck.device_id or last_ck.owner == "Guest")
                        out_addr = last_ck.custom_address or ""
                        out_out_flag = is_outside_company(out_addr, last_ck.latitude, last_ck.longitude)
                        row_out["_meta"][d_str] = {
                            "src": "B" if out_bio else "W",
                            "addr": out_addr,
                            "outside": out_out_flag,
                            "lat": last_ck.latitude,
                            "lon": last_ck.longitude,
                            "dist_km": calc_dist_km(last_ck.latitude, last_ck.longitude) if out_out_flag else None
                        }

            # -------------------------------------------------------------
            # 1. LEAVE CHECK (HR directly marked in Attendance OR Approved Leave Application)
            # -------------------------------------------------------------
            leave_type_str = ""
            is_half_day_leave = False
            half_day_session = ""

            if rec and rec.leave_type:
                leave_type_str = (rec.leave_type or "").upper()
                is_half_day_leave = (rec.status == "Half Day")
                half_day_session = rec.get("custom_half_day_session") or ""
            elif la_rec:
                leave_type_str = (la_rec.leave_type or "").upper()
                is_half_day_leave = bool(la_rec.half_day and (not la_rec.half_day_date or getdate(la_rec.half_day_date) == d))
                half_day_session = la_rec.get("custom_half_day_session") or ""

            if not half_day_session and is_half_day_leave and la_rec:
                half_day_session = la_rec.get("custom_half_day_session") or ""

            is_first_half = bool(is_half_day_leave and half_day_session and "First" in half_day_session)
            is_second_half = bool(is_half_day_leave and half_day_session and "Second" in half_day_session)
            worked_other_half = bool(has_in and has_out and float(rec.working_hours or 0.0) >= 3.5)

            def fmt_half(code, fallback):
                other = "P" if worked_other_half else "A"
                if is_first_half:
                    return f"{code}/{other}"
                if is_second_half:
                    return f"{other}/{code}"
                return fallback if worked_other_half else f"{fallback}/A"

            if leave_type_str:
                if "CASUAL" in leave_type_str or "CL" in leave_type_str:
                    cl_count += (0.5 if is_half_day_leave else 1.0)
                    st_val = (fmt_half("CL", "C") if is_half_day_leave else "CL")
                elif "SICK" in leave_type_str or "SL" in leave_type_str:
                    sl_count += (0.5 if is_half_day_leave else 1.0)
                    st_val = (fmt_half("SL", "S") if is_half_day_leave else "SL")
                elif "EARNED" in leave_type_str or "PRIVILEGE" in leave_type_str or "EL" in leave_type_str:
                    el_count += (0.5 if is_half_day_leave else 1.0)
                    st_val = (fmt_half("EL", "E") if is_half_day_leave else "EL")
                elif "COMPENSATORY" in leave_type_str or "CO" in leave_type_str or "C-OFF" in leave_type_str or "CPL" in leave_type_str:
                    coff_count += (0.5 if is_half_day_leave else 1.0)
                    st_val = (fmt_half("CO", "O") if is_half_day_leave else "CO")
                elif "WITHOUT PAY" in leave_type_str or "LWP" in leave_type_str:
                    st_val = (fmt_half("LWP", "LWP(H)") if is_half_day_leave else "LWP")
                else:
                    st_val = "L"

                if is_half_day_leave:
                    if worked_other_half:
                        wh = float(rec.working_hours or 0.0)
                        tot_work_hours += wh
                        thrs_val = str(round(wh, 1)) if wh > 0 else ""
                        p_count += 0.5
                    else:
                        absent_count += 0.5

            # -------------------------------------------------------------
            # 2. MISSING PUNCH LOGIC (Items 12 & 13)
            # -------------------------------------------------------------
            elif has_in != has_out:
                # Single punch
                if is_sunday or h_type == "W/O":
                    st_val = "W/O" # Item 13: Single punch on Sunday shows W/O
                    wo_count += 1
                elif h_type == "H/D":
                    st_val = "H/D"
                    h_count += 1
                else:
                    st_val = "A"   # Item 12: Single punch on working day shows A
                    absent_count += 1

            elif not has_in and not has_out:
                # No punches
                if is_sunday or h_type == "W/O":
                    # Req 4: Sandwich rule for Weekly Off
                    prev_w, next_w = find_working_days_around(d, holiday_map)
                    q_prev = is_emp_qualified(emp_id, prev_w)
                    q_next = is_emp_qualified(emp_id, next_w)
                    if q_prev or q_next:
                        st_val = "W/O"
                        wo_count += 1
                    else:
                        st_val = "A"
                        absent_count += 1
                elif h_type == "H/D":
                    # Req 2 & 4: Sandwich rule for Holiday
                    prev_w, next_w = find_working_days_around(d, holiday_map)
                    q_prev = is_emp_qualified(emp_id, prev_w)
                    q_next = is_emp_qualified(emp_id, next_w)
                    if q_prev or q_next:
                        st_val = "H/D"
                        h_count += 1
                    else:
                        st_val = "A"
                        absent_count += 1
                else:
                    st_val = "A" if d <= getdate() else ""
                    if st_val == "A":
                        absent_count += 1

            else:
                # Both Check In and Check Out exist!
                wh = float(rec.working_hours or 0.0)
                tot_work_hours += wh
                thrs_val = str(round(wh, 1)) if wh > 0 else ""

                if is_sunday or h_type == "W/O":
                    # ---------------------------------------------------------
                    # SUNDAY ATTENDANCE & CPL / OT (Req 3)
                    # ---------------------------------------------------------
                    st_val = "PWO"
                    wo_count += 1 # PWO counted in W/O total!

                    if is_ot_applicable:
                        ot_h = round(wh, 1)
                        ot_val = str(ot_h)
                        tot_ot_hours += ot_h
                        cpl_val = ""
                        cpl_hrs_val = ""
                    else:
                        if wh >= 7.0:
                            cpl_val = "1"
                            tot_sunday_cpl += 1.0
                        elif wh > 3.5:
                            cpl_val = "0.5"
                            tot_sunday_cpl += 0.5
                        else:
                            cpl_val = ""
                        cpl_hrs_val = ""

                elif h_type == "H/D":
                    # ---------------------------------------------------------
                    # HOLIDAY ATTENDANCE (PHD) (Req 1)
                    # ---------------------------------------------------------
                    st_val = "PHD"
                    h_count += 1 # Counted in Holiday total!

                    if is_ot_applicable:
                        ot_h = round(wh, 1)
                        ot_val = str(ot_h)
                        tot_ot_hours += ot_h
                        cpl_val = ""
                        cpl_hrs_val = ""
                    else:
                        if wh >= 7.0:
                            cpl_val = "1"
                            tot_sunday_cpl += 1.0
                        elif wh > 3.5:
                            cpl_val = "0.5"
                            tot_sunday_cpl += 0.5
                        else:
                            cpl_val = ""
                        cpl_hrs_val = ""

                else:
                    # ---------------------------------------------------------
                    # WORKING DAY ATTENDANCE, GATE PASS & LATE COMING (Items 1, 8, 9)
                    # ---------------------------------------------------------
                    if wh < 4.0 and wh > 0:
                        st_val = "A"
                        absent_count += 1
                    else:
                        is_late_entry = (in_val > late_cutoff_str)

                        if is_late_entry:
                            if in_val <= grace_cutoff:
                                # Late Coming grace period (up to 30 mins)
                                late_grace_used += 1
                                late_val = "1"
                                tot_late_count += 1
                                if late_grace_used <= 2:
                                    st_val = "P"
                                    p_count += 1.0
                                else:
                                    st_val = "A/P"
                                    p_count += 0.5

                            elif in_val <= gp_max_cutoff:
                                # Gate pass allowance window (30 mins to 2 hours)
                                if gate_pass_used < 2:
                                    gate_pass_used += 1
                                    gp_val = "1"
                                    tot_gp_count += 1
                                    st_val = "P" # Items 1 & 8: 1st & 2nd gate pass allowed -> P
                                    p_count += 1.0
                                else:
                                    st_val = "A/P" # Item 9: after 2 gate passes -> A/P
                                    p_count += 0.5
                            else:
                                # Arrived after gp_max_cutoff
                                st_val = "A/P"
                                p_count += 0.5

                        else:
                            # On-time arrival
                            st_val = "P"
                            p_count += 1.0

                        # Check early departure before shift end
                        if out_val and out_val < shift_end_str and wh < 8.5:
                            if st_val == "P":
                                if wh < 7.0:
                                    # Left >2 hours early (e.g. 4.8 hrs): Half Day, do not consume Gate Pass
                                    st_val = "P/A"
                                    p_count -= 0.5
                                elif gp_val == "1":
                                    # Already used 1 Gate Pass for morning late arrival & worked >= 7.0 hrs: don't double-count
                                    pass
                                elif gate_pass_used < 2:
                                    gate_pass_used += 1
                                    gp_val = "1"
                                    tot_gp_count += 1
                                    st_val = "P"
                                else:
                                    st_val = "P/A"
                                    p_count -= 0.5 # adjusted to half day

                        # ---------------------------------------------------------
                        # OVERTIME (No OT up to 10 hrs; if > 10.0 hrs, OT is wh - 9.0)
                        # ---------------------------------------------------------
                        if is_ot_applicable:
                            if round(wh, 1) > 10.0:
                                ot_h = round(wh - 9.0, 1)
                                ot_val = str(ot_h)
                                tot_ot_hours += ot_h
                            else:
                                ot_val = ""

                        # ---------------------------------------------------------
                        # CPL HOURS (Items 6 & 10)
                        # ---------------------------------------------------------
                        if not is_ot_applicable:
                            out_dt = datetime.strptime(f"{d_str} {out_val}", "%Y-%m-%d %H:%M")
                            shift_end = datetime.strptime(f"{d_str} {shift_end_str}", "%Y-%m-%d %H:%M")
                            if out_dt > shift_end:
                                extra_secs = (out_dt - shift_end).total_seconds()
                                extra_mins = extra_secs / 60.0
                                if extra_mins >= 115.0:
                                    cpl_hrs_int = 2 if extra_mins < 150.0 else int(round(extra_secs / 3600.0))
                                    cpl_hrs_val = str(cpl_hrs_int)
                                    tot_cpl_hours += cpl_hrs_int
                                else:
                                    cpl_hrs_val = ""

            # Populate cells
            row_in[d_str] = in_val
            row_out[d_str] = out_val
            row_status[d_str] = st_val
            row_thrs[d_str] = thrs_val
            row_late[d_str] = late_val
            row_gp[d_str] = gp_val
            row_ot[d_str] = ot_val
            row_cpl_hrs[d_str] = cpl_hrs_val
            row_cpl[d_str] = cpl_val

        # Populate Totals for each metric row
        row_in["total_value"] = str(round(p_count, 1))
        row_out["total_value"] = ""
        row_status["total_value"] = ""
        row_thrs["total_value"] = str(round(tot_work_hours, 1)) if tot_work_hours > 0 else ""
        row_late["total_value"] = str(tot_late_count) if tot_late_count > 0 else ""
        row_gp["total_value"] = str(tot_gp_count) if tot_gp_count > 0 else ""
        row_ot["total_value"] = str(round(tot_ot_hours, 1)) if is_ot_applicable and tot_ot_hours > 0 else ""
        row_cpl_hrs["total_value"] = str(int(round(tot_cpl_hours))) if not is_ot_applicable and tot_cpl_hours > 0 else ""
        row_cpl["total_value"] = str(round(tot_sunday_cpl, 1)) if tot_sunday_cpl > 0 else ""

        # G. Total strictly excludes CPL/CO earned until applied (as per rule: do not add CPL value in G. Total)
        g_total = p_count + wo_count + h_count + cl_count + sl_count + el_count + coff_count

        # Populate additional summary columns on row_in (primary employee row)
        row_in["total_wo"] = wo_count
        row_in["total_h"] = h_count
        row_in["total_cl"] = cl_count
        row_in["total_sl"] = sl_count
        row_in["total_el"] = el_count
        row_in["total_coff"] = coff_count
        row_in["g_total"] = g_total
        row_in["total_ot"] = round(tot_ot_hours, 1) if is_ot_applicable else 0.0
        row_in["attendance_bonus"] = 2000.0 if (p_count > 0 and absent_count == 0) else 0.0

        # Leave other metric rows empty for summary columns to maintain clean layout
        for r in [row_out, row_status, row_thrs, row_late, row_gp, row_ot, row_cpl_hrs, row_cpl]:
            r["total_wo"] = ""
            r["total_h"] = ""
            r["total_cl"] = ""
            r["total_sl"] = ""
            r["total_el"] = ""
            r["total_coff"] = ""
            r["g_total"] = ""
            r["total_ot"] = ""
            r["attendance_bonus"] = ""

        data.extend([
            row_in, row_out, row_status, row_thrs, 
            row_late, row_gp, row_ot, row_cpl_hrs, row_cpl
        ])

    return columns, data
