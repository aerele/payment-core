# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

import frappe
from frappe.database.schema import add_column
from frappe.tests import IntegrationTestCase

from payment_core import gateway_accounts, overrides
from payment_core.gateway_accounts import (
	DOCTYPE,
	TABLE_FIELD,
	get_gateway_account,
	migrate_standalone_rows,
	remap_subscription_plans,
	setup,
	uses_child_accounts,
)
from payment_core.overrides import load_payment_request_overrides
from payment_core.tests.gateway_account_utils import make_gateway_account

CHILD_LAYOUT = uses_child_accounts()
ERPNEXT_INSTALLED = "erpnext" in frappe.get_installed_apps()

if ERPNEXT_INSTALLED:
	from payment_core.overrides.payment_request import erpnext_original

if CHILD_LAYOUT:
	import erpnext.accounts.doctype.payment_request.payment_request as erpnext_payment_request
	from erpnext.tests.utils import BootStrapTestData


class TestLayoutDecision(IntegrationTestCase):
	def _decide(self, apps, erpnext_ships_doctype):
		with (
			patch.object(gateway_accounts.frappe, "get_installed_apps", return_value=apps),
			patch.object(gateway_accounts.frappe, "get_app_path", return_value="/erpnext/pga.json"),
			patch.object(gateway_accounts.os.path, "exists", return_value=erpnext_ships_doctype),
		):
			return uses_child_accounts()

	def test_child_accounts_only_on_erpnext_without_its_own_doctype(self):
		self.assertTrue(self._decide(["frappe", "erpnext", "payment_core"], False))
		self.assertFalse(self._decide(["frappe", "erpnext", "payment_core"], True))
		self.assertFalse(self._decide(["frappe", "payment_core"], False))
		# the payments app owns this schema when installed
		self.assertFalse(self._decide(["frappe", "erpnext", "payments", "payment_core"], False))


class TestOverrideLoading(IntegrationTestCase):
	def setUp(self):
		patcher = patch.object(overrides, "_load_failed", False)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_a_broken_override_is_logged_once_and_never_breaks_the_request(self):
		with (
			patch.object(overrides.frappe, "get_installed_apps", return_value=["frappe", "erpnext"]),
			patch.object(overrides, "import_module", side_effect=ImportError("gone")) as load,
			patch.object(overrides.frappe, "log_error") as log_error,
		):
			load_payment_request_overrides()
			load_payment_request_overrides()

		load.assert_called_once()
		log_error.assert_called_once()

	@skipUnless(ERPNEXT_INSTALLED, "the override needs ERPNext")
	def test_erpnext_without_get_gateway_details(self):
		self.assertIsNone(erpnext_original(SimpleNamespace(), "get_gateway_details"))

		def original(args):
			pass

		def wrapper(args):
			pass

		wrapper.erpnext_original = original
		module = SimpleNamespace(get_gateway_details=original)
		self.assertIs(erpnext_original(module, "get_gateway_details"), original)
		module = SimpleNamespace(get_gateway_details=wrapper)
		self.assertIs(erpnext_original(module, "get_gateway_details"), original)


@skipUnless(CHILD_LAYOUT, "ERPNext ships its own Payment Gateway Account")
class TestChildGatewayAccounts(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.get_value("Company", {}):
			BootStrapTestData()
		cls.company = frappe.db.get_value("Company", {}, "name")
		abbr = frappe.db.get_value("Company", cls.company, "abbr")
		cls.cash = f"Cash - {abbr}"
		cls.other = frappe.db.get_value(
			"Account", {"company": cls.company, "is_group": 0, "name": ("!=", cls.cash)}
		)

	def _gateway(self):
		gateway = f"_Test PGA {frappe.generate_hash(length=6)}"
		frappe.get_doc({"doctype": "Payment Gateway", "gateway": gateway}).insert()
		return gateway

	def test_setup_provides_the_schema(self):
		self.assertEqual(frappe.db.get_value("DocType", DOCTYPE, ["custom", "istable"]), (1, 1))
		self.assertEqual(frappe.get_meta("Payment Gateway").get_field(TABLE_FIELD).options, DOCTYPE)
		for doctype, fieldname in (
			("Payment Request", "payment_gateway"),
			("Payment Request", "payment_account"),
			("Payment Request", "payment_url"),
			("Subscription Plan", "payment_gateway"),
		):
			self.assertTrue(frappe.get_meta(doctype).has_field(fieldname), (doctype, fieldname))

		setup()
		self.assertEqual(frappe.db.count("DocType", {"name": DOCTYPE}), 1)

	def test_one_row_per_company_and_currency(self):
		gateway = self._gateway()
		make_gateway_account(gateway, self.company, self.cash)
		with self.assertRaises(frappe.ValidationError):
			make_gateway_account(gateway, self.company, self.cash)

	def test_one_default_per_company_across_gateways(self):
		first, second = self._gateway(), self._gateway()
		first_row = make_gateway_account(first, self.company, self.cash, is_default=1)
		second_row = make_gateway_account(second, self.company, self.cash, is_default=1)

		self.assertEqual(frappe.db.get_value(DOCTYPE, first_row, "is_default"), 0)
		self.assertEqual(frappe.db.get_value(DOCTYPE, second_row, "is_default"), 1)
		self.assertEqual(get_gateway_account(company=self.company).gateway, second)

	def test_lookup_by_gateway_account_and_row_name(self):
		gateway = self._gateway()
		row = make_gateway_account(gateway, self.company, self.cash)

		by_gateway = get_gateway_account(company=self.company, gateway=gateway, payment_account=self.cash)
		self.assertEqual((by_gateway.gateway, by_gateway.payment_account), (gateway, self.cash))
		self.assertEqual(get_gateway_account(name=row).gateway, gateway)
		self.assertIsNone(get_gateway_account(company=self.company, gateway=gateway, payment_account="x"))

	def test_gateway_lookup_is_replaced_before_any_payment_request_loads(self):
		# make_payment_request asks for the gateway before it builds a Payment Request
		self.assertIn(
			"payment_core.overrides.load_payment_request_overrides", frappe.get_hooks("before_request")
		)
		self.assertIn("payment_core.overrides.load_payment_request_overrides", frappe.get_hooks("before_job"))
		load_payment_request_overrides()
		self.assertEqual(
			erpnext_payment_request.get_gateway_details.__module__, "payment_core.overrides.payment_request"
		)

	def test_payment_request_gets_the_gateway_and_rejects_a_foreign_account(self):
		gateway = self._gateway()
		make_gateway_account(gateway, self.company, self.cash)
		details = erpnext_payment_request.get_gateway_details(
			frappe._dict(company=self.company, payment_gateway=gateway)
		)
		self.assertEqual((details.parent, details.payment_account), (gateway, self.cash))

		pr = frappe.new_doc("Payment Request")
		pr.update(
			{
				"payment_request_type": "Inward",
				"company": self.company,
				"payment_gateway": gateway,
				"payment_account": self.other,
			}
		)
		with self.assertRaises(frappe.ValidationError):
			pr.validate_gateway_account()

	def test_standalone_rows_are_attached_to_their_gateway(self):
		gateway = self._gateway()
		# ERPNext's old column; a fresh site never had it, and the column list is cached
		add_column(DOCTYPE, "payment_gateway", "Data")
		frappe.client_cache.delete_value(f"table_columns::tab{DOCTYPE}")
		name = f"_Test old row {frappe.generate_hash(length=6)}"
		account = frappe.qb.DocType(DOCTYPE)
		(
			frappe.qb.into(account)
			.columns(account.name, account.payment_gateway, account.company, account.payment_account)
			.insert(name, gateway, self.company, self.cash)
		).run()

		migrate_standalone_rows()
		migrate_standalone_rows()

		row = frappe.db.get_value(DOCTYPE, name, ["parent", "parenttype", "parentfield", "idx"])
		self.assertEqual(row, (gateway, "Payment Gateway", TABLE_FIELD, 1))
		self.assertEqual(len(frappe.get_doc("Payment Gateway", gateway).get(TABLE_FIELD)), 1)

	def test_plans_pointing_to_a_deleted_account_row_are_cleared(self):
		gateway = self._gateway()
		plan = frappe.qb.DocType("Subscription Plan")
		orphan, current = (f"_Test plan {frappe.generate_hash(length=6)}" for _ in range(2))
		(
			frappe.qb.into(plan)
			.columns(plan.name, plan.plan_name, plan.payment_gateway)
			.insert(orphan, orphan, "_Test deleted account row")
			.insert(current, current, gateway)
		).run()

		remap_subscription_plans()

		self.assertIsNone(frappe.db.get_value("Subscription Plan", orphan, "payment_gateway"))
		self.assertEqual(frappe.db.get_value("Subscription Plan", current, "payment_gateway"), gateway)
