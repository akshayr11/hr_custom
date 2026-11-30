// Job Requisition: the Staffing Plan list shows only the submitted plans of the company that have
// the requisition's designation (the server links and checks the plan on approval).
frappe.ui.form.on("Job Requisition", {
	setup(frm) {
		if (!frm.fields_dict.staffing_plan) return;
		frm.set_query("staffing_plan", () => {
			const filters = [["Staffing Plan", "docstatus", "=", 1]];
			if (frm.doc.company) filters.push(["Staffing Plan", "company", "=", frm.doc.company]);
			if (frm.doc.designation) {
				filters.push(["Staffing Plan Detail", "designation", "=", frm.doc.designation]);
			}
			return { filters };
		});
	},
	designation(frm) {
		if (frm.fields_dict.staffing_plan && frm.doc.staffing_plan) frm.set_value("staffing_plan", null);
	},
});
