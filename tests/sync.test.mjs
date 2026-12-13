import test from "node:test"
import assert from "node:assert/strict"
import { findAccents, checkTiming } from "../web/sync-worker.js"

const rate = 12000
const rows = Array.from({length:72}, (_, i) => ({time:500 + i * 500, weight:2}))

// Generate independent drum attacks with deterministic noise and a short
// bass tone. Positive offsets put the scheduled chart after the attack.
function recording(offset) {
  const samples = new Float32Array(37 * rate)
  let state = 1293811
  rows.forEach((row, i) => {
    const start = Math.round((row.time - offset(i)) * rate / 1000)
    for (let j = 0; j < rate * .09; j++) {
      state = (Math.imul(state, 1664525) + 1013904223) >>> 0
      const noise = state / 2**31 - 1
      samples[start + j] = Math.exp(-j / 170) * (.32 * noise + .64 * Math.sin(2 * Math.PI * 88 * j / rate))
    }
  })
  return findAccents([samples], rate)
}

test("accent extraction and signed estimates for aligned, early and late taps", () => {
  for (const offset of [0, -73, 90]) {
    const {overall, varying, sections} = checkTiming(rows, recording(() => offset))
    assert.equal(varying, false)
    assert.equal(overall.count, rows.length)
    for (const part of [overall, ...sections]) assert.ok(Math.abs(part.offset - offset) <= 5)
  }
})

test("timing changes across a chart even if the midpoint is aligned", () => {
  const {sections, varying} = checkTiming(rows, recording(i => i * 1.5 - 54))
  assert.ok(varying)
  assert.ok(sections[0].offset < -25 && sections[2].offset > 25)
  assert.ok(Math.abs(sections[1].offset) < 10)
  assert.ok(sections[0].at < sections[1].at && sections[1].at < sections[2].at)
})

test("silence, few taps, offbeats and competing offsets do not imply a correction", () => {
  const silent = findAccents([new Float32Array(rate * 5)], rate)
  assert.deepEqual(silent, [])
  assert.equal(checkTiming(rows, silent).overall, null)
  assert.equal(checkTiming(rows.slice(0, 7), rows).overall, null)
  for (const offset of [() => 250, i => i % 2 ? -55 : 55]) {
    const result = checkTiming(rows, recording(offset))
    assert.equal(result.overall, null)
    assert.equal(result.varying, false)
  }
})

test("a repeated subdivision supports a near-beat match but no unique correction", () => {
  const peaks = rows.flatMap(row => [-125, 0, 125].map(extra => ({time:row.time + extra, weight:1})))
  const result = checkTiming(rows, peaks)
  assert.ok(result.overall.repeated)
  assert.equal(result.overall.offset, 0)
  assert.equal(result.varying, false)
})

test("changing tempos, long rests and offbeat steps are compared at their actual times", () => {
  const taps = rows.map(({time}, i) => ({time:i < 36 ? time : 24000 + (i - 36) * 187.5, weight:i % 2 ? 1 : 2}))
  const peaks = taps.map(({time}) => ({time:time + 48, weight:1}))
  const result = checkTiming(taps, peaks)
  assert.equal(result.overall.offset, -48)
  assert.equal(result.varying, false)
})
