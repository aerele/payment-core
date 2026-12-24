# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

"""A one-page payment receipt for an ERPNext Payment Entry made from a Payment Request.

The payer downloads it from the status page; staff print it from the Payment
Entry with the "Payment Receipt" print format. Both render the same template.
"""

import copy

import frappe
from frappe.contacts.doctype.address.address import get_address_display
from frappe.utils import flt, fmt_money, formatdate, get_url, money_in_words, nowdate

RECEIPT_FORMAT = "Payment Receipt"
TEMPLATE = "payment_core/templates/print/payment_receipt.html"
# apps add receipt rows with `payment_receipt_context = ["app.module.fn"]`; fn(payment_entry, context)
# returns {"details": [{"label", "value"}], "received_from": ...}; any other key is ignored
RECEIPT_HOOK = "payment_receipt_context"
# references whose line items are the fees being paid
ITEMIZED_REFERENCES = ("Sales Invoice", "Sales Order")


def setup_print_format():
	"""Add the desk print format on ERPNext sites; an edited copy is left alone."""
	if "erpnext" not in frappe.get_installed_apps() or frappe.db.exists("Print Format", RECEIPT_FORMAT):
		return
	frappe.get_doc(
		{
			"doctype": "Print Format",
			"name": RECEIPT_FORMAT,
			"doc_type": "Payment Entry",
			"module": "Payment Core",
			"standard": "No",
			"custom_format": 1,
			"print_format_type": "Jinja",
			"html": f'{{% include "{TEMPLATE}" %}}',
		}
	).insert(ignore_permissions=True)


def after_app_install(app_name):
	if app_name == "erpnext":
		setup_print_format()


def get_receipt_entry(payment_request):
	"""The latest submitted Payment Entry paying this Payment Request, or None."""
	entry = frappe.qb.DocType("Payment Entry")
	reference = frappe.qb.DocType("Payment Entry Reference")
	rows = (
		frappe.qb.from_(entry)
		.join(reference)
		.on(reference.parent == entry.name)
		.select(entry.name)
		.where((reference.payment_request == payment_request) & (entry.docstatus == 1))
		.orderby(entry.creation, order=frappe.qb.desc)
		.limit(1)
		.run()
	)
	return rows[0][0] if rows else None


def render_receipt(payment_entry):
	"""The receipt as staff print it: the site's own copy of the print format, else the app's template."""
	context = {"doc": frappe.get_cached_doc("Payment Entry", payment_entry)}
	if html := _site_receipt_html():
		try:
			# written by a System Manager on this site; the desk renders the same HTML when staff print it
			return frappe.render_template(html, context)  # nosemgrep: rules.security.frappe-ssti
		except Exception:
			# the desk gives a format more names than this does, so one that prints for staff can
			# still fail here: the payer gets the app's receipt instead of an error page
			# deferred: the download is a GET request, which Frappe rolls back
			frappe.log_error(
				title=f"Payment Core: {RECEIPT_FORMAT} print format failed for {payment_entry}",
				defer_insert=True,
			)
	# TEMPLATE is this app's own file, never user input
	return frappe.render_template(TEMPLATE, context)  # nosemgrep: rules.security.frappe-ssti


def _site_receipt_html():
	print_format = frappe.db.get_value(
		"Print Format",
		RECEIPT_FORMAT,
		["doc_type", "disabled", "custom_format", "print_format_type", "html"],
		as_dict=True,
	)
	if (
		print_format
		and print_format.doc_type == "Payment Entry"
		and not print_format.disabled
		and print_format.custom_format
		and print_format.print_format_type == "Jinja"
	):
		return print_format.html


def get_receipt_context(doc):
	"""What the receipt shows for a Payment Entry; the template calls this as a Jinja method."""
	reference = next((row for row in doc.references if row.payment_request), None) or (
		doc.references[0] if doc.references else None
	)
	currency = doc.paid_from_account_currency or doc.paid_to_account_currency
	context = frappe._dict(
		receipt_no=doc.name,
		date=formatdate(doc.posting_date),
		company=doc.company,
		company_logo=_absolute(frappe.db.get_value("Company", doc.company, "company_logo")),
		company_address=_company_address(doc.company),
		received_from=doc.party_name or doc.party,
		reference_doctype=reference.reference_doctype if reference else None,
		reference_name=reference.reference_name if reference else None,
		payment_request=reference.payment_request if reference else None,
		currency=currency,
		amount=fmt_money(doc.paid_amount, currency=currency),
		in_words=money_in_words(doc.paid_amount, currency),
		mode_of_payment=doc.mode_of_payment,
		transaction_ref=doc.reference_no,
		lines=[],
		taxes=None,
		total=None,
		balance_due=None,
		balance_as_on=None,
		details=[],
	)
	if reference and reference.reference_doctype in ITEMIZED_REFERENCES:
		context.update(_fee_lines(reference.reference_doctype, reference.reference_name))
	_add_hook_details(doc, context)
	return context


def _add_hook_details(doc, context):
	"""Rows from other apps; a failing hook is logged and the receipt still renders."""
	for method in frappe.get_hooks(RECEIPT_HOOK):
		try:
			# a copy, so a hook can only change what it returns
			extra = frappe.get_attr(method)(doc, copy.deepcopy(context)) or {}
		except Exception:
			frappe.clear_last_message()
			# deferred: the payer's download is a GET request, which Frappe rolls back
			frappe.log_error(
				title="Payment receipt hook failed",
				message=f"{method}\n{frappe.get_traceback()}",
				defer_insert=True,
			)
			continue
		for row in extra.get("details") or []:
			if row.get("label") and row.get("value") not in (None, ""):
				context.details.append(frappe._dict(label=str(row["label"]), value=str(row["value"])))
		if "received_from" in extra:
			context.received_from = extra["received_from"]


def _fee_lines(doctype, name):
	"""The fees on the reference, in the reference's currency, and what an invoice still owes."""
	fields = ["currency", "total_taxes_and_charges", "grand_total"]
	if doctype == "Sales Invoice":
		fields.extend(["outstanding_amount", "party_account_currency"])
	totals = frappe.db.get_value(doctype, name, fields, as_dict=True)
	if not totals:
		return {}
	# get_all: the payer is a guest; the signed link already limits this to their Payment Entry
	rows = frappe.get_all(
		f"{doctype} Item",
		filters={"parent": name, "parenttype": doctype},
		fields=["item_name", "qty", "amount"],
		order_by="idx asc",
	)
	fees = {
		"lines": [
			frappe._dict(
				item_name=row.item_name,
				qty=flt(row.qty),
				amount=fmt_money(row.amount, currency=totals.currency),
			)
			for row in rows
		],
		"taxes": fmt_money(totals.total_taxes_and_charges, currency=totals.currency)
		if flt(totals.total_taxes_and_charges)
		else None,
		"total": fmt_money(totals.grand_total, currency=totals.currency),
	}
	if doctype == "Sales Invoice":
		# today's balance, so a receipt printed again later shows what is owed then;
		# ERPNext keeps it in the receivable account's currency, not the invoice's
		fees["balance_due"] = fmt_money(
			max(flt(totals.outstanding_amount), 0), currency=totals.party_account_currency or totals.currency
		)
		fees["balance_as_on"] = formatdate(nowdate())
	return fees


def _company_address(company):
	# get_all: the payer is a guest; the signed link already limits this to their Payment Entry's company
	address = frappe.get_all(
		"Address",
		filters=[
			["Dynamic Link", "link_doctype", "=", "Company"],
			["Dynamic Link", "link_name", "=", company],
		],
		fields=["name"],
		order_by="is_primary_address desc, creation asc",
		limit=1,
	)
	return get_address_display(address[0].name) if address else None


def _absolute(url):
	# the PDF renderer fetches images over HTTP, so a site-relative file path needs the host
	return get_url(url) if url and url.startswith("/") else url
