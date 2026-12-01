// Job Offer: the Staffing Plan field(s) list only the submitted plans of the company that have the
// offer's designation, and are filled in from the Job Opening (budgeted hires) or cleared
// (non-budgeted hires) when the applicant is chosen. The server does the same on save.
function hr_offer_plan_fields(frm) {
	return (frm.meta.fields || [])
		.filter((df) => df.fieldtype === "Link" && df.options === "Staffing Plan")
		.map((df) => df.fieldname);
}

function hr_fill_offer_plan(frm) {
	const fields = hr_offer_plan_fields(frm);
	if (!fields.length || frm.doc.docstatus || !frm.doc.job_applicant) return;
	frappe.call({
		method: "hr_custom.overrides.staffing_plan.get_offer_staffing_plan",
		args: { job_applicant: frm.doc.job_applicant, company: frm.doc.company, designation: frm.doc.designation },
		callback(r) {
			const d = r.message || {};
			fields.forEach((f) => {
				if (d.non_budgeted) {
					if (frm.doc[f]) frm.set_value(f, null);
				} else if (d.staffing_plan && frm.doc[f] !== d.staffing_plan) {
					frm.set_value(f, d.staffing_plan);
				}
			});
		},
	});
}

frappe.ui.form.on("Job Offer", {
	setup(frm) {
		hr_offer_plan_fields(frm).forEach((f) => {
			frm.set_query(f, () => {
				const filters = [["Staffing Plan", "docstatus", "=", 1]];
				if (frm.doc.company) filters.push(["Staffing Plan", "company", "=", frm.doc.company]);
				if (frm.doc.designation) {
					filters.push(["Staffing Plan Detail", "designation", "=", frm.doc.designation]);
				}
				return { filters };
			});
		});
	},
	refresh(frm) {
		if (frm.is_new()) hr_fill_offer_plan(frm);
	},
	job_applicant(frm) {
		// after the applicant's opening / designation are fetched
		setTimeout(() => hr_fill_offer_plan(frm), 500);
	},
	designation(frm) {
		setTimeout(() => hr_fill_offer_plan(frm), 500);
	},
});
