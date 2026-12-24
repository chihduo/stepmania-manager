// The field scrolls at a constant speed in song seconds. Holds are drawn in a
// separate pass so a long trail never covers the next note in that column.
const dance = [-90, 180, 0, 90];
const solo = [-90, -45, 180, 0, 45, 90]; // Left, UpLeft, Down, Up, UpRight, Right
const pump = [-135, -45, null, 45, 135];
const pumpColors = ["#70bbff", "#ff778d", "#ffdb69", "#ff778d", "#70bbff"];

function color(note, angles) {
  if (note.type === "Mine") return "#ff874e";
  if (note.type === "Roll") return "#7af2ab";
  if (angles === pump) return pumpColors[note.col % 5];
  const row = Math.round(note.beat * 48);
  if (row % 48 === 0) return "#ff7285";
  if (row % 24 === 0) return "#61b4ff";
  if (row % 16 === 0) return "#c894ff";
  if (row % 12 === 0) return "#ffda65";
  return "#6be1bb";
}

class Field {
  constructor(canvas, chart, timing) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    if (!this.ctx) throw Error("The browser could not create a drawing surface for the notes.");
    this.arrow = new Path2D("M0 -.48 L.46 -.03 L.27 .16 L.15 .04 L.15 .41 L-.15 .41 L-.15 .04 L-.27 .16 L-.46 -.03 Z");
    this.center = new Path2D("M-.2 -.4 H.2 L.4 -.2 V.2 L.2 .4 H-.2 L-.4 .2 V-.2 Z");
    this.mine = new Path2D("M0 -.44 L.1 -.18 L.35 -.31 L.2 -.05 L.46 .11 L.16 .15 L.2 .43 L0 .24 L-.2 .43 L-.16 .15 L-.46 .11 L-.2 -.05 L-.35 -.31 L-.1 -.18 Z");
    this.timing = timing;
    this.angles = chart.layout === "dance-solo" ? solo : chart.layout.startsWith("pump") ? pump : dance;
    this.count = this.angles.length * (chart.layout.endsWith("double") ? 2 : 1);
    let through = -Infinity;
    this.notes = chart.notes.map(note => {
      const end = note.hold ? timing.seconds(note.beat + note.hold) : note.second;
      through = Math.max(through, end);
      return {...note, end, through, row:noteRow(note.beat), color:color(note, this.angles)};
    });
  }

  resize() {
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    this.width = this.canvas.clientWidth;
    this.height = this.canvas.clientHeight;
    this.canvas.width = Math.round(this.width * ratio);
    this.canvas.height = Math.round(this.height * ratio);
    this.ctx.scale(ratio, ratio);
  }

  draw(second) {
    const {ctx:c, width:w, height:h, angles, count, notes, timing, arrow, center, mine} = this;
    if (!w || !h) return;
    const lane = Math.min(w/(count+.85), h*.153, 84);
    const size = lane*.85, receptor = Math.max(36, size*.97);
    const speed = Math.max((h-receptor)/2.05, lane*3.5);
    const x = col => (w + lane*(2*col-count+1))/2;
    const y = t => receptor + (t-second)*speed;
    const horizon = second + (h-receptor+size)/speed;
    c.clearRect(0, 0, w, h);
    for (let i = 0; i < count; i++) {
      c.fillStyle = i % 2 ? "#ffffff08" : "#ffffff03";
      c.fillRect(x(i)-lane/2, 0, lane, h);
    }
    const beat = timing.beat(second);
    const skin = this.skin && new SkinFrame(c, this.skin, size, beat, second);
    const first = Math.max(0, Math.ceil(beat));
    const last = Math.min(first+128, Math.ceil(timing.beat(horizon)));
    for (let b = first; b <= last; b++) {
      const line = y(timing.seconds(b));
      c.fillStyle = b % 4 ? "#ffffff10" : "#ffffff30";
      c.fillRect(x(0)-lane/2, Math.round(line), count*lane, 1);
    }
    function mark(col, top, fill, outline, type) {
      const angle = angles[col % angles.length];
      c.save();
      c.translate(x(col), top);
      c.scale(size, size);
      c.rotate(angle * Math.PI/180);
      const path = type === "Mine" ? mine : angle === null ? center : arrow;
      c.lineJoin = "round";
      c.fillStyle = fill;
      c.strokeStyle = "#0b162a";
      c.lineWidth = .105;
      c.stroke(path);
      c.fill(path);
      c.strokeStyle = outline;
      c.lineWidth = .036;
      c.stroke(path);
      if (type === "Lift") {
        c.scale(.5, .5);
        c.fillStyle = "#17263c";
        c.fill(path);
      }
      c.restore();
    }

    let lo = 0, hi = notes.length;
    while (lo < hi) {
      const mid = (lo+hi) >> 1;
      if (notes[mid].through < second-.14) lo = mid+1;
      else hi = mid;
    }
    let stop = lo;
    while (stop < notes.length && notes[stop].second <= horizon) stop++;
    for (let i = lo; i < stop; i++) {
      const note = notes[i];
      if (!note.hold || note.end < second) continue;
      const top = y(Math.max(second, note.second));
      if (skin) {
        skin.hold(note, x(note.col), top, y(note.end), h);
        continue;
      }
      c.lineCap = "round";
      c.beginPath();
      c.moveTo(x(note.col), top);
      c.lineTo(x(note.col), y(note.end));
      c.lineWidth = size*.42;
      c.strokeStyle = note.color;
      c.stroke();
      c.lineWidth = size*.28;
      c.strokeStyle = "#12243d85";
      c.stroke();
    }
    if (skin?.images.outline) {
      for (let col = 2; col < count; col += 5) {
        c.drawImage(skin.images.outline, x(col)-lane*2.5, receptor-size/2, lane*5, size);
      }
    }
    for (let col = 0; col < count; col++) {
      if (skin) skin.mark(col, x(col), receptor);
      else mark(col, receptor, "#2a4059", "#bdd0e2");
    }
    for (let i = stop-1; i >= lo; i--) {
      const n = notes[i];
      if (n.end < second-.14) continue;
      const hit = n.second <= second;
      if (hit && n.type === "Mine") continue;
      c.globalAlpha = Math.min(1, 1 + (n.end-second)/.14);
      const top = hit ? receptor : y(n.second);
      if (skin) skin.mark(n.col, x(n.col), top, n);
      else mark(n.col, top, hit ? "#eafff7" : n.color, hit ? "#63f0c2" : "#ffffffb0", n.type);
      c.globalAlpha = 1;
    }
  }
}
