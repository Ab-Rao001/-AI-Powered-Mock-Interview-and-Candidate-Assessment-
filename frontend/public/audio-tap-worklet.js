// Microphone tap for src/lib/liveRecorder.js: passes the audio on in frames of 2048 samples (FRAME there).
// A file of its own, not a Blob URL, so the Content-Security-Policy's script-src 'self' allows it.
const FRAME = 2048
class Tap extends AudioWorkletProcessor {
  constructor() { super(); this.buffer = new Float32Array(FRAME); this.filled = 0 }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0]
    if (channel) {
      for (let i = 0; i < channel.length; i++) {
        this.buffer[this.filled++] = channel[i]
        if (this.filled === FRAME) { this.port.postMessage(this.buffer.slice(0)); this.filled = 0 }
      }
    }
    return true
  }
}
registerProcessor('interviewai-tap', Tap)
