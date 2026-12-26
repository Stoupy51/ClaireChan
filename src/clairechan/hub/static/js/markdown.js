// @ts-check

import { element } from "./dom.js";
import { t } from "./i18n.js";
import { picture } from "./attachments.js";
import { load, save } from "./state.js";

// What Claude Code hands the session as a prompt nobody typed: another session's message, a subagent's report, a background task's end
export const FOREIGN = /^\s*<(cross-session-message|agent-message|task-notification)\b[^>]*>/;
const FOREIGN_BLOCK = /<(cross-session-message|agent-message|task-notification)\b([^>]*)>([\s\S]*?)(?:<\/\1>|$)/g;
const ENTITIES = { lt: "<", gt: ">", quot: '"', apos: "'", "#39": "'", amp: "&" };

function unescape(text) {
	return text.replace(/&(lt|gt|quot|apos|#39|amp);/g, (_, name) => ENTITIES[name]);
}

// A subagent's report comes with every line indented by the harness
function dedent(text) {
	const lines = text.replace(/\r/g, "").split("\n");
	const margins = lines.filter(line => line.trim()).map(line => line.match(/^ */)[0].length);
	const margin = margins.length ? Math.min(...margins) : 0;
	return lines.map(line => line.slice(margin)).join("\n").trim();
}

// Its title and its text without the tags, the technical attributes (the sender's address, its mode, the task's ids and files) left out
function foreignPart(tag, attributes, body) {
	if (tag === "cross-session-message") {
		const name = unescape(attributes.match(/\bfrom-name="([^"]*)"/)?.[1] || "").trim();
		return { title: name ? t("fromSession", name) : t("fromAnotherSession"), text: body.trim(), open: true };
	}
	if (tag === "agent-message") {
		return { title: t("fromAgent"), text: dedent(body.replace(/^\s*\[Subagent hand-back\][^\n]*\n/, "")), open: false };
	}
	const field = name => unescape(body.match(new RegExp(`<${name}>([\\s\\S]*?)</${name}>`))?.[1] || "").trim();
	const result = field("result");
	return { title: t("fromTask"), text: [field("summary"), result].filter(Boolean).join("\n\n"), open: !result };
}

// One card per block, as Claude Code may join several in one prompt, the text around them going in the last card
export function foreign(text) {
	const cards = [];
	let rest = "";
	let last = 0;
	for (const match of text.matchAll(FOREIGN_BLOCK)) {
		const [whole, tag, attributes, body] = match;
		rest += text.slice(last, match.index);
		last = match.index + whole.length;
		const part = foreignPart(tag, attributes, body);
		const node = element("details", "msg agent");
		node.open = part.open;
		node.append(element("summary", "", part.title));
		cards.push(part.text ? rich(node, part.text) : node);
	}
	rest = (rest + text.slice(last)).trim();
	if (rest) rich(cards.at(-1), rest);
	if (cards.length === 1) return cards[0];
	const group = element("div", "foreign");
	group.append(...cards);
	return group;
}

// A code block, closed by as many marks as open it so that ```` holds ``` blocks, or open to the end while it is written
export const CODE_BLOCK = /(`{3,})([\s\S]*?)(?:\1`*|$)/g;

// Markdown with its code blocks, built as elements and text nodes only: nothing the model writes becomes markup
export function rich(node, text) {
	text.split(CODE_BLOCK).forEach((part, index) => {
		if (index % 3 === 2) node.append(codeBlock(part.replace(/^[\w-]*\n/, "")));
		else if (index % 3 === 0 && part.trim()) markdown(node, part);
	});
	return node;
}

// Whether the long lines of the code blocks wrap, one choice for every block, kept on this device
const WRAP_KEY = "claire.wrap";
document.documentElement.classList.toggle("wrap-code", load(WRAP_KEY) === "1");

// A block says whether a line of it is wider than it is, whether it wraps or not: its button shows then
const widths = new ResizeObserver((entries) => {
	for (const { target } of entries) {
		const root = document.documentElement.classList;
		const wrapped = root.contains("wrap-code");
		root.remove("wrap-code");
		target.parentElement.classList.toggle("long", target.scrollWidth > target.clientWidth);
		root.toggle("wrap-code", wrapped);
	}
});

function codeBlock(code) {
	const block = element("div", "code");
	const pre = element("pre", "", code);
	const wrap = element("button", "wrap", t("wrapLines"));
	wrap.type = "button";
	wrap.onclick = () => save(WRAP_KEY, document.documentElement.classList.toggle("wrap-code") ? "1" : "");
	const tools = element("div", "code-tools");
	tools.append(wrap, copyButton(() => code));
	block.append(pre, tools);
	widths.observe(pre);
	return block;
}

const INLINE = /(`[^`\n]+`)|(\*\*[^\n]+?\*\*|__[^_\n]+?__)|(~~[^~\n]+?~~)|(\*[^*\s][^*\n]*?\*|\b_[^_\s][^_\n]*?_\b)|\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])|!\[([^\]\n]*)\]\(([^)\n]+)\)/g;

// Code, bold, strikethrough, italics and links inside a line
export function inline(node, text) {
	let last = 0;
	for (const match of text.matchAll(INLINE)) {
		const [whole, code, bold, strike, italic, label, href, url, alt, path] = match;
		node.append(text.slice(last, match.index));
		if (code) node.append(element("code", "", code.slice(1, -1)));
		else if (bold) node.append(inline(element("strong"), bold.slice(2, -2)));
		else if (strike) node.append(inline(element("s"), strike.slice(2, -2)));
		else if (italic) node.append(inline(element("em"), italic.slice(1, -1)));
		else if (path) {
			const name = path.match(/^\/api\/images\/([a-f0-9]{32}\.(?:png|jpg|webp|gif))$/)?.[1];
			if (name) node.append(picture(name, alt || t("attachedImage")));
			else if (/^https?:\/\//.test(path)) node.append(link(alt || path, path));
			else node.append(element("span", "", (alt || path) + " (" + t("badImage") + ")"));
		} else node.append(link(label || url, href || url));
		last = match.index + whole.length;
	}
	node.append(text.slice(last));
	return node;
}

function link(label, href) {
	const anchor = element("a", "", label);
	anchor.href = href;
	anchor.target = "_blank";
	anchor.rel = "noopener noreferrer";
	return anchor;
}

const LIST_ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const TABLE_RULE = /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$/;

// Headings, lists (one level of nesting), quotes, tables, rules and paragraphs
function markdown(node, text) {
	const lines = text.replace(/\r/g, "").split("\n");
	let paragraph = [];
	let lists = [];
	const flush = () => {
		if (paragraph.length) node.append(inline(element("p"), paragraph.join("\n")));
		paragraph = [];
	};
	for (let index = 0; index < lines.length; index++) {
		const line = lines[index];
		const item = line.match(LIST_ITEM);
		if (item) {
			flush();
			lists = listItem(node, lists, item);
			continue;
		}
		if (lists.length && /^\s{2,}\S/.test(line)) {
			inline(lists.at(-1).lastChild, ` ${line.trim()}`);
			continue;
		}
		lists = [];
		const heading = line.match(/^(#{1,6})\s+(.*)$/);
		if (!line.trim()) flush();
		else if (heading) (flush(), node.append(inline(element(/** @type {"h3" | "h4" | "h5" | "h6"} */ (`h${Math.min(heading[1].length + 2, 6)}`)), heading[2])));
		else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) (flush(), node.append(element("hr")));
		else if (/^\s*>/.test(line)) (flush(), node.append(inline(element("blockquote"), line.replace(/^\s*>\s?/, ""))));
		else if (line.includes("|") && TABLE_RULE.test(lines[index + 1] || "")) {
			flush();
			index = table(node, lines, index);
		} else paragraph.push(line);
	}
	flush();
}

// Adds a list item, nested under the previous one when indented, and returns the open lists
function listItem(node, lists, [, indent, marker, text]) {
	const tag = /\d/.test(marker) ? "ol" : "ul";
	const depth = indent.length >= 2 && lists.length ? 1 : 0;
	lists = lists.slice(0, depth + 1);
	if (!lists[depth] || lists[depth].tagName.toLowerCase() !== tag) {
		const list = element(tag);
		if (list instanceof HTMLOListElement && parseInt(marker, 10) > 1) list.start = parseInt(marker, 10);
		(depth ? lists[0].lastChild : node).append(list);
		lists[depth] = list;
	}
	lists[depth].append(inline(element("li"), text));
	return lists;
}

// A table of the lines from `start`, its header then its rows, and returns the index of its last line
function table(node, lines, start) {
	// A pipe written \| is text of its cell
	const cells = (line) => line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map((cell) => cell.replaceAll("\\|", "|").trim());
	const grid = element("table");
	const head = element("tr");
	cells(lines[start]).forEach((cell) => head.append(inline(element("th"), cell)));
	grid.append(head);
	let index = start + 2;
	for (; index < lines.length && lines[index].includes("|"); index++) {
		const row = element("tr");
		cells(lines[index]).forEach((cell) => row.append(inline(element("td"), cell)));
		grid.append(row);
	}
	const wrapper = element("div", "table");
	wrapper.append(grid);
	node.append(wrapper);
	return index - 1;
}

export function copyButton(text) {
	const button = element("button", "copy", t("copy"));
	button.type = "button";
	button.onclick = async (event) => {
		event.stopPropagation();
		try {
			await navigator.clipboard.writeText(text());
			button.textContent = t("copied");
		} catch {
			button.textContent = t("copyFailed");
		}
		setTimeout(() => { button.textContent = t("copy"); }, 1500);
	};
	return button;
}
