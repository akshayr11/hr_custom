// Job Requisition: the Staffing Plan is shown (and can be changed) when Budgeted = Yes; the list
// shows only the submitted plans of the company that have the requisition's designation. The
// server fills in the designation's active plan and checks it on approval.
function hr_budget_field(frm) {
	return (frm.meta.fields || []).find(
		(df) =>
			["Select", "Check"].includes(df.fieldtype) &&
			(df.fieldname.toLowerCase().includes("budget") || (df.label || "").toLowerCase().includes("budget"))
	);
}

function hr_is_budgeted(frm) {
	const df = hr_budget_field(frm);
	if (!df) return false;
	const value = frm.doc[df.fieldname];
	if (df.fieldtype === "Check") return !!value;
	return !["", "no", "non budgeted", "non-budgeted", "not budgeted"].includes(String(value || "").trim().toLowerCase());
}

function hr_toggle_staffing_plan(frm) {
	if (!frm.fields_dict.staffing_plan) return;
	const budgeted = hr_is_budgeted(frm);
	frm.set_df_property("staffing_plan", "read_only", budgeted && !frm.doc.docstatus ? 0 : 1);
	frm.toggle_display("staffing_plan", budgeted);
}

let hr_budget_handler_added = false;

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
		const df = hr_budget_field(frm);
		if (df && !hr_budget_handler_added) {
			hr_budget_handler_added = true;
			frappe.ui.form.on("Job Requisition", df.fieldname, (f) => {
				hr_toggle_staffing_plan(f);
				if (!hr_is_budgeted(f) && f.doc.staffing_plan) f.set_value("staffing_plan", null);
			});
		}
	},
	refresh(frm) {
		hr_toggle_staffing_plan(frm);
	},
	designation(frm) {
		if (frm.fields_dict.staffing_plan && frm.doc.staffing_plan) frm.set_value("staffing_plan", null);
	},
});
