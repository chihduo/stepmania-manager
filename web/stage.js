// Render Footnotes' indexed meshes in the worker. A small software depth buffer
// also works in browsers with hardware acceleration disabled. Coordinates and
// light direction follow the game's FootnotesDancer camera.
export class Stage {
  constructor(geometry, double) {
    this.double = double;
    this.meshes = geometry.map(([vertices, triangles]) => ({
      vertices:new Float32Array(vertices), triangles:new Uint32Array(triangles),
      projected:new Float32Array(vertices.byteLength / 36 * 6)
    }));
    this.canvas = new OffscreenCanvas(1, 1);
    this.ctx = this.canvas.getContext("2d");
  }

  draw(pose, {width, height, azimuth, elevation, zoom}) {
    if (width !== this.canvas.width || height !== this.canvas.height) {
      this.canvas.width = width;
      this.canvas.height = height;
      this.image = this.ctx.createImageData(width, height);
      this.depth = new Float32Array(width * height);
    }
    this.image.data.fill(0);
    this.depth.fill(-Infinity);
    const ca = Math.cos(azimuth), sa = Math.sin(azimuth);
    const ce = Math.cos(elevation), se = Math.sin(elevation);
    const scale = zoom * Math.min(height * (this.double ? .43 : .49), width / (this.double ? 2.95 : 2.1));
    this.meshes.forEach(({vertices:v, triangles:t, projected:p}, index) => {
      const m = pose.subarray(20 * index, 20 * index + 20);
      if (!m[19]) return;
      // Inverse transpose up to a common scale. Limbs stretch as the dancer steps.
      const xx=m[5]*m[10]-m[6]*m[9], xy=m[6]*m[8]-m[4]*m[10], xz=m[4]*m[9]-m[5]*m[8];
      const yx=m[9]*m[2]-m[10]*m[1], yy=m[10]*m[0]-m[8]*m[2], yz=m[8]*m[1]-m[9]*m[0];
      const zx=m[1]*m[6]-m[2]*m[5], zy=m[2]*m[4]-m[0]*m[6], zz=m[0]*m[5]-m[1]*m[4];
      for (let i = 0, j = 0; i < v.length; i += 9, j += 6) {
        const x = m[0]*v[i] + m[4]*v[i+1] + m[8]*v[i+2] + m[12];
        const y = m[1]*v[i] + m[5]*v[i+1] + m[9]*v[i+2] + m[13];
        const z = m[2]*v[i] + m[6]*v[i+1] + m[10]*v[i+2] + m[14];
        const along = sa*x + ca*z;
        p[j] = width * .5 + scale * (ca*x - sa*z);
        p[j+1] = height * (this.double ? .67 : .715) - scale * (ce*y - se*along);
        p[j+2] = se*y + ce*along;
        const nx = xx*v[i+3] + yx*v[i+4] + zx*v[i+5];
        const ny = xy*v[i+3] + yy*v[i+4] + zy*v[i+5];
        const nz = xz*v[i+3] + yz*v[i+4] + zz*v[i+5];
        const light = 255 * (.71 + .29 * Math.max(0, (-.43*nx + .77*ny + .47*nz) /
          Math.max(1e-6, Math.sqrt(nx*nx + ny*ny + nz*nz))));
        p[j+3] = light * v[i+6] * m[16];
        p[j+4] = light * v[i+7] * m[17];
        p[j+5] = light * v[i+8] * m[18];
      }
      for (let i = 0; i < t.length; i += 3)
        this.triangle(p, 6*t[i], 6*t[i+1], 6*t[i+2], m[19]);
    });
    this.ctx.putImageData(this.image, 0, 0);
    return this.canvas.transferToImageBitmap();
  }

  triangle(p, a, b, c, alpha) {
    const {width, height, data} = this.image;
    const ax = p[a], ay = p[a+1], bx = p[b], by = p[b+1], cx = p[c], cy = p[c+1];
    const left = Math.max(0, Math.ceil(Math.min(ax, bx, cx)));
    const right = Math.min(width-1, Math.floor(Math.max(ax, bx, cx)));
    const top = Math.max(0, Math.ceil(Math.min(ay, by, cy)));
    const bottom = Math.min(height-1, Math.floor(Math.max(ay, by, cy)));
    const area = (bx-ax)*(cy-ay) - (by-ay)*(cx-ax);
    if (Math.abs(area) < 1e-6 || left > right || top > bottom) return;
    const du = (cy-ay)/area, dv = (ay-by)/area;
    for (let y = top; y <= bottom; y++) {
      let u = du*(left-ax) - (cx-ax)*(y-ay)/area;
      let v = dv*(left-ax) + (bx-ax)*(y-ay)/area;
      for (let i = y*width + left, end = y*width + right; i <= end; i++, u+=du, v+=dv) {
        const w = 1-u-v;
        if (u < 0 || v < 0 || w < 0) continue;
        const z = p[a+2]*w + p[b+2]*u + p[c+2]*v;
        if (z <= this.depth[i]) continue;
        this.depth[i] = z;
        // Shadows are drawn last. Keep the pad beneath them visible.
        const blend = alpha < 1 && data[4*i+3] === 255;
        for (let j = 3; j <= 5; j++) {
          const pixel = 4*i+j-3;
          const color = p[a+j]*w + p[b+j]*u + p[c+j]*v;
          data[pixel] = blend ? color*alpha + data[pixel]*(1-alpha) : color;
        }
        data[4*i+3] = blend ? 255 : 255*alpha;
      }
    }
  }
}
