// The real Claude Code session of terminal/session.cast, replayed in xterm.js inside a Windows Terminal window
const CAMPBELL = {
	background: "#0c0c0c", foreground: "#cccccc", cursor: "#cccccc", black: "#0c0c0c", red: "#c50f1f", green: "#13a10e", yellow: "#c19c00",
	blue: "#0037da", magenta: "#881798", cyan: "#3a96dd", white: "#cccccc", brightBlack: "#767676", brightRed: "#e74856",
	brightGreen: "#16c60c", brightYellow: "#f9f1a5", brightBlue: "#3b78ff", brightMagenta: "#b4009e", brightCyan: "#61d6d6", brightWhite: "#f2f2f2",
};

export async function terminalWindow(parent, { until, left, top, fontSize = 17, style = "" }) {
	const cast = (await (await fetch("terminal/session.cast")).text()).trim().split("\n").map((line) => JSON.parse(line));
	const [header, ...events] = cast;
	const frame = document.createElement("div");
	frame.className = "window";
	frame.style.cssText = `left:${left}px;top:${top}px;${style}`;
	frame.innerHTML = `<div class="tabs"><div class="tab"><i></i>Claude Code</div></div><div class="term"></div>`;
	parent.append(frame);
	const terminal = new Terminal({
		cols: header.width, rows: header.height, fontFamily: "'Cascadia Mono', Consolas, monospace", fontSize, lineHeight: 1.12,
		theme: CAMPBELL, allowProposedApi: true, cursorBlink: false, scrollback: 0,
	});
	terminal.open(frame.querySelector(".term"));
	// Plays the recording on to a later second; a terminal only moves forward, as the video's frames do
	let played = -1;
	frame.play = (second) => {
		const shown = events.filter(([at]) => at > played && at <= second).map(([, , data]) => data).join("");
		played = Math.max(played, second);
		return new Promise((resolve) => terminal.write(shown, resolve));
	};
	await frame.play(until);
	return frame;
}
