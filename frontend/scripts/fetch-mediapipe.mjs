// Puts MediaPipe's runtime and models in public/mediapipe/, so the app serves them itself and a candidate's browser
// never fetches anything from a third party when the camera is on. Runs before `dev` and `build`; files that are
// already there are kept. The folder is git-ignored (about 32 MB).
//
// Runtime: @mediapipe/tasks-vision (npm, Apache-2.0). Models: Google's MediaPipe model cards, Apache-2.0:
//   face landmarker (478 landmarks, 52 expression blendshapes, head pose), pose landmarker lite, hand landmarker.
import { copyFile, mkdir, stat, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const out = join(root, 'public', 'mediapipe')
const wasm = join(root, 'node_modules', '@mediapipe', 'tasks-vision', 'wasm')
const BASE = 'https://storage.googleapis.com/mediapipe-models'
const MODELS = {
  'face_landmarker.task': `${BASE}/face_landmarker/face_landmarker/float16/1/face_landmarker.task`,
  'pose_landmarker_lite.task': `${BASE}/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task`,
  'hand_landmarker.task': `${BASE}/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task`,
}

const exists = async path => { try { return (await stat(path)).size > 0 } catch { return false } }

await mkdir(join(out, 'wasm'), { recursive: true })
for (const name of ['vision_wasm_internal.js', 'vision_wasm_internal.wasm']) {
  if (!(await exists(join(out, 'wasm', name)))) await copyFile(join(wasm, name), join(out, 'wasm', name))
}
for (const [name, url] of Object.entries(MODELS)) {
  const target = join(out, name)
  if (await exists(target)) continue
  process.stdout.write(`Downloading ${name}… `)
  const response = await fetch(url)
  if (!response.ok) throw new Error(`${name}: HTTP ${response.status}`)
  await writeFile(target, Buffer.from(await response.arrayBuffer()))
  console.log('done')
}
