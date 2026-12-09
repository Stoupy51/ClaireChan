export const $ = (id) => document.getElementById(id);

export function element(tag, className, text) {
	const node = document.createElement(tag);
	if (className) node.className = className;
	if (text !== undefined) node.textContent = text;
	return node;
}

// Drawer, composer, microphone

export function closeDrawer() {
	$("drawer").classList.remove("open");
	$("scrim").classList.remove("open");
}

export function grow() {
	const text = $("text");
	text.style.height = "auto";
	text.style.height = `${Math.min(text.scrollHeight, 160)}px`;
}
