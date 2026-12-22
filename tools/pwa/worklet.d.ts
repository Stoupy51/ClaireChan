// The globals of an audio worklet, which the DOM lib leaves out, used by static/js/worklet.js

declare class AudioWorkletProcessor {
	readonly port: MessagePort;
}

declare const sampleRate: number;

declare function registerProcessor(name: string, processor: new () => AudioWorkletProcessor): void;
