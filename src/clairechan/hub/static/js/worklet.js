// @ts-check

// The microphone's sound as the hub hears it, 16-bit mono at 16 kHz, posted every 100 ms. A message to the processor
// makes it post what it still holds, then null, and stop.

class Samples extends AudioWorkletProcessor {
	constructor() {
		super();
		this.chunk = new Int16Array(1600);
		this.filled = 0;
		this.sum = 0;
		this.summed = 0;
		this.read = 0;
		this.next = sampleRate / 16000;
		this.stopped = false;
		this.port.onmessage = () => {
			this.post();
			this.port.postMessage(null);
			this.stopped = true;
		};
	}

	/** @param {Float32Array[][]} inputs */
	process(inputs) {
		for (const value of inputs[0][0] || []) {
			this.sum += value;
			this.summed++;
			if (++this.read < this.next) continue;

			// Each output sample averages the input samples it spans, which filters out what 16 kHz cannot hold
			this.chunk[this.filled++] = Math.max(-1, Math.min(1, this.sum / this.summed)) * 32767;
			this.sum = this.summed = 0;
			this.next += sampleRate / 16000;
			if (this.filled === this.chunk.length) this.post();
		}
		return !this.stopped;
	}

	post() {
		if (this.filled) this.port.postMessage(this.chunk.slice(0, this.filled));
		this.filled = 0;
	}
}

registerProcessor("samples", Samples);
