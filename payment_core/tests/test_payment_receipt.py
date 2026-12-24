# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from payment_core import payment_receipt, payment_status
from payment_core.payment_status import (
	PENDING,
	SUCCESS,
	download_receipt,
	get_payment_status_url,
	get_status,
)

ERPNEXT_INSTALLED = "erpnext" in frappe.get_installed_apps()
MODULE = "payment_core.payment_status"

if ERPNEXT_INSTALLED:
	import erpnext.accounts.doctype.payment_request.payment_request as erpnext_payment_request

	# the module, not the class: a TestCase imported here would run a second time
	from payment_core.tests import test_payment_request_override as override_tests


TEST_MODULE = "payment_core.tests.test_payment_receipt"


def _query(doctype="Payment Request", docname="ACC-PRQ-1"):
	return urlsplit(get_payment_status_url(doctype, docname)).query


def _student_rows(doc, context):
	return {
		"details": [
			{"label": "Student", "value": "Priya S"},
			{"label": "Roll No", "value": 7},
			{"label": "Term", "value": ""},
		],
		"received_from": None,
		"amount": "999",
	}


def _tampering_hook(doc, context):
	context.amount = "1"
	context.details.append({"label": "Injected", "value": "x"})


def _failing_hook(doc, context):
	frappe.throw("broken add-on")


def _hooks(*methods):
	original = frappe.get_hooks

	def lookup(hook=None, *args, **kwargs):
		if hook == payment_receipt.RECEIPT_HOOK:
			return [f"{TEST_MODULE}.{method}" for method in methods]
		return original(hook, *args, **kwargs)

	return patch.object(payment_receipt.frappe, "get_hooks", side_effect=lookup)


class TestReceiptHook(IntegrationTestCase):
	def _context(self):
		return frappe._dict(received_from="Priya S", amount="₹ 150.00", details=[])

	def test_a_hook_adds_rows_and_hides_the_payer_line(self):
		context = self._context()
		with _hooks("_student_rows"):
			payment_receipt._add_hook_details(frappe._dict(), context)
		# blank values are dropped; values become text
		self.assertEqual(
			[(row.label, row.value) for row in context.details], [("Student", "Priya S"), ("Roll No", "7")]
		)
		self.assertIsNone(context.received_from)
		# keys outside details and received_from are ignored
		self.assertEqual(context.amount, "₹ 150.00")

	def test_a_hook_cannot_change_the_receipt_in_place(self):
		context = self._context()
		with _hooks("_tampering_hook"):
			payment_receipt._add_hook_details(frappe._dict(), context)
		self.assertEqual((context.amount, context.details), ("₹ 150.00", []))

	def test_a_failing_hook_is_logged_and_the_rest_still_run(self):
		context = self._context()
		with (
			_hooks("_failing_hook", "_student_rows"),
			patch.object(payment_receipt.frappe, "log_error") as log_error,
		):
			payment_receipt._add_hook_details(frappe._dict(), context)
		log_error.assert_called_once()
		self.assertIs(log_error.call_args.kwargs.get("defer_insert"), True)
		self.assertEqual(len(context.details), 2)


class TestReceiptEndpoint(IntegrationTestCase):
	def _download(self, query, state=SUCCESS, entry="ACC-PAY-1"):
		with (
			patch(f"{MODULE}.resolve_status", return_value={"state": state}),
			patch.object(payment_status.frappe, "get_installed_apps", return_value=["frappe", "erpnext"]),
			patch(f"{MODULE}.get_receipt_entry", return_value=entry) as find,
			patch(f"{MODULE}.render_receipt", return_value="<p>receipt</p>"),
			patch(f"{MODULE}.get_pdf", return_value=b"%PDF"),
		):
			download_receipt(query)
		return find

	def test_a_paid_request_downloads_its_receipt(self):
		find = self._download(_query())
		find.assert_called_once_with("ACC-PRQ-1")
		self.assertEqual(frappe.local.response.type, "pdf")
		self.assertEqual(frappe.local.response.filename, "ACC-PAY-1.pdf")
		self.assertEqual(frappe.local.response.filecontent, b"%PDF")

	def test_no_receipt_without_a_received_payment(self):
		for query, state, entry in (
			(_query(), PENDING, "ACC-PAY-1"),
			(_query(), "failed", "ACC-PAY-1"),
			(_query(), SUCCESS, None),
			(_query("Note", "NOTE-1"), SUCCESS, "ACC-PAY-1"),
			(_query().replace("ACC-PRQ-1", "ACC-PRQ-2"), SUCCESS, "ACC-PAY-1"),
			("doctype=Payment+Request&docname=ACC-PRQ-1&_signature=forged", SUCCESS, "ACC-PAY-1"),
		):
			with self.assertRaises(frappe.DoesNotExistError, msg=(query, state, entry)):
				self._download(query, state, entry)

	def test_status_says_when_a_receipt_exists(self):
		with (
			patch.object(payment_status.frappe, "get_installed_apps", return_value=["frappe", "erpnext"]),
			patch(f"{MODULE}.get_receipt_entry", return_value="ACC-PAY-1"),
		):
			for state, expected in ((SUCCESS, True), ("partially_paid", True), (PENDING, False)):
				with (
					patch(f"{MODULE}.resolve_status", return_value={"state": state}),
					patch(f"{MODULE}.reconcile_reference_payments"),
				):
					self.assertEqual(get_status(_query())["has_receipt"], expected, state)


class TestReceiptPrintFormat(IntegrationTestCase):
	def test_the_print_format_follows_erpnext(self):
		with patch.object(payment_receipt.frappe, "get_installed_apps", return_value=["frappe"]):
			payment_receipt.setup_print_format()
		self.assertEqual(
			bool(frappe.db.exists("Print Format", payment_receipt.RECEIPT_FORMAT)), ERPNEXT_INSTALLED
		)


@skipUnless(ERPNEXT_INSTALLED, "the receipt prints an ERPNext Payment Entry")
class TestReceiptContent(IntegrationTestCase):
	def _paid_request(self, amount=None):
		company, customer, item, currency = (
			override_tests.TestPaymentRequestOverride._ensure_erpnext_fixtures()
		)
		invoice = frappe.new_doc("Sales Invoice")
		invoice.update({"customer": customer, "company": company, "currency": currency})
		invoice.append("items", {"item_code": item, "qty": 2, "rate": 75})
		invoice.insert()
		invoice.submit()
		request = erpnext_payment_request.make_payment_request(
			dt="Sales Invoice", dn=invoice.name, recipient_id=None, mute=1
		)
		request = frappe.get_doc(
			"Payment Request", request.get("name") if isinstance(request, dict) else request.name
		)
		request.flags.mute_email = 1
		if amount:
			request.grand_total = amount
			request.save()
		with patch.object(request, "set_payment_request_url"):
			request.submit()
		entry = request.create_payment_entry(submit=False)
		entry.reference_no = "pay_receipt1"
		entry.insert(ignore_permissions=True)
		entry.submit()
		return invoice, request, entry

	def test_receipt_shows_the_payment_and_its_fees(self):
		invoice, request, entry = self._paid_request()
		self.assertEqual(payment_receipt.get_receipt_entry(request.name), entry.name)

		receipt = payment_receipt.get_receipt_context(entry)
		self.assertEqual(
			(receipt.receipt_no, receipt.reference_name, receipt.payment_request, receipt.transaction_ref),
			(entry.name, invoice.name, request.name, "pay_receipt1"),
		)
		self.assertEqual(
			[(line.item_name, line.qty) for line in receipt.lines], [(invoice.items[0].item_name, 2)]
		)
		self.assertIn("150", receipt.amount)
		self.assertTrue(receipt.in_words)

		html = payment_receipt.render_receipt(entry.name)
		self.assertIn(entry.name, html)
		self.assertIn("pay_receipt1", html)
		self.assertIn("Received from", html)

		with _hooks("_student_rows"):
			html = payment_receipt.render_receipt(entry.name)
		self.assertIn("Priya S", html)
		self.assertIn("Roll No", html)
		self.assertNotIn("Received from", html)

	def test_a_cancelled_entry_gives_no_receipt(self):
		_invoice, request, entry = self._paid_request()
		entry.cancel()
		self.assertIsNone(payment_receipt.get_receipt_entry(request.name))

	def test_a_part_payment_shows_what_the_invoice_still_owes(self):
		_invoice, _request, entry = self._paid_request(amount=50)
		receipt = payment_receipt.get_receipt_context(entry)
		self.assertIn("50", receipt.amount)
		self.assertIn("100", receipt.balance_due)
		self.assertIn("Balance due as on", payment_receipt.render_receipt(entry.name))

	def test_a_foreign_currency_invoice_owes_in_its_account_currency(self):
		company, customer, item, currency = (
			override_tests.TestPaymentRequestOverride._ensure_erpnext_fixtures()
		)
		invoice = frappe.new_doc("Sales Invoice")
		invoice.update(
			{
				"customer": customer,
				"company": company,
				"currency": "USD" if currency != "USD" else "EUR",
				"conversion_rate": 83,
			}
		)
		invoice.append("items", {"item_code": item, "qty": 1, "rate": 100})
		# the fixture customer's receivable account is in the company currency
		with self.change_settings(
			"Accounts Settings", {"allow_multi_currency_invoices_against_single_party_account": 1}
		):
			invoice.insert()
			invoice.submit()

		self.assertEqual(invoice.party_account_currency, currency)
		fees = payment_receipt._fee_lines("Sales Invoice", invoice.name)
		self.assertEqual(fees["total"], frappe.utils.fmt_money(100, currency=invoice.currency))
		self.assertEqual(fees["balance_due"], frappe.utils.fmt_money(8300, currency=currency))

	def test_the_download_uses_the_sites_print_format(self):
		_invoice, _request, entry = self._paid_request()
		fmt = payment_receipt.RECEIPT_FORMAT
		original = frappe.db.get_value("Print Format", fmt, ["html", "disabled"], as_dict=True)
		self.addCleanup(frappe.db.set_value, "Print Format", fmt, original)
		frappe.db.set_value("Print Format", fmt, "html", "<p>College receipt {{ doc.name }}</p>")
		self.assertEqual(payment_receipt.render_receipt(entry.name), f"<p>College receipt {entry.name}</p>")

		frappe.db.set_value("Print Format", fmt, "disabled", 1)
		html = payment_receipt.render_receipt(entry.name)
		self.assertNotIn("College receipt", html)
		self.assertIn("pay_receipt1", html)

	def test_a_site_format_that_fails_still_gives_the_payer_a_receipt(self):
		_invoice, _request, entry = self._paid_request()
		fmt = payment_receipt.RECEIPT_FORMAT
		original = frappe.db.get_value("Print Format", fmt, "html")
		self.addCleanup(frappe.db.set_value, "Print Format", fmt, "html", original)
		# the desk passes print_settings; the payer's download does not
		frappe.db.set_value("Print Format", fmt, "html", "<p>{{ print_settings.font }}</p>")

		with patch.object(payment_receipt.frappe, "log_error") as log_error:
			html = payment_receipt.render_receipt(entry.name)
		self.assertIn("pay_receipt1", html)
		log_error.assert_called_once()
		self.assertIs(log_error.call_args.kwargs.get("defer_insert"), True)
