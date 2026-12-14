"""Staffing Plan for budgeted hiring, none for non-budgeted.

Budgeted = Yes: when the Job Requisition is approved (status Open & Approved, or an approved
workflow state) it is linked to the active Staffing Plan of its designation (company, posting
date), and must fit in that plan: its positions within the designation's vacancies, and its cost
(positions x expected compensation, else the plan's cost per position) within the designation's
estimated cost, less what the other approved requisitions of the plan already take.

Its Job Opening is linked to that Staffing Plan automatically (the active plan of the designation
when the requisition has none yet); without one the opening cannot be saved.

Budgeted = No: no Staffing Plan is needed. Hired for outside the staffing plan, so its Job
Opening is not linked to (or checked against) a Staffing Plan, and the Job Offers for its
applicants are not checked against staffing plan vacancies / budget.

Path: Job Offer -> Job Applicant -> Job Opening -> Job Requisition (Budgeted field, found by
label as in hr_custom.overrides.job_requisition).
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, get_link_to_form, getdate, today

from hr_custom.overrides.job_requisition import get_fields, is_non_budgeted

APPROVED_STATUS = "Open & Approved"
# requisitions that no longer take a place in the plan
RELEASED_STATUSES = ("Rejected", "Cancelled")


def get_current_requisition(job_requisition):
	"""The requisition, or its latest amendment when it was cancelled and amended (e.g. an opening
	still linked to HR-HIREQ-00047 while HR-HIREQ-00047-1 is the one in force)."""
	if not job_requisition or not frappe.db.exists("Job Requisition", job_requisition):
		return None
	if not frappe.get_meta("Job Requisition").has_field("amended_from"):
		return job_requisition
	seen = {job_requisition}
	while frappe.db.get_value("Job Requisition", job_requisition, "docstatus") == 2:
		amendment = frappe.db.get_value("Job Requisition", {"amended_from": job_requisition}, "name")
		if not amendment or amendment in seen:
			break
		seen.add(amendment)
		job_requisition = amendment
	return job_requisition


def is_non_budgeted_requisition(job_requisition):
	job_requisition = get_current_requisition(job_requisition)
	if not job_requisition:
		return False
	budgeted, _justification = get_fields(frappe.get_meta("Job Requisition"))
	if not budgeted:
		return False
	return is_non_budgeted(frappe.db.get_value("Job Requisition", job_requisition, budgeted.fieldname), budgeted.fieldtype)


def is_non_budgeted_opening(job_opening):
	return bool(job_opening) and is_non_budgeted_requisition(
		frappe.db.get_value("Job Opening", job_opening, "job_requisition")
	)


@frappe.whitelist()
def is_non_budgeted_hire(job_applicant=None, job_opening=None):
	"""True when the applicant's (or the given) Job Opening comes from a non-budgeted requisition.
	Server / Client Scripts doing their own staffing plan check can skip it when this is True:
	    if frappe.call("hr_custom.overrides.staffing_plan.is_non_budgeted_hire", job_applicant=doc.job_applicant): ...
	"""
	if not job_opening and job_applicant:
		job_opening = frappe.db.get_value("Job Applicant", job_applicant, "job_title")
	return is_non_budgeted_opening(job_opening)


def is_budgeted_requisition(job_requisition):
	"""True when the requisition says Budgeted = Yes (False without a Budgeted field)."""
	job_requisition = get_current_requisition(job_requisition)
	if not job_requisition:
		return False
	budgeted, _justification = get_fields(frappe.get_meta("Job Requisition"))
	if not budgeted:
		return False
	return not is_non_budgeted(frappe.db.get_value("Job Requisition", job_requisition, budgeted.fieldname), budgeted.fieldtype)


def get_requisition_staffing_plan(job_requisition, company, designation):
	"""The Staffing Plan linked to the requisition, else the active one of the designation."""
	if has_staffing_plan_link(frappe.get_meta("Job Requisition")):
		plan = frappe.db.get_value("Job Requisition", job_requisition, "staffing_plan")
		if plan:
			return plan
	date = frappe.db.get_value("Job Requisition", job_requisition, "posting_date") or today()
	detail = get_staffing_plan_detail(company, designation, date)
	return detail.name if detail else None


class JobOpeningMixin:
	def validate_current_vacancies(self):
		requisition = self.get("job_requisition")
		if is_non_budgeted_requisition(requisition):
			# not budgeted: no Staffing Plan (HRMS would link the designation's active one)
			self.staffing_plan = None
			self.planned_vacancies = 0
			return
		if is_budgeted_requisition(requisition):
			# budgeted: the requisition's Staffing Plan, always
			plan = get_requisition_staffing_plan(requisition, self.company, self.designation)
			if not plan:
				frappe.throw(
					_("Job Requisition {0} is budgeted but no active Staffing Plan has {1} for {2}. Add it to a Staffing Plan, or set the requisition as not budgeted.").format(
						get_link_to_form("Job Requisition", requisition), frappe.bold(self.designation), frappe.bold(self.company)
					),
					title=_("No Staffing Plan"),
				)
			if plan != self.staffing_plan:
				self.staffing_plan = plan
				self.planned_vacancies = 0  # HRMS reads it from the plan
		return super().validate_current_vacancies()


def get_staffing_plan_fields(meta):
	"""The doctype's links to Staffing Plan (the site's own fields, e.g. on Job Offer)."""
	return [df.fieldname for df in meta.fields if df.fieldtype == "Link" and df.options == "Staffing Plan"]


def get_hire_staffing_plan(job_applicant=None, job_opening=None, company=None, designation=None):
	"""(non_budgeted, staffing plan) of a hire: the Job Opening's plan, else its requisition's, else
	the active plan of the designation; none when the requisition is not budgeted."""
	if not job_opening and job_applicant:
		job_opening = frappe.db.get_value("Job Applicant", job_applicant, "job_title")
	opening = (
		frappe.db.get_value(
			"Job Opening", job_opening, ["staffing_plan", "job_requisition", "company", "designation"], as_dict=True
		)
		if job_opening
		else None
	) or frappe._dict()
	requisition = get_current_requisition(opening.get("job_requisition"))
	if requisition and is_non_budgeted_requisition(requisition):
		return True, None

	company = company or opening.company
	designation = designation or opening.designation
	plan = opening.staffing_plan
	if not plan and requisition and has_staffing_plan_link(frappe.get_meta("Job Requisition")):
		plan = frappe.db.get_value("Job Requisition", requisition, "staffing_plan")
	if not plan and company and designation:
		detail = get_staffing_plan_detail(company, designation, today())
		plan = detail.name if detail else None
	return False, plan


@frappe.whitelist()
def get_offer_staffing_plan(job_applicant=None, company=None, designation=None):
	"""Job Offer form: the Staffing Plan to fill in (none for a non-budgeted hire)."""
	frappe.has_permission("Job Offer", "read", throw=True)
	non_budgeted, plan = get_hire_staffing_plan(job_applicant, company=company, designation=designation)
	return {"non_budgeted": non_budgeted, "staffing_plan": plan}


class JobOfferMixin:
	def validate(self):
		fields = get_staffing_plan_fields(self.meta)
		if fields:
			non_budgeted, plan = get_hire_staffing_plan(
				self.job_applicant, company=self.company, designation=self.designation
			)
			for fieldname in fields:
				if non_budgeted:
					# not budgeted: no Staffing Plan, however it was filled (client script, fetch, by hand)
					self.set(fieldname, None)
				elif not self.get(fieldname) and plan:
					# budgeted: the opening's / requisition's plan
					self.set(fieldname, plan)
		super().validate()

	def validate_vacancies(self):
		if is_non_budgeted_hire(self.job_applicant):
			return
		return super().validate_vacancies()


def is_approved(doc):
	return doc.get("status") == APPROVED_STATUS or "approved" in (doc.get("workflow_state") or "").lower()


def is_budgeted(doc):
	budgeted, _justification = get_fields(doc.meta)
	return bool(budgeted) and not is_non_budgeted(doc.get(budgeted.fieldname), budgeted.fieldtype)


def validate_requisition_staffing_plan(doc):
	"""Job Requisition validate: link and check the staffing plan of an approved budgeted requisition."""
	if not has_staffing_plan_link(doc.meta):
		return
	if not is_budgeted(doc):
		doc.staffing_plan = None
		return
	if doc.staffing_plan and not get_plan_row(doc.staffing_plan, doc.company, doc.designation):
		doc.staffing_plan = None  # chosen for another designation / company, or cancelled
	if not is_approved(doc) or doc.get("status") in RELEASED_STATUSES:
		if not doc.staffing_plan:
			# shown from the start; checked against its vacancies / budget on approval
			plan = get_staffing_plan_detail(doc.company, doc.designation, doc.get("posting_date") or today())
			doc.staffing_plan = plan.name if plan else None
		return

	before = doc.get_doc_before_save()
	changed = not before or not is_approved(before) or not doc.staffing_plan or any(
		doc.get(f) != before.get(f)
		for f in ("designation", "company", "no_of_positions", "expected_compensation", "staffing_plan")
	)
	if changed:
		check_staffing_plan(doc)


def check_staffing_plan(doc):
	plan = (doc.staffing_plan and get_plan_row(doc.staffing_plan, doc.company, doc.designation)) or (
		get_staffing_plan_detail(doc.company, doc.designation, doc.get("posting_date") or today())
	)
	if not plan:
		frappe.throw(
			_("No active Staffing Plan has {0} for {1}. Add it to the Staffing Plan, or set the requisition as not budgeted.").format(
				frappe.bold(doc.designation), frappe.bold(doc.company)
			),
			title=_("No Staffing Plan"),
		)

	taken = get_taken(plan.name, doc.designation, exclude=doc.name)
	positions = cint(doc.no_of_positions)
	cost_per_position = flt(doc.expected_compensation) or flt(plan.estimated_cost_per_position)
	cost = positions * cost_per_position
	vacancies_left = cint(plan.vacancies) - taken.positions
	budget_left = flt(plan.total_estimated_cost) - taken.cost
	currency = frappe.get_cached_value("Company", doc.company, "default_currency")

	if positions > vacancies_left:
		frappe.throw(
			_("Staffing Plan {0} has {1} vacancies for {2}; {3} are taken by other requisitions, so {4} are left and this requisition asks for {5}.").format(
				get_link_to_form("Staffing Plan", plan.name), cint(plan.vacancies), frappe.bold(doc.designation),
				taken.positions, frappe.bold(max(vacancies_left, 0)), frappe.bold(positions),
			),
			title=_("Staffing Plan Vacancies Exceeded"),
		)
	if flt(plan.total_estimated_cost) and cost > budget_left:
		frappe.throw(
			_("Staffing Plan {0} budget for {1} is {2}; {3} is taken by other requisitions, so {4} is left and this requisition costs {5} ({6} x {7}).").format(
				get_link_to_form("Staffing Plan", plan.name), frappe.bold(doc.designation),
				fmt_money(plan.total_estimated_cost, currency=currency), fmt_money(taken.cost, currency=currency),
				frappe.bold(fmt_money(max(budget_left, 0), currency=currency)), frappe.bold(fmt_money(cost, currency=currency)),
				positions, fmt_money(cost_per_position, currency=currency),
			),
			title=_("Staffing Plan Budget Exceeded"),
		)

	doc.staffing_plan = plan.name
	if doc.meta.has_field("staffing_plan_vacancies_left"):
		doc.staffing_plan_vacancies_left = vacancies_left - positions
	if doc.meta.has_field("staffing_plan_budget_left"):
		doc.staffing_plan_budget_left = budget_left - cost if flt(plan.total_estimated_cost) else 0


def get_plan_row(staffing_plan, company, designation):
	"""The designation's row of the given submitted Staffing Plan (of the company or a parent company)."""
	if not staffing_plan or not designation:
		return None
	plan = frappe.db.get_value("Staffing Plan", staffing_plan, ["docstatus", "company"], as_dict=True)
	if not plan or plan.docstatus != 1:
		return None
	companies, c = set(), company
	while c and c not in companies:
		companies.add(c)
		c = frappe.get_cached_value("Company", c, "parent_company")
	if company and plan.company not in companies:
		return None
	row = frappe.db.get_value(
		"Staffing Plan Detail",
		{"parent": staffing_plan, "parenttype": "Staffing Plan", "designation": designation},
		["vacancies", "total_estimated_cost", "estimated_cost_per_position"],
		as_dict=True,
	)
	if row:
		row.name = staffing_plan
	return row


def get_staffing_plan_detail(company, designation, date):
	"""The designation's row of the submitted Staffing Plan covering `date` (company, else parent company)."""
	date = getdate(date)
	while company:
		sp = frappe.qb.DocType("Staffing Plan")
		spd = frappe.qb.DocType("Staffing Plan Detail")
		rows = (
			frappe.qb.from_(spd)
			.join(sp)
			.on(spd.parent == sp.name)
			.select(sp.name, spd.vacancies, spd.total_estimated_cost, spd.estimated_cost_per_position)
			.where(
				(sp.company == company)
				& (spd.designation == designation)
				& (sp.docstatus == 1)
				& (sp.from_date <= date)
				& (sp.to_date >= date)
			)
			.orderby(sp.from_date, order=frappe.qb.desc)
			.limit(1)
			.run(as_dict=True)
		)
		if rows:
			return rows[0]
		company = frappe.get_cached_value("Company", company, "parent_company")


def get_taken(staffing_plan, designation, exclude=None):
	"""Positions and cost of the other requisitions linked to the plan for the designation."""
	plan_cost = flt(
		frappe.db.get_value(
			"Staffing Plan Detail", {"parent": staffing_plan, "designation": designation}, "estimated_cost_per_position"
		)
	)
	positions, cost = 0, 0
	for d in frappe.get_all(
		"Job Requisition",
		filters={
			"staffing_plan": staffing_plan,
			"designation": designation,
			"name": ("!=", exclude or ""),
			"status": ("not in", RELEASED_STATUSES),
		},
		fields=["no_of_positions", "expected_compensation"],
	):
		positions += cint(d.no_of_positions)
		cost += cint(d.no_of_positions) * (flt(d.expected_compensation) or plan_cost)
	return frappe._dict(positions=positions, cost=cost)


def has_staffing_plan_link(meta):
	"""The requisition's Staffing Plan link (the site may already have its own `staffing_plan` field)."""
	df = meta.get_field("staffing_plan")
	return bool(df and df.fieldtype == "Link" and df.options == "Staffing Plan")


def make_fields():
	"""Staffing Plan, Plan Vacancies Left and Plan Budget Left on Job Requisition (fields the site
	already has are left as they are)."""
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	meta = frappe.get_meta("Job Requisition")
	existing = meta.get_field("staffing_plan")
	if existing:
		print(f"Job Requisition already has staffing_plan: {existing.fieldtype} {existing.options or ''} ({existing.label})")
		if not has_staffing_plan_link(meta):
			print("It is not a link to Staffing Plan: the requisition will not be linked to its plan.")

	fields = [
		{
			"fieldname": "staffing_plan",
			"fieldtype": "Link",
			"label": "Staffing Plan",
			"options": "Staffing Plan",
			"insert_after": "expected_compensation",
			"read_only": 1,
			"no_copy": 1,
			"description": "Linked when a budgeted requisition is approved",
		},
		{
			"fieldname": "staffing_plan_vacancies_left",
			"fieldtype": "Int",
			"label": "Plan Vacancies Left",
			"insert_after": "staffing_plan",
			"read_only": 1,
			"no_copy": 1,
			"depends_on": "staffing_plan",
		},
		{
			"fieldname": "staffing_plan_budget_left",
			"fieldtype": "Currency",
			"label": "Plan Budget Left",
			"options": "Company:company:default_currency",
			"insert_after": "staffing_plan_vacancies_left",
			"read_only": 1,
			"no_copy": 1,
			"depends_on": "staffing_plan",
		},
	]
	missing = [df for df in fields if not meta.has_field(df["fieldname"])]
	if missing:
		create_custom_fields({"Job Requisition": missing}, update=True)
	print("Added:", ", ".join(df["fieldname"] for df in missing) or "nothing (all fields exist)")


def link_existing_staffing_plans(apply=0):
	"""One-off for records made before the plans were linked automatically. Dry run by default:
	    bench --site <site> execute hr_custom.overrides.staffing_plan.link_existing_staffing_plans
	    bench --site <site> execute hr_custom.overrides.staffing_plan.link_existing_staffing_plans --kwargs "{'apply': 1}"
	- approved budgeted Job Requisitions without a plan: the active plan of the designation;
	- Job Openings of budgeted requisitions without a plan: the requisition's plan;
	- Job Offers (not cancelled) of budgeted hires with an empty plan: the opening's plan."""
	apply = cint(apply)
	changes = 0
	jr_meta = frappe.get_meta("Job Requisition")
	if has_staffing_plan_link(jr_meta) and get_fields(jr_meta)[0]:
		for d in frappe.get_all(
			"Job Requisition",
			filters={"staffing_plan": ("is", "not set"), "docstatus": ("<", 2)},
			fields=["name", "company", "designation", "posting_date", "status"],
		):
			doc = frappe.get_doc("Job Requisition", d.name)
			if not is_budgeted(doc) or not is_approved(doc) or doc.get("status") in RELEASED_STATUSES:
				continue
			plan = get_staffing_plan_detail(d.company, d.designation, d.posting_date or today())
			print(f"Job Requisition {d.name} ({d.designation}): staffing plan -> {plan.name if plan else 'NONE ACTIVE, add the designation to a Staffing Plan'}")
			if plan:
				changes += 1
				if apply:
					frappe.db.set_value("Job Requisition", d.name, "staffing_plan", plan.name, update_modified=False)

	for d in frappe.get_all(
		"Job Opening",
		filters={"staffing_plan": ("is", "not set"), "job_requisition": ("is", "set")},
		fields=["name", "job_requisition", "company", "designation"],
	):
		if not is_budgeted_requisition(d.job_requisition):
			continue
		plan = get_requisition_staffing_plan(get_current_requisition(d.job_requisition), d.company, d.designation)
		print(f"Job Opening {d.name} ({d.designation}): staffing plan -> {plan or 'NONE ACTIVE'}")
		if plan:
			changes += 1
			if apply:
				frappe.db.set_value("Job Opening", d.name, "staffing_plan", plan, update_modified=False)

	fields = get_staffing_plan_fields(frappe.get_meta("Job Offer"))
	for fieldname in fields:
		for d in frappe.get_all(
			"Job Offer",
			filters={fieldname: ("is", "not set"), "docstatus": ("<", 2)},
			fields=["name", "job_applicant", "company", "designation"],
		):
			non_budgeted, plan = get_hire_staffing_plan(d.job_applicant, company=d.company, designation=d.designation)
			if non_budgeted or not plan:
				continue
			print(f"Job Offer {d.name} ({d.designation}): {fieldname} -> {plan}")
			changes += 1
			if apply:
				frappe.db.set_value("Job Offer", d.name, fieldname, plan, update_modified=False)

	if apply:
		frappe.db.commit()
		print(f"{changes} record(s) linked")
	else:
		print(f"{changes} record(s) would be linked. Dry run: nothing changed; run with apply 1 to link them.")


# oerp_overtime (another team's app) checks every Job Offer against the Job Opening's Staffing Plan
# (doc_events validate / on_update in oerp_overtime.doctype_functions.job_offer) and stops with
# "Job Opening ... is not linked to a Staffing Plan" for non-budgeted hires. Without changing that
# app, its two staffing plan functions are wrapped here to skip non-budgeted hires (the salary
# totals are still calculated). Frappe looks a doc_event handler up by name each time it runs it,
# and this module is loaded with the Job Offer controller (JobOfferMixin), before any doc_event.
def _skip_for_non_budgeted(fn):
	def wrapper(doc, *args, **kwargs):
		if is_non_budgeted_hire(doc.get("job_applicant")):
			return None
		return fn(doc, *args, **kwargs)

	wrapper._hr_custom_original = fn
	wrapper.__name__ = fn.__name__
	wrapper.__doc__ = fn.__doc__
	return wrapper


def _wrap_oerp_overtime_job_offer():
	try:
		from oerp_overtime.doctype_functions import job_offer
	except ImportError:
		return
	for name in ("validate_salary_against_staffing_plan", "update_staffing_plan_cost"):
		fn = getattr(job_offer, name, None)
		if callable(fn) and not hasattr(fn, "_hr_custom_original"):
			setattr(job_offer, name, _skip_for_non_budgeted(fn))


_wrap_oerp_overtime_job_offer()
