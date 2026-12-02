# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import frappe

from payment_core.utils import safe_redirect_to


def get_context(context):
	context.redirect_to = safe_redirect_to(frappe.local.form_dict.redirect_to)
	token = frappe.local.form_dict.token

	if token:
		frappe.db.set_value("Integration Request", token, "status", "Cancelled")
		frappe.db.commit()  # nosemgrep: rules.frappe-manual-commit
