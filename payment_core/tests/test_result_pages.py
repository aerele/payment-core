# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE
#
# Guest result pages: redirect_to comes from the query string, so only
# same-site paths may become the payer's Continue link.

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from payment_core.templates.pages import payment_cancel, payment_failed
from payment_core.utils import safe_redirect_to

UNSAFE = (
	"https://evil.example",
	"//evil.example",
	"/\\evil.example",
	"/%09/evil.example",
	"/\t/evil.example",
	"javascript:alert(1)",
	"/x:y",
	"orders",
	"",
	None,
)


class TestResultPageRedirects(IntegrationTestCase):
	def test_only_same_site_paths_are_kept(self):
		for value in ("/", "/orders", "/orders?id=1&tab=paid"):
			self.assertEqual(safe_redirect_to(value), value)
		for value in UNSAFE:
			self.assertEqual(safe_redirect_to(value), "", value)

	def _context(self, page, **form):
		with patch.object(frappe.local, "form_dict", frappe._dict(form)):
			context = frappe._dict()
			page.get_context(context)
		return context

	def test_failed_and_cancel_pages_drop_offsite_links(self):
		for page in (payment_failed, payment_cancel):
			self.assertEqual(self._context(page, redirect_to="/orders").redirect_to, "/orders")
			self.assertEqual(self._context(page, redirect_to="https://evil.example").redirect_to, "")
