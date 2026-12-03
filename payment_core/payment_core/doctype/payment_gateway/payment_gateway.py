# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

from frappe.model.document import Document

from payment_core.gateway_accounts import validate_gateway


class PaymentGateway(Document):
	def validate(self):
		validate_gateway(self)
