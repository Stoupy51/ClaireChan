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

// Narrow, or short as a phone turned on its side
export const PHONE = matchMedia("(max-width: 760px), (max-height: 460px)");

/**
 * A panel on a side of the screen, which a swipe pulls in or pushes back with the finger.
 * `settle` keeps it shown or hidden once the finger lifts, `shade` darkens the page as far as the panel covers it.
 * @typedef {{panel: HTMLElement, opening: boolean, settle: (shown: boolean) => void, shade?: HTMLElement}} Drag
 */

/**
 * @param {Drag} drag
 * @param {number} direction Where the finger goes: 1 to the right, -1 to the left
 * @param {number} travelled Pixels the finger went that way
 */
function follow({ panel, opening, shade }, direction, travelled) {
	const travel = Math.min(1, Math.max(0, travelled / panel.offsetWidth));
	const shown = opening ? travel : 1 - travel;
	const side = opening ? -direction : direction;
	panel.style.transition = "none";
	panel.style.transform = `translateX(${side * (1 - shown) * 100}%)`;
	if (shade) Object.assign(shade.style, { transition: "none", opacity: String(shown) });
}

/**
 * Lets the panel go where its styles put it, from where the finger left it
 * @param {Drag} drag
 * @param {boolean} shown
 */
function letGo({ panel, shade, settle }, shown) {
	panel.style.transition = panel.style.transform = "";
	if (shade) shade.style.transition = shade.style.opacity = "";
	settle(shown);
}

/**
 * `drag` gives the panel a swipe in that direction moves, when there is one, in place of `left` and `right`
 * @param {HTMLElement} surface
 * @param {{left: () => void, right: () => void, down?: () => void, drag?: (direction: number) => Drag | null}} actions
 */
export function onSwipe(surface, actions) {
	let start = null;
	/** @type {{drag: Drag, direction: number, x: number, at: number, speed: number} | null} */
	let held = null;
	const drop = () => {
		if (held) letGo(held.drag, !held.drag.opening);
		held = start = null;
	};
	surface.addEventListener("touchstart", (event) => {
		drop();
		if (event.touches.length !== 1 || window.visualViewport?.scale > 1 || !window.getSelection().isCollapsed) return;
		const target = /** @type {Element} */ (event.target);
		if (target.closest("input, textarea, select, [contenteditable], [popover], #mic, #dictation, #child-grip, .board, .map-tools, .map-style, .map-outline, .map-slides")) return;
		const row = target.closest("pre, .table, .table-wrap, .where, .attachments");
		if (row && row.scrollWidth > row.clientWidth) return;
		const { clientX, clientY } = event.touches[0];
		start = { clientX, clientY };
	}, { passive: true });
	surface.addEventListener("touchmove", (event) => {
		if (!start) return;
		const { clientX, clientY } = event.touches[0];
		const dx = clientX - start.clientX;
		const dy = Math.abs(clientY - start.clientY);
		if (!held) {
			if (dy > 8 && dy > Math.abs(dx) && !actions.down) start = null;
			if (Math.abs(dx) <= 6 || Math.abs(dx) <= 1.5 * dy || !event.cancelable) return;
			const direction = Math.sign(dx);
			const drag = actions.drag?.(direction);
			if (drag) held = { drag, direction, x: start.clientX, at: event.timeStamp, speed: 0 };
		}
		if (event.cancelable) event.preventDefault();
		if (!held) return;
		follow(held.drag, held.direction, held.direction * dx);
		held.speed = held.direction * (clientX - held.x) / Math.max(1, event.timeStamp - held.at);
		held.x = clientX;
		held.at = event.timeStamp;
	}, { passive: false });
	surface.ontouchcancel = drop;
	surface.ontouchend = (event) => {
		if (!start) return;
		const end = event.changedTouches[0];
		const dx = end.clientX - start.clientX;
		const dy = end.clientY - start.clientY;
		start = null;
		if (held) {
			const { drag, direction, at } = held;
			const travelled = direction * dx;
			// A finger that rested before lifting throws nothing
			const speed = event.timeStamp - at > 100 ? 0 : held.speed;
			held = null;
			// Past 40% of the panel or thrown, unless thrown back
			const done = speed > -0.3 && (travelled >= 0.4 * drag.panel.offsetWidth || (speed > 0.3 && travelled >= 50));
			letGo(drag, done ? drag.opening : !drag.opening);
			if (event.cancelable) event.preventDefault();
			return;
		}
		if (Math.abs(dx) >= 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) (dx > 0 ? actions.right : actions.left)();
		else if (actions.down && dy >= 50 && dy > 1.5 * Math.abs(dx)) actions.down();
		else return;
		if (event.cancelable) event.preventDefault();
	};
}

// The height of the page at each of its widths, as no keyboard covers it
const TALLEST = {};
// More than the bar of shortcuts an iPad shows with a physical keyboard, less than any screen keyboard
const KEYBOARD_PX = 120;

function measurePage() {
	const { clientWidth, clientHeight } = document.documentElement;
	TALLEST[clientWidth] = Math.max(TALLEST[clientWidth] || 0, clientHeight);
}
measurePage();
addEventListener("resize", measurePage);

/**
 * Whether a key comes from a keyboard on the screen, which no browser says: Android leaves its `code` empty, iOS covers the page
 * @param {KeyboardEvent} event
 */
function onScreenKeyboard(event) {
	if (!matchMedia("(hover: none)").matches) return false;
	const { height, scale } = window.visualViewport;
	return !event.code || TALLEST[document.documentElement.clientWidth] - height * scale > KEYBOARD_PX;
}

/**
 * Enter sends the form of a message. With Shift it makes a new line, as it does alone on a screen keyboard, whose Shift no key tells
 * @param {HTMLTextAreaElement} text
 */
export function sendOnEnter(text) {
	text.onkeydown = (event) => {
		if (event.key !== "Enter" || event.shiftKey || event.isComposing || onScreenKeyboard(event)) return;
		event.preventDefault();
		text.form.requestSubmit();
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

/**
 * Puts a text in the message box, below what is already being written, which stays
 * @param {string} added
 */
export function addText(added) {
	/** @type {HTMLTextAreaElement} */
	const text = $("text");
	text.value = [text.value, added].filter(Boolean).join("\n");
	grow();
	text.focus();
}
