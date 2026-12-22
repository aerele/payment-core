# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE
#
# Temporary shim: redirects ERPNext's Payment Request gateway resolution from
# the `payments` app to payment_core, until ERPNext changes it upstream.
# Rebinding the two module-level resolver helpers is enough — ERPNext's own
# methods resolve them at call time. Only `create_subscription` needs a class
# override (its payments import is function-local). The class is registered
# via `extend_doctype_class` (see hooks.py) so this module loads with the
# Payment Request controller; ERPNext's controller file stays pristine.

import erpnext.accounts.doctype.payment_request.payment_request as erpnext_payment_request
import frappe
from frappe import _

from payment_core.api.subscriptions import create_gateway_subscription
from payment_core.gateway_accounts import get_gateway_account, uses_child_accounts
from payment_core.mode_of_payment import get_mode_of_payment_for_gateway
from payment_core.utils import get_payment_gateway_controller, is_v2_gateway


def erpnext_original(module, name):
	"""ERPNext's own function `name`, or None if ERPNext no longer has it.

	On a re-import the module already holds our wrapper, so unwrap it.
	"""
	current = getattr(module, name, None)
	return getattr(current, "erpnext_original", current)


_erpnext_get_gateway_details = erpnext_original(erpnext_payment_request, "get_gateway_details")


def get_gateway_details(args):  # nosemgrep: rules.overusing-args
	"""ERPNext develop returns nothing here without the `payments` app; on such
	sites payment_core holds the accounts and answers in the same shape."""
	# the replacement is process-wide: other sites in this worker may not have payment_core
	if "payment_core" not in frappe.get_installed_apps() or not uses_child_accounts():
		return _erpnext_get_gateway_details(args) if _erpnext_get_gateway_details else None
	if args.get("payment_gateway_account"):
		account = get_gateway_account(name=args.payment_gateway_account)
	else:
		account = get_gateway_account(
			company=args.get("company"),
			gateway=args.get("payment_gateway"),
			payment_account=args.get("payment_account"),
		)
	if not account:
		return None
	return frappe._dict(account, parent=account.gateway)


get_gateway_details.erpnext_original = _erpnext_get_gateway_details

_erpnext_get_default_gateway_account = erpnext_original(
	erpnext_payment_request, "get_default_gateway_account"
)


def get_default_gateway_account(company, currency=None, phone_number=None):
	"""The gateway a new Payment Request uses when the caller names none.

	ERPNext develop returns nothing here without the `payments` app; on such sites the
	same choice is made from payment_core's accounts.
	"""
	if "payment_core" not in frappe.get_installed_apps() or not uses_child_accounts():
		return (
			_erpnext_get_default_gateway_account(company, currency, phone_number)
			if _erpnext_get_default_gateway_account
			else None
		)
	# a settings read: portal users cannot read Payment Gateway, and ERPNext reads it the same way
	accounts = frappe.get_all(
		"Payment Gateway Account",
		filters={"parenttype": "Payment Gateway", "company": company},
		fields=["parent", "payment_account", "payment_channel", "message", "currency", "is_default"],
		order_by="is_default desc, creation asc",
	)
	# a phone gateway can only ask a number
	if accounts and accounts[0].is_default and (accounts[0].payment_channel != "Phone" or phone_number):
		return accounts[0]
	# nobody chose the others as the default, so one is only picked if it collects in the document's currency
	return next(
		(
			account
			for account in accounts
			if account.payment_channel != "Phone" and account.currency == currency
		),
		None,
	)


get_default_gateway_account.erpnext_original = _erpnext_get_default_gateway_account

erpnext_payment_request._get_payment_gateway_controller = get_payment_gateway_controller
erpnext_payment_request._is_v2_gateway = is_v2_gateway
# once ERPNext drops it nothing calls it, so only replace it while it exists
if _erpnext_get_gateway_details:
	erpnext_payment_request.get_gateway_details = get_gateway_details
if _erpnext_get_default_gateway_account:
	erpnext_payment_request.get_default_gateway_account = get_default_gateway_account


class PaymentRequest(erpnext_payment_request.PaymentRequest):
	"""Payment Request whose gateway resolution is owned by payment_core.

	Gateway resolution is redirected at module level (above); the class only
	overrides `create_subscription` (function-local payments import) and adds
	`validate` to stamp the gateway's Mode of Payment when the caller didn't
	set one — so it flows onto the Payment Entry through ERPNext's own copy
	in `create_payment_entry`.
	"""

	def validate(self):
		# stamp BEFORE super().validate() so ERPNext's own
		# validate_enabled_mode_of_payment also covers the stamped value
		self.set_default_mode_of_payment()
		super().validate()
		self.validate_gateway_account()

	def validate_gateway_account(self):
		"""ERPNext develop runs this check only with the `payments` app installed."""
		if self.payment_request_type != "Inward" or not uses_child_accounts():
			return
		if not self.get("payment_gateway") or not self.get("payment_account"):
			return
		if not get_gateway_account(
			company=self.company, gateway=self.payment_gateway, payment_account=self.payment_account
		):
			frappe.throw(
				_("Payment Account {0} is not configured under Payment Gateway {1} for company {2}").format(
					self.payment_account, self.payment_gateway, self.company
				),
				title=_("Invalid Payment Account"),
			)

	def set_default_mode_of_payment(self):
		"""Stamp the gateway's auto-created Mode of Payment when unset.

		ERPNext copies `self.mode_of_payment` onto the Payment Entry
		(payment_request.py create_payment_entry), which makes the gateway
		visible in Bank Reconciliation and POS reports. Only enabled Modes
		of Payment are stamped — a disabled one would make the Payment
		Entry fail after the buyer already paid.
		"""
		if self.mode_of_payment or not self.get("payment_gateway"):
			return
		mop = get_mode_of_payment_for_gateway(self.payment_gateway)
		if mop:
			self.mode_of_payment = mop

	def create_subscription(self, payment_provider, gateway_controller, data):
		# Dispatch via payment_core's registry, not payments.stripe_integration.
		return create_gateway_subscription(payment_provider, gateway_controller, data)
