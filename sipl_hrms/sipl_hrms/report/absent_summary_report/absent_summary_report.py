import frappe
from frappe.utils import getdate, add_days, formatdate
import re
from sipl_hrms.utils import get_all_shift_details

def execute(filters=None):
    if not filters:
        filters = {}

    from_date = getdate(filters.get("from_date"))
    to_date = getdate(filters.get("to_date"))
    company = filters.get("company") or "SIMPLE INTEGRAL PVT. LTD."
    today_d = getdate()
    if to_date > today_d:
        to_date = today_d

    columns = [
        {"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 120},
        {"label": "Employee Number", "fieldname": "employee_number", "fieldtype": "Data", "width": 130},
        {"label": "Employee Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 160},
        {"label": "Department", "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 130},
        {"label": "Absent Days", "fieldname": "absent_days", "fieldtype": "Int", "width": 100},
        {"label": "Absent Dates", "fieldname": "absent_dates", "fieldtype": "Data", "width": 280},
        {"label": "Half Days (A/P or P/A)", "fieldname": "half_days", "fieldtype": "Int", "width": 150},
        {"label": "Half Day Dates", "fieldname": "half_day_dates", "fieldtype": "Data", "width": 240}
    ]

    if from_date > to_date:
        return columns, []

    emp_filters = {"status": "Active"}
    if company: emp_filters["company"] = company
    if filters.get("department"): emp_filters["department"] = filters.get("department")
    if filters.get("employee"): emp_filters["name"] = filters.get("employee")

    employees = frappe.get_all(
        "Employee",
        filters=emp_filters,
        fields=["name", "employee_number", "employee_name", "department", "default_shift", "date_of_joining", "relieving_date"]
    )
    employees.sort(key=lambda e: (int(re.findall(r'\d+', e.get("employee_number") or "")[0]) if re.findall(r'\d+', e.get("employee_number") or "") else 999999, e.get("name") or ""))

    if not employees:
        return columns, []

    emp_ids = [e.name for e in employees]
    buf_from = add_days(from_date, -15)
    buf_to = add_days(to_date, 15)

    attendances = frappe.get_all(
        "Attendance",
        filters={"employee": ["in", emp_ids], "attendance_date": ["between", [buf_from, buf_to]], "docstatus": ["!=", 2]},
        fields=["employee", "attendance_date", "status", "leave_type", "in_time", "out_time", "working_hours", "shift"]
    )
    att_map = {(a.employee, str(a.attendance_date)): a for a in attendances}

    leave_apps = frappe.get_all(
        "Leave Application",
        filters={"employee": ["in", emp_ids], "docstatus": 1, "status": "Approved", "to_date": [">=", buf_from], "from_date": ["<=", buf_to]},
        fields=["employee", "leave_type", "from_date", "to_date", "half_day", "half_day_date"]
    )
    leave_app_map = {}
    for la in leave_apps:
        cur = getdate(la.from_date)
        end = getdate(la.to_date)
        while cur <= end:
            leave_app_map[(la.employee, str(cur))] = la
            cur = add_days(cur, 1)

    holiday_list = frappe.db.get_value("Company", company, "default_holiday_list") or "Holiday List 2026"
    holidays = frappe.get_all("Holiday", filters={"parent": holiday_list, "holiday_date": ["between", [buf_from, buf_to]]}, fields=["holiday_date", "weekly_off"])
    holiday_map = {str(h.holiday_date): ("W/O" if h.weekly_off else "H/D") for h in holidays}
    scan_d = getdate(buf_from)
    while scan_d <= getdate(buf_to):
        if scan_d.weekday() == 6:
            holiday_map[str(scan_d)] = "W/O"
        scan_d = getdate(add_days(scan_d, 1))

    def find_working_days_around(target_date):
        prev_d = getdate(add_days(target_date, -1))
        while str(prev_d) in holiday_map or prev_d.weekday() == 6:
            prev_d = getdate(add_days(prev_d, -1))
        next_d = getdate(add_days(target_date, 1))
        while str(next_d) in holiday_map or next_d.weekday() == 6:
            next_d = getdate(add_days(next_d, 1))
        return str(prev_d), str(next_d)

    def is_emp_qualified(e_id, d_str):
        rec = att_map.get((e_id, d_str))
        la = leave_app_map.get((e_id, d_str))
        if la or (rec and rec.leave_type):
            return True
        if rec:
            wh = float(rec.working_hours or 0.0)
            if rec.in_time and rec.out_time and 0.0 < wh < 4.0:
                return False
            if rec.status in ["Present", "Half Day"] or (rec.in_time and not rec.out_time):
                return True
        return False

    shift_map = get_all_shift_details()
    dates = []
    cur = from_date
    while cur <= to_date:
        dates.append(cur)
        cur = add_days(cur, 1)

    data = []
    for emp in employees:
        absent_dates = []
        half_day_dates = []
        gate_pass_used = 0
        late_grace_used = 0

        doj = getdate(emp.date_of_joining) if emp.get("date_of_joining") else None
        dor = getdate(emp.relieving_date) if emp.get("relieving_date") else None

        for d in dates:
            if (doj and d < doj) or (dor and d > dor):
                continue
            d_str = str(d)
            rec = att_map.get((emp.name, d_str))
            la_rec = leave_app_map.get((emp.name, d_str))
            h_type = holiday_map.get(d_str)
            is_sunday = (d.weekday() == 6)

            shift_name = rec.shift if (rec and rec.shift) else (emp.get("default_shift") or "General")
            shift_info = shift_map.get(shift_name) or shift_map.get("General") or {
                "start_time": "09:30", "end_time": "18:30", "grace_cutoff": "10:00", "gp_max_cutoff": "11:30"
            }

            has_in = bool(rec and rec.in_time)
            has_out = bool(rec and rec.out_time)
            in_val = str(rec.in_time)[11:16] if has_in else ""
            out_val = str(rec.out_time)[11:16] if has_out else ""

            if (rec and rec.leave_type) or la_rec:
                continue
            elif has_in != has_out:
                if not is_sunday and h_type not in ("W/O", "H/D"):
                    absent_dates.append(formatdate(d, "dd-MMM"))
            elif not has_in and not has_out:
                if is_sunday or h_type == "W/O":
                    pw, nw = find_working_days_around(d)
                    if not (is_emp_qualified(emp.name, pw) or is_emp_qualified(emp.name, nw)):
                        absent_dates.append(formatdate(d, "dd-MMM"))
                elif h_type == "H/D":
                    pw, nw = find_working_days_around(d)
                    if not (is_emp_qualified(emp.name, pw) or is_emp_qualified(emp.name, nw)):
                        absent_dates.append(formatdate(d, "dd-MMM"))
                else:
                    absent_dates.append(formatdate(d, "dd-MMM"))
            else:
                wh = float(rec.working_hours or 0.0)
                if is_sunday or h_type in ("W/O", "H/D"):
                    continue
                if wh < 4.0 and wh > 0:
                    absent_dates.append(formatdate(d, "dd-MMM"))
                else:
                    is_half = False
                    gp_used_today = 0
                    if in_val > (shift_info.get("late_cutoff") or "09:35"):
                        if in_val <= shift_info["grace_cutoff"]:
                            late_grace_used += 1
                            if late_grace_used > 2:
                                is_half = True
                        elif in_val <= shift_info["gp_max_cutoff"]:
                            if gate_pass_used < 2:
                                gate_pass_used += 1
                                gp_used_today = 1
                            else:
                                is_half = True
                        else:
                            is_half = True

                    if out_val and out_val < shift_info["end_time"] and wh < 8.5 and not is_half:
                        if wh < 7.0:
                            is_half = True
                        elif not gp_used_today:
                            if gate_pass_used < 2:
                                gate_pass_used += 1
                            else:
                                is_half = True

                    if is_half:
                        half_day_dates.append(formatdate(d, "dd-MMM"))

        if absent_dates or half_day_dates:
            data.append({
                "employee": emp.name,
                "employee_number": emp.employee_number or "",
                "employee_name": emp.employee_name,
                "department": emp.department or "",
                "absent_days": len(absent_dates),
                "absent_dates": ", ".join(absent_dates),
                "half_days": len(half_day_dates),
                "half_day_dates": ", ".join(half_day_dates)
            })

    return columns, data
