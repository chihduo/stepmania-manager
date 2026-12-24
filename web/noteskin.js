// The editor's existing SM4 (Dance) and Fiesta (Pump) PNGs are usable
// without opening its iframe, starting WebGL or running any noteskin code.
const editorSheets = {
  dance: {
    arrow:"tap-DwqKTAFN.png", receptor:"receptor-5R8Lorwf.png",
    lift:"lift-CXChmvQD.png", mine:"base-D9F4mYP2.png",
    HoldBottomCapActive:"bottomCapActive-BVHFrfdH.png",
    HoldBottomCapInactive:"bottomCapInactive-D64n8m-R.png",
    RollBottomCapActive:"bottomCapActive-1u5NQoIT.png",
    RollBottomCapInactive:"bottomCapInactive-CDXYXfyS.png"
  },
  pump: {
    receptor:"receptors-ClMPK2PG.png", mine:"mine-CXNV-Tkv.png",
    tap0:"DownLeft-CCQpM5KI.png", tap1:"UpLeft-DCVIFOE4.png", tap2:"Center-DEnNgMrZ.png",
    tap3:"UpRight-LoaMP83y.png", tap4:"DownRight-D8WWRxGH.png",
    roll0:"DownLeft-DQvAtmv4.png", roll1:"UpLeft-DdwIun7e.png", roll2:"Center-y78VMvJ2.png",
    roll3:"UpRight-CD7gotAG.png", roll4:"DownRight-C9zgHSqS.png",
    body0:"DownLeft-Dv780hUZ.png", body1:"UpLeft-hBDkZcEo.png", body2:"Center-BL4DQV0a.png",
    body3:"UpRight-DdnVFhNk.png", body4:"DownRight-B6gvcS76.png"
  }
};

const loadedSkins = new Map();
function loadNoteskin(game, source, angles) {
  // Solo and Single use the same textures, but need different pad labels.
  const key = game + "/" + source + "/" + angles.length;
  if (!loadedSkins.has(key)) {
    loadedSkins.set(key, decodeSkin(game, source, angles).catch(() => null));
  }
  return loadedSkins.get(key);
}

async function decodeSkin(game, source, angles) {
  const editor = source === "smeditor";
  const files = editor ? editorSheets[game] : await request("noteskin/" + game);
  if (!Object.keys(files).length) return null;
  const images = {};
  await Promise.all(Object.entries(files).map(async ([name, path]) => {
    const image = new Image();
    image.src = editor ? "smeditor/assets/" + path : path;
    await image.decode();
    images[name] = image;
  }));
  const skin = {images, editor, pump:game === "pump", angles};
  // Rasterize one pad of static targets. Both sides use the same labels on Double.
  const canvas = document.createElement("canvas");
  const size = canvas.width = canvas.height = 96;
  const ctx = canvas.getContext("2d", {willReadFrequently:true});
  const frame = new SkinFrame(ctx, skin, size, skin.pump ? .45 : 0, 0);
  skin.panels = angles.map((_, col) => {
    ctx.clearRect(0, 0, size, size);
    frame.mark(col, size/2, size/2);
    return ctx.getImageData(0, 0, size, size);
  });
  return skin;
}

// StepMania has 48 rows per beat. Test the coarsest matching division
// first, with the final texture row shared by 64ths and finer notes.
function noteRow(beat) {
  const row = Math.round(beat * 48);
  return [48, 24, 16, 12, 8, 6, 4, 1].findIndex(step => row % step === 0);
}

class SkinFrame {
  constructor(ctx, skin, size, beat, second) {
    this.ctx = ctx;
    this.images = skin.images;
    this.editor = skin.editor;
    this.pump = skin.pump;
    this.angles = skin.angles;
    this.size = size;
    this.beat = beat;
    this.second = second;
    // Derive every frame from the preview clock so a paused seek is repeatable.
    this.phase = beat - Math.floor(beat);
    this.frame = this.pump ? Math.floor(second / (this.editor ? .3 : .25) * 6) % 6
                           : Math.floor(((beat % 4 + 4) % 4) * 2);
  }

  // Sprites are square cells, drawn around the current origin.
  sprite(image, column = 0, row = 0, columns = 1, size = this.size) {
    const cell = image.width / columns;
    this.ctx.drawImage(image, column*cell, row*cell, cell, cell, -size/2, -size/2, size, size);
  }

  mark(column, x, y, note) {
    const {ctx:c, images:a, editor, size, frame, phase} = this;
    const col = column % this.angles.length;
    c.save();
    c.translate(x, y);
    if (note?.type === "Mine") {
      if (this.pump && editor) this.sprite(a.mine, frame%3, Math.floor(frame/3), 3);
      else {
        c.rotate((editor ? this.second : this.beat) * 2*Math.PI);
        this.sprite(a.mine);
      }
    } else {
      // Both Dance sheets point down. Field angles start at up.
      if (!this.pump) c.rotate((this.angles[col] + 180) % 360 * Math.PI/180);
      else if (!editor && col > 2) c.scale(-1, 1);
      if (note?.type === "Lift" && !(editor && !this.pump)) {
        const pulse = .95 + .05*Math.cos(phase * Math.PI*2);
        c.scale(pulse, pulse);
      }
      if (this.pump) this.pumpMark(col, note);
      else this.danceMark(note);
      if (note && note.second <= this.second) {
        c.globalCompositeOperation = "lighter";
        c.globalAlpha *= .5;
        if (a.rflash) this.sprite(a.rflash, 0, 0, 1, size*148/128);
        else if (this.pump) this.pumpMark(col, note);
        else this.danceMark(note);
      }
    }
    c.restore();
  }

  danceMark(note) {
    const {ctx:c, images:a, editor, size, phase, frame} = this;
    if (!note) {
      c.globalAlpha *= .72 + .28*(1-phase);
      this.sprite(a.receptor);
    } else if (note.type === "Lift") {
      if (editor) this.sprite(a.lift, Math.floor(frame/2), 0, 4);
      else this.sprite(a.arrow, 0, 7);
    } else if (editor) {
      this.sprite(a.arrow, frame, note.row, 8);
    } else {
      this.sprite(a.arrow, 0, note.row);
      const alpha = c.globalAlpha;
      for (let i = 0; i < 4; i++) {
        c.globalAlpha = alpha * .35 * ((phase + i/4) % 1);
        c.drawImage(a.circle, -size/16, (11-10*i)*size/64, size/8, size/8);
      }
      c.globalAlpha = alpha;
    }
  }

  pumpMark(col, note) {
    const {ctx:c, images:a, editor, phase, frame} = this;
    if (!editor && col > 2) col = 4-col;
    if (!note) {
      const target = editor ? a.receptor : a["receptor" + col];
      this.sprite(target, editor ? col : 0, 0, editor ? 5 : 1);
      // Fiesta's second row is a full-color target. Blend it over the
      // gray one to keep the white detail visible at the beat.
      if (!editor) c.globalCompositeOperation = "lighter";
      c.globalAlpha = editor ? (1-phase)/2 : this.beat < 0 ? 0 : Math.max(0, 1-2*phase);
      this.sprite(target, editor ? col : 0, 1, editor ? 5 : 1);
    } else {
      const tap = a[(editor && note.type === "Roll" ? "roll" : "tap") + col];
      this.sprite(tap, frame%3, Math.floor(frame/3), 3);
    }
  }

  hold(note, x, top, end, height) {
    const {ctx:c, images:a, editor, size, frame} = this;
    const left = x-size/2;
    if (this.pump) {
      // Fiesta packs the body and arrow cap into a single three-cell strip.
      // StepMania has separate sheets, including distinct right-side trails.
      const col = note.col%5, cell = editor ? 96 : 64;
      const body = a["body" + col], cap = editor ? body : a["cap" + col];
      const sy = editor ? 2*cell : 0;
      const bottom = end-size/2;
      if (bottom > top) {
        c.drawImage(body, frame*cell, 0, cell, editor ? 2*cell : cell, left, top, size, bottom-top+.5);
      }
      const crop = Math.max(0, top-bottom);
      if (crop < size && bottom < height) {
        const cut = cell*crop/size;
        c.drawImage(cap, frame*cell, sy+cut, cell, cell-cut, left, bottom+crop, size, size-crop);
      }
      return;
    }
    const kind = note.type === "Roll" ? "Roll" : "Hold";
    const state = note.second <= this.second ? "Active" : "Inactive";
    const cap = a[kind + "BottomCap" + state];
    if (editor) {
      // The plain SM4 shaft uses the same gradient as the middle of its cap.
      c.drawImage(cap, 0, 16, 64, 1, left, top, size, end-top);
      if (end < height) c.drawImage(cap, left, end, size, size);
    } else {
      const body = a[kind + "Body" + state];
      c.drawImage(a[kind + "TopCap" + state], left, top-size/2, size, size/2);
      // Stretch the plain shaft in a single pass. Only rolls need repeated
      // chevrons. Overlap the edges slightly to avoid subpixel seams.
      if (kind === "Hold") {
        c.drawImage(body, left, top-.5, size, end-top+1);
      } else {
        for (let y = top; y < Math.min(end, height); y += size/2) {
          const h = Math.min(size/2, end-y);
          c.drawImage(body, 0, 0, 128, h*128/size, left, y-.5, size, h+1);
        }
      }
      if (end < height) c.drawImage(cap, left, end, size, size/2);
    }
  }
}
