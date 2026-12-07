import vue from "@vitejs/plugin-vue";
import frappeui from "frappe-ui/vite";
import { lucideIconsPlugin } from "frappe-ui/vite/lucideIconsPlugin";
import { defineConfig } from "vite";

export default defineConfig({
	plugins: [
		frappeui({
			frontendRoute: "/payment-status",
			// explicit, like CRM and LMS: inferring it needs the app checked out as apps/payment_core
			buildConfig: { indexHtmlPath: "../payment_core/www/payment-status.html" },
		}),
		// icons are imported explicitly (~icons/lucide/<name>), so only the resolver is needed
		lucideIconsPlugin(),
		vue(),
	],
});
