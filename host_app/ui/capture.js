// Mono capture only. The output stays silent to avoid feeding the microphone back.
class VoiceCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    // 100 ms at 16 kHz, at most 300 packets in a 30-second session.
    this.buffer = new Int16Array(1600);
    this.count = this.phase = this.total = this.n = 0;
    this.port.onmessage = () => {
      this.finished = true;
      if (this.count) this.port.postMessage(this.buffer.slice(0,this.count));
      this.count = 0;
      this.port.postMessage(null);
    };
  }
  process(inputs) {
    if (this.finished) return false;
    const mono = inputs[0][0];
    if (!mono) return true;
    for (const sample of mono) {
      this.total += sample;
      this.n++;
      this.phase += 16000;
      if (this.phase < sampleRate) continue;
      this.phase -= sampleRate;
      const value = Math.max(-1, Math.min(1, this.total / this.n));
      this.buffer[this.count++] = Math.round(value * 32767);
      this.total = this.n = 0;
      if (this.count === this.buffer.length) {
        this.port.postMessage(this.buffer);
        this.count = 0;
      }
    }
    return true;
  }
}
registerProcessor('voice-capture',VoiceCapture);
