/**
 * Live answer recording: the microphone is read in the browser, cut into pieces at the candidate's natural pauses,
 * and each piece goes to the server's Whisper as soon as it ends, so the answer is written while they speak.
 *
 * Measured here, from the microphone itself (automatic gain control off, so loudness is real):
 * - speech loudness in dBFS (energy average over speech frames);
 * - pitch variation: standard deviation of the voice's pitch in semitones (autocorrelation pitch on voiced frames);
 * - silences between pieces, and how long the candidate has been silent (for hands-free submission).
 *
 * Nothing is stored in the browser and no audio is kept after a piece is sent.
 */

const TARGET_RATE = 16000          // what Whisper works at
const FRAME = 2048                 // samples per analysis frame (about 43 ms at 48 kHz)
const PRE_ROLL_FRAMES = 6          // audio kept from before speech starts, so the first syllable is not cut
const END_SILENCE = 0.6            // seconds of silence that end a piece...
const MIN_PIECE = 1.2              // ...once it is at least this long
const SOFT_MAX_PIECE = 12          // after this, end the piece at the first short gap
const HARD_MAX_PIECE = 25          // and never let a piece run longer
const MIN_PAUSE = 0.6              // gaps shorter than this are not pauses

const WORKLET = `
class Tap extends AudioWorkletProcessor {
  constructor() { super(); this.buffer = new Float32Array(${FRAME}); this.filled = 0 }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0]
    if (channel) {
      for (let i = 0; i < channel.length; i++) {
        this.buffer[this.filled++] = channel[i]
        if (this.filled === ${FRAME}) { this.port.postMessage(this.buffer.slice(0)); this.filled = 0 }
      }
    }
    return true
  }
}
registerProcessor('interviewai-tap', Tap)
`

export const liveRecordingSupported = () =>
  Boolean(navigator.mediaDevices?.getUserMedia && window.AudioContext && window.AudioWorkletNode)

const toDb = power => 10 * Math.log10(Math.max(power, 1e-10))

/** Average down to 16 kHz (a simple low-pass that is enough for speech recognition). */
const downsample = (samples, rate) => {
  if (rate === TARGET_RATE) return samples
  const ratio = rate / TARGET_RATE
  const out = new Float32Array(Math.floor(samples.length / ratio))
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio), end = Math.min(samples.length, Math.floor((i + 1) * ratio))
    let sum = 0
    for (let j = start; j < end; j++) sum += samples[j]
    out[i] = sum / Math.max(1, end - start)
  }
  return out
}

const wav = samples => {
  const view = new DataView(new ArrayBuffer(44 + samples.length * 2))
  const text = (offset, value) => { for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i)) }
  text(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); text(8, 'WAVE'); text(12, 'fmt ')
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
  view.setUint32(24, TARGET_RATE, true); view.setUint32(28, TARGET_RATE * 2, true)
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); text(36, 'data'); view.setUint32(40, samples.length * 2, true)
  for (let i = 0; i < samples.length; i++) view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, samples[i])) * 0x7fff, true)
  return new Blob([view], { type: 'audio/wav' })
}

/** Pitch of one frame in Hz (75-400 Hz, normalised autocorrelation), or 0 when the frame is not clearly voiced. */
const pitchOf = frame16 => {
  const minLag = Math.floor(TARGET_RATE / 400), maxLag = Math.floor(TARGET_RATE / 75)
  if (frame16.length < maxLag * 2) return 0
  let mean = 0
  for (const v of frame16) mean += v
  mean /= frame16.length
  let best = 0, bestLag = 0
  for (let lag = minLag; lag <= maxLag; lag++) {
    let sum = 0, a = 0, b = 0
    for (let i = 0; i + lag < frame16.length; i++) {
      const x = frame16[i] - mean, y = frame16[i + lag] - mean
      sum += x * y; a += x * x; b += y * y
    }
    const r = sum / Math.sqrt(a * b || 1)
    if (r > best) { best = r; bestLag = lag }
  }
  return best >= 0.6 && bestLag ? TARGET_RATE / bestLag : 0
}

export class LiveRecorder {
  /**
   * @param {object} handlers
   * @param {(piece: {audio: Blob, start: number, end: number}) => void} handlers.onPiece  a piece of speech is ready
   * @param {(state: {level: number, speaking: boolean, silence: number, heard: boolean}) => void} [handlers.onLevel]
   *   about ten times a second: the microphone level (0-1), whether the candidate is speaking, seconds of silence
   *   since they last spoke, and whether any speech has been heard yet
   */
  constructor({ onPiece, onLevel }) {
    this.onPiece = onPiece
    this.onLevel = onLevel || (() => {})
  }

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: false },
    })
    this.context = new AudioContext()
    if (this.context.state === 'suspended') await this.context.resume().catch(() => {})  // opened outside a click
    const url = URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' }))
    try { await this.context.audioWorklet.addModule(url) } finally { URL.revokeObjectURL(url) }
    this.rate = this.context.sampleRate
    this.frameSeconds = FRAME / this.rate
    this.source = this.context.createMediaStreamSource(this.stream)
    this.node = new AudioWorkletNode(this.context, 'interviewai-tap')
    this.node.port.onmessage = event => this._frame(event.data)
    this.source.connect(this.node)
    // Reset every measurement.
    this.time = 0
    this.floor = null
    this.recent = []          // pre-roll frames
    this.piece = null         // {frames, start, lastSpeech}
    this.lastSpeechEnd = null // end time of the last piece's speech, for pauses between pieces
    this.speechFrames = 0
    this.speechPower = 0
    this.pitches = []
    this.gaps = []
    this.lastLevelAt = -1
    this.heard = false
    this.running = true
  }

  _frame(samples) {
    if (!this.running) return
    const start = this.time
    this.time += this.frameSeconds
    let power = 0
    for (const v of samples) power += v * v
    power /= samples.length
    const db = toDb(power)
    // Background noise level: starts from the first frames and follows the quietest part of the recording.
    if (this.floor === null) this.floor = Math.min(db, -50)
    else if (db < this.floor + 6) this.floor = this.floor * 0.98 + db * 0.02
    const speaking = db > Math.max(this.floor + 10, -58)

    if (speaking) {
      this.heard = true
      this.speechFrames += 1
      this.speechPower += power
      const pitch = pitchOf(downsample(samples, this.rate))
      if (pitch) this.pitches.push(pitch)
    }

    if (!this.piece && speaking) {
      this.piece = { frames: [...this.recent, samples], start: Math.max(0, start - this.recent.length * this.frameSeconds), lastSpeech: this.time }
      if (this.lastSpeechEnd !== null && start - this.lastSpeechEnd >= MIN_PAUSE) this.gaps.push(+(start - this.lastSpeechEnd).toFixed(2))
    } else if (this.piece) {
      this.piece.frames.push(samples)
      if (speaking) this.piece.lastSpeech = this.time
      const length = this.time - this.piece.start
      const silent = this.time - this.piece.lastSpeech
      if ((silent >= END_SILENCE && length >= MIN_PIECE) || (length >= SOFT_MAX_PIECE && silent >= 0.2) || length >= HARD_MAX_PIECE) {
        this._emit()
      }
    }
    this.recent.push(samples)
    if (this.recent.length > PRE_ROLL_FRAMES) this.recent.shift()

    if (this.time - this.lastLevelAt >= 0.1) {
      this.lastLevelAt = this.time
      const silence = this.heard ? Math.max(0, this.time - (this.piece ? this.piece.lastSpeech : this.lastSpeechEnd ?? this.time)) : 0
      this.onLevel({ level: Math.max(0, Math.min(1, (db + 60) / 50)), speaking, silence, heard: this.heard })
    }
  }

  _emit() {
    const piece = this.piece
    this.piece = null
    if (!piece) return
    this.lastSpeechEnd = piece.lastSpeech
    // Keep a little of the silence after the last word, drop the rest.
    const keep = Math.min(piece.frames.length, Math.ceil((piece.lastSpeech + 0.25 - piece.start) / this.frameSeconds))
    const frames = piece.frames.slice(0, keep)
    const joined = new Float32Array(frames.length * FRAME)
    frames.forEach((f, i) => joined.set(f, i * FRAME))
    this.onPiece({ audio: wav(downsample(joined, this.rate)), start: piece.start, end: piece.lastSpeech })
  }

  /** Stop listening; a piece still being spoken is sent. Returns what was measured. */
  async stop() {
    if (!this.running) return this.summary()
    if (this.piece) this._emit()
    this.running = false
    try { this.source?.disconnect(); this.node?.disconnect() } catch { /* already disconnected */ }
    this.stream?.getTracks().forEach(track => track.stop())
    await this.context?.close().catch(() => {})
    return this.summary()
  }

  summary() {
    const speakingSeconds = +(this.speechFrames * (this.frameSeconds || 0)).toFixed(1)
    let pitchVariation = null
    if (this.pitches.length >= 20) {  // about a second of voiced speech
      // Octave mistakes of the pitch tracker would look like wild swings: keep within an octave of the median.
      const raw = this.pitches.map(p => 12 * Math.log2(p / 100)).sort((a, b) => a - b)
      const median = raw[Math.floor(raw.length / 2)]
      const semis = raw.filter(s => Math.abs(s - median) <= 12)
      const mean = semis.reduce((a, b) => a + b, 0) / semis.length
      pitchVariation = +Math.sqrt(semis.reduce((a, b) => a + (b - mean) ** 2, 0) / semis.length).toFixed(2)
    }
    return {
      speakingSeconds,
      gaps: this.gaps.slice(0, 100),
      volumeDb: this.speechFrames >= 10 ? +toDb(this.speechPower / this.speechFrames).toFixed(1) : null,
      pitchVariation,
    }
  }
}
