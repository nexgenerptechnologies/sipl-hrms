frappe.query_reports["Attendance Performance Summary"] = {
    "filters": [
        {
            "fieldname": "from_date",
            "label": __("From Date"),
            "fieldtype": "Date",
            "default": frappe.datetime.month_start(),
            "reqd": 1
        },
        {
            "fieldname": "to_date",
            "label": __("To Date"),
            "fieldtype": "Date",
            "default": frappe.datetime.get_today(),
            "reqd": 1
        },
        {
            "fieldname": "company",
            "label": __("Company"),
            "fieldtype": "Link",
            "options": "Company",
            "default": frappe.defaults.get_user_default("Company") || "SIMPLE INTEGRAL PVT. LTD."
        },
        {
            "fieldname": "department",
            "label": __("Department"),
            "fieldtype": "Link",
            "options": "Department"
        },
        {
            "fieldname": "employee",
            "label": __("Employee"),
            "fieldtype": "Link",
            "options": "Employee"
        }
    ],
    "onload": function(report) {
        const is_privileged = frappe.user_roles.includes("HR Manager") ||
                              frappe.user_roles.includes("Director") ||
                              frappe.user_roles.includes("System Manager");
        if (!is_privileged) {
            const dept_filter = report.get_filter("department");
            if (dept_filter) {
                dept_filter.toggle(false);
            }
            frappe.db.get_value("Employee", { user_id: frappe.session.user, status: "Active" }, "name", function(r) {
                if (r && r.name) {
                    const emp_filter = report.get_filter("employee");
                    if (emp_filter) {
                        emp_filter.set_value(r.name);
                        emp_filter.df.read_only = 1;
                        emp_filter.refresh();
                    }
                    report.refresh();
                }
            });
        }
    },
    "formatter": function(value, row, column, data, default_formatter) {
        value = default_formatter(value, row, column, data);
        if (!data) return value;

        if (data.metric === "in" || data.metric === "out") {
            const meta = data._meta && data._meta[column.fieldname];
            if (meta && value) {
                const is_web = (meta.src === "W");
                const addr = meta.addr || "";
                const dist_txt = (meta.dist_km !== null && meta.dist_km !== undefined) ? `${meta.dist_km} km from Office` : "Outside Company";
                const has_coords = (meta.lat && meta.lon);
                const maps_url = has_coords ? `https://www.google.com/maps?q=${meta.lat},${meta.lon}` : "";
                const pin = meta.outside
                    ? (maps_url
                        ? ` <a href="${maps_url}" target="_blank" title="${dist_txt} | Click for Google Maps: ${frappe.utils.escape_html(addr)}" style="text-decoration:none;">📍</a>`
                        : ` <span title="${dist_txt}">📍</span>`)
                    : "";
                const badge = is_web ? ' <sup style="font-size:9px; color:#7b1fa2; font-weight:bold;">W</sup>' : "";
                const color_style = is_web ? "color: #7b1fa2; font-weight: 600;" : "";
                const title_attr = addr ? `${is_web ? "Web Punch" : "Biometric"} | ${meta.outside ? dist_txt + " | " : ""}${frappe.utils.escape_html(addr)}` : (is_web ? "Web Punch" : "Biometric");
                value = `<span style="${color_style}" title="${title_attr}">${value}${badge}</span>${pin}`;
            }
        } else if (data.metric === "Status") {
            if (value === "P") {
                value = `<span style="color: #2e7d32; font-weight: bold;">P</span>`;
            } else if (value === "PWO") {
                value = `<span style="color: #6a1b9a; font-weight: bold;">PWO</span>`;
            } else if (value === "PHD") {
                value = `<span style="color: #00695c; font-weight: bold;">PHD</span>`;
            } else if (value === "A") {
                value = `<span style="color: #c62828; font-weight: bold;">A</span>`;
            } else if (value === "A/P" || value === "P/A") {
                value = `<span style="color: #ef6c00; font-weight: bold;">${value}</span>`;
            } else if (value === "W/O") {
                value = `<span style="color: #1565c0; font-weight: bold;">W/O</span>`;
            } else if (value === "H/D") {
                value = `<span style="color: #00838f; font-weight: bold;">H/D</span>`;
            } else if (["CL", "SL", "EL", "CO", "LWP", "LWP(H)", "L", "C", "S", "E", "O", "C/A", "S/A", "E/A", "O/A", "LWP(H)/A"].includes(value) || /^(CL|SL|EL|CO|LWP)\/(P|A)$/.test(value) || /^(P|A)\/(CL|SL|EL|CO|LWP)$/.test(value)) {
                value = `<span style="color: #d84315; font-weight: 600;">${value}</span>`;
            }
        } else if (data.metric === "Late Coming" || data.metric === "Gate Pass") {
            if (value === "1") {
                value = `<span style="color: #e65100; font-weight: bold;">1</span>`;
            }
        } else if (data.metric === "CPL") {
            if (value === "1" || value === "1.0") {
                value = `<span style="color: #4a148c; font-weight: bold;">1</span>`;
            } else if (value === "0.5") {
                value = `<span style="color: #7b1fa2; font-weight: bold;">0.5</span>`;
            }
        } else if (data.metric === "OT Hours" && value && value !== "0.0") {
            value = `<span style="color: #0277bd; font-weight: 600;">${value}</span>`;
        } else if (data.metric === "CPL Hours" && value && value !== "0") {
            value = `<span style="color: #2e7d32; font-weight: 600;">${value}</span>`;
        }

        return value;
    }
};
