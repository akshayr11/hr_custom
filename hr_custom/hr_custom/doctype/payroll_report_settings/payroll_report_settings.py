# Copyright (c) 2026, akshayr11 and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class PayrollReportSettings(Document):
	def validate(self):
		for row in self.components:
			if not row.report_column and not row.register_column:
				frappe.throw(
					_("Component Mapping row {0}: set Report Column or Register Column for {1}.").format(
						row.idx, frappe.bold(row.salary_component)
					)
				)
