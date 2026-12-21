// Not yet among the DOM types of TypeScript
declare class CloseWatcher {
	onclose: (() => void) | null;
	destroy(): void;
}
