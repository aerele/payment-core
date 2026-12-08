app_name = "payment_core"
app_title = "Payment Core"
app_publisher = "Aerele Technologies"
app_description = "Shared payment gateway core logic for Frappe payment apps"
app_email = "integrations-support@aerele.in"
app_license = "mit"

# Installation
# ------------
before_install = "payment_core.install.before_install"
after_install = "payment_core.install.after_install"
before_uninstall = "payment_core.install.before_uninstall"

# Gateway-only mode: suppress the shared ledger from schema sync, purge leftovers.
before_migrate = ["payment_core.ledger_gate.suppress_ledger_module"]
after_migrate = [
	"payment_core.ledger_gate.purge_ledger",
	"payment_core.gateway_accounts.setup",
	"payment_core.onboarding.sync_onboarding_steps",
	"payment_core.payment_receipt.setup_print_format",
]
after_sync = [
	"payment_core.ledger_gate.purge_ledger",
	"payment_core.gateway_accounts.setup",
	"payment_core.onboarding.sync_onboarding_steps",
	"payment_core.payment_receipt.setup_print_format",
]
# ERPNext installed after payment_core: give it the gateway account schema and receipt it expects
after_app_install = [
	"payment_core.gateway_accounts.after_app_install",
	"payment_core.payment_receipt.after_app_install",
]

# the payment receipt template reads its data through this
jinja = {"methods": ["payment_core.payment_receipt.get_receipt_context"]}

before_request = ["payment_core.overrides.load_payment_request_overrides"]
before_job = ["payment_core.overrides.load_payment_request_overrides"]

# Payment status page (/payment-status): provider apps may answer for their own
# flows with payment_status_providers = ["app.module.fn"], where
# fn(reference_doctype, reference_docname, transaction) returns a status dict or None.
# See payment_core.payment_status.

# Web Form payments, plus the ERPNext-only Payment Request extension.
extend_doctype_class = {
	"Web Form": "payment_core.overrides.payment_webform.PaymentWebForm",
	"Payment Request": "payment_core.overrides.payment_request.PaymentRequest",
}
override_whitelisted_methods = {
	"frappe.website.doctype.web_form.web_form.accept": "payment_core.overrides.payment_webform.accept"
}

# Hook on document methods and events
doc_events = {
	"Custom Field": {
		"on_trash": "payment_core.field_mapping.on_custom_field_trash",
	},
	"Payment Gateway": {
		"on_update": [
			"payment_core.gateway_accounts.clear_other_defaults",
			"payment_core.mode_of_payment.sync_for_gateway",
		],
	},
	"Payment Gateway Account": {
		"on_update": "payment_core.mode_of_payment.sync_for_gateway_account",
	},
	"Payment Transaction": {
		"on_update": "payment_core.notifications.on_transaction_update",
	},
}

# Apps
# ------------------


# Each item in the list will be shown as an app in the apps page
add_to_apps_screen = [
	{
		"name": "payment_core",
		"logo": "/assets/payment_core/images/payment_core-logo.png",
		"title": "Payment Core",
		"route": "/app/payment-core",
	}
]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/payment_core/css/payment_core.css"
app_include_js = "/assets/payment_core/js/payment_reference_button.js"

# include js, css files in header of web template
# web_include_css = "/assets/payment_core/css/payment_core.css"
# web_include_js = "/assets/payment_core/js/payment_core.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "payment_core/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
doctype_list_js = {"Payment Field Mapping": "public/js/payment_field_mapping_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "payment_core/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# (the Payment Analytics workspace block ships as a Custom HTML Block fixture)
importable_doctypes = ["Custom HTML Block"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "payment_core.utils.jinja_methods",
# 	"filters": "payment_core.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "payment_core.install.before_install"
# after_install = "payment_core.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "payment_core.uninstall.before_uninstall"
# after_uninstall = "payment_core.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "payment_core.utils.before_app_install"
# after_app_install = "payment_core.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "payment_core.utils.before_app_uninstall"
# after_app_uninstall = "payment_core.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "payment_core.build.after_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "payment_core.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"payment_core.tasks.all"
# 	],
# 	"daily": [
# 		"payment_core.tasks.daily"
# 	],
# 	"hourly": [
# 		"payment_core.tasks.hourly"
# 	],
# 	"weekly": [
# 		"payment_core.tasks.weekly"
# 	],
# 	"monthly": [
# 		"payment_core.tasks.monthly"
# 	],
# }

# Testing
# -------

before_tests = "payment_core.tests.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "payment_core.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "payment_core.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "payment_core.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["payment_core.utils.before_request"]
# after_request = ["payment_core.utils.after_request"]

# Job Events
# ----------
# before_job = ["payment_core.utils.before_job"]
# after_job = ["payment_core.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"payment_core.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

# Require all whitelisted methods to have type annotations
require_type_annotated_api_methods = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

# Scheduler Events
# ---------------
scheduler_events = {
	"daily": [
		"payment_core.tasks.reconcile_stale_transactions",
	],
}

# -----
# Boot: advertise mapped doctypes for the desk payment action
extend_bootinfo = ["payment_core.boot.extend_bootinfo"]
