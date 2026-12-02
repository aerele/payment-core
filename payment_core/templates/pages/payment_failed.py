# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import frappe

from payment_core.utils import safe_redirect_to

no_cache = True


def get_context(context):
	context.redirect_to = safe_redirect_to(frappe.local.form_dict.redirect_to)
