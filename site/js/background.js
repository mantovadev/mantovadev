// Animated block background on a 1920x1080 canvas (scale it with CSS if needed): horizontal stripes on a grid of cells, cut
// by a density map, that slide and bend at random but move the way the timeline in the design does. It never repeats.
// No dependencies. The one engine for the site and the stream overlays (stream/overlay/*.html load it from here). A
// "transparent" background clears the canvas instead of painting it, so the page shows through. It only draws while the
// canvas is on screen and returns { stop }. grainTile makes the specks tile, so the page can use it too.
//   map: rows of digits, the share of rows lit in tenths, spread smoothly over the grid
//   colors: [frame, background, blocks] keyframes over a 300-frame loop at 30 fps; one entry for a fixed palette
//   grain: strength of the specks on the blocks, 0 for none
//   motion: { gaps, x, y }: frames from one move to the next (one picked at random each time), and how far one move can go
//           along x (slide, % of the distance between stripes) and y (bend, % of a wave)
//   avoid: CSS selector of the page's text and logos: the blocks never come within MARGIN px of them
//   whole: optional; true draws only whole stripes: one that would run off the visible area (the page may crop the canvas,
//          like a cover background) or into a text margin is left out rather than shown cut. minRun needs it
//   intro: optional { delay, duration } in seconds: the stripes grow from nothing to the map's thickness, as the density
//          field moves in during the first second of the "Sfondo" timeline in the social design
//   minRun: optional, with whole, in canvas px: stripes that show narrower than this are left out, so no slivers
//   scale: optional, CSS px per canvas px. Without it the canvas is 1920x1080, scaled by the page. With it the canvas
//          takes the size of its box and the cells keep one size: a wider box gets more cells, so the stripes grow
//          longer, never taller (the map stretches over them)
//   stairs: optional; true keeps two stacked rows of a stripe from running exactly as long, so stripes step
//   still: optional; true draws one frame at full thickness, no intro and no animation, and draws it again when the box
//          resizes, the page scrolls (a fixed navbar in avoid moves over it) or finishes loading (for visitors who ask for
//          less motion)
// A 256 px tile of black and white specks at low alpha, about the given spread in brightness on a mid-tone block. The stripes
// lay it on their blocks, and the site tiles it over its background too.
window.grainTile = (grain) => {
  const tile = document.createElement("canvas");
  tile.width = tile.height = 256;
  const ctx = tile.getContext("2d");
  const image = ctx.createImageData(256, 256);
  for (let i = 0; i < image.data.length; i += 4) {
    image.data[i] = image.data[i + 1] = image.data[i + 2] = Math.random() < 0.5 ? 0 : 255;
    image.data[i + 3] = Math.random() * grain * 3.5;
  }
  ctx.putImageData(image, 0, 0);
  return tile;
};

window.playBackground = (canvas, { map, colors, grain, motion, avoid, whole, intro, minRun = 0, scale, stairs, still }) => {
  const PERIOD = 4; // rows from one stripe to the next
  const LOOP = 300;
  // the grid: columns 35 px apart from x 15, rows 45.5 px apart from y 40, as in the 1920x1080 design
  let W, H, COLS, ROWS, XS, YS, shares;
  const rand = Math.random;
  // from the design: the timeline's reach, its easing (a quick start, a long settle), the bend and where the stripes rest
  const REACH = [80, 50];
  const EASE = [0.19847, 0, 0.29771, 1];
  const INTRO_EASE = [0.5, 0, 0.5, 1]; // the density field's ease-in-out in the "Sfondo" design
  const WAVE = 0.97; // amplitude of the bend in rows: 2.3% of 1920 px, over a 45.5 px row
  const PHASE = 0.8; // where the stripes sit at offset 0, in rows
  const MARGIN = 40;

  const clearFrame = colors.every(([, bg]) => bg === "transparent");
  const ctx = canvas.getContext("2d", { alpha: clearFrame });

  const noise = ctx.createPattern(window.grainTile(grain), "repeat");

  // the map spread over every cell: the share of rows lit there
  const digit = (x, y) => +map[Math.min(map.length - 1, Math.max(0, y))][Math.min(map[0].length - 1, Math.max(0, x))] / 10;
  // sizes the canvas and its grid; with scale, again whenever its box changes size
  const layout = () => {
    const box = canvas.getBoundingClientRect();
    const w = scale ? Math.max(1, Math.round(box.width / scale)) : 1920;
    const h = scale ? Math.max(1, Math.round(box.height / scale)) : 1080;
    if (w === W && h === H) return;
    [W, H] = [w, h];
    canvas.width = W;
    canvas.height = H;
    XS = [0];
    for (let x = 15; x < W; x += 35) XS.push(x);
    XS.push(W);
    YS = [0];
    for (let y = 40; y < H; y += 45.5) YS.push(Math.floor(y));
    YS.push(H);
    COLS = XS.length - 1;
    ROWS = YS.length - 1;
    shares = Array.from({ length: ROWS }, (_, row) =>
      Array.from({ length: COLS }, (_, col) => {
        const fx = ((col + 0.5) / COLS) * map[0].length - 0.5;
        const fy = ((row + 0.5) / ROWS) * map.length - 0.5;
        const x = Math.floor(fx);
        const y = Math.floor(fy);
        const a = fx - x;
        const b = fy - y;
        return (digit(x, y) * (1 - a) + digit(x + 1, y) * a) * (1 - b) + (digit(x, y + 1) * (1 - a) + digit(x + 1, y + 1) * a) * b;
      }),
    );
  };
  layout();

  // in canvas px: the part of the canvas its parent shows, and with avoid, the areas near the text and logos. Measured at
  // every frame, so a logo that loads late, a ticker or a new talk is never covered. Text counts as far as it shows: its
  // glyphs, clipped to its own box; a box with its own background (a card) counts whole
  const measure = () => {
    const box = canvas.getBoundingClientRect();
    if (!box.width) return null;
    const k = W / box.width;
    const toCanvas = (r, m) => [(r.left - box.left) * k - m, (r.top - box.top) * k - m, (r.right - box.left) * k + m, (r.bottom - box.top) * k + m];
    const clip = canvas.parentElement.getBoundingClientRect();
    const view = toCanvas({ left: Math.max(box.left, clip.left), top: Math.max(box.top, clip.top), right: Math.min(box.right, clip.right), bottom: Math.min(box.bottom, clip.bottom) }, 0);
    const rects = [];
    for (const el of avoid ? document.querySelectorAll(avoid) : []) {
      let r = el.getBoundingClientRect();
      if (!el.matches("img, svg, canvas, video") && getComputedStyle(el).backgroundColor === "rgba(0, 0, 0, 0)") {
        const range = document.createRange();
        range.selectNodeContents(el);
        const t = range.getBoundingClientRect();
        r = { left: Math.max(r.left, t.left), top: Math.max(r.top, t.top), right: Math.min(r.right, t.right), bottom: Math.min(r.bottom, t.bottom) };
      }
      if (r.right > r.left && r.bottom > r.top) rects.push(toCanvas(r, MARGIN));
    }
    return { view, rects };
  };

  // CSS-style cubic-bezier easing: the x of the curve is time, solved by Newton's method
  const ease = (x, [x1, y1, x2, y2] = EASE) => {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    let t = x;
    for (let i = 0; i < 8; i++) {
      const err = ((ax * t + bx) * t + cx) * t - x;
      const slope = (3 * ax * t + 2 * bx) * t + cx;
      if (Math.abs(err) < 1e-6 || Math.abs(slope) < 1e-6) break;
      t -= err / slope;
    }
    t = Math.min(1, Math.max(0, t));
    return ((ay * t + by) * t + cy) * t;
  };
  // the next keyframe [frame, x, y] is picked when the last one is reached: a gap from motion.gaps, then a spot within
  // motion.x and motion.y of the current one, inside the timeline's reach
  const within = (now, step, reach) => {
    const lo = Math.max(-reach, now - step);
    const hi = Math.min(reach, now + step);
    return lo + rand() * (hi - lo);
  };
  let from = [0, 0, 0];
  let to = [0, 0, 0];
  const offsetAt = (f) => {
    while (f >= to[0]) {
      from = to;
      to = [from[0] + motion.gaps[Math.floor(rand() * motion.gaps.length)], within(from[1], motion.x, REACH[0]), within(from[2], motion.y, REACH[1])];
    }
    const k = ease((f - from[0]) / (to[0] - from[0]));
    return [from[1] + (to[1] - from[1]) * k, from[2] + (to[2] - from[2]) * k];
  };

  const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const mix = (a, b, k) => `rgb(${rgb(a).map((v, i) => Math.round(v + (rgb(b)[i] - v) * k))})`;
  const colorsAt = (f) => {
    const t = f % LOOP;
    const n = colors.findLastIndex(([at]) => at <= t);
    const [at, bg, fg] = colors[n];
    const [end, nextBg, nextFg] = colors[n + 1] ?? [LOOP, colors[0][1], colors[0][2]];
    const k = (t - at) / (end - at);
    return [mix(bg, nextBg, k), mix(fg, nextFg, k)];
  };

  const draw = (f) => {
    const [bg, fg] = clearFrame ? [null, colors[0][2]] : colorsAt(f);
    if (scale) layout();
    if (clearFrame) ctx.clearRect(0, 0, W, H);
    else {
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, W, H);
    }
    const [ox, oy] = offsetAt(f);
    const base = PHASE - (ox / 100) * PERIOD;
    // with intro, the stripes start at no thickness and grow to the map's, after a pause
    const grow = intro && !still ? ease(Math.min(1, Math.max(0, (f / 30 - intro.delay) / intro.duration)), INTRO_EASE) : 1;
    const seen = measure();
    if (!seen) return;
    const [vl, vt, vr, vb] = seen.view;
    const blocked = (row, col) => seen.rects.some(([l, t, r, b]) => XS[col] < r && XS[col + 1] > l && YS[row] < b && YS[row + 1] > t);
    // a row shows if it is in view and not the thin leftover at the bottom of a box that ends mid-row
    const shown = (row) => row >= 0 && row < ROWS && YS[row] >= vt - 0.5 && YS[row + 1] <= vb + 0.5 && YS[row + 1] - YS[row] >= 40;
    const cells = Array.from({ length: ROWS }, () => new Uint8Array(COLS));
    // each stripe, in each column, lights a run of rows: a segment. With whole, it is kept only if it shows whole, so a
    // stripe never looks cut at the top or bottom. bands: stripe index -> column -> [first row, last row]
    const bands = new Map();
    for (let col = 0; col < COLS; col++) {
      // straight stripes, bent by one wave across the whole width
      const wave = -WAVE * Math.sin(((W / 2 - (XS[col] + XS[col + 1]) / 2) / W + oy / 100) * 2 * Math.PI);
      let seg = null;
      const close = () => {
        if (seg?.intact) {
          if (!bands.has(seg.k)) bands.set(seg.k, new Map());
          bands.get(seg.k).set(col, [seg.first, seg.last]);
        }
        seg = null;
      };
      // a stripe's rows beyond the grid count too, so one that runs off it is known to be cut
      for (let row = -PERIOD; row < ROWS + PERIOD; row++) {
        const share = shares[Math.min(ROWS - 1, Math.max(0, row))][col] * grow;
        const d = row - base - wave;
        const k = Math.round(d / PERIOD);
        const lit = share > 0 && Math.abs(d - k * PERIOD) < (share * PERIOD) / 2;
        if (!whole) {
          // every lit cell on the grid and clear of the text, cut stripes included
          if (lit && row >= 0 && row < ROWS && !blocked(row, col)) cells[row][col] = 1;
          continue;
        }
        if (!lit || seg?.k !== k) close();
        if (!lit) continue;
        seg ??= { k, first: row, last: row, intact: true };
        seg.last = row;
        if (!shown(row) || blocked(row, col)) seg.intact = false;
      }
      close();
    }
    // neighbouring segments of one stripe make a run; a run that shows narrower than minRun is left out
    for (const cols of bands.values()) {
      let run = [];
      const flush = () => {
        const width = run.reduce((w, col) => w + Math.max(0, Math.min(XS[col + 1], vr) - Math.max(XS[col], vl)), 0);
        if (width >= minRun) {
          for (const col of run) {
            const [first, last] = cols.get(col);
            for (let row = first; row <= last; row++) cells[row][col] = 1;
          }
        }
        run = [];
      };
      for (const col of [...cols.keys()].sort((a, b) => a - b)) {
        if (run.length && col !== run.at(-1) + 1) flush();
        run.push(col);
      }
      flush();
    }
    // the lit cells of a row as runs [first column, last column]
    const runsOf = (line) => {
      const runs = [];
      for (let col = 0; col < COLS; col++) {
        if (!line[col]) continue;
        if (runs.length && runs.at(-1)[1] === col - 1) runs.at(-1)[1] = col;
        else runs.push([col, col]);
      }
      return runs;
    };
    // with stairs, two rows on top of each other never run exactly as long, which would make a block: the lower one
    // gives up a cell, on its end away from the section's edge
    if (stairs) {
      for (let row = 1; row < ROWS; row++) {
        const above = runsOf(cells[row - 1]);
        for (const [a, b] of runsOf(cells[row])) {
          if (b === a || !above.some(([c, d]) => c === a && d === b)) continue;
          const atRight = XS[b + 1] >= vr - 1;
          const atLeft = XS[a] <= vl + 1;
          cells[row][atRight && !atLeft ? a : b] = 0;
        }
      }
    }
    ctx.beginPath();
    for (let row = 0; row < ROWS; row++) {
      for (const [a, b] of runsOf(cells[row])) ctx.rect(XS[a], YS[row], XS[b + 1] - XS[a], YS[row + 1] - YS[row]);
    }
    ctx.fillStyle = fg;
    ctx.fill();
    if (grain) {
      ctx.fillStyle = noise;
      ctx.fill();
    }
  };

  let stopped = false;
  const observers = [];
  if (still) {
    // one frame, redrawn when what it was measured against changes: the box, the scroll, the fonts, the images
    const again = () => { if (!stopped) draw(0); };
    again();
    // two frames after the scroll, so the page's own scroll handlers (a navbar coming back) have run first
    let queued = false;
    const scrolled = () => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => requestAnimationFrame(() => { queued = false; again(); }));
    };
    addEventListener("scroll", scrolled, { passive: true });
    if ("ResizeObserver" in window) {
      const resize = new ResizeObserver(again);
      resize.observe(canvas);
      observers.push(resize);
    }
    document.fonts?.ready.then(again);
    addEventListener("load", again);
    return { stop: () => { stopped = true; removeEventListener("scroll", scrolled); observers.forEach((o) => o.disconnect()); } };
  }

  // nothing is drawn while the canvas is off screen; on its way back it draws at once
  let visible = true;
  let frame = -1;
  if ("IntersectionObserver" in window) {
    const watch = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible) frame = -1;
    });
    watch.observe(canvas);
    observers.push(watch);
  }
  const begin = performance.now();
  const tick = (now) => {
    if (stopped) return;
    const f = Math.max(0, Math.floor(((now - begin) / 1000) * 30)); // the first frame can come a few ms before begin
    if (visible && f !== frame) {
      frame = f;
      draw(f);
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  return { stop: () => { stopped = true; observers.forEach((o) => o.disconnect()); } };
};
