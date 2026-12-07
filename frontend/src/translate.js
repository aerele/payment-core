// Strings are sent translated in the page's boot data (window.translations).
export function __(message, replace = []) {
	const translated = window.translations?.[message] || message;
	return translated.replace(/{(\d+)}/g, (match, index) => replace[index] ?? match);
}
