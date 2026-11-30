"""Employee status from the Relieving Date: an Active employee with a Relieving Date becomes
"End of Service Initiated" (not Inactive: HRMS blocks Gratuity, Salary Slips, Additional Salary,
Attendance, Leave Applications etc. for Inactive employees, and the leaving employee still needs
their final salary, gratuity and Full and Final Statement).

Removing the Relieving Date makes the employee Active again. "Inactive", "Suspended" and "Left"
are left as they are.

ERPNext only allows the statuses Active / Inactive / Suspended / Left on save, and its employee
search shows Active and Suspended employees only; EmployeeMixin and employee_query let
"End of Service Initiated" through (searchable, and the user account stays enabled).
Link searches call erpnext.controllers.queries.employee_query directly (not through
override_whitelisted_methods), so patch_employee_query swaps it on every request.
"""

import frappe
from frappe import _
from frappe.utils import add_months, today

END_OF_SERVICE = "End of Service Initiated"
SEARCHABLE_STATUSES = ("Active", "Suspended", END_OF_SERVICE)
# make_status: Inactive employees relieved this recently were made Inactive by the earlier rule
RECENT_MONTHS = 3


def set_status_from_relieving_date(doc, method=None):
	"""Employee validate (after the controller's own validate)."""
	if doc.relieving_date:
		if doc.status == "Active":
			doc.status = END_OF_SERVICE
			frappe.msgprint(
				_("Status set to {0} as the Relieving Date is set").format(_(END_OF_SERVICE)),
				indicator="orange",
				alert=True,
			)
		return

	if doc.status == END_OF_SERVICE:
		doc.status = "Active"
		frappe.msgprint(_("Status set to Active as the Relieving Date is removed"), indicator="green", alert=True)


class EmployeeMixin:
	def validate(self):
		# ERPNext's validate refuses statuses other than Active / Inactive / Suspended / Left
		end_of_service = self.status == END_OF_SERVICE
		if end_of_service:
			self.status = "Active"
		try:
			super().validate()
		finally:
			if end_of_service and self.status == "Active":
				self.status = END_OF_SERVICE

	def update_user_status(self):
		# still working until the Relieving Date: keep the user enabled as for Active
		if self.status != END_OF_SERVICE:
			return super().update_user_status()
		if self.user_id and not frappe.db.get_value("User", self.user_id, "enabled"):
			user = frappe.get_doc("User", self.user_id)
			user.enabled = 1
			user.save(ignore_permissions=True)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def employee_query(
	doctype,
	txt,
	searchfield,
	start,
	page_len,
	filters,
	reference_doctype: str | None = None,
	ignore_user_permissions: bool = False,
):
	"""ERPNext's employee search (Attendance, Leave Application, Salary Slip, ...) with End of
	Service Initiated employees as well as Active and Suspended ones."""
	from frappe.desk.reportview import get_filters_cond, get_match_cond

	from erpnext.controllers.queries import get_fields

	fields = get_fields("Employee", ["name", "employee_name"])
	ignore_permissions = False
	if reference_doctype and ignore_user_permissions:
		try:
			from erpnext.controllers.queries import has_ignored_field

			ignore_permissions = has_ignored_field(reference_doctype, "Employee") and frappe.has_permission(
				"Employee", ptype="select" if frappe.only_has_select_perm("Employee") else "read"
			)
		except ImportError:
			ignore_permissions = False

	search_conditions = " or ".join([f"{field} like %(txt)s" for field in fields])
	mcond = "" if ignore_permissions else get_match_cond("Employee")
	statuses = ", ".join(frappe.db.escape(s) for s in SEARCHABLE_STATUSES)

	return frappe.db.sql(
		"""select {fields} from `tabEmployee`
		where status in ({statuses})
			and docstatus < 2
			and ({key} like %(txt)s or {search_conditions})
			{fcond} {mcond}
		order by
			(case when locate(%(_txt)s, name) > 0 then locate(%(_txt)s, name) else 99999 end),
			(case when locate(%(_txt)s, employee_name) > 0 then locate(%(_txt)s, employee_name) else 99999 end),
			idx desc,
			name, employee_name
		limit %(page_len)s offset %(start)s""".format(
			fields=", ".join(fields),
			statuses=statuses,
			key=searchfield,
			fcond=get_filters_cond("Employee", filters, []),
			mcond=mcond,
			search_conditions=search_conditions,
		),
		{"txt": f"%{txt}%", "_txt": txt.replace("%", ""), "start": start, "page_len": page_len},
	)


def patch_employee_query():
	"""before_request: ERPNext's employee search -> employee_query (End of Service Initiated too)."""
	try:
		import erpnext.controllers.queries as queries
	except ImportError:
		return
	if queries.employee_query is not employee_query:
		queries.employee_query = employee_query


def make_status():
	"""Adds End of Service Initiated to Employee Status, and moves employees made Inactive by the
	earlier rule (Inactive with a Relieving Date) to it."""
	from frappe.custom.doctype.property_setter.property_setter import make_property_setter

	options = (frappe.get_meta("Employee").get_field("status").options or "").split("\n")
	if END_OF_SERVICE not in options:
		options.append(END_OF_SERVICE)
		make_property_setter(
			"Employee", "status", "options", "\n".join(options), "Text", validate_fields_for_doctype=False
		)
	print("Employee Status:", " / ".join(o for o in options if o))

	# recent leavers only (the earlier rule); older Inactive employees were set so by hand
	since = add_months(today(), -RECENT_MONTHS)
	employees = frappe.get_all(
		"Employee",
		filters={"status": "Inactive", "relieving_date": (">=", since)},
		fields=["name", "employee_name", "relieving_date"],
	)
	for d in employees:
		frappe.db.set_value("Employee", d.name, "status", END_OF_SERVICE, update_modified=False)
		print(f"{d.name} {d.employee_name} (relieving {d.relieving_date}): Inactive -> {END_OF_SERVICE}")
	print(f"{len(employees)} employee(s) with a Relieving Date from {since} moved to {END_OF_SERVICE}")
	older = frappe.db.count("Employee", {"status": "Inactive", "relieving_date": ("<", since)})
	if older:
		print(f"{older} Inactive employee(s) with an older Relieving Date left as they are")
