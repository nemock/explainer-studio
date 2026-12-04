// Raw mic capture for the audiobook booth: hands the page float32 blocks of ~85 ms,
// untouched (the page asks getUserMedia for no echo cancellation, noise suppression or AGC).
class BoothCapture extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(4096); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (ch) {
      for (let i = 0; i < ch.length; i++) {
        this.buf[this.n++] = ch[i];
        if (this.n === this.buf.length) { this.port.postMessage(this.buf.slice(0)); this.n = 0; }
      }
    }
    return true;
  }
}
registerProcessor('booth-capture', BoothCapture);
