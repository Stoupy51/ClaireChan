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

export const PHONE = matchMedia("(max-width: 760px)");

/**
 * @param {HTMLElement} surface
 * @param {{left: () => void, right: () => void, down?: () => void}} actions
 */
export function onSwipe(surface, actions) {
	let start = null;
	surface.addEventListener("touchstart", (event) => {
		start = null;
		if (event.touches.length !== 1 || window.visualViewport?.scale > 1 || !window.getSelection().isCollapsed) return;
		const target = /** @type {Element} */ (event.target);
		if (target.closest("input, textarea, select, [contenteditable], [popover], #mic, #child-grip, .board, .map-tools")) return;
		const row = target.closest("pre, .table, .table-wrap, .where, .attachments");
		if (row && row.scrollWidth > row.clientWidth) return;
		const { clientX, clientY } = event.touches[0];
		start = { clientX, clientY };
	}, { passive: true });
	surface.addEventListener("touchmove", (event) => {
		if (!start) return;
		const dx = Math.abs(event.touches[0].clientX - start.clientX);
		const dy = Math.abs(event.touches[0].clientY - start.clientY);
		if (dy > 8 && dy > dx && !actions.down) start = null;
		if (dx > 6 && dx > 1.5 * dy && event.cancelable) event.preventDefault();
	}, { passive: false });
	surface.ontouchcancel = () => { start = null; };
	surface.ontouchend = (event) => {
		if (!start) return;
		const end = event.changedTouches[0];
		const dx = end.clientX - start.clientX;
		const dy = end.clientY - start.clientY;
		start = null;
		if (Math.abs(dx) >= 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) (dx > 0 ? actions.right : actions.left)();
		else if (actions.down && dy >= 50 && dy > 1.5 * Math.abs(dx)) actions.down();
		else return;
		if (event.cancelable) event.preventDefault();
	};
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
