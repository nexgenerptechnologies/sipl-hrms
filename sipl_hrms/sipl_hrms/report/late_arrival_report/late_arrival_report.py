import frappe
from frappe.utils import getdate, time_diff_in_seconds
from sipl_hrms.utils import get_all_shift_details

def execute(filters=None):
    if not filters:
        filters = {}

    from_date = getdate(filters.get("from_date"))
    to_date = getdate(filters.get("to_date"))
    company = filters.get("company") or "SIMPLE INTEGRAL PVT. LTD."

    columns = [
        {"label": "Date", "fieldname": "attendance_date", "fieldtype": "Date", "width": 100},
        {"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 115},
        {"label": "Employee Number", "fieldname": "employee_number", "fieldtype": "Data", "width": 120},
        {"label": "Employee Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 150},
        {"label": "Department", "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 120},
        {"label": "Shift Start", "fieldname": "shift_start", "fieldtype": "Data", "width": 85},
        {"label": "Actual In Time", "fieldname": "actual_in_time", "fieldtype": "Data", "width": 115},
        {"label": "HR Edited In Time", "fieldname": "edited_in_time", "fieldtype": "Data", "width": 125},
        {"label": "Actual Late (Mins)", "fieldname": "actual_late_mins", "fieldtype": "Int", "width": 120},
        {"label": "Punch Source", "fieldname": "in_source", "fieldtype": "Data", "width": 105},
        {"label": "Attendance Status", "fieldname": "status", "fieldtype": "Data", "width": 120}
    ]

    emp_filters = {"status": "Active"}
    if company: emp_filters["company"] = company
    if filters.get("department"): emp_filters["department"] = filters.get("department")
    if filters.get("employee"): emp_filters["name"] = filters.get("employee")

    employees = frappe.get_all(
        "Employee",
        filters=emp_filters,
        fields=["name", "employee_number", "employee_name", "department", "default_shift"]
    )
    if not employees:
        return columns, []

    emp_map = {e.name: e for e in employees}
    emp_ids = list(emp_map.keys())

    # Fetch Attendances
    atts = frappe.get_all(
        "Attendance",
        filters={
            "employee": ["in", emp_ids],
            "attendance_date": ["between", [from_date, to_date]],
            "docstatus": ["!=", 2]
        },
        fields=["employee", "attendance_date", "in_time", "custom_actual_in_time", "custom_in_source", "status", "shift"],
        order_by="attendance_date desc, employee asc"
    )

    # Also fetch raw Employee Checkins so even if custom_actual_in_time wasn't set, we always get the true raw arrival
    checkins = frappe.get_all(
        "Employee Checkin",
        filters={
            "employee": ["in", emp_ids],
            "time": ["between", [f"{from_date} 00:00:00", f"{to_date} 23:59:59"]],
            "docstatus": ["<", 2]
        },
        fields=["employee", "time", "device_id", "owner"],
        order_by="time asc"
    )
    raw_in_map = {}
    for ck in checkins:
        key = (ck.employee, str(ck.time)[:10])
        if key not in raw_in_map:
            raw_in_map[key] = {
                "time": ck.time,
                "source": "Biometric" if (ck.device_id or ck.owner == "Guest") else "Web"
            }

    shift_map = get_all_shift_details()
    data = []

    for a in atts:
        d_str = str(a.attendance_date)
        emp = emp_map.get(a.employee)
        if not emp:
            continue

        shift_name = a.shift or emp.get("default_shift") or "General"
        shift_info = shift_map.get(shift_name) or shift_map.get("General") or {"start_time": "09:30", "late_cutoff": "09:35"}
        shift_start_str = shift_info["start_time"]
        late_cutoff_str = shift_info.get("late_cutoff") or "09:35"

        raw_ck = raw_in_map.get((a.employee, d_str))
        actual_in_dt = a.get("custom_actual_in_time") or (raw_ck["time"] if raw_ck else None) or a.in_time
        if not actual_in_dt:
            continue

        actual_hhmm = str(actual_in_dt)[11:16]
        if actual_hhmm <= late_cutoff_str:
            continue

        diff_secs = time_diff_in_seconds(f"{d_str} {actual_hhmm}:00", f"{d_str} {shift_start_str}:00")
        late_mins = int(diff_secs // 60)
        if late_mins <= 0:
            continue

        edited_str = ""
        if a.in_time and str(a.in_time)[:16] != str(actual_in_dt)[:16]:
            edited_str = str(a.in_time)[11:19]

        in_source = a.get("custom_in_source") or (raw_ck["source"] if raw_ck else "")

        data.append({
            "attendance_date": a.attendance_date,
            "employee": a.employee,
            "employee_number": emp.employee_number or "",
            "employee_name": emp.employee_name,
            "department": emp.department or "",
            "shift_start": shift_start_str,
            "actual_in_time": str(actual_in_dt)[11:19],
            "edited_in_time": edited_str or "-",
            "actual_late_mins": late_mins,
            "in_source": in_source,
            "status": a.status
        })

    return columns, data
