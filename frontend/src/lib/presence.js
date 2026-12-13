/**
 * Camera coaching, in the browser only: MediaPipe's face, pose and hand landmarkers read the webcam, and only
 * numbers per answer leave the device (see backend/app/services/presence.py). No frame is stored or sent.
 *
 * What is measured, as shares of the time the camera saw the candidate during an answer:
 * - face in frame, another face in frame;
 * - facing the camera: head within a few degrees of the candidate's own calibrated straight-ahead pose and eyes not
 *   turned away (MediaPipe's eye-look blendshapes); looking down (head well below it, or eyes down: reading notes);
 * - head movement (degrees per second), upright posture (level shoulders, head not sunk towards them);
 * - hands: visible and moving (gesturing), and touching the face (events of half a second or more);
 * - visible expressions: smiling, a lowered (tense) brow. These describe the face, not feelings: no emotion is inferred.
 * The model files are served by the app itself (scripts/fetch-mediapipe.mjs).
 */

const ASSETS = '/mediapipe'
const TICK_MS = 100                  // face every 2 ticks, hands and pose every 4 (spread over the ticks)
const FACING_YAW = 15, FACING_PITCH = 12, LOOKING_DOWN_PITCH = 20  // degrees from the calibrated pose
const SMILE = 0.5, BROW_DOWN = 0.45, EYES_AWAY = 0.5, EYES_DOWN = 0.55
const TOUCH_MIN_SECONDS = 0.5

export const cameraSupported = () => Boolean(navigator.mediaDevices?.getUserMedia && window.WebAssembly)

const shape = (categories, name) => categories.find(c => c.categoryName === name)?.score ?? 0
const median = values => { const s = [...values].sort((a, b) => a - b); return s.length ? s[Math.floor(s.length / 2)] : 0 }

/** Yaw and pitch in degrees from MediaPipe's facial transformation matrix (column-major 4x4). */
const headPose = matrix => {
  const m = matrix.data
  const r = (row, col) => m[col * 4 + row]
  const pitch = Math.atan2(r(2, 1), r(2, 2)) * 180 / Math.PI
  const yaw = Math.asin(Math.max(-1, Math.min(1, -r(2, 0)))) * 180 / Math.PI
  return { yaw, pitch }
}

const box = landmarks => {
  let minX = 1, minY = 1, maxX = 0, maxY = 0
  for (const p of landmarks) { minX = Math.min(minX, p.x); minY = Math.min(minY, p.y); maxX = Math.max(maxX, p.x); maxY = Math.max(maxY, p.y) }
  return { minX, minY, maxX, maxY, width: maxX - minX, height: maxY - minY, cx: (minX + maxX) / 2, cy: (minY + maxY) / 2 }
}

const emptySegment = () => ({
  face: 0, faceSeen: 0, many: 0, facing: 0, down: 0, smile: 0, brow: 0, turn: 0, turnSeconds: 0, lastPose: null,
  pose: 0, upright: 0, hands: 0, handsSeen: 0, moving: 0, touches: 0, touching: 0, lastWrists: null,
})
const FACE_SECONDS = 0.2  // the face is read every other tick

export class PresenceTracker {
  /** @param {(state: object) => void} onState  a few times a second: what the camera sees now (for the live view) */
  constructor(onState = () => {}) { this.onState = onState }

  /** Open the camera into ``video`` and load the models. Throws if the camera is refused. */
  async start(video) {
    this.video = video
    this.stream = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' }, audio: false })
    video.srcObject = this.stream
    video.muted = true
    video.playsInline = true
    await video.play().catch(() => {})
    const vision = await import('@mediapipe/tasks-vision')
    const files = await vision.FilesetResolver.forVisionTasks(`${ASSETS}/wasm`)
    const make = async (Task, file, options) => {
      for (const delegate of ['GPU', 'CPU']) {
        try { return await Task.createFromOptions(files, { baseOptions: { modelAssetPath: `${ASSETS}/${file}`, delegate }, runningMode: 'VIDEO', ...options }) }
        catch (error) { if (delegate === 'CPU') throw error }
      }
      return null
    }
    this.face = await make(vision.FaceLandmarker, 'face_landmarker.task', { numFaces: 2, outputFaceBlendshapes: true, outputFacialTransformationMatrixes: true })
    this.pose = await make(vision.PoseLandmarker, 'pose_landmarker_lite.task', { numPoses: 1 })
    this.hands = await make(vision.HandLandmarker, 'hand_landmarker.task', { numHands: 2 })
    this.canvas = document.createElement('canvas')
    this.canvas.width = 64; this.canvas.height = 48
    this.tick = 0
    this.lastTime = 0
    this.baseline = null
    this.calibrating = null
    this.segment = null
    this.live = { face: 'none', facing: false, brightness: null, size: 0, centered: false, calibrated: false }
    this.timer = setInterval(() => this._tick(), TICK_MS)
  }

  /** Learn the candidate's straight-ahead pose: they look at the camera for ``seconds``. */
  calibrate(seconds = 2) {
    this.calibrating = { until: performance.now() + seconds * 1000, yaw: [], pitch: [], ratio: [] }
    return new Promise(resolve => { this.calibrated = resolve })
  }

  /** Start measuring a new answer (the question on screen changed). */
  beginSegment() { this.segment = emptySegment() }

  /** While paused, nothing is counted. */
  setPaused(paused) { this.paused = paused }

  /**
   * Measurements since beginSegment(), or null before the camera check (calibration) or with under two seconds
   * watched. Reading them does not end the segment, so a failed submission can be sent again with the same numbers.
   */
  measure() {
    const s = this.segment
    if (!s || !this.baseline || s.face < 10) return null
    const share = (n, of) => of ? +(n / of).toFixed(3) : null
    return {
      seconds: +(s.face * FACE_SECONDS).toFixed(1),
      face_visible: share(s.faceSeen, s.face),
      other_person: share(s.many, s.face),
      eye_contact: share(s.facing, s.faceSeen),
      looking_down: share(s.down, s.faceSeen),
      head_movement: s.turnSeconds > 0 ? +(s.turn / s.turnSeconds).toFixed(1) : null,
      upright: share(s.upright, s.pose),
      // Only while the hands were in view: most webcams frame the head and shoulders, so unseen hands say nothing.
      gesturing: s.handsSeen >= Math.max(5, s.hands * 0.1) ? share(s.moving, s.handsSeen) : null,
      face_touches: s.touches,
      smiling: share(s.smile, s.faceSeen),
      brow_tension: share(s.brow, s.faceSeen),
    }
  }

  stop() {
    clearInterval(this.timer)
    this.timer = null
    this.stream?.getTracks().forEach(track => track.stop())
    if (this.video) this.video.srcObject = null
    for (const task of [this.face, this.pose, this.hands]) { try { task?.close() } catch { /* already closed */ } }
    this.face = this.pose = this.hands = null
  }

  _tick() {
    const video = this.video
    if (!video || video.readyState < 2 || !this.face || this.paused) return
    let now = performance.now()
    if (now <= this.lastTime) now = this.lastTime + 1  // MediaPipe needs increasing timestamps
    this.lastTime = now
    const step = this.tick++ % 4
    try {
      if (step === 0 || step === 2) this._face(video, now)
      else if (step === 1) this._hands(video, now)
      else this._pose(video, now)
    } catch { /* a dropped frame */ }
  }

  _face(video, now) {
    const result = this.face.detectForVideo(video, now)
    const faces = result.faceLandmarks || []
    const s = this.segment
    if (s) { s.face += 1; if (faces.length >= 2) s.many += 1 }
    // Brightness of the picture, for the camera check.
    const ctx = this.canvas.getContext('2d', { willReadFrequently: true })
    ctx.drawImage(video, 0, 0, 64, 48)
    const pixels = ctx.getImageData(0, 0, 64, 48).data
    let light = 0
    for (let i = 0; i < pixels.length; i += 4) light += 0.2126 * pixels[i] + 0.7152 * pixels[i + 1] + 0.0722 * pixels[i + 2]
    const brightness = light / (pixels.length / 4) / 255
    if (!faces.length) {
      this.faceBox = null
      this._state({ face: 'none', facing: false, brightness, size: 0, centered: false })
      return
    }
    const area = box(faces[0])
    this.faceBox = area
    const blend = result.faceBlendshapes?.[0]?.categories || []
    const pose = result.facialTransformationMatrixes?.[0] ? headPose(result.facialTransformationMatrixes[0]) : null
    if (this.calibrating && pose) {
      const c = this.calibrating
      c.yaw.push(pose.yaw); c.pitch.push(pose.pitch)
      if (now >= c.until && c.yaw.length >= 5) {
        this.baseline = { yaw: median(c.yaw), pitch: median(c.pitch), ratio: c.ratio.length ? median(c.ratio) : null }
        this.calibrating = null
        this.calibrated?.()
      }
    }
    const base = this.baseline || { yaw: 0, pitch: 0 }
    const dyaw = pose ? pose.yaw - base.yaw : 0, dpitch = pose ? pose.pitch - base.pitch : 0
    const eyesAway = Math.max((shape(blend, 'eyeLookOutLeft') + shape(blend, 'eyeLookInRight')) / 2,
                              (shape(blend, 'eyeLookInLeft') + shape(blend, 'eyeLookOutRight')) / 2,
                              (shape(blend, 'eyeLookUpLeft') + shape(blend, 'eyeLookUpRight')) / 2)
    const eyesDown = (shape(blend, 'eyeLookDownLeft') + shape(blend, 'eyeLookDownRight')) / 2
    // Pitch grows as the head tips back in MediaPipe's frame; "down" is the other way, so compare both signs to the
    // calibrated pose and treat the larger drop towards the desk (eyes down agree) as looking down.
    const facing = pose ? Math.abs(dyaw) <= FACING_YAW && Math.abs(dpitch) <= FACING_PITCH && eyesAway < EYES_AWAY && eyesDown < EYES_DOWN : false
    const down = eyesDown >= EYES_DOWN || (Math.abs(dpitch) > LOOKING_DOWN_PITCH && eyesDown >= 0.3)
    const s2 = this.segment
    if (s2) {
      s2.faceSeen += 1
      if (facing) s2.facing += 1
      if (down) s2.down += 1
      if ((shape(blend, 'mouthSmileLeft') + shape(blend, 'mouthSmileRight')) / 2 >= SMILE) s2.smile += 1
      if ((shape(blend, 'browDownLeft') + shape(blend, 'browDownRight')) / 2 >= BROW_DOWN) s2.brow += 1
      if (pose && s2.lastPose) {
        const dt = (now - s2.lastPose.time) / 1000
        if (dt > 0 && dt < 1) { s2.turn += Math.abs(pose.yaw - s2.lastPose.yaw) + Math.abs(pose.pitch - s2.lastPose.pitch); s2.turnSeconds += dt }
      }
      if (pose) s2.lastPose = { ...pose, time: now }
    }
    this._state({ face: faces.length >= 2 ? 'many' : 'one', facing, brightness, size: area.width,
                  centered: area.cx > 0.25 && area.cx < 0.75 && area.cy > 0.2 && area.cy < 0.8 })
  }

  _pose(video, now) {
    const result = this.pose.detectForVideo(video, now)
    const p = result.landmarks?.[0]
    if (!p) return
    const [nose, left, right] = [p[0], p[11], p[12]]
    if ((left.visibility ?? 1) < 0.5 || (right.visibility ?? 1) < 0.5) return  // shoulders out of frame
    const width = Math.hypot(left.x - right.x, left.y - right.y)
    if (width < 0.05) return
    const tilt = Math.abs(Math.atan2(left.y - right.y, left.x - right.x) * 180 / Math.PI)
    const level = Math.min(tilt, 180 - tilt) <= 10
    const ratio = ((left.y + right.y) / 2 - nose.y) / width  // head height above the shoulders, in shoulder widths
    if (this.calibrating) this.calibrating.ratio.push(ratio)
    const base = this.baseline?.ratio
    const raised = base ? ratio >= base * 0.8 : true
    const s = this.segment
    if (s) { s.pose += 1; if (level && raised) s.upright += 1 }
  }

  _hands(video, now) {
    const result = this.hands.detectForVideo(video, now)
    const hands = result.landmarks || []
    const s = this.segment
    if (!s) return
    s.hands += 1
    if (!hands.length) { s.lastWrists = null; this._touch(s, false); return }
    s.handsSeen += 1
    const wrists = hands.map(h => h[0])
    if (s.lastWrists && s.lastWrists.length === wrists.length) {
      const moved = wrists.some((w, i) => Math.hypot(w.x - s.lastWrists[i].x, w.y - s.lastWrists[i].y) > 0.015)
      if (moved) s.moving += 1
    }
    s.lastWrists = wrists
    const face = this.faceBox
    const touching = Boolean(face) && hands.some(h => [4, 8, 12, 16, 20].some(i => {
      const t = h[i]
      return t.x > face.minX - 0.03 && t.x < face.maxX + 0.03 && t.y > face.minY - 0.03 && t.y < face.maxY + 0.05
    }))
    this._touch(s, touching)
  }

  _touch(s, touching) {
    // Hands are sampled every 0.4 s; a touch counts once it lasts half a second, then not again until it ends.
    if (touching) { s.touching += 0.4; if (s.touching >= TOUCH_MIN_SECONDS && s.touching < TOUCH_MIN_SECONDS + 0.4) s.touches += 1 }
    else s.touching = 0
  }

  _state(change) {
    this.live = { ...this.live, ...change, calibrated: Boolean(this.baseline) }
    const t = performance.now()
    if (!this.lastState || t - this.lastState >= 250) { this.lastState = t; this.onState(this.live) }
  }
}
