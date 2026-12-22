// How things move in the film: Web Animations on the individual opacity, translate and scale properties, so an element keeps its own transform,
// all paused and sought to a second of the shot by seekTo, which is how both the style frames and the video are shot
const DECELERATE = "cubic-bezier(0.05, 0.7, 0.1, 1)";
const STANDARD = "cubic-bezier(0.2, 0, 0, 1)";

export function animate(element, keyframes, at, duration = 0.4, easing = DECELERATE) {
	const animation = element.animate(keyframes, { delay: at * 1000, duration: duration * 1000, easing, fill: "both" });
	// An act that waits for a page lets its animations run, and Chrome drops a finished one that a later one covers, which a seek back needs
	animation.persist();
	return animation;
}

// Enters by rising and fading in, 400 ms decelerated as Material motion has it
export const enter = (element, at, { rise = 40, from = 0.96, duration = 0.4 } = {}) =>
	animate(element, [{ opacity: 0, translate: `0 ${rise}px`, scale: `${from}` }, { opacity: 1, translate: "0 0", scale: "1" }], at, duration);

export const pop = (element, at) => animate(element, [{ opacity: 0, scale: "0.7" }, { opacity: 1, scale: "1.04", offset: 0.7 }, { opacity: 1, scale: "1" }], at, 0.45, STANDARD);

export const travel = (element, at, from, duration = 0.7) =>
	animate(element, [{ translate: from }, { translate: "0 0" }], at, duration, STANDARD);

// Wraps each word of an element in a span and reveals them one after the other; dim keeps the words visible but faint until said
export function words(element, at, { stagger = 0.08, dim = false } = {}) {
	const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
	const texts = [];
	while (walker.nextNode()) texts.push(walker.currentNode);
	const spans = texts.flatMap((text) => {
		const parts = text.textContent.split(/(\s+)/).map((part) => {
			if (!part.trim()) return document.createTextNode(part);
			const span = document.createElement("span");
			span.textContent = part;
			span.style.display = "inline-block";
			return span;
		});
		text.replaceWith(...parts);
		return parts.filter((part) => part.nodeType === Node.ELEMENT_NODE);
	});
	spans.forEach((span, index) => {
		const start = at + index * stagger;
		if (dim) animate(span, [{ opacity: 0.25 }, { opacity: 1 }], start, 0.2);
		else enter(span, start, { rise: 30, from: 1 });
	});
	return at + spans.length * stagger;
}

// Where an element's centre sits in the stage, from its layout box, so a running animation of it or its parents does not move the answer
export function centre(element) {
	let [x, y] = [element.offsetWidth / 2, element.offsetHeight / 2];
	for (let node = element; node && node.id !== "stage"; node = node.offsetParent) {
		x += node.offsetLeft;
		y += node.offsetTop;
	}
	return [x, y];
}

export async function seekTo(stage, seconds) {
	for (const animation of document.getAnimations()) {
		animation.pause();
		animation.currentTime = seconds * 1000;
	}
	await stage.seek?.(seconds);
}
