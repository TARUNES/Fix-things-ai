// Mic capture (16 kHz PCM out) and gapless playback of 24 kHz PCM with instant flush on barge-in.
// Both expose level() in 0..1 so the screen can show the agent listening and speaking.

function levelOf(analyser, buf) {
  if (!analyser) return 0;
  analyser.getFloatTimeDomainData(buf);
  let sum = 0;
  for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
  return Math.min(1, Math.sqrt(sum / buf.length) * 4);
}

export class Mic {
  constructor(onFrame) {
    this.onFrame = onFrame;
    this.ctx = null;
    this.stream = null;
    this.node = null;
    this.analyser = null;
    this.buf = new Float32Array(1024);
  }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    this.ctx = new AudioContext();
    await this.ctx.audioWorklet.addModule("/capture-worklet.js");
    const src = this.ctx.createMediaStreamSource(this.stream);
    this.node = new AudioWorkletNode(this.ctx, "capture-16k");
    this.node.port.onmessage = (e) => this.onFrame(e.data);
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 1024;
    src.connect(this.node);
    src.connect(this.analyser); // measuring only; the mic is never played back
  }

  level() {
    return levelOf(this.analyser, this.buf);
  }

  async stop() {
    this.stream?.getTracks().forEach((t) => t.stop());
    this.node?.disconnect();
    await this.ctx?.close().catch(() => {});
    this.ctx = this.stream = this.node = this.analyser = null;
  }
}

export class Player {
  constructor() {
    this.ctx = null;
    this.out = null;
    this.next = 0;
    this.sources = new Set();
    this.buf = new Float32Array(1024);
  }

  async start() {
    // A 24 kHz context avoids resampling the model's audio ourselves.
    this.ctx = new AudioContext({ sampleRate: 24000 });
    if (this.ctx.state === "suspended") await this.ctx.resume();
    this.out = this.ctx.createAnalyser();
    this.out.fftSize = 1024;
    this.out.connect(this.ctx.destination);
  }

  play(arrayBuffer) {
    if (!this.ctx) return;
    const pcm = new Int16Array(arrayBuffer);
    if (!pcm.length) return;
    const buf = this.ctx.createBuffer(1, pcm.length, 24000);
    const ch = buf.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 0x8000;
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.out);
    const now = this.ctx.currentTime;
    if (this.next < now + 0.02) this.next = now + 0.02; // small jitter cushion
    src.start(this.next);
    this.next += buf.duration;
    this.sources.add(src);
    src.onended = () => this.sources.delete(src);
  }

  level() {
    return levelOf(this.out, this.buf);
  }

  get playing() {
    return this.ctx ? this.next > this.ctx.currentTime : false;
  }

  // Barge-in: drop everything queued immediately.
  flush() {
    for (const s of this.sources) {
      try { s.stop(); } catch { /* already stopped */ }
    }
    this.sources.clear();
    this.next = 0;
  }

  async stop() {
    this.flush();
    await this.ctx?.close().catch(() => {});
    this.ctx = this.out = null;
  }
}
