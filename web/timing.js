// Shared by the scrolling chart and Footnotes. During a freeze the beat stays
// fixed. A warp can have many events at one time, so take the last one.
export function clock(points) {
  function at(key, value) {
    let lo = 0, hi = points.length;
    while (lo + 1 < hi) {
      const i = (lo + hi) >> 1;
      if (points[i][key] <= value) lo = i;
      else hi = i;
    }
    return points[lo];
  }
  function seconds(beat) {
    const p = at("beat", beat + 1e-8);
    if (beat < 0) return p.arrival + beat * 60 / p.bpm;
    if (Math.abs(beat - p.beat) < 1e-8) return p.hit;
    return p.after + (beat - p.beat) * p.slope;
  }
  function beat(second) {
    const p = at("arrival", second);
    if (second < p.arrival) return (second - p.arrival) * p.bpm / 60;
    return p.beat + (p.slope ? Math.max(0, second - p.after) / p.slope : 0);
  }
  return {seconds, beat, bpm: second => at("arrival", second).bpm};
}
