// Mic capture: downsample to 16 kHz mono Int16 and post ~40 ms frames to the main thread.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.pos = 0;
    this.frame = new Int16Array(640); // 40 ms at 16 kHz
    this.fill = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    // Linear-interpolation resampling is enough for speech recognition.
    while (this.pos < ch.length - 1) {
      const i = Math.floor(this.pos);
      const f = this.pos - i;
      const s = ch[i] * (1 - f) + ch[i + 1] * f;
      this.frame[this.fill++] = Math.max(-1, Math.min(1, s)) * 0x7fff;
      if (this.fill === this.frame.length) {
        this.port.postMessage(this.frame.buffer.slice(0));
        this.fill = 0;
      }
      this.pos += this.ratio;
    }
    this.pos -= ch.length;
    if (this.pos < 0) this.pos = 0;
    return true;
  }
}
registerProcessor("capture-16k", Capture);
