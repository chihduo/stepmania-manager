// Adapted from StepMania Utils/Footnotes. See web/footnotes/StepMania-LICENSE.txt.
import { DancerScene } from "footnotes/gui/dancer/DancerScene"
import { DancerMotion } from "footnotes/gui/dancer/DancerMotion"
import { Color } from "three-core"
import { scene } from "native-renderer"
import { nativeMount } from "./mount"
import { ParityInternals } from "footnotes/chart/stats/parity/ParityInternals"
import { STAGE_LAYOUTS } from "footnotes/chart/stats/parity/StageLayouts"
import { getDancerTiming } from "footnotes/gui/dancer/DancerFootwork"

// Hundreds of thousands of edges can have identical read-only scores.
// Match every component before sharing one, since distinct moves can tie.
// Limit the lookup table even on charts with continuously changing tempo.
function sharedEdgeCosts() {
  const byTotal = new Map()
  return costs => {
    const previous = byTotal.get(costs.TOTAL)
    if (previous) {
      const keys = Object.keys(costs)
      if (keys.length === Object.keys(previous).length && keys.every(key => Object.is(previous[key], costs[key])))
        return previous
    }
    if (byTotal.size >= 4096) byTotal.clear()
    byTotal.set(costs.TOTAL, costs)
    return costs
  }
}

export function planMovement(input, secondsFromBeat, beatFromSeconds, {style = "Minimal effort", moves} = {}) {
  const { notes, rate } = input
  const layout = STAGE_LAYOUTS[input.layout]
  if (!layout) throw new Error("This pad layout is unsupported.")
  if (!notes.length || !(rate > 0) || !Number.isFinite(rate))
    throw new Error("A playable chart and a positive music rate are required.")
  const chart = { getNotedata: () => notes, getSecondsFromBeat: secondsFromBeat,
    getBeatFromSeconds: beatFromSeconds, stats: {} }
  const timing = getDancerTiming(chart, rate)
  const planner = new ParityInternals(input.layout, style, moves)
  planner.shareCost = sharedEdgeCosts()
  chart.stats.parity = planner.compute(notes[0].beat, notes.at(-1).beat, notes, timing)
  return { chart, layout, timing, parity: chart.stats.parity }
}

const displayColor = new Color()
let motion, dancer, meshes, transforms

// The preview supplies the same timing conversions to the chart and dancer.
export function prepare(input, secondsFromBeat, beatFromSeconds, options) {
  const { rate, end } = input
  const { chart, layout, parity } = planMovement(input, secondsFromBeat, beatFromSeconds, options)
  const conflict = parity?.moveConflict
  if (!parity || parity.states.length <= 2) {
    if (conflict) return { ready: false, conflict }
    throw new Error("Footnotes could not find a two-foot sequence for this chart.")
  }
  motion = new DancerMotion(chart, layout, rate, end)
  dancer = new DancerScene(nativeMount(), () => {})
  dancer.setLayout(layout)
  dancer.resize(320, 240)
  dancer.draw(motion.sample(0))
  meshes = []
  scene.traverse(object => { if (object.isMesh) meshes.push(object) })
  // Blend shadows over the finished pad in the software renderer.
  meshes.sort((a, b) => Number(a.material.transparent) - Number(b.material.transparent))
  transforms = new Float32Array(meshes.length * 20)
  return { ready: true, conflict, fastSteps: motion.fastSteps.length }
}

// Indexed geometry stays in the stage renderer. Only the world transforms
// and material colors change while the audio is playing.
export function geometry() {
  return meshes.map(mesh => {
    const { position, normal, color } = mesh.geometry.attributes
    const vertices = new Float32Array(position.count * 9)
    for (let i = 0; i < position.count; i++) {
      let rgb = [1, 1, 1]
      if (color) rgb = displayColor.fromBufferAttribute(color, i).convertLinearToSRGB().toArray()
      vertices.set([position.getX(i), position.getY(i), position.getZ(i),
        normal.getX(i), normal.getY(i), normal.getZ(i), ...rgb], i * 9)
    }
    const indices = mesh.geometry.index
    const triangles = indices ? Uint32Array.from(indices.array) : Uint32Array.from({length: position.count}, (_, i) => i)
    // Match the pad's flat arrows and Pump center discs to the tiles below
    // them. The stage can replace just these labels while keeping the tiles,
    // foot highlights and original geometry for the Simple view.
    let column = -1
    if (mesh.parent === dancer.pad && ["ShapeGeometry", "CircleGeometry"].includes(mesh.geometry.type)) {
      column = dancer.tiles.findIndex(tile =>
        tile.position.x === mesh.position.x && tile.position.z === mesh.position.z)
    }
    return [vertices.buffer, triangles.buffer, column]
  })
}

// Footnotes' sole radii are 0.057 and 0.132. Keep the shadow inside that
// footprint even at peak lift. Contact includes a pivot on a held panel.
function shadeFoot(shadow, foot) {
  shadow.scale.set(0.05, 0.11, 1)
  const air = Math.max(0, foot.lift - 0.002)
  shadow.material.opacity = foot.contact ? 0 : 0.26 * Math.min(1, air / 0.03)
}

export function sample(second) {
  const pose = motion.sample(second)
  dancer.draw(pose)
  shadeFoot(dancer.legs[0].shadow, pose.left)
  shadeFoot(dancer.legs[1].shadow, pose.right)
  scene.updateMatrixWorld(true)
  meshes.forEach((mesh, i) => {
    const offset = i * 20
    transforms.set(mesh.matrixWorld.elements, offset)
    displayColor.copy(mesh.material.color).convertLinearToSRGB().toArray(transforms, offset + 16)
    transforms[offset + 19] = mesh.material.opacity
  })
  return [transforms.buffer, pose.coaching, pose.paceWarning]
}
