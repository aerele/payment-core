from importlib import import_module

import frappe

_load_failed = False


def load_payment_request_overrides():
	"""Load the Payment Request override before ERPNext code runs.

	It also replaces ERPNext module-level helpers such as `get_gateway_details`,
	which `make_payment_request` calls before any Payment Request controller (and
	so `extend_doctype_class`) has been loaded. Imported by name because the
	module imports ERPNext, which is not installed on every site.

	This runs on every request and job, so a failure is logged instead of raised:
	an ERPNext change that breaks the override must not take the whole site down.
	"""
	global _load_failed
	if _load_failed or "erpnext" not in frappe.get_installed_apps():
		return
	try:
		import_module("payment_core.overrides.payment_request")
	except Exception:
		# a failed import is retried by Python every time; log it once per process
		_load_failed = True
		frappe.log_error(title="Payment Core: Payment Request override not loaded")
