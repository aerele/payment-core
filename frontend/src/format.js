const locale = () => window.lang || navigator.language;

export function formatAmount(amount, currency) {
	if (amount == null) return "";
	try {
		return new Intl.NumberFormat(locale(), { style: "currency", currency }).format(amount);
	} catch {
		// an unknown currency code: show the plain number with its code
		return `${new Intl.NumberFormat(locale()).format(amount)} ${currency || ""}`.trim();
	}
}

// paid_at is the site's local time without a zone; show it as is
export function formatDate(value) {
	if (!value) return "";
	const [date, time = "00:00:00"] = String(value).split(" ");
	const [year, month, day] = date.split("-").map(Number);
	const [hour, minute] = time.split(":").map(Number);
	if (!year || !month || !day) return value;
	return new Intl.DateTimeFormat(locale(), {
		dateStyle: "medium",
		timeStyle: "short",
		timeZone: "UTC",
	}).format(new Date(Date.UTC(year, month - 1, day, hour || 0, minute || 0)));
}
