// @ts-check

/**
 * A page's element by its id, typed as what the caller declares for the constant that takes it (`@type {HTMLInputElement}`)
 * @template {HTMLElement} [T=HTMLElement]
 * @param {string} id
 * @returns {T}
 */
export const $ = (id) => /** @type {T} */ (document.getElementById(id));

/**
 * @template {keyof HTMLElementTagNameMap} K
 * @param {K} tag
 * @param {string} [className]
 * @param {string} [text]
 * @returns {HTMLElementTagNameMap[K]}
 */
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
	if (CSS.supports("field-sizing", "content")) return;
	/** @type {HTMLTextAreaElement} */
	const text = $("text");
	text.style.height = "auto";
	text.style.height = `${Math.min(text.scrollHeight, 160)}px`;
}
