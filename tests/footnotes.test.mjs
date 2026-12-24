// Run against the generated module, including the manager's renderer adapter.
import assert from "node:assert/strict"
import test from "node:test"
import { Footnotes } from "../web/footnotes/dancer.js"
import { Stage } from "../web/stage.js"

const seconds = beat => beat / 2
const beat = second => second * 2
const defaults = { swing: "default", crossed: "default", bracket: "exclude" }
const styles = ["Minimal effort", "Free style", "Natural", "Alternating"]

function song(rows, layout = "dance-single") {
  const notes = rows.flatMap((row, beat) => row.map(col =>
    ({ type: "Tap", col, beat, second: seconds(beat) })))
  return { layout, notes, rate: 1, end: seconds(rows.length) + 2 }
}

test("all four styles plan Dance and Pump layouts, including Solo", () => {
  for (const layout of ["dance-single", "dance-solo", "dance-double", "pump-single", "pump-double"]) {
    const chart = song([[0], [1], [2], [3], [1], [0], [1], [2], [0]], layout)
    const routes = styles.map(style => {
      const { parity } = Footnotes.planMovement(chart, seconds, beat, { style, moves: defaults })
      assert.equal(parity.moveConflict, undefined)
      assert.equal(parity.states.length, chart.notes.length + 2)
      return parity.states.map(row => row.footColumns)
    })
    if (layout === "dance-single") {
      assert.notDeepEqual(routes[0], routes[2])
      assert.notDeepEqual(routes[2], routes[3])
    }
  }
})

test("every panel has one replaceable label in chart order", () => {
  for (const [layout, count] of [["dance-single", 4], ["dance-solo", 6], ["dance-double", 8], ["pump-single", 5], ["pump-double", 10]]) {
    assert.ok(Footnotes.prepare(song([[0], [1], [2], [3]], layout), seconds, beat).ready)
    const labels = Footnotes.geometry().map(mesh => mesh[2]).filter(column => column >= 0)
    assert.deepEqual(labels, Array.from({length:count}, (_, i) => i))
  }
})

test("Solo uses the two upper diagonals and dances on all six columns", () => {
  const chart = song([[0], [1], [2], [3], [4], [5]], "dance-solo")
  const { layout } = Footnotes.planMovement(chart, seconds, beat)
  assert.deepEqual(layout.layout.map(({x, y}) => [x, y]), [[-1,0], [-1,1], [0,-1], [0,1], [1,1], [1,0]])
  const plan = Footnotes.prepare(chart, seconds, beat)
  assert.ok(plan.ready && !plan.padOnly && !plan.conflict)
  for (const note of chart.notes)
    assert.ok(new Float32Array(Footnotes.sample(note.second)[0]).every(Number.isFinite))
})

test("when five panels coincide, the pad shows every contact, respects holds and supports seeking", () => {
  const chart = song([[0, 1, 2, 4, 5], [3, 5], [0]], "dance-solo")
  Object.assign(chart.notes[1], { type: "Hold", hold: 1.5 })
  chart.notes[6].type = "Mine"
  const before = structuredClone(chart.notes)
  const plan = Footnotes.prepare(chart, seconds, beat)
  assert.ok(plan.ready && plan.padOnly && !plan.conflict)
  assert.equal(plan.fastSteps, undefined)
  assert.deepEqual(chart.notes, before)
  const labels = Footnotes.geometry().map(mesh => mesh[2])
  assert.deepEqual(labels.filter(col => col >= 0), [0, 1, 2, 3, 4, 5])
  function highlighted(time) {
    const colors = new Float32Array(Footnotes.sample(time)[0])
    // Each tile immediately precedes its arrow in the Footnotes pad.
    return labels.filter((col, i) => col >= 0 && colors[(i - 1) * 20 + 17] > .7)
  }
  assert.deepEqual(highlighted(0), [0, 1, 2, 4, 5])
  assert.deepEqual(highlighted(.52), [1, 3])
  assert.deepEqual(highlighted(.8), [])
  assert.deepEqual(highlighted(.4), [1])
  assert.deepEqual(highlighted(-.1), [])
  assert.deepEqual(highlighted(1), [0])
})

test("pad labels preserve transparent pixels and stay beneath closer geometry", () => {
  const image = {width:3, height:3, data:new Uint8ClampedArray(36).fill(255)}
  const stage = {image, depth:new Float32Array(9)}
  stage.depth[5] = 2
  const stamp = {width:3, height:3, data:new Uint8ClampedArray(36)}
  stamp.data[4*4+3] = stamp.data[4*5+3] = 255
  Stage.prototype.panel.call(stage, stamp, 1, 1, 1, 3/.226, 1, 0, 0, 1)
  assert.deepEqual([...image.data.slice(12, 24)], [255,255,255,255, 0,0,0,255, 255,255,255,255])
})

test("each exclusion reports the first blocked beat, including before the first valid step", () => {
  const swing = song([[0, 2], [3], [0], [3]])
  Object.assign(swing.notes[1], { type: "Hold", hold: 4 })
  const crossed = song([[0, 3], [0]])
  // Constrain the opening jump to right heel on Left, left heel on Right.
  crossed.notes[0].parity = { override: 3 }
  crossed.notes[1].parity = { override: 1 }
  for (const [chart, move, at] of [
    [swing, "swing", 1], [crossed, "crossed", 0],
    [song([[1, 3], [0, 1, 3], [0]]), "bracket", 1],
    [song([[0, 1, 3], [0]]), "bracket", 0]
  ]) {
    const plan = value => Footnotes.prepare(chart, seconds, beat, { moves: { ...defaults, [move]: value } })
    const blocked = plan("exclude")
    assert.deepEqual(blocked.conflict, { beat: at, moves: [move] })
    assert.equal(blocked.ready, at > 0)
    const complete = plan("allow")
    assert.ok(complete.ready && !complete.conflict)
  }
})

function overlappingHolds(tailBeat, rate = 1) {
  const chart = song([[1, 3], [], [0], [2]])
  chart.rate = rate
  Object.assign(chart.notes[0], { type: "Hold", hold: tailBeat })
  Object.assign(chart.notes[1], { type: "Hold", hold: 4 })
  return chart
}

test("the moving foot may leave a hold up to 200 ms early at the selected speed", () => {
  for (const rate of [.5, .75, 1, 1.25]) {
    // The tap at beat 2 needs the foot on Down. Right remains held until beat 4.
    const chart = overlappingHolds(2 + beat(.199 * rate), rate)
    const original = structuredClone(chart.notes)
    const { parity } = Footnotes.planMovement(chart, seconds, beat)
    assert.equal(parity.moveConflict, undefined)
    const [, head, tap] = parity.states
    assert.equal(tap.action[0], head.action[1])
    assert.equal(tap.action[1], 0)
    assert.equal(tap.action[3], head.action[3])
    assert.equal(tap.releasedHolds.get(1), seconds(chart.notes[0].hold) - .2 * rate)
    assert.deepEqual(chart.notes, original)

    const longer = overlappingHolds(2 + beat(.201 * rate), rate)
    const blocked = Footnotes.planMovement(longer, seconds, beat)
    assert.deepEqual(blocked.parity.moveConflict, { beat: 2, moves: ["bracket"] })
  }
})

test("the dancer keeps the supporting foot down during a hold transfer in every style", () => {
  for (const style of styles) {
    for (const rate of [.5, .75, 1, 1.25]) {
      const plan = Footnotes.prepare(overlappingHolds(2, rate), seconds, beat, { style })
      assert.ok(plan.ready && !plan.padOnly && !plan.conflict, style)
      assert.equal(plan.fastSteps, 0)
      const visible = shoeShadows()
      assert.deepEqual(visible(1 - .2 * rate), [false, false])
      assert.deepEqual(visible(1 - .1 * rate), [true, false])
      assert.deepEqual(visible(1), [false, false])
      assert.deepEqual(visible(1 - .1 * rate), [true, false], "seeking back mid-step")
    }
  }
})

function shoeShadows() {
  // The two translucent shadow discs are drawn last. Inspect both scale
  // axes in world space so turning the shoes cannot invalidate the test.
  const geometry = Footnotes.geometry()
  for (const [, indices] of geometry.slice(-2)) assert.equal(indices.byteLength, 18 * 3 * 4)
  return time => {
    const pose = new Float32Array(Footnotes.sample(time)[0])
    return [geometry.length - 2, geometry.length - 1].map(index => {
      const i = index * 20
      const width = Math.hypot(...pose.subarray(i, i + 3))
      const length = Math.hypot(...pose.subarray(i + 4, i + 7))
      assert.ok(width > 0 && width <= 0.057 && length > 0 && length <= 0.132)
      assert.ok(pose[i + 19] >= 0 && pose[i + 19] < 0.3)
      return pose[i + 19] > 0
    })
  }
}

test("shadows fade independently, disappear at contact and stay smaller than the sole", () => {
  const chart = song([[0, 3], [1, 2], [0], [3], [1, 3], [0, 2]])
  assert.ok(Footnotes.prepare(chart, seconds, beat).ready)
  const visible = shoeShadows()
  for (let n = 0; n <= 250; n++) {
    const shadows = visible(n / 100)
    if (n % 50 === 0) assert.deepEqual(shadows, [false, false])
  }
  assert.deepEqual(visible(0.3), [true, true])
  assert.deepEqual(visible(0.9), [true, false])
  assert.deepEqual(visible(1.4), [false, true])
})

test("a translucent shadow darkens the pad without clearing its pixels", () => {
  const image = { width: 1, height: 1, data: new Uint8ClampedArray([160, 80, 40, 255]) }
  const stage = { image, depth: [0] }
  const triangle = [-1, -1, 1, 0, 0, 0,  2, -1, 1, 0, 0, 0,  -1, 2, 1, 0, 0, 0]
  Stage.prototype.triangle.call(stage, triangle, 0, 6, 12, 0.25)
  assert.deepEqual([...image.data], [120, 60, 30, 255])
})
