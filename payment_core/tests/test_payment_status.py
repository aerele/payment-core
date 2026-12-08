# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import urlsplit

import frappe
from frappe.tests import IntegrationTestCase

from payment_core import payment_status
from payment_core.mode import ledger_installed
from payment_core.payment_status import (
	CANCELLED,
	FAILED,
	INVALID,
	PARTIALLY_PAID,
	PENDING,
	SUCCESS,
	get_payment_status_url,
	get_status,
	resolve_status,
	verify_params,
)
from payment_core.utils import create_payment_transaction

MODULE = "payment_core.payment_status"


def _query(url):
	return urlsplit(url).query


def _provider(state, **values):
	return lambda reference_doctype, reference_docname, transaction: {"state": state, **values}


class TestSignedLink(IntegrationTestCase):
	def test_link_round_trip(self):
		url = get_payment_status_url("Note", "NOTE-1", transaction="PAY-1", redirect_to="/orders")
		self.assertTrue(urlsplit(url).path.endswith("/payment-status"))
		self.assertEqual(
			verify_params(_query(url)),
			{"doctype": "Note", "docname": "NOTE-1", "transaction": "PAY-1", "redirect_to": "/orders"},
		)

	def test_a_changed_or_unsigned_link_is_rejected(self):
		query = _query(get_payment_status_url("Note", "NOTE-1", redirect_to="/orders"))
		self.assertIsNone(verify_params(query.replace("NOTE-1", "NOTE-2")))
		self.assertIsNone(verify_params(query.replace("%2Forders", "%2Fadmin")))
		self.assertIsNone(verify_params(query.split("&_signature=")[0]))
		self.assertIsNone(verify_params(""))

	def test_a_non_ascii_signature_is_rejected(self):
		query = _query(get_payment_status_url("Note", "NOTE-1")).split("&_signature=")[0]
		self.assertIsNone(verify_params(f"{query}&_signature=é"))
		self.assertEqual(get_status(f"{query}&_signature=é"), {"state": INVALID})

	def test_an_offsite_redirect_never_enters_the_link(self):
		query = _query(get_payment_status_url("Note", "NOTE-1", redirect_to="https://evil.example"))
		self.assertNotIn("redirect_to", verify_params(query))


class TestStatusSources(IntegrationTestCase):
	def test_a_provider_hook_answers_first(self):
		with patch.object(payment_status.frappe, "get_hooks", return_value=["provider.status"]):
			with patch.object(payment_status.frappe, "get_attr", return_value=_provider(SUCCESS, amount=10)):
				status = resolve_status("Note", "NOTE-1")
		self.assertEqual((status["state"], status["amount"]), (SUCCESS, 10))

	def test_a_broken_provider_is_logged_and_skipped(self):
		def broken(*args):
			raise ValueError("provider down")

		with (
			patch.object(payment_status.frappe, "get_hooks", return_value=["provider.broken", "provider.ok"]),
			patch.object(payment_status.frappe, "get_attr", side_effect=[broken, _provider(PENDING)]),
			patch.object(payment_status.frappe, "log_error") as log_error,
		):
			status = resolve_status("Note", "NOTE-1")
		log_error.assert_called_once()
		self.assertEqual(status["state"], PENDING)

	def test_only_page_fields_leave_the_server(self):
		provider = _provider(
			FAILED,
			amount=10,
			payer_email="payer@example.com",
			error_message="card declined by issuer",
			retry_url="javascript:alert(1)",
		)
		with (
			patch.object(payment_status.frappe, "get_hooks", return_value=["provider.status"]),
			patch.object(payment_status.frappe, "get_attr", return_value=provider),
		):
			status = resolve_status("Note", "NOTE-1")
		self.assertEqual(set(status), {"state", *payment_status.FIELDS})
		self.assertIsNone(status["retry_url"])

	def test_an_unknown_state_from_a_provider_falls_through(self):
		with (
			patch.object(payment_status.frappe, "get_hooks", return_value=["provider.status"]),
			patch.object(payment_status.frappe, "get_attr", return_value=_provider("mystery")),
			patch(f"{MODULE}._transaction_status", return_value=None),
			patch(f"{MODULE}._payment_request_status", return_value=None),
		):
			self.assertIsNone(resolve_status("Note", "NOTE-1"))

	def test_a_failing_builtin_source_is_logged_and_skipped(self):
		with (
			patch(f"{MODULE}._transaction_status", side_effect=ValueError("db down")),
			patch(f"{MODULE}._payment_request_status", return_value={"state": PENDING}),
			patch.object(payment_status.frappe, "log_error") as log_error,
		):
			status = resolve_status("Note", "NOTE-1")
		log_error.assert_called_once()
		self.assertEqual(status["state"], PENDING)

	def test_payment_request_states(self):
		def status_for(pr_status, docstatus=1, party_account_currency="INR"):
			pr = frappe._dict(
				status=pr_status,
				grand_total=250,
				outstanding_amount=100,
				currency="INR",
				party_account_currency=party_account_currency,
				payment_url="https://pay.example/retry",
				docstatus=docstatus,
			)
			with (
				patch.object(payment_status.frappe, "get_installed_apps", return_value=["frappe", "erpnext"]),
				patch.object(payment_status.frappe.db, "get_value", return_value=pr),
			):
				return payment_status._payment_request_status("Payment Request", "ACC-PRQ-1")

		self.assertEqual(status_for("Paid")["state"], SUCCESS)
		self.assertEqual(status_for("Initiated")["state"], PENDING)
		failed = status_for("Failed")
		self.assertEqual((failed["state"], failed["retry_url"]), (FAILED, "https://pay.example/retry"))
		self.assertIsNone(status_for("Paid", docstatus=0))
		self.assertEqual(status_for("Cancelled", docstatus=2)["state"], CANCELLED)
		partial = status_for("Partially Paid")
		self.assertEqual((partial["state"], partial["amount"]), (PARTIALLY_PAID, 150))
		# outstanding is in another currency, so the paid part is unknown
		self.assertIsNone(status_for("Partially Paid", party_account_currency="USD")["amount"])
		self.assertIsNone(payment_status._payment_request_status("Note", "NOTE-1"))


@skipUnless(ledger_installed(), "shared ledger not installed (gateway-only site)")
class TestTransactionStatus(IntegrationTestCase):
	def _transaction(self, status, **values):
		reference = frappe.get_doc({"doctype": "Note", "title": frappe.generate_hash(length=8)}).insert().name
		transaction = create_payment_transaction(
			reference_doctype="Note", reference_docname=reference, gateway="Stripe:Test", amount=120
		).name
		frappe.db.set_value("Payment Transaction", transaction, {"status": status, **values})
		return reference, transaction

	def test_states_and_fields_come_from_the_transaction(self):
		reference, _transaction = self._transaction(
			"Paid", provider_transaction_id="pay_1", order_id="order_1", payment_method="UPI"
		)
		status = resolve_status("Note", reference)
		self.assertEqual(status["state"], SUCCESS)
		self.assertEqual(
			(
				status["reference"],
				status["amount"],
				status["order_id"],
				status["payment_id"],
				status["method"],
			),
			(reference, 120, "order_1", "pay_1", "UPI"),
		)
		reference, _transaction = self._transaction("Partially Paid", outstanding_amount=70)
		status = resolve_status("Note", reference)
		# the paid part, never the full amount
		self.assertEqual((status["state"], status["amount"]), (PARTIALLY_PAID, 50))
		for transaction_status, state in (
			("Initiated", PENDING),
			("Refunded", "refunded"),
			("Cancelled", "cancelled"),
		):
			reference, _transaction = self._transaction(transaction_status)
			self.assertEqual(resolve_status("Note", reference)["state"], state, transaction_status)

	def test_a_failed_payment_offers_its_checkout_again(self):
		reference, _transaction = self._transaction("Failed", checkout_url="https://pay.example/c/1")
		self.assertEqual(resolve_status("Note", reference)["retry_url"], "https://pay.example/c/1")

	def test_a_named_transaction_must_belong_to_the_reference(self):
		reference, transaction = self._transaction("Paid")
		other, _other_transaction = self._transaction("Paid")
		self.assertEqual(resolve_status("Note", reference, transaction)["state"], SUCCESS)
		self.assertIsNone(payment_status._transaction_status("Note", other, transaction))


class TestStatusEndpoint(IntegrationTestCase):
	def test_bad_links_and_unknown_references_look_the_same(self):
		with patch(f"{MODULE}.resolve_status", return_value=None):
			unknown = get_status(_query(get_payment_status_url("Note", "NOTE-404")))
		self.assertEqual(unknown, {"state": INVALID})
		self.assertEqual(get_status("doctype=Note&docname=NOTE-1&_signature=forged"), {"state": INVALID})

	def test_pending_rechecks_the_gateway_once(self):
		query = _query(get_payment_status_url("Note", "NOTE-1", redirect_to="/orders"))
		with (
			patch(f"{MODULE}.resolve_status", side_effect=[{"state": PENDING}, {"state": SUCCESS}]),
			patch(f"{MODULE}.reconcile_reference_payments") as reconcile,
		):
			status = get_status(query)
		reconcile.assert_called_once_with("Note", "NOTE-1", retries=0, delay=0)
		self.assertEqual(status, {"state": SUCCESS, "redirect_to": "/orders", "has_receipt": False})

	def test_settled_payments_are_not_rechecked(self):
		with (
			patch(f"{MODULE}.resolve_status", return_value={"state": SUCCESS}),
			patch(f"{MODULE}.reconcile_reference_payments") as reconcile,
		):
			get_status(_query(get_payment_status_url("Note", "NOTE-1")))
		reconcile.assert_not_called()
