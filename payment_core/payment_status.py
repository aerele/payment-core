# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

"""The shared payment status page (`/payment-status`).

Provider apps send the payer here after a payment. The link is signed with
the site secret, so its parameters cannot be changed or guessed, and every
value the page shows is read from the database, never from the URL.

The status comes from the first source that answers:

1. ``payment_status_providers`` hooks: ``fn(reference_doctype,
   reference_docname, transaction) -> dict | None``, for flows that keep
   their own records (e.g. a provider's checkout log).
2. The latest Payment Transaction of the reference (full-ledger sites).
3. The Payment Request itself (ERPNext, gateway-only sites).
"""

import hashlib
import hmac
from urllib.parse import parse_qsl, urlencode

import frappe
from frappe.rate_limiter import rate_limit
from frappe.utils import get_url
from frappe.utils.pdf import get_pdf
from frappe.utils.verified_command import get_secret

from payment_core.payment_ledger.status_flow import PaymentTransactionStatus
from payment_core.payment_receipt import get_receipt_entry, render_receipt
from payment_core.utils import reconcile_reference_payments, safe_redirect_to

STATUS_HOOK = "payment_status_providers"
SIGNATURE_KEY = "_signature"

SUCCESS = "success"
PARTIALLY_PAID = "partially_paid"
PENDING = "pending"
FAILED = "failed"
CANCELLED = "cancelled"
REFUNDED = "refunded"
NOT_APPLIED = "not_applied"
INVALID = "invalid"
STATES = (SUCCESS, PARTIALLY_PAID, PENDING, FAILED, CANCELLED, REFUNDED, NOT_APPLIED)
# a receipt is offered only once money was received
RECEIPT_STATES = (SUCCESS, PARTIALLY_PAID)

# what the page may show; payer details and gateway error text never leave the server
FIELDS = (
	"reference",
	"amount",
	"currency",
	"order_id",
	"payment_id",
	"method",
	"paid_at",
	"message",
	"retry_url",
)

TRANSACTION_STATES = {
	PaymentTransactionStatus.PAID: SUCCESS,
	PaymentTransactionStatus.PARTIALLY_PAID: PARTIALLY_PAID,
	PaymentTransactionStatus.FAILED: FAILED,
	PaymentTransactionStatus.CANCELLED: CANCELLED,
	PaymentTransactionStatus.REFUNDED: REFUNDED,
}
PAYMENT_REQUEST_STATES = {
	"Paid": SUCCESS,
	"Partially Paid": PARTIALLY_PAID,
	"Failed": FAILED,
	"Cancelled": CANCELLED,
}


def get_payment_status_url(reference_doctype, reference_docname, transaction=None, redirect_to=None):
	"""Signed link to the status page for a payment reference."""
	params = {"doctype": reference_doctype, "docname": reference_docname}
	if transaction:
		params["transaction"] = transaction
	if redirect_to := safe_redirect_to(redirect_to):
		params["redirect_to"] = redirect_to
	query = urlencode(params)
	return get_url(f"/payment-status?{query}&{SIGNATURE_KEY}={_sign(query)}")


@frappe.whitelist(  # nosemgrep: rules.security.guest-whitelisted-method
	methods=["GET"],
	allow_guest=True,
)
@rate_limit(limit=30, seconds=60)
def get_status(params: str) -> dict:
	"""The payment status behind a signed status-page query string.

	A bad signature, an unknown reference and a source error all answer
	``{"state": "invalid"}``, so the endpoint never reveals what exists.
	"""
	values = verify_params(params)
	if not values or not values.get("doctype") or not values.get("docname"):
		return {"state": INVALID}

	status = resolve_status(values["doctype"], values["docname"], values.get("transaction"))
	if status and status["state"] == PENDING:
		# one re-check with the gateway per poll, as the payment-success page does;
		# GET requests commit only on request, and settlement writes must survive
		frappe.local.flags.commit = True
		reconcile_reference_payments(values["doctype"], values["docname"], retries=0, delay=0)
		status = resolve_status(values["doctype"], values["docname"], values.get("transaction"))
	if not status:
		return {"state": INVALID}

	status["redirect_to"] = safe_redirect_to(values.get("redirect_to"))
	status["has_receipt"] = bool(_receipt_entry(values, status))
	return status


@frappe.whitelist(  # nosemgrep: rules.security.guest-whitelisted-method
	methods=["GET"],
	allow_guest=True,
)
@rate_limit(limit=30, seconds=60)
def download_receipt(params: str):
	"""The payment receipt PDF behind a signed status-page query string."""
	values = verify_params(params) or {}
	status = (
		resolve_status(values["doctype"], values["docname"], values.get("transaction"))
		if values.get("doctype") and values.get("docname")
		else None
	)
	entry = _receipt_entry(values, status)
	if not entry:
		raise frappe.DoesNotExistError
	frappe.local.response.filename = f"{entry}.pdf"
	frappe.local.response.filecontent = get_pdf(render_receipt(entry))
	frappe.local.response.type = "pdf"


def _receipt_entry(values, status):
	"""The Payment Entry a paid Payment Request's receipt is printed from, or None."""
	if (
		not values
		or not status
		or status["state"] not in RECEIPT_STATES
		or values.get("doctype") != "Payment Request"
		or "erpnext" not in frappe.get_installed_apps()
	):
		return None
	return get_receipt_entry(values["docname"])


def verify_params(params):
	"""The parameters of a signed query string, or None when it was not signed here."""
	params = (params or "").lstrip("?")
	query, separator, signature = params.rpartition(f"&{SIGNATURE_KEY}=")
	# bytes: compare_digest raises TypeError on a str with non-ASCII characters
	if not separator or not hmac.compare_digest(signature.encode(), _sign(query).encode()):
		return None
	return dict(parse_qsl(query))


def resolve_status(reference_doctype, reference_docname, transaction=None):
	"""The status from the first source that knows the reference, or None."""
	for method in frappe.get_hooks(STATUS_HOOK):
		try:
			status = frappe.get_attr(method)(reference_doctype, reference_docname, transaction)
		except Exception:
			# one broken provider must not take the page down for every other payment
			frappe.log_error(title="Payment status provider failed", reference_doctype=reference_doctype)
			continue
		if status:
			return _clean(status)
	for source in (_transaction_status, _payment_request_status):
		try:
			status = source(reference_doctype, reference_docname, transaction)
		except Exception:
			frappe.log_error(title="Payment status source failed", reference_doctype=reference_doctype)
			continue
		if status := _clean(status):
			return status
	return None


def _transaction_status(reference_doctype, reference_docname, transaction=None):
	if not frappe.db.table_exists("Payment Transaction"):
		return None
	# the signed link already proves the payer was sent to this reference, so
	# reads here skip document permissions: the page is open to guests
	filters = {"reference_doctype": reference_doctype, "reference_docname": reference_docname}
	if transaction:
		filters["name"] = transaction
	row = frappe.db.get_value(
		"Payment Transaction",
		filters,
		[
			"status",
			"amount",
			"outstanding_amount",
			"currency",
			"order_id",
			"provider_transaction_id",
			"payment_method",
			"paid_at",
			"checkout_url",
		],
		as_dict=True,
		# creation, not modified: status writes keep modified untouched
		order_by="creation desc",
	)
	if not row:
		return None
	state = TRANSACTION_STATES.get(row.status, PENDING)
	# the paid part, as for a Payment Request; both are in the transaction currency
	amount = row.amount - row.outstanding_amount if state == PARTIALLY_PAID else row.amount
	return {
		"state": state,
		"reference": reference_docname,
		"amount": amount,
		"currency": row.currency,
		"order_id": row.order_id,
		"payment_id": row.provider_transaction_id,
		"method": row.payment_method,
		"paid_at": row.paid_at,
		"retry_url": row.checkout_url
		if state == FAILED and not _reference_paid(reference_doctype, reference_docname)
		else None,
	}


def _reference_paid(reference_doctype, reference_docname):
	return bool(
		frappe.db.exists(
			"Payment Transaction",
			{
				"reference_doctype": reference_doctype,
				"reference_docname": reference_docname,
				"status": ("in", PaymentTransactionStatus.SETTLED),
			},
		)
	)


def _payment_request_status(reference_doctype, reference_docname, transaction=None):
	if reference_doctype != "Payment Request" or "erpnext" not in frappe.get_installed_apps():
		return None
	pr = frappe.db.get_value(
		"Payment Request",
		reference_docname,
		[
			"status",
			"grand_total",
			"outstanding_amount",
			"currency",
			"party_account_currency",
			"payment_url",
			"docstatus",
		],
		as_dict=True,
	)
	# a cancelled request (docstatus 2) still answers "cancelled"; only drafts are unknown
	if not pr or pr.docstatus == 0:
		return None
	state = PAYMENT_REQUEST_STATES.get(pr.status, PENDING)
	amount = pr.grand_total
	if state == PARTIALLY_PAID:
		# the paid part, never the full total; outstanding is kept in the party account currency
		amount = (
			pr.grand_total - pr.outstanding_amount
			if (pr.party_account_currency or pr.currency) == pr.currency
			else None
		)
	return {
		"state": state,
		"reference": reference_docname,
		"amount": amount,
		"currency": pr.currency,
		"retry_url": pr.payment_url if state == FAILED else None,
	}


def _clean(status):
	"""Only the fields the page may show, or None for an unknown state."""
	if not status or status.get("state") not in STATES:
		return None
	clean = {"state": status["state"]}
	for field in FIELDS:
		clean[field] = status.get(field) or None
	retry_url = clean["retry_url"]
	if retry_url and not (retry_url.startswith(("https://", "http://")) or safe_redirect_to(retry_url)):
		clean["retry_url"] = None
	return clean


def _sign(message):
	# the same HMAC as frappe.utils.verified_command, which renders a web page on
	# failure instead of returning
	return hmac.new(get_secret().encode(), message.encode(), digestmod=hashlib.sha512).hexdigest()
