// Job Opening: the Staffing Plan list shows only the submitted plans of the company that have the
// opening's designation (same as Job Requisition / Job Offer). The server links a budgeted
// requisition's plan and clears it for a non-budgeted one (overrides/staffing_plan.py).
frappe.ui.form.on("Job Opening", {
	setup(frm) {
		frm.set_query("staffing_plan", () => {
			const filters = [["Staffing Plan", "docstatus", "=", 1]];
			if (frm.doc.company) filters.push(["Staffing Plan", "company", "=", frm.doc.company]);
			if (frm.doc.designation) {
				filters.push(["Staffing Plan Detail", "designation", "=", frm.doc.designation]);
			}
			return { filters };
		});
	},
});
