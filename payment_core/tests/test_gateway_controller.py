# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from payment_core import utils


def _gateway(name, settings=None, controller=None):
	"""A Payment Gateway row; ToDo stands in for a settings doctype with a record per account."""
	if frappe.db.exists("Payment Gateway", name):
		frappe.delete_doc("Payment Gateway", name, force=True)
	return frappe.get_doc(
		{
			"doctype": "Payment Gateway",
			"gateway": name,
			"gateway_settings": settings,
			"gateway_controller": controller,
		}
	).insert()


class TestGatewayController(IntegrationTestCase):
	def setUp(self):
		self.account = frappe.get_doc({"doctype": "ToDo", "description": "an account"}).insert()

	def test_a_gateway_row_loads_its_settings_record(self):
		_gateway("_Test Account Gateway", "ToDo", self.account.name)
		self.assertEqual(
			utils.get_payment_gateway_controller("_Test Account Gateway").name, self.account.name
		)

	def test_a_single_settings_doctype_loads_without_a_record(self):
		_gateway("_Test Single Gateway", "System Settings")
		self.assertEqual(
			utils.get_payment_gateway_controller("_Test Single Gateway").doctype, "System Settings"
		)

	def test_settings_with_a_record_per_account_need_the_record(self):
		_gateway("_Test Recordless Gateway", "ToDo")
		with self.assertRaisesRegex(frappe.ValidationError, "Settings not found"):
			utils.get_payment_gateway_controller("_Test Recordless Gateway")

	def test_the_checkout_url_comes_from_the_gateway_rows_record(self):
		_gateway("_Test Account Gateway", "ToDo", self.account.name)
		controller = MagicMock()
		controller.get_payment_url.return_value = "/checkout"
		with patch.object(utils, "get_payment_gateway_controller", return_value=controller) as load:
			url = utils.get_checkout_url(payment_gateway="_Test Account Gateway", amount="10")
		load.assert_called_once_with("_Test Account Gateway")
		self.assertEqual(url, "/checkout")
		controller.get_payment_url.assert_called_once_with(
			payment_gateway="_Test Account Gateway", amount="10"
		)
