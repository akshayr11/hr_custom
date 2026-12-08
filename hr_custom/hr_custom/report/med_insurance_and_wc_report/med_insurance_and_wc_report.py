# Copyright (c) 2026, akshayr11 and contributors
# For license information, please see license.txt

"""Med Insurance & WC Report: a slim print view of Employee CTC (same Company /
Month / Year / filters), showing only Location, Emp No, Emp Full Name, Basic
Salary, Medical Insurance Cost and Workmens Compensation -- the month's
figures for each, straight from Employee CTC's own already-tested cost
computation (hr_custom.hr_custom.report.employee_ctc.employee_ctc.get_data),
not reimplemented here.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from hr_custom.hr_custom.report.employee_ctc.employee_ctc import get_data as get_ctc_data


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company or not filters.month or not cint(filters.year):
		frappe.throw(_("Please set Company, Month and Year"))

	ctc_rows = get_ctc_data(filters)
	data = [
		{
			"location": r.location,
			"employee": r.employee,
			"employee_name": r.employee_name,
			"basic_salary": flt(r.basic_salary, 3),
			"medical_insurance_cost": flt(r.medical_insurance_cost, 3),
			"workmens_compensation": flt(r.workmens_compensation, 3),
			"currency": r.currency,
		}
		for r in ctc_rows
	]

	columns = get_columns()
	message = get_message(filters)
	return columns, data, message


def get_columns():
	return [
		{"label": _("Location"), "fieldname": "location", "fieldtype": "Data", "width": 100},
		{"label": _("EmpNo"), "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 90},
		{"label": _("Emp Full Name"), "fieldname": "employee_name", "fieldtype": "Data", "width": 200},
		{"label": _("Basic"), "fieldname": "basic_salary", "fieldtype": "Currency", "options": "currency", "width": 110},
		{
			"label": _("Medical Insurance Cost"),
			"fieldname": "medical_insurance_cost",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 140,
		},
		{
			"label": _("Workmens Compensation"),
			"fieldname": "workmens_compensation",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 140,
		},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]


def get_message(filters):
	return f"""
		<div style="text-align:center; margin-bottom:8px;">
			<span style="font-weight:bold; text-decoration: underline;">Med Insurance &amp; WC Report</span>
			<span style="margin-left:40px; font-weight:bold;">{cint(filters.year)}</span>
		</div>
	"""
