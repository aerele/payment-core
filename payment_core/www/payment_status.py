# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import frappe
from frappe.translate import get_translations_from_apps

no_cache = 1


def get_context(context):
	# the page loads its status from payment_core.payment_status.get_status, so
	# nothing about the payment is rendered into the HTML
	lang = frappe.local.lang
	context.boot = frappe._dict(
		{
			"lang": lang,
			# the page's own strings only: a guest page must stay small
			"translations": get_translations_from_apps(lang, apps=["payment_core"]) if lang != "en" else {},
		}
	)
	return context
