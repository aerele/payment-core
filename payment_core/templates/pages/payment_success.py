# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe

from payment_core.utils import reconcile_reference_payments, safe_redirect_to

no_cache = True


def get_context(context):
	context.payment_message = ""

	doctype = frappe.local.form_dict.get("doctype") or ""
	docname = frappe.local.form_dict.get("docname") or ""
	context.doctype = doctype
	context.docname = docname
	context.redirect_to = safe_redirect_to(frappe.local.form_dict.get("redirect_to"))

	if not doctype or not docname or not frappe.db.exists(doctype, docname):
		return

	# One immediate re-confirm with no wait/retries (guest GET; the page
	# poller keeps re-checking). GETs need the commit flag so settlement
	# writes survive, like the gateway redirect handlers.
	frappe.local.flags.commit = True
	reconcile_reference_payments(doctype, docname, retries=0, delay=0)

	doc = frappe.get_doc(doctype, docname)
	if hasattr(doc, "get_payment_success_message"):
		context.payment_message = doc.get_payment_success_message()
