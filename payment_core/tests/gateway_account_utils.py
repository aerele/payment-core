# Copyright (c) Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import frappe

from payment_core.gateway_accounts import DOCTYPE, TABLE_FIELD, uses_child_accounts


def make_gateway_account(gateway, company, payment_account, **values):
	"""Add a gateway account on either ERPNext layout and return its row name."""
	if not uses_child_accounts():
		return (
			frappe.get_doc(
				{
					"doctype": DOCTYPE,
					"payment_gateway": gateway,
					"company": company,
					"payment_account": payment_account,
					**values,
				}
			)
			.insert()
			.name
		)
	doc = frappe.get_doc("Payment Gateway", gateway)
	row = doc.append(TABLE_FIELD, {"company": company, "payment_account": payment_account, **values})
	doc.save()
	return row.name


def update_gateway_account(name, **values):
	"""Change a gateway account on either ERPNext layout, through its owning document."""
	if not uses_child_accounts():
		doc = frappe.get_doc(DOCTYPE, name)
		doc.update(values)
		doc.save()
		return
	doc = frappe.get_doc("Payment Gateway", frappe.db.get_value(DOCTYPE, name, "parent"))
	next(row for row in doc.get(TABLE_FIELD) if row.name == name).update(values)
	doc.save()
