// Not yet among the DOM types of TypeScript
declare class CloseWatcher {
	onclose: (() => void) | null;
	destroy(): void;
}
interface Navigator {
	audioSession?: { type: "auto" | "play-and-record" };
}
