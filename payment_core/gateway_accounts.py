# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

"""Payment Gateway Accounts on both ERPNext layouts.

ERPNext version-16 ships Payment Gateway Account as a standalone doctype and
keeps the gateway fields on Payment Request. ERPNext develop removed both and
expects the `payments` app to provide them, with the accounts as a child table
of Payment Gateway. payment_core replaces that app, so on such sites `setup`
provides the same schema: a custom child doctype (custom, so it can never be
synced over ERPNext's own doctype on version-16), the payments app's custom
fields, and a migration of the old rows. `setup` runs on every install and
migrate and is idempotent, so a site that upgrades ERPNext later is migrated
on its next `bench migrate`.
"""

import os

import frappe
from frappe import _
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.query_builder.functions import Max

DOCTYPE = "Payment Gateway Account"
TABLE_FIELD = "payment_gateway_account"
MODULE = "Payment Core"
ACCOUNT_FIELDS = ("payment_channel", "message")

MESSAGE_EXAMPLES = (
	"<pre><h5>Message Example</h5>\n\n"
	"&lt;p&gt; Thank You for being a part of {{ doc.company }}! We hope you are enjoying the service.&lt;/p&gt;\n\n"
	"&lt;p&gt; Please find enclosed the E Bill statement. The outstanding amount is {{ doc.grand_total }}.&lt;/p&gt;\n\n"
	'&lt;a href="{{ payment_url }}"&gt; click here to pay &lt;/a&gt;\n</pre>'
)


def uses_child_accounts() -> bool:
	"""Whether this site keeps gateway accounts as Payment Gateway rows.

	True on ERPNext without its own Payment Gateway Account doctype, unless the
	`payments` app is installed and owns that schema itself.
	"""
	apps = frappe.get_installed_apps()
	if "erpnext" not in apps or "payments" in apps:
		return False
	# the json, not the folder: a removed doctype's folder can stay behind with its __pycache__
	return not os.path.exists(
		frappe.get_app_path(
			"erpnext", "accounts", "doctype", "payment_gateway_account", "payment_gateway_account.json"
		)
	)


def setup():
	if not uses_child_accounts():
		return
	ensure_doctype()
	create_custom_fields(get_custom_fields(), update=True)
	migrate_standalone_rows()
	remap_subscription_plans()
	backfill_draft_requests()


def after_app_install(app_name):
	if app_name == "erpnext":
		setup()


def ensure_doctype():
	custom = frappe.db.get_value("DocType", DOCTYPE, "custom")
	if custom:
		return
	if custom is not None:
		# ERPNext's old record, left until the migrate's orphan cleanup: deleting the
		# DocType keeps its table and rows, which become this doctype's rows
		frappe.delete_doc("DocType", DOCTYPE, force=True)

	doc = frappe.get_doc(
		{
			"doctype": "DocType",
			"name": DOCTYPE,
			"module": MODULE,
			"custom": 1,
			"istable": 1,
			"editable_grid": 1,
			"fields": [
				{
					"fieldname": "company",
					"fieldtype": "Link",
					"label": "Company",
					"options": "Company",
					"reqd": 1,
					"in_list_view": 1,
				},
				{
					"fieldname": "payment_account",
					"fieldtype": "Link",
					"label": "Payment Account",
					"options": "Account",
					"reqd": 1,
					"in_list_view": 1,
				},
				{"fieldname": "column_break_4", "fieldtype": "Column Break"},
				{
					"fieldname": "payment_channel",
					"fieldtype": "Select",
					"label": "Payment Channel",
					"options": "\nEmail\nPhone\nOther",
					"default": "Email",
				},
				{
					"fieldname": "currency",
					"fieldtype": "Read Only",
					"label": "Currency",
					"fetch_from": "payment_account.account_currency",
				},
				{
					"fieldname": "is_default",
					"fieldtype": "Check",
					"label": "Is Default",
					"default": "0",
					"in_list_view": 1,
				},
				{
					"fieldname": "payment_request_message",
					"fieldtype": "Section Break",
					"depends_on": "eval: doc.payment_channel == 'Email' || (!doc.payment_channel)",
				},
				{
					"fieldname": "message",
					"fieldtype": "Small Text",
					"label": "Default Payment Request Message",
					"default": "Please click on the link below to make your payment",
				},
				{
					"fieldname": "message_examples",
					"fieldtype": "HTML",
					"label": "Message Examples",
					"options": MESSAGE_EXAMPLES,
				},
			],
		}
	)
	doc.insert()
	# creating a doctype over an existing table does not add the child columns
	doc.add_child_table_fields()


def get_custom_fields():
	"""The payments app's fields, with the same names so existing values stay readable."""
	fields = {
		"Payment Gateway": [
			{
				"fieldname": "pga_section",
				"fieldtype": "Section Break",
				"insert_after": "gateway_controller",
			},
			{
				"fieldname": TABLE_FIELD,
				"fieldtype": "Table",
				"label": "Payment Gateway Account",
				"options": DOCTYPE,
				"insert_after": "pga_section",
			},
		],
		"Subscription Plan": [
			{
				"fieldname": "payment_gateway",
				"fieldtype": "Link",
				"label": "Payment Gateway",
				"options": "Payment Gateway",
				"insert_after": "column_break_16",
			},
			{
				"fieldname": "payment_account",
				"fieldtype": "Link",
				"label": "Payment Account",
				"options": "Account",
				"insert_after": "payment_gateway",
			},
		],
		"Payment Request": [
			{
				"fieldname": "payment_details_section",
				"fieldtype": "Section Break",
				"label": "Payment Gateway Details",
				"collapsible": 1,
				"collapsible_depends_on": "doc.payment_gateway",
				"depends_on": "eval: doc.payment_request_type == 'Inward'",
				"insert_after": "mute_email",
			},
			{
				"fieldname": "payment_gateway",
				"fieldtype": "Link",
				"label": "Payment Gateway",
				"options": "Payment Gateway",
				"insert_after": "payment_details_section",
			},
			{
				"fieldname": "payment_account",
				"fieldtype": "Link",
				"label": "Payment Account",
				"options": "Account",
				"mandatory_depends_on": "eval: doc.payment_gateway",
				"insert_after": "payment_gateway",
			},
			{
				"fieldname": "payment_channel",
				"fieldtype": "Select",
				"label": "Payment Channel",
				"options": "\nEmail\nPhone\nOther",
				"depends_on": 'eval: doc.payment_channel=="Phone"',
				"read_only": 1,
				"insert_after": "payment_account",
			},
			{
				"fieldname": "column_break_pnyv",
				"fieldtype": "Column Break",
				"insert_after": "payment_channel",
			},
			{
				"fieldname": "payment_url",
				"fieldtype": "Data",
				"label": "Payment URL",
				"length": 500,
				"options": "URL",
				"read_only": 1,
				"insert_after": "column_break_pnyv",
			},
			{
				"fieldname": "column_break_iiuv",
				"fieldtype": "Column Break",
				"insert_after": "payment_url",
			},
			{
				"fieldname": "phone_number",
				"fieldtype": "Data",
				"label": "Phone Number",
				"insert_after": "column_break_iiuv",
			},
		],
	}
	for rows in fields.values():
		for field in rows:
			# uninstalling payment_core removes the custom fields of its modules
			field["module"] = MODULE
	return fields


def migrate_standalone_rows():
	"""Attach ERPNext's standalone rows to their gateway, numbered by creation."""
	if not frappe.db.has_column(DOCTYPE, "payment_gateway"):
		return
	account = frappe.qb.DocType(DOCTYPE)
	orphans = (
		frappe.qb.from_(account)
		.select(account.name, account.payment_gateway)
		.where((account.parent.isnull()) | (account.parent == ""))
		.where(account.payment_gateway.isnotnull())
		.orderby(account.creation)
		.run(as_dict=True)
	)
	if not orphans:
		return
	next_idx = {}
	for row in orphans:
		if row.payment_gateway not in next_idx:
			next_idx[row.payment_gateway] = (
				frappe.qb.from_(account)
				.select(Max(account.idx))
				.where(account.parent == row.payment_gateway)
				.run()[0][0]
				or 0
			)
		next_idx[row.payment_gateway] += 1
		(
			frappe.qb.update(account)
			.set(account.parent, row.payment_gateway)
			.set(account.parenttype, "Payment Gateway")
			.set(account.parentfield, TABLE_FIELD)
			.set(account.idx, next_idx[row.payment_gateway])
			.where(account.name == row.name)
		).run()


def remap_subscription_plans():
	"""Subscription Plan linked an account row by name; it now links the gateway."""
	plan = frappe.qb.DocType("Subscription Plan")
	account = frappe.qb.DocType(DOCTYPE)
	rows = (
		frappe.qb.from_(plan)
		.inner_join(account)
		.on(plan.payment_gateway == account.name)
		.select(plan.name, account.parent, account.payment_account)
		.where(account.parenttype == "Payment Gateway")
		.run(as_dict=True)
	)
	for row in rows:
		(
			frappe.qb.update(plan)
			.set(plan.payment_gateway, row.parent)
			.set(plan.payment_account, row.payment_account)
			.where(plan.name == row.name)
		).run()
	# plans whose account row was deleted keep its old name, which is not a gateway
	gateway = frappe.qb.DocType("Payment Gateway")
	(
		frappe.qb.update(plan)
		.set(plan.payment_gateway, None)
		.where(plan.payment_gateway.isnotnull())
		.where(plan.payment_gateway != "")
		.where(plan.payment_gateway.notin(frappe.qb.from_(gateway).select(gateway.name)))
	).run()


def backfill_draft_requests():
	"""Drafts saved before the upgrade only carry the old account link."""
	if not frappe.db.has_column("Payment Request", "payment_gateway_account"):
		return
	request = frappe.qb.DocType("Payment Request")
	account = frappe.qb.DocType(DOCTYPE)
	rows = (
		frappe.qb.from_(request)
		.inner_join(account)
		.on(request.payment_gateway_account == account.name)
		.select(request.name, account.parent, account.payment_account, account.payment_channel)
		.where(request.docstatus == 0)
		.where((request.payment_gateway.isnull()) | (request.payment_gateway == ""))
		.where(account.parenttype == "Payment Gateway")
		.run(as_dict=True)
	)
	for row in rows:
		(
			frappe.qb.update(request)
			.set(request.payment_gateway, row.parent)
			.set(request.payment_account, row.payment_account)
			.set(request.payment_channel, row.payment_channel)
			.where(request.name == row.name)
		).run()


def get_gateway_account(company=None, gateway=None, payment_account=None, name=None):
	"""One gateway account on either layout, as {gateway, payment_account, payment_channel, message}.

	By `name` (a row name, kept from the standalone layout), else by `gateway`
	and optional `payment_account`, else the company's default.
	"""
	child = uses_child_accounts()
	gateway_field = "parent" if child else "payment_gateway"
	filters = {"parenttype": "Payment Gateway"} if child else {}
	if name:
		filters["name"] = name
	else:
		if company:
			filters["company"] = company
		if gateway:
			filters[gateway_field] = gateway
			if payment_account:
				filters["payment_account"] = payment_account
		else:
			filters["is_default"] = 1
	row = frappe.db.get_value(
		DOCTYPE,
		filters,
		[f"{gateway_field} as gateway", "payment_account", *ACCOUNT_FIELDS],
		as_dict=True,
		order_by="is_default desc, creation asc",
	)
	return row or None


def validate_gateway(doc):
	"""Payment Gateway rules for its accounts: one row per company and currency,
	and one default per company across all gateways."""
	rows = doc.get(TABLE_FIELD) or []
	if not rows:
		return
	seen = set()
	for row in rows:
		row.currency = (
			frappe.get_cached_value("Account", row.payment_account, "account_currency")
			if row.payment_account
			else None
		)
		key = (row.company, row.currency)
		if key in seen:
			frappe.throw(
				_("Row #{0}: {1} - {2} is already added under this Payment Gateway").format(
					row.idx, row.company, row.currency
				),
				title=_("Duplicate Payment Gateway Account"),
			)
		seen.add(key)

	before = doc.get_doc_before_save()
	was_default = {row.name for row in before.get(TABLE_FIELD) or [] if row.is_default} if before else set()
	by_company = {}
	for row in rows:
		by_company.setdefault(row.company, []).append(row)
	defaulted_elsewhere = _companies_with_default_elsewhere(list(by_company), doc.name)
	for company, company_rows in by_company.items():
		defaults = [row for row in company_rows if row.is_default]
		if defaults:
			# a newly ticked default replaces the old one
			keep = next((row for row in defaults if row.name not in was_default), defaults[-1])
			for row in company_rows:
				row.is_default = int(row is keep)
		elif company not in defaulted_elsewhere:
			company_rows[0].is_default = 1


def clear_other_defaults(doc, method=None):
	"""on_update: a company keeps one default account across all gateways."""
	companies = {row.company for row in doc.get(TABLE_FIELD) or [] if row.is_default}
	if not companies:
		return
	account = frappe.qb.DocType(DOCTYPE)
	(
		frappe.qb.update(account)
		.set(account.is_default, 0)
		.where(account.parenttype == "Payment Gateway")
		.where(account.company.isin(list(companies)))
		.where(account.is_default == 1)
		.where(account.parent != doc.name)
	).run()


def _companies_with_default_elsewhere(companies, gateway):
	"""The given companies that already have a default account on another gateway."""
	if not companies:
		return set()
	account = frappe.qb.DocType(DOCTYPE)
	return set(
		(
			frappe.qb.from_(account)
			.select(account.company)
			.distinct()
			.where(account.parenttype == "Payment Gateway")
			.where(account.company.isin(companies))
			.where(account.is_default == 1)
			.where(account.parent != (gateway or ""))
		).run(pluck=True)
	)
