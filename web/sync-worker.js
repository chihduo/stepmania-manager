// Match chart rows against attacks in the recording. Times in this file
// are milliseconds at normal speed. Positive offsets mean the tap is late.
const STEP = 5, RANGE = 180, TOLERANCE = 20;
const SIZE = 256;

// A short Hann-windowed FFT every 5 ms. Positive changes in log magnitude
// across the spectrum pick up drum hits even under a sustained melody.
export function findAccents(channels, rate) {
  const hop = Math.round(rate * STEP / 1000);
  const frames = Math.floor((channels[0].length - SIZE) / hop) + 1;
  if (frames < 3) return [];
  const flux = new Float32Array(frames), previous = new Float32Array(SIZE / 2);
  const real = new Float32Array(SIZE), imag = new Float32Array(SIZE);
  const window = new Float32Array(SIZE), reverse = new Uint8Array(SIZE);
  const sin = new Float32Array(SIZE), cos = new Float32Array(SIZE);
  for (let i = 0; i < SIZE; i++) {
    sin[i] = Math.sin(-2 * Math.PI * i / SIZE);
    cos[i] = Math.cos(-2 * Math.PI * i / SIZE);
    window[i] = .5 - .5 * cos[i];
    reverse[i] = (reverse[i >> 1] >> 1) | ((i & 1) << 7);
  }

  for (let frame = 0; frame < frames; frame++) {
    imag.fill(0);
    for (let i = 0; i < SIZE; i++) {
      const at = frame * hop + i;
      let value = 0;
      for (const channel of channels) value += channel[at];
      real[reverse[i]] = value * window[i] / channels.length;
    }
    for (let half = 1; half < SIZE; half *= 2) {
      const stride = SIZE / (2 * half);
      for (let start = 0; start < SIZE; start += 2 * half) {
        for (let j = 0; j < half; j++) {
          const a = start + j, b = a + half, k = j * stride;
          const x = real[b] * cos[k] - imag[b] * sin[k];
          const y = real[b] * sin[k] + imag[b] * cos[k];
          real[b] = real[a] - x;
          imag[b] = imag[a] - y;
          real[a] += x;
          imag[a] += y;
        }
      }
    }
    for (let k = 1; k < previous.length; k++) {
      const value = Math.log1p(Math.sqrt(real[k] ** 2 + imag[k] ** 2));
      flux[frame] += Math.max(0, value - previous[k]);
      previous[k] = value;
    }
  }

  // Compare peaks with their local background, so a loud chorus cannot
  // outweigh a quieter verse. Ignore the first window's artificial attack.
  flux[0] = 0;
  const sum = new Float64Array(frames + 1), peaks = [];
  for (let i = 0; i < frames; i++) sum[i + 1] = sum[i] + flux[i];
  for (let i = 1; i < frames - 1; i++) {
    const lo = Math.max(0, i - 60), hi = Math.min(frames, i + 61);
    const mean = (sum[hi] - sum[lo]) / (hi - lo);
    const v = flux[i];
    if (v < .15 || v < 1.65 * mean || v <= flux[i-1] || v < flux[i+1]) continue;
    // An attack peaks as it moves through the rising part of the window.
    const time = (i * hop + .625 * SIZE) * 1000 / rate;
    const weight = Math.min(4, v / Math.max(.1, mean) - 1);
    const last = peaks.at(-1);
    if (last && time - last.time < 35) {
      if (weight <= last.weight) continue;
      peaks.pop();
    }
    peaks.push({time, weight});
  }
  return peaks;
}

// Vote for a shared offset instead of pairing each tap with the closest
// sound. Nearest-neighbour matching biases even unrelated rhythms toward 0.
function estimate(rows, peaks, minimum) {
  if (rows.length < minimum) return null;
  const scores = new Float64Array(2 * RANGE / STEP + 1);
  let first = 0;
  const pairs = [];
  for (const row of rows) {
    while (first < peaks.length && peaks[first].time < row.time - RANGE) first++;
    for (let i = first; i < peaks.length && peaks[i].time <= row.time + RANGE; i++) {
      const offset = row.time - peaks[i].time;
      const weight = row.weight * peaks[i].weight;
      pairs.push({offset, weight, row});
      const center = Math.round((offset + RANGE) / STEP);
      for (let k = Math.max(0, center - 4); k <= Math.min(scores.length - 1, center + 4); k++) {
        scores[k] += weight * Math.max(0, 1 - Math.abs(k * STEP - RANGE - offset) / TOLERANCE);
      }
    }
  }
  const best = Math.max(...scores);
  const mean = scores.reduce((n, v) => n + v, 0) / scores.length;
  if (!best || best < 2 * mean) return null;
  let index = scores.indexOf(best);
  // A fast repeating rhythm may fit both the actual taps and a neighbouring
  // subdivision. In that case only report direct evidence near zero, never
  // suggest a shift by a whole subdivision.
  const repeated = scores.some((score, i) => Math.abs(i - index) * STEP >= 40 && score > .8 * best);
  if (repeated) {
    const mid = RANGE / STEP, radius = TOLERANCE / STEP;
    const near = scores.subarray(mid - radius, mid + radius + 1);
    const aligned = Math.max(...near);
    if (aligned < .7 * best) return null;
    index = mid - radius + near.indexOf(aligned);
  }
  const mode = index * STEP - RANGE;
  if (Math.abs(mode) > RANGE - TOLERANCE) return null;
  const matches = pairs.filter(pair => Math.abs(pair.offset - mode) < TOLERANCE);
  const count = new Set(matches.map(pair => pair.row)).size;
  // Dense music produces accidental matches, especially on short charts.
  // Estimate their frequency from the number of peaks in all search windows
  // and require a substantial margin above that background.
  const chance = Math.min(1, pairs.length * TOLERANCE / (rows.length * RANGE));
  const expected = rows.length * chance;
  const background = expected + 4 * Math.sqrt(expected * (1 - chance));
  if (count < Math.max(minimum, background, rows.length * (repeated ? .6 : .2))) return null;
  let total = 0, weight = 0;
  for (const pair of matches) {
    total += pair.offset * pair.weight;
    weight += pair.weight;
  }
  const offset = Math.round(total / weight);
  if (repeated && Math.abs(offset) > TOLERANCE) return null;
  return {offset, count, repeated, at:matches[Math.floor(matches.length / 2)].row.time};
}

export function checkTiming(rows, peaks) {
  const overall = estimate(rows, peaks, 8);
  const sections = [];
  if (rows.length >= 18) {
    const start = rows[0].time, span = (rows.at(-1).time - start) / 3;
    for (let i = 0; i < 3; i++) {
      const part = rows.filter(row => row.time >= start + i * span && (i === 2 || row.time < start + (i + 1) * span));
      sections.push(estimate(part, peaks, 6));
    }
  }
  const offsets = sections.filter(Boolean).map(section => section.offset);
  const varying = offsets.length >= 2 && Math.max(...offsets) - Math.min(...offsets) >= 40;
  return {overall, sections, varying, total:rows.length};
}

if (typeof self !== "undefined") self.onmessage = ({data}) => {
  const peaks = data.peaks || findAccents(data.channels, data.rate);
  self.postMessage({peaks, result:checkTiming(data.rows, peaks)});
};
