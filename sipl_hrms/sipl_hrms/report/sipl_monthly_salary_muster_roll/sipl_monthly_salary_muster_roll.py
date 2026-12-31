# Copyright (c) 2026, Nexgen ERP Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import getdate, add_days, flt, cint
import calendar
import re
from sipl_hrms.utils import get_all_shift_details

def execute(filters=None):
    if not filters:
        filters = {}

    month = cint(filters.get("month") or (getdate().month))
    year = cint(filters.get("year") or (getdate().year))
    company = filters.get("company") or frappe.defaults.get_user_default("Company") or "SIMPLE INTEGRAL PVT. LTD."

    total_days = calendar.monthrange(year, month)[1]
    from_date = f"{year}-{month:02d}-01"
    to_date = f"{year}-{month:02d}-{total_days:02d}"

    columns = get_columns()
    data = []

    # 1. Fetch active employees
    emp_filters = {"status": "Active"}
    if company: emp_filters["company"] = company
    if filters.get("department"): emp_filters["department"] = filters.get("department")
    if filters.get("employee"): emp_filters["name"] = filters.get("employee")

    employees = frappe.get_all(
        "Employee",
        filters=emp_filters,
        fields=[
            "name", "employee_number", "employee_name", "custom_fathers_name",
            "date_of_joining", "date_of_birth", "cell_number", "pan_number",
            "custom_uan_number", "custom_esi_number", "bank_ac_no", "ifsc_code",
            "department", "designation", "custom_overtime_applicable", "default_shift", "date_of_joining", "relieving_date"
        ]
    )

    def natural_sort_key(emp):
        emp_num = emp.get("employee_number") or ""
        digits = re.findall(r'\d+', emp_num)
        num_part = int(digits[0]) if digits else 999999
        return (num_part, emp_num, emp.get("name") or "")

    employees.sort(key=natural_sort_key)
    emp_ids = [e.name for e in employees]

    # 2. Fetch Salary Structure Assignments active for this period
    ssa_records = frappe.get_all(
        "Salary Structure Assignment",
        filters={
            "employee": ["in", emp_ids],
            "docstatus": 1,
            "from_date": ["<=", to_date]
        },
        fields=[
            "employee", "from_date", "base", "custom_hra", "custom_misc_allowance",
            "custom_special_allowance", "custom_meal_allowance", "custom_conveyance_allowance",
            "custom_medical_allowance", "custom_bonus", "custom_medical_insurance",
            "custom_pf_applicable", "custom_esi_applicable", "custom_lwf_applicable"
        ],
        order_by="from_date desc"
    )

    # Pick the latest assignment per employee
    ssa_map = {}
    for ssa in ssa_records:
        if ssa.employee not in ssa_map:
            ssa_map[ssa.employee] = ssa

    # 2b. Fetch Additional Salary deductions (Salary Advance, Mediclaim, TDS) for the month
    add_sal_records = frappe.get_all(
        "Additional Salary",
        filters={
            "employee": ["in", emp_ids],
            "docstatus": 1,
            "payroll_date": ["between", [from_date, to_date]],
            "type": "Deduction"
        },
        fields=["employee", "salary_component", "amount"]
    )
    add_ded_map = {}
    for ad in add_sal_records:
        comp = (ad.salary_component or "").upper()
        entry = add_ded_map.setdefault(ad.employee, {"advance": 0.0, "tds": 0.0, "med_ins": 0.0})
        if "ADVANCE" in comp:
            entry["advance"] += flt(ad.amount)
        elif "TDS" in comp or "TAX" in comp:
            entry["tds"] += flt(ad.amount)
        elif "MEDICLAIM" in comp or "MEDICAL INSURANCE" in comp:
            entry["med_ins"] += flt(ad.amount)

    # 3. Fetch attendance, approved leaves, shifts, and holidays (aligned with Attendance Performance Summary)
    today_d = getdate()
    if year == today_d.year and month == today_d.month:
        eval_end_date = today_d
    elif (year < today_d.year) or (year == today_d.year and month < today_d.month):
        eval_end_date = getdate(to_date)
    else:
        eval_end_date = None

    buf_from = add_days(from_date, -15)
    buf_to = add_days(to_date, 15)

    att_records = frappe.get_all(
        "Attendance",
        filters={
            "employee": ["in", emp_ids],
            "attendance_date": ["between", [buf_from, buf_to]],
            "docstatus": ["!=", 2]
        },
        fields=["employee", "attendance_date", "status", "leave_type", "working_hours", "in_time", "out_time", "shift"]
    )

    att_map = {(a.employee, str(a.attendance_date)): a for a in att_records}

    leave_applications = frappe.get_all(
        "Leave Application",
        filters={
            "employee": ["in", emp_ids],
            "docstatus": 1,
            "status": "Approved",
            "to_date": [">=", buf_from],
            "from_date": ["<=", buf_to]
        },
        fields=["employee", "leave_type", "from_date", "to_date", "half_day", "half_day_date"]
    )
    leave_app_map = {}
    for la in leave_applications:
        cur_d = getdate(la.from_date)
        end_d = getdate(la.to_date)
        while cur_d <= end_d:
            leave_app_map[(la.employee, str(cur_d))] = la
            cur_d = add_days(cur_d, 1)

    shift_map = get_all_shift_details()

    holiday_list = frappe.db.get_value("Company", company, "default_holiday_list") or "Holiday List 2026"
    holidays = frappe.get_all("Holiday", filters={
        "parent": holiday_list,
        "holiday_date": ["between", [buf_from, buf_to]]
    }, fields=["holiday_date", "weekly_off"])
    
    holiday_map = {str(h.holiday_date): ("W/O" if h.weekly_off else "H/D") for h in holidays}
    scan_c = getdate(buf_from)
    end_c = getdate(buf_to)
    while scan_c <= end_c:
        if scan_c.weekday() == 6:
            holiday_map[str(scan_c)] = "W/O"
        scan_c = getdate(add_days(scan_c, 1))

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
            st = rec.status
            if rec.in_time and rec.out_time and 0.0 < wh < 4.0:
                return False
            if st in ["Present", "Half Day"]:
                return True
            if rec.in_time and not rec.out_time:
                return True
        return False

    s_no = 1
    for emp in employees:
        ssa = ssa_map.get(emp.name)
        if not ssa:
            continue

        # Calculate attendance counts (identical to Attendance Performance Summary)
        p_count = 0.0
        wo_count = 0
        h_count = 0
        cl_count = 0.0
        sl_count = 0.0
        el_count = 0.0
        coff_count = 0.0
        absent_count = 0
        gate_pass_used = 0
        late_grace_used = 0

        doj = getdate(emp.date_of_joining) if emp.get("date_of_joining") else None
        dor = getdate(emp.relieving_date) if emp.get("relieving_date") else None

        for d in range(1, total_days + 1):
            d_obj = getdate(f"{year}-{month:02d}-{d:02d}")
            if not eval_end_date or d_obj > eval_end_date:
                continue
            if (doj and d_obj < doj) or (dor and d_obj > dor):
                continue
            d_str = str(d_obj)
            rec = att_map.get((emp.name, d_str))
            la_rec = leave_app_map.get((emp.name, d_str))
            h_code = holiday_map.get(d_str)
            is_sun = (d_obj.weekday() == 6)

            shift_name = rec.shift if (rec and rec.shift) else (emp.get("default_shift") or "General")
            shift_info = shift_map.get(shift_name) or shift_map.get("General") or {
                "start_time": "09:30", "end_time": "18:30", "grace_cutoff": "10:00", "gp_max_cutoff": "11:30"
            }
            shift_start_str = shift_info["start_time"]
            late_cutoff_str = shift_info.get("late_cutoff") or "09:35"
            shift_end_str = shift_info["end_time"]
            grace_cutoff = shift_info["grace_cutoff"]
            gp_max_cutoff = shift_info["gp_max_cutoff"]

            has_in = bool(rec and rec.in_time)
            has_out = bool(rec and rec.out_time)
            in_val = str(rec.in_time)[11:16] if has_in else ""
            out_val = str(rec.out_time)[11:16] if has_out else ""

            leave_type_str = ""
            is_half_day_leave = False
            if rec and rec.leave_type:
                leave_type_str = (rec.leave_type or "").upper()
                is_half_day_leave = (rec.status == "Half Day")
            elif la_rec:
                leave_type_str = (la_rec.leave_type or "").upper()
                is_half_day_leave = bool(la_rec.half_day and (not la_rec.half_day_date or getdate(la_rec.half_day_date) == d_obj))

            if leave_type_str:
                if "CASUAL" in leave_type_str or "CL" in leave_type_str:
                    cl_count += (0.5 if is_half_day_leave else 1.0)
                elif "SICK" in leave_type_str or "SL" in leave_type_str:
                    sl_count += (0.5 if is_half_day_leave else 1.0)
                elif "EARNED" in leave_type_str or "PRIVILEGE" in leave_type_str or "EL" in leave_type_str:
                    el_count += (0.5 if is_half_day_leave else 1.0)
                elif "COMPENSATORY" in leave_type_str or "CO" in leave_type_str or "C-OFF" in leave_type_str or "CPL" in leave_type_str:
                    coff_count += (0.5 if is_half_day_leave else 1.0)
                elif "WITHOUT PAY" in leave_type_str or "LWP" in leave_type_str:
                    pass
                else:
                    cl_count += (0.5 if is_half_day_leave else 1.0)

                if is_half_day_leave and has_in and has_out and float(rec.working_hours or 0.0) >= 3.5:
                    p_count += 0.5
            elif has_in != has_out:
                if is_sun or h_code == "W/O": wo_count += 1
                elif h_code == "H/D": h_count += 1
                else: absent_count += 1
            elif not has_in and not has_out:
                if is_sun or h_code == "W/O":
                    prev_w, next_w = find_working_days_around(d_obj)
                    if is_emp_qualified(emp.name, prev_w) or is_emp_qualified(emp.name, next_w):
                        wo_count += 1
                    else:
                        absent_count += 1
                elif h_code == "H/D":
                    prev_w, next_w = find_working_days_around(d_obj)
                    if is_emp_qualified(emp.name, prev_w) or is_emp_qualified(emp.name, next_w):
                        h_count += 1
                    else:
                        absent_count += 1
                else:
                    absent_count += 1
            else:
                wh = float(rec.working_hours or 0.0)
                if is_sun or h_code == "W/O":
                    wo_count += 1
                elif h_code == "H/D":
                    h_count += 1
                elif wh < 4.0 and wh > 0:
                    absent_count += 1
                else:
                    day_p = 1.0
                    gp_used_today = 0
                    if in_val > late_cutoff_str:
                        if in_val <= grace_cutoff:
                            late_grace_used += 1
                            day_p = 1.0 if late_grace_used <= 2 else 0.5
                        elif in_val <= gp_max_cutoff:
                            if gate_pass_used < 2:
                                gate_pass_used += 1
                                gp_used_today = 1
                                day_p = 1.0
                            else:
                                day_p = 0.5
                        else:
                            day_p = 0.5

                    if out_val and out_val < shift_end_str and wh < 8.5 and day_p == 1.0:
                        if wh < 7.0:
                            day_p = 0.5
                        elif gp_used_today:
                            pass
                        elif gate_pass_used < 2:
                            gate_pass_used += 1
                            gp_used_today = 1
                        else:
                            day_p = 0.5

                    p_count += day_p

        payable_days = p_count + wo_count + h_count + cl_count + sl_count + el_count + coff_count
        if payable_days > total_days:
            payable_days = float(total_days)

        ratio = payable_days / float(total_days) if total_days else 0.0

        # Monthly Rates (Fixed)
        rate_basic = flt(ssa.base)
        rate_hra = flt(ssa.custom_hra)
        rate_misc = flt(ssa.custom_misc_allowance)
        rate_spl = flt(ssa.custom_special_allowance)
        rate_meal = flt(ssa.custom_meal_allowance)
        rate_ca = flt(ssa.custom_conveyance_allowance)
        rate_medical = flt(ssa.custom_medical_allowance)
        rate_bonus = flt(ssa.custom_bonus)
        rate_total = rate_basic + rate_hra + rate_misc + rate_spl + rate_meal + rate_ca + rate_medical + rate_bonus

        # Earned Salary
        earned_basic = round(rate_basic * ratio, 2)
        earned_hra = round(rate_hra * ratio, 2)
        earned_misc = round(rate_misc * ratio, 2)
        earned_spl = round(rate_spl * ratio, 2)
        earned_meal = round(rate_meal * ratio, 2)
        earned_ca = round(rate_ca * ratio, 2)
        earned_medical = round(rate_medical * ratio, 2)
        earned_bonus = round(rate_bonus * ratio, 2)
        earned_total = earned_basic + earned_hra + earned_misc + earned_spl + earned_meal + earned_ca + earned_medical + earned_bonus

        # Statutory Deductions
        # 1. PF (Employee 12%, Employer 12% + 1% Admin/EDLI; Basic capped at ₹25,000)
        is_pf = bool(ssa.custom_pf_applicable)
        if is_pf and earned_basic > 0:
            pf_base = min(earned_basic, 25000.0)
            ee_pf = round(pf_base * 0.12, 2)
            er_pf = ee_pf
            er_epf_admin = round(pf_base * 0.01, 2)
        else:
            ee_pf = 0.0
            er_pf = 0.0
            er_epf_admin = 0.0

        # 2. ESIC (EE = 0.75%, ER = 3.25% when ESI Applicable is checked)
        is_esi = bool(ssa.custom_esi_applicable)
        for_esic = 0.0
        ee_esi = 0.0
        er_esi = 0.0
        if is_esi and earned_total > 0:
            for_esic = earned_basic
            ee_esi = round(for_esic * 0.0075, 2)
            er_esi = round(for_esic * 0.0325, 0)

        # 3. Medical Insurance, TDS & Salary Advance
        emp_add = add_ded_map.get(emp.name, {})
        med_ins = flt(ssa.custom_medical_insurance) + flt(emp_add.get("med_ins"))

        # 4. LWF (Earned Gross * 0.2%, capped at ₹35; Employer = 2x Employee capped at ₹70)
        is_lwf = bool(ssa.custom_lwf_applicable)
        if is_lwf and earned_total > 0:
            ee_lwf = round(min(earned_total * 0.002, 35.0), 2)
            er_lwf = round(ee_lwf * 2.0, 2)
        else:
            ee_lwf = 0.0
            er_lwf = 0.0

        tds = flt(emp_add.get("tds"))
        advance = flt(emp_add.get("advance"))

        total_deductions = ee_pf + ee_esi + med_ins + ee_lwf + tds + advance
        net_pay = round(earned_total - total_deductions, 2)

        bill_amt = round(earned_total + er_pf + er_epf_admin + er_esi + er_lwf, 2)

        data.append({
            "s_no": s_no,
            "employee": emp.name,
            "employee_number": emp.employee_number or "",
            "employee_name": emp.employee_name,
            "father_name": emp.custom_fathers_name or "",
            "date_of_joining": emp.date_of_joining,
            "date_of_birth": emp.date_of_birth,
            "pan": emp.pan_number or "",
            "uan": emp.custom_uan_number or "",
            "esic": emp.custom_esi_number or ("N/A" if not is_esi else ""),
            "bank_acc": emp.bank_ac_no or "",
            "ifsc": emp.ifsc_code or "",
            "department": emp.department or "",
            "designation": emp.designation or "",
            
            # Attendance
            "total_p": p_count,
            "total_wo": wo_count,
            "total_h": h_count,
            "total_cl": cl_count,
            "total_sl": sl_count,
            "total_el": el_count,
            "total_coff": coff_count,
            "payable_days": payable_days,

            # Rate
            "rate_basic": rate_basic,
            "rate_hra": rate_hra,
            "rate_misc": rate_misc,
            "rate_spl": rate_spl,
            "rate_meal": rate_meal,
            "rate_ca": rate_ca,
            "rate_medical": rate_medical,
            "rate_bonus": rate_bonus,
            "rate_total": rate_total,

            # Earned
            "earned_basic": earned_basic,
            "earned_hra": earned_hra,
            "earned_misc": earned_misc,
            "earned_spl": earned_spl,
            "earned_meal": earned_meal,
            "earned_ca": earned_ca,
            "earned_medical": earned_medical,
            "earned_bonus": earned_bonus,
            "earned_total": earned_total,

            # Employer
            "for_esic": for_esic,
            "er_pf": er_pf,
            "er_epf_admin": er_epf_admin,
            "er_esi": er_esi,
            "er_lwf": er_lwf,
            "bill_amt": bill_amt,

            # Deductions
            "ee_pf": ee_pf,
            "ee_esi": ee_esi,
            "med_ins": med_ins,
            "ee_lwf": ee_lwf,
            "tds": tds,
            "advance": advance,
            "total_deductions": total_deductions,

            # Net
            "net_pay": net_pay
        })
        s_no += 1

    return columns, data

def get_columns():
    return [
        {"label": _("S.No"), "fieldname": "s_no", "fieldtype": "Int", "width": 45},
        {"label": _("E.Code"), "fieldname": "employee_number", "fieldtype": "Data", "width": 85},
        {"label": _("Emp Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 140},
        {"label": _("Father's Name"), "fieldname": "father_name", "fieldtype": "Data", "width": 130},
        {"label": _("DOJ"), "fieldname": "date_of_joining", "fieldtype": "Date", "width": 85},
        {"label": _("DOB"), "fieldname": "date_of_birth", "fieldtype": "Date", "width": 85},
        {"label": _("PAN"), "fieldname": "pan", "fieldtype": "Data", "width": 95},
        {"label": _("UAN"), "fieldname": "uan", "fieldtype": "Data", "width": 110},
        {"label": _("ESIC"), "fieldname": "esic", "fieldtype": "Data", "width": 105},
        {"label": _("Acc. No."), "fieldname": "bank_acc", "fieldtype": "Data", "width": 130},
        {"label": _("IFSC"), "fieldname": "ifsc", "fieldtype": "Data", "width": 110},
        {"label": _("Dept"), "fieldname": "department", "fieldtype": "Data", "width": 95},
        {"label": _("Designation"), "fieldname": "designation", "fieldtype": "Data", "width": 115},

        # Attendance Summary
        {"label": _("P"), "fieldname": "total_p", "fieldtype": "Float", "width": 45},
        {"label": _("WO"), "fieldname": "total_wo", "fieldtype": "Int", "width": 45},
        {"label": _("H"), "fieldname": "total_h", "fieldtype": "Int", "width": 45},
        {"label": _("CL"), "fieldname": "total_cl", "fieldtype": "Float", "width": 45},
        {"label": _("SL"), "fieldname": "total_sl", "fieldtype": "Float", "width": 45},
        {"label": _("EL"), "fieldname": "total_el", "fieldtype": "Float", "width": 45},
        {"label": _("C/OFF"), "fieldname": "total_coff", "fieldtype": "Float", "width": 55},
        {"label": _("G Total"), "fieldname": "payable_days", "fieldtype": "Float", "width": 65},

        # Monthly Rates (Fixed)
        {"label": _("Rate Basic"), "fieldname": "rate_basic", "fieldtype": "Currency", "width": 85},
        {"label": _("Rate HRA"), "fieldname": "rate_hra", "fieldtype": "Currency", "width": 80},
        {"label": _("Rate Misc"), "fieldname": "rate_misc", "fieldtype": "Currency", "width": 80},
        {"label": _("Rate Spl"), "fieldname": "rate_spl", "fieldtype": "Currency", "width": 80},
        {"label": _("Rate Meal"), "fieldname": "rate_meal", "fieldtype": "Currency", "width": 80},
        {"label": _("Rate CA"), "fieldname": "rate_ca", "fieldtype": "Currency", "width": 75},
        {"label": _("Rate Med"), "fieldname": "rate_medical", "fieldtype": "Currency", "width": 75},
        {"label": _("Rate Bonus"), "fieldname": "rate_bonus", "fieldtype": "Currency", "width": 80},
        {"label": _("Total Rate"), "fieldname": "rate_total", "fieldtype": "Currency", "width": 95},

        # Earned Salary
        {"label": _("Earned Basic"), "fieldname": "earned_basic", "fieldtype": "Currency", "width": 90},
        {"label": _("Earned HRA"), "fieldname": "earned_hra", "fieldtype": "Currency", "width": 85},
        {"label": _("Earned Misc"), "fieldname": "earned_misc", "fieldtype": "Currency", "width": 85},
        {"label": _("Earned Spl"), "fieldname": "earned_spl", "fieldtype": "Currency", "width": 85},
        {"label": _("Earned Meal"), "fieldname": "earned_meal", "fieldtype": "Currency", "width": 85},
        {"label": _("Earned CA"), "fieldname": "earned_ca", "fieldtype": "Currency", "width": 80},
        {"label": _("Earned Med"), "fieldname": "earned_medical", "fieldtype": "Currency", "width": 80},
        {"label": _("Earned Bonus"), "fieldname": "earned_bonus", "fieldtype": "Currency", "width": 85},
        {"label": _("Earned Total"), "fieldname": "earned_total", "fieldtype": "Currency", "width": 105},

        # Employer Contributions
        {"label": _("For ESIC"), "fieldname": "for_esic", "fieldtype": "Currency", "width": 85},
        {"label": _("ER PF 13%"), "fieldname": "er_pf", "fieldtype": "Currency", "width": 85},
        {"label": _("1% EPF Admin"), "fieldname": "er_epf_admin", "fieldtype": "Currency", "width": 85},
        {"label": _("ER ESI 3.25%"), "fieldname": "er_esi", "fieldtype": "Currency", "width": 90},
        {"label": _("ER LWF"), "fieldname": "er_lwf", "fieldtype": "Currency", "width": 65},
        {"label": _("Bill Amt"), "fieldname": "bill_amt", "fieldtype": "Currency", "width": 105},

        # Employee Deductions
        {"label": _("EE PF 12%"), "fieldname": "ee_pf", "fieldtype": "Currency", "width": 85},
        {"label": _("EE ESI 0.75%"), "fieldname": "ee_esi", "fieldtype": "Currency", "width": 85},
        {"label": _("Medical Ins"), "fieldname": "med_ins", "fieldtype": "Currency", "width": 85},
        {"label": _("EE LWF"), "fieldname": "ee_lwf", "fieldtype": "Currency", "width": 65},
        {"label": _("TDS"), "fieldname": "tds", "fieldtype": "Currency", "width": 65},
        {"label": _("Advance"), "fieldname": "advance", "fieldtype": "Currency", "width": 75},
        {"label": _("Total Deduct"), "fieldname": "total_deductions", "fieldtype": "Currency", "width": 95},

        # Net Payment
        {"label": _("Net Payment"), "fieldname": "net_pay", "fieldtype": "Currency", "width": 115}
    ]
