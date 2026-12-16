# Copyright (c) 2026, akshayr11 and contributors
# For license information, please see license.txt

"""Locationwise Payroll Register: submitted salary slips of a month, grouped by payroll cost center
(cost centers set as department-wise - e.g. Head Office - are also grouped by department).

Each employee has
- a main row with the days of the month and the amounts paid,
- an "Original Salary Details" row with the full monthly salary from the salary structure,
- remark rows for manual additions/deductions (Additional Salary) and days deducted."""

import calendar
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, formatdate, get_last_day, getdate

from hr_custom.hr_custom.report.payroll_additions_and_deductions.payroll_additions_and_deductions import (
	get_overtime_components,
)
from hr_custom.utils import salary_slip_cost_center

# (label, fieldname)
DAY_COLUMNS = [
	("AL Days", "al_days"),
	("Rest Days", "rest_days"),
	("Wkd Days", "wkd_days"),
	("Unpd LV", "unpd_lv"),
	("Sick Days", "sick_days"),
	("EL Days", "el_days"),
	("Abs", "abs_days"),
]
EARNING_COLUMNS = [
	("Basic", "basic"),
	("HRA", "hra"),
	("Food", "food"),
	("Transport", "transport"),
	("Desert", "desert"),
	("Living", "living"),
	("Other", "other"),
	("Spl", "spl"),
	("Air Fare", "air_fare"),
]
DEDUCTION_COLUMNS = [
	("PASI", "pasi"),
	("Sec Fund", "sec_fund"),
	("House Loan", "house_loan"),
	("Adv. Salary", "adv_salary"),
	("Leave Ded", "leave_ded"),
	("Oth Ded", "oth_ded"),
]
FIELD = dict(DAY_COLUMNS + EARNING_COLUMNS + DEDUCTION_COLUMNS + [("OT", "ot")])
AMOUNT_FIELDS = [f for _l, f in EARNING_COLUMNS] + ["ot", "gross_salary"] + [f for _l, f in DEDUCTION_COLUMNS] + [
	"tot_manual_additions",
	"net_salary",
]
TOTAL_FIELDS = [f for _l, f in DAY_COLUMNS] + ["ot_hrs"] + AMOUNT_FIELDS


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.month or not cint(filters.year):
		frappe.throw(_("Please set Month and Year"))

	month = list(calendar.month_name).index(filters.month)
	filters.from_date = getdate(f"{cint(filters.year)}-{month:02d}-01")
	filters.to_date = get_last_day(filters.from_date)
	filters.currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	slips = get_salary_slips(filters)
	employees = build_employee_rows(slips, filters)
	return get_columns(), arrange(employees, filters)


def get_columns():
	columns = [
		{"fieldname": "employee", "label": _("Emp No"), "fieldtype": "Data", "width": 90},
		{"fieldname": "employee_name", "label": _("Name"), "fieldtype": "Data", "width": 230},
		{"fieldname": "designation", "label": _("Designation"), "fieldtype": "Data", "width": 140},
		{"fieldname": "department", "label": _("Dept Name"), "fieldtype": "Data", "width": 130},
	]
	columns += [{"fieldname": f, "label": _(label), "fieldtype": "Float", "precision": 1, "width": 70} for label, f in DAY_COLUMNS]

	def money(label, fieldname, width=100):
		return {"fieldname": fieldname, "label": _(label), "fieldtype": "Currency", "options": "currency", "width": width}

	columns += [money(label, f) for label, f in EARNING_COLUMNS]
	columns += [
		{"fieldname": "ot_hrs", "label": _("OT Hrs"), "fieldtype": "Float", "precision": 2, "width": 70},
		money("OT", "ot"),
		money("Gross Salary", "gross_salary", 115),
	]
	columns += [money(label, f) for label, f in DEDUCTION_COLUMNS]
	columns += [
		money("Tot Manual Additions", "tot_manual_additions", 120),
		money("Net Salary", "net_salary", 115),
		{"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]
	return columns


# ------------------------------------------------------------------------------------------------
# data


def get_salary_slips(filters):
	ss = frappe.qb.DocType("Salary Slip")
	emp = frappe.qb.DocType("Employee")
	dept = frappe.qb.DocType("Department")
	pe = frappe.qb.DocType("Payroll Entry")
	cost_center = salary_slip_cost_center(pe, emp, dept)

	query = (
		frappe.qb.from_(ss)
		.join(emp)
		.on(ss.employee == emp.name)
		.left_join(dept)
		.on(emp.department == dept.name)
		.left_join(pe)
		.on(ss.payroll_entry == pe.name)
		.select(
			ss.name,
			ss.employee,
			ss.employee_name,
			ss.start_date,
			ss.end_date,
			ss.payroll_entry,
			ss.leave_without_pay,
			ss.absent_days,
			ss.gross_pay,
			ss.net_pay,
			emp.designation.as_("emp_designation"),
			emp.department.as_("emp_department"),
			ss.designation,
			ss.department,
			cost_center.as_("cost_center"),
		)
		.where(
			(ss.docstatus == 1)
			& (ss.company == filters.company)
			& (ss.start_date >= filters.from_date)
			& (ss.start_date <= filters.to_date)
		)
		.orderby(ss.end_date)
	)
	if filters.cost_center:
		cost_centers = [filters.cost_center, *(frappe.db.get_descendants("Cost Center", filters.cost_center) or [])]
		query = query.where(cost_center.isin(cost_centers))
	if filters.department:
		query = query.where((ss.department == filters.department) | (emp.department == filters.department))
	if filters.employee:
		query = query.where(ss.employee == filters.employee)

	return query.run(as_dict=True)


def build_employee_rows(slips, filters):
	"""One entry per (cost center, employee): main row, original salary row and remarks."""
	if not slips:
		return []

	classify = get_classifier()
	details = get_salary_details([s.name for s in slips])
	loans = get_loan_repayments([s.name for s in slips])
	overtime_hours = get_overtime_hours(slips)
	days = get_days(slips, filters)
	additional_dates = get_additional_salary_dates(details)

	entries = {}
	for slip in slips:
		entry = entries.get((slip.cost_center, slip.employee))
		if not entry:
			entry = entries[(slip.cost_center, slip.employee)] = frappe._dict(
				cost_center=slip.cost_center or _("Not Set"),
				department=slip.department or slip.emp_department,
				row=new_row(
					"employee",
					filters.currency,
					employee=slip.employee,
					employee_name=slip.employee_name,
					designation=slip.designation or slip.emp_designation,
					department=slip.department or slip.emp_department,
					**days.get(slip.employee, {}),
				),
				original=None,
				remarks=[],
			)
		row = entry.row

		original = new_row("original", filters.currency, employee_name=_("Original Salary Details"))
		for d in details.get(slip.name, []):
			column = classify(d)
			row[column] += flt(d.amount)
			if d.additional_salary:
				entry.remarks.append(additional_salary_remark(d, additional_dates, slip))
				if d.parentfield == "earnings":
					row.tot_manual_additions += flt(d.amount)
			elif d.parentfield == "earnings":
				# full monthly amount of the salary structure, before unpaid days are taken off
				original[column] += flt(d.default_amount or d.amount)

		for loan in loans.get(slip.name, []):
			row[loan_column(loan)] += flt(loan.total_payment)

		row.ot_hrs += flt(overtime_hours.get(slip.name))
		row.gross_salary += flt(slip.gross_pay)
		row.net_salary += flt(slip.net_pay)
		row.unpd_lv += flt(slip.leave_without_pay)
		row.abs_days += flt(slip.absent_days)

		original.gross_salary = sum(flt(original[f]) for _l, f in EARNING_COLUMNS) + flt(original.ot)
		if original.gross_salary:
			entry.original = original  # the latest slip of the month wins
		for label, count in ((_("Attendance"), slip.absent_days), (_("Unpaid Leave"), slip.leave_without_pay)):
			if flt(count):
				entry.remarks.append(_("Ded {0} days Salary ({1})").format(f"{flt(count):g}", label))

	return list(entries.values())


def new_row(row_type, currency, **values):
	row = frappe._dict({f: 0.0 for f in TOTAL_FIELDS})
	row.update(row_type=row_type, currency=currency, **values)
	return row


def additional_salary_remark(d, additional_dates, slip):
	kind = _("addition") if d.parentfield == "earnings" else _("deduction")
	payroll_date = additional_dates.get(d.additional_salary) or slip.start_date
	return _("{0} {1} month of {2}").format(d.salary_component, kind, getdate(payroll_date).strftime("%b-%Y"))


def arrange(entries, filters):
	"""Rows grouped by cost center; department-wise cost centers also grouped by department."""
	department_wise = get_department_wise_cost_centers(filters.company)
	data, grand = [], new_row("total", filters.currency, employee_name=_("Grand Total"))

	by_cost_center = {}
	for entry in entries:
		by_cost_center.setdefault(entry.cost_center, []).append(entry)

	for cost_center in sorted(by_cost_center):
		group = by_cost_center[cost_center]
		data.append(new_header("group", cost_center, filters.currency))
		total = new_row("total", filters.currency, employee_name=_("Total - {0}").format(cost_center))

		if cost_center in department_wise:
			by_department = {}
			for entry in group:
				by_department.setdefault(entry.department or _("Not Set"), []).append(entry)
			for department in sorted(by_department):
				data.append(new_header("dept", department, filters.currency))
				dept_total = new_row("total", filters.currency, employee_name=_("Total - {0}").format(department))
				add_entries(data, by_department[department], dept_total)
				data.append(dept_total)
				add_to(total, dept_total)
		else:
			add_entries(data, group, total)

		data.append(total)
		add_to(grand, total)
		data.append({})

	if data:
		data.append(grand)
	return data


def add_entries(data, entries, total):
	for entry in sorted(entries, key=lambda e: natural_key(e.row.employee)):
		data.append(entry.row)
		if entry.original:
			data.append(entry.original)
		data += [{"row_type": "remark", "employee_name": remark} for remark in unique(entry.remarks)]
		add_to(total, entry.row)


def new_header(row_type, title, currency):
	return {"row_type": row_type, "employee_name": title, "currency": currency}


def add_to(total, row):
	for f in TOTAL_FIELDS:
		total[f] += flt(row.get(f))


def natural_key(value):
	return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", value or "")]


def unique(items):
	return list(dict.fromkeys(items))


# ------------------------------------------------------------------------------------------------
# lookups


def get_settings():
	return frappe.get_cached_doc("Payroll Report Settings")


def get_department_wise_cost_centers(company):
	settings = get_settings()
	cost_centers = [d.cost_center for d in settings.get("department_wise_cost_centers") or []]
	if not cost_centers:
		cost_centers = frappe.get_all(
			"Cost Center", filters={"company": company, "cost_center_name": ("like", "head office%")}, pluck="name"
		)
	result = set()
	for cost_center in cost_centers:
		result.add(cost_center)
		result.update(frappe.db.get_descendants("Cost Center", cost_center) or [])
	return result


def get_classifier():
	"""fn(salary_detail_row) -> fieldname. Payroll Report Settings 'Register Column' wins, then the
	component's name/abbreviation."""
	mapping = {
		d.salary_component: FIELD[d.register_column]
		for d in get_settings().components
		if d.get("register_column") in FIELD
	}
	overtime = set(get_overtime_components())
	abbrs = dict(frappe.get_all("Salary Component", fields=["name", "salary_component_abbr"], as_list=True))

	def classify(d):
		component = d.salary_component
		if component in mapping:
			return mapping[component]
		text = f"{component} {abbrs.get(component) or ''}".lower()
		words = set(re.split(r"[^a-z]+", text))

		if d.parentfield == "earnings":
			if component in overtime or "overtime" in text or "over time" in text or "ot" in words:
				return "ot"
			if "basic" in text:
				return "basic"
			if "air" in words or "airfare" in text or "air ticket" in text:
				return "air_fare"
			if "hra" in words or "house rent" in text or "housing" in text or "accommodation" in text:
				return "hra"
			if "food" in text:
				return "food"
			if "transport" in text:
				return "transport"
			if "desert" in text or "dessert" in text:
				return "desert"
			if "living" in text or "cola" in words:
				return "living"
			if "special" in text or "spl" in words:
				return "spl"
			return "other"

		if "pasi" in text:
			return "pasi"
		if "social security" in text or "security fund" in text or "sec fund" in text or "ssf" in words:
			return "sec_fund"
		if ("house" in text or "housing" in text) and "loan" in text:
			return "house_loan"
		if "advance" in text:
			return "adv_salary"
		if "leave" in text or "attendance" in text or "absent" in text:
			return "leave_ded"
		return "oth_ded"

	return classify


def loan_column(loan):
	text = f"{loan.loan_product or ''} {loan.loan or ''}".lower()
	if "house" in text or "housing" in text:
		return "house_loan"
	if "advance" in text:
		return "adv_salary"
	return "oth_ded"


def get_salary_details(salary_slips):
	sd = frappe.qb.DocType("Salary Detail")
	rows = (
		frappe.qb.from_(sd)
		.select(sd.parent, sd.parentfield, sd.salary_component, sd.amount, sd.default_amount, sd.additional_salary)
		.where(
			(sd.parenttype == "Salary Slip")
			& (sd.parent.isin(salary_slips))
			& (sd.statistical_component == 0)
			& (sd.do_not_include_in_total == 0)
		)
		.orderby(sd.idx)
	).run(as_dict=True)

	details = {}
	for d in rows:
		details.setdefault(d.parent, []).append(d)
	return details


def get_additional_salary_dates(details):
	names = {d.additional_salary for rows in details.values() for d in rows if d.additional_salary}
	if not names:
		return {}
	return dict(
		frappe.get_all(
			"Additional Salary", filters={"name": ("in", list(names))}, fields=["name", "payroll_date"], as_list=True
		)
	)


def get_loan_repayments(salary_slips):
	if not frappe.db.table_exists("Salary Slip Loan"):
		return {}
	loans = {}
	for d in frappe.get_all(
		"Salary Slip Loan",
		filters={"parenttype": "Salary Slip", "parent": ("in", salary_slips)},
		fields=["parent", "loan", "loan_product", "total_payment"],
	):
		loans.setdefault(d.parent, []).append(d)
	return loans


def get_overtime_hours(slips):
	"""Overtime hours per salary slip: OERP Overtime's hours on the Payroll Entry, plus HRMS Overtime
	Slips linked to the salary slip."""
	hours = {}
	if frappe.db.table_exists("Payroll Overtime Detail"):
		entries = {s.payroll_entry for s in slips if s.payroll_entry}
		if entries:
			per_entry = {}
			for d in frappe.get_all(
				"Payroll Overtime Detail",
				filters={"parenttype": "Payroll Entry", "parent": ("in", list(entries))},
				fields=["parent", "employee", "hours_overtime"],
			):
				key = (d.parent, d.employee)
				per_entry[key] = per_entry.get(key, 0) + flt(d.hours_overtime)
			for s in slips:
				hours[s.name] = per_entry.get((s.payroll_entry, s.employee), 0)

	if frappe.db.table_exists("Overtime Slip"):
		for d in frappe.get_all(
			"Overtime Slip",
			filters={"docstatus": 1, "salary_slip": ("in", [s.name for s in slips])},
			fields=["salary_slip", "total_overtime_duration"],
		):
			hours[d.salary_slip] = hours.get(d.salary_slip, 0) + flt(d.total_overtime_duration)
	return hours


def get_days(slips, filters):
	"""Per employee: worked, rest and leave days from Attendance and the holiday list. Unpaid leave and
	absent days come from the salary slip (what payroll deducted)."""
	periods = {}
	for s in slips:
		start, end = periods.get(s.employee, (s.start_date, s.end_date))
		periods[s.employee] = (min(start, s.start_date), max(end, s.end_date))

	leave_column = get_leave_classifier()
	attendance = {}
	for d in frappe.get_all(
		"Attendance",
		filters={
			"docstatus": 1,
			"employee": ("in", list(periods)),
			"attendance_date": ("between", [min(p[0] for p in periods.values()), max(p[1] for p in periods.values())]),
		},
		fields=["employee", "attendance_date", "status", "leave_type"],
	):
		start, end = periods[d.employee]
		if start <= d.attendance_date <= end:
			attendance.setdefault(d.employee, []).append(d)

	days = {}
	for employee, (start, end) in periods.items():
		row = days[employee] = {f: 0.0 for _l, f in DAY_COLUMNS}
		marked = set()
		for d in attendance.get(employee, []):
			marked.add(d.attendance_date)
			if d.status in ("Present", "Work From Home"):
				row["wkd_days"] += 1
			elif d.status == "Half Day":
				row["wkd_days"] += 0.5
				add_leave(row, leave_column(d.leave_type), 0.5)
			elif d.status == "On Leave":
				add_leave(row, leave_column(d.leave_type), 1)
		row["rest_days"] = len([h for h in get_holidays(employee, start, end) if h not in marked])
	return days


def add_leave(row, column, count):
	# unpaid leave is taken from the salary slip, so only non-LWP types mapped to Unpd LV are added here
	if column:
		row[column] += count


def get_leave_classifier():
	mapping = {d.leave_type: FIELD[d.register_column] for d in get_settings().get("register_leave_types") or []}
	lwp = set(frappe.get_all("Leave Type", filters={"is_lwp": 1}, pluck="name"))

	def classify(leave_type):
		if not leave_type:
			return None
		if leave_type in lwp:
			return None  # counted in the slip's leave_without_pay
		if leave_type in mapping:
			return mapping[leave_type]
		text = leave_type.lower()
		if "annual" in text or "privilege" in text:
			return "al_days"
		if "sick" in text:
			return "sick_days"
		return "el_days"

	return classify


def get_holidays(employee, start, end):
	from erpnext.setup.doctype.employee.employee import get_holiday_list_for_employee

	holiday_list = get_holiday_list_for_employee(employee, raise_exception=False)
	if not holiday_list:
		return []
	return frappe.get_all(
		"Holiday",
		filters={"parent": holiday_list, "holiday_date": ("between", [start, end])},
		pluck="holiday_date",
	)
