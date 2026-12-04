// Room positions for drawing a map.
//   autoLayout(mapDef) -> {[room]: {x, y}}  a force-directed layout on a 0–100 grid, the same
//                                           every time for the same rooms and corridors (seeded
//                                           from the room names, no Math.random)
//   roomPositions(mapDef) -> the map's own `layout` when it places every room, else autoLayout
// Display only: it never changes how the game plays.

const MARGIN = 8; // keep room boxes off the picture's edge
const ITERATIONS = 300;

function hash(text) { // FNV-1a, 32 bit
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h;
}

function random(seed) { // mulberry32
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function autoLayout(mapDef) {
  const rooms = Object.keys(mapDef?.rooms || {}).sort();
  const out = {};
  if (rooms.length === 0) return out;
  if (rooms.length === 1) return { [rooms[0]]: { x: 50, y: 50 } };
  const rand = random(hash(rooms.join("\n")));
  const pos = rooms.map((r) => {
    const own = random(hash(r) ^ Math.floor(rand() * 4294967296));
    return { x: own(), y: own() };
  });
  const index = Object.fromEntries(rooms.map((r, i) => [r, i]));
  const edges = (mapDef.corridors || [])
    .map(([a, b]) => [index[a], index[b]])
    .filter(([a, b]) => a !== undefined && b !== undefined && a !== b);
  const k = Math.sqrt(1 / rooms.length);
  for (let step = 0; step < ITERATIONS; step++) {
    const temp = 0.1 * (1 - step / ITERATIONS) + 0.002;
    const move = pos.map(() => ({ x: 0, y: 0 }));
    for (let i = 0; i < pos.length; i++) {
      for (let j = i + 1; j < pos.length; j++) {
        let dx = pos[i].x - pos[j].x;
        let dy = pos[i].y - pos[j].y;
        let d = Math.sqrt(dx * dx + dy * dy);
        if (d < 1e-6) { dx = (i - j) * 1e-3; dy = 1e-3; d = Math.sqrt(dx * dx + dy * dy); }
        const f = (k * k) / d;
        move[i].x += (dx / d) * f; move[i].y += (dy / d) * f;
        move[j].x -= (dx / d) * f; move[j].y -= (dy / d) * f;
      }
    }
    for (const [a, b] of edges) {
      const dx = pos[a].x - pos[b].x;
      const dy = pos[a].y - pos[b].y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1e-6;
      const f = (d * d) / k;
      move[a].x -= (dx / d) * f; move[a].y -= (dy / d) * f;
      move[b].x += (dx / d) * f; move[b].y += (dy / d) * f;
    }
    for (let i = 0; i < pos.length; i++) {
      const len = Math.sqrt(move[i].x ** 2 + move[i].y ** 2) || 1;
      const by = Math.min(len, temp);
      pos[i].x += (move[i].x / len) * by;
      pos[i].y += (move[i].y / len) * by;
    }
  }
  const xs = pos.map((p) => p.x);
  const ys = pos.map((p) => p.y);
  const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const span = 100 - 2 * MARGIN;
  const fit = (v, lo, hi) => (hi - lo < 1e-9 ? 50 : MARGIN + ((v - lo) / (hi - lo)) * span);
  rooms.forEach((r, i) => {
    out[r] = { x: Math.round(fit(pos[i].x, minX, maxX) * 10) / 10,
               y: Math.round(fit(pos[i].y, minY, maxY) * 10) / 10 };
  });
  return out;
}

export function roomPositions(mapDef) {
  const rooms = Object.keys(mapDef?.rooms || {});
  const given = mapDef?.layout || {};
  if (rooms.length && rooms.every((r) => given[r] && Number.isFinite(given[r].x)
                                         && Number.isFinite(given[r].y))) {
    return Object.fromEntries(rooms.map((r) => [r, { x: given[r].x, y: given[r].y }]));
  }
  return autoLayout(mapDef);
}
