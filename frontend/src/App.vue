<template>
	<main
		class="flex min-h-screen items-start justify-center bg-surface-gray-1 dark:bg-surface-base px-4 py-10 sm:items-center print:bg-white print:py-0"
	>
		<div
			class="w-full max-w-md rounded-xl border border-outline-gray-1 bg-surface-elevation-1 p-6 shadow-sm sm:p-8 print:border-0 print:shadow-none"
		>
			<div v-if="!status" class="flex flex-col items-center gap-3 py-10">
				<LoadingText :text="__('Checking your payment')" />
			</div>

			<template v-else>
				<div class="flex flex-col items-center text-center">
					<div
						:class="[
							'flex size-14 items-center justify-center rounded-full',
							view.tone,
						]"
					>
						<component
							:is="view.icon"
							:class="['size-7', { 'animate-spin': view.spin }]"
						/>
					</div>
					<h1 class="mt-4 text-xl font-semibold text-ink-gray-9">{{ view.title }}</h1>
					<p class="mt-2 text-p-base text-ink-gray-6">
						{{ status.message || view.text }}
					</p>
					<p v-if="amount" class="mt-5 text-3xl font-semibold text-ink-gray-9">
						{{ amount }}
					</p>
				</div>

				<dl
					v-if="details.length"
					class="mt-6 divide-y divide-outline-gray-1 border-y border-outline-gray-1"
				>
					<div
						v-for="row in details"
						:key="row.label"
						class="flex justify-between gap-4 py-2.5 text-base"
					>
						<dt class="shrink-0 text-ink-gray-5">{{ row.label }}</dt>
						<dd class="break-all text-right font-medium text-ink-gray-8">
							{{ row.value }}
						</dd>
					</div>
				</dl>

				<div class="mt-6 flex flex-col gap-2 print:hidden">
					<Button
						v-if="status.retry_url"
						variant="solid"
						size="md"
						:label="__('Try again')"
						@click="go(status.retry_url)"
					/>
					<Button
						v-if="status.state !== 'invalid'"
						:variant="status.retry_url ? 'subtle' : 'solid'"
						size="md"
						:label="__('Continue')"
						@click="go(status.redirect_to || '/')"
					/>
					<Button
						v-if="status.has_receipt"
						variant="subtle"
						size="md"
						:label="__('Download receipt')"
						@click="go(receiptUrl)"
					>
						<template #prefix><LucideDownload class="size-4" /></template>
					</Button>
					<!-- the receipt replaces Print once it exists -->
					<Button
						v-if="
							!status.has_receipt &&
							status.state !== 'invalid' &&
							status.state !== 'pending'
						"
						variant="ghost"
						size="md"
						:label="__('Print')"
						@click="print"
					>
						<template #prefix><LucidePrinter class="size-4" /></template>
					</Button>
				</div>
			</template>

			<p v-if="request.error" class="mt-4 text-center text-sm text-ink-red-4">
				{{ __("Could not reach the server. Retrying…") }}
			</p>
		</div>
	</main>
</template>

<script setup>
import { Button, createResource, LoadingText } from "frappe-ui";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import LucideBan from "~icons/lucide/ban";
import LucideCircleAlert from "~icons/lucide/circle-alert";
import LucideCircleCheck from "~icons/lucide/circle-check";
import LucideCircleDashed from "~icons/lucide/circle-dashed";
import LucideCircleX from "~icons/lucide/circle-x";
import LucideDownload from "~icons/lucide/download";
import LucideLink2Off from "~icons/lucide/link-2-off";
import LucideLoaderCircle from "~icons/lucide/loader-circle";
import LucidePrinter from "~icons/lucide/printer";
import LucideUndo2 from "~icons/lucide/undo-2";

import { formatAmount, formatDate } from "./format";
import { __ } from "./translate";

// confirming polls every 5 s for about two minutes, then asks the payer to come back
const POLL_MS = 5000;
const MAX_POLLS = 24;

const polls = ref(0);
const status = ref(null);
let timer = null;

const request = createResource({
	url: "payment_core.payment_status.get_status",
	method: "GET",
	params: { params: window.location.search.slice(1) },
	auto: true,
	onSuccess(data) {
		status.value = data;
	},
});

const VIEWS = {
	success: {
		icon: LucideCircleCheck,
		tone: "bg-surface-green-2 text-ink-green-3",
		title: __("Payment successful"),
		text: __("Thank you. Your payment has been received."),
	},
	partially_paid: {
		icon: LucideCircleDashed,
		tone: "bg-surface-amber-2 text-ink-amber-3",
		title: __("Partial payment received"),
		text: __("We received this amount. The balance is still due."),
	},
	pending: {
		icon: LucideLoaderCircle,
		spin: true,
		tone: "bg-surface-amber-2 text-ink-amber-3",
		title: __("Confirming your payment"),
		text: __("This usually takes a few seconds. Please keep this page open."),
	},
	failed: {
		icon: LucideCircleX,
		tone: "bg-surface-red-2 text-ink-red-4",
		title: __("Payment failed"),
		text: __("Your payment could not be completed."),
	},
	cancelled: {
		icon: LucideBan,
		tone: "bg-surface-gray-2 text-ink-gray-6",
		title: __("Payment cancelled"),
		text: __("This payment was cancelled."),
	},
	refunded: {
		icon: LucideUndo2,
		tone: "bg-surface-gray-2 text-ink-gray-6",
		title: __("Payment refunded"),
		text: __("This payment has been refunded."),
	},
	not_applied: {
		icon: LucideCircleAlert,
		tone: "bg-surface-amber-2 text-ink-amber-3",
		title: __("Payment received"),
		text: __(
			"We received your payment but could not apply it. It will be reviewed and you will be contacted."
		),
	},
	invalid: {
		icon: LucideLink2Off,
		tone: "bg-surface-gray-2 text-ink-gray-6",
		title: __("Invalid link"),
		text: __("This link is invalid."),
	},
};

const view = computed(() => {
	const current = VIEWS[status.value?.state] || VIEWS.invalid;
	if (status.value?.state === "pending" && polls.value >= MAX_POLLS) {
		return {
			...current,
			spin: false,
			text: __(
				"We are still confirming your payment. You can close this page and check again later."
			),
		};
	}
	return current;
});

const receiptUrl = `/api/method/payment_core.payment_status.download_receipt?params=${encodeURIComponent(
	window.location.search.slice(1)
)}`;

const amount = computed(() => formatAmount(status.value?.amount, status.value?.currency));

const details = computed(() => {
	const data = status.value || {};
	return [
		{ label: __("Reference"), value: data.reference },
		{ label: __("Order ID"), value: data.order_id },
		{ label: __("Payment ID"), value: data.payment_id },
		{ label: __("Method"), value: data.method },
		{ label: __("Date"), value: formatDate(data.paid_at) },
	].filter((row) => row.value);
});

watch(
	() => [status.value?.state, request.error],
	([state, error]) => {
		clearTimeout(timer);
		if ((state === "pending" || error) && polls.value < MAX_POLLS) {
			timer = setTimeout(() => {
				polls.value += 1;
				request.reload();
			}, POLL_MS);
		}
	}
);

onBeforeUnmount(() => clearTimeout(timer));

function go(url) {
	window.location.href = url;
}

function print() {
	window.print();
}
</script>
