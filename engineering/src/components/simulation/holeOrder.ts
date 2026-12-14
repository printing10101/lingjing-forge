import type { Candidate } from "./solidTypes";

const number = "([+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))";
const locate = new RegExp(
  "^G0?0\\s*X" + number + "\\s*Y" + number + "\\s*Z" + number + "$",
);
const plunge = new RegExp("^G0?1\\s*Z" + number + "\\s*F" + number + "$");
const retract = new RegExp("^G0?0\\s*Z" + number + "$");

interface Hole {
  x: number;
  y: number;
  block: string[];
}
const distance = (a: Hole, b: Hole) => Math.hypot(a.x - b.x, a.y - b.y);

// Keep the entry and exit moves identical. Reverse only complete independent blocks.
export function reorderHoles(program: Candidate): Candidate {
  const unsupported =
    "仅支持 G21 G17 G90 开头、M30 结束的 4 至 500 个独立孔，每孔三行均须明确指定定位、下刀进给和退刀。";
  const lines = program.text.trim().split(/\r\n?|\n/);
  const normalized = lines.map((s) => s.trim().toUpperCase());
  if (
    program.tools?.length ||
    !Number.isFinite(program.diameter) ||
    program.diameter <= 0 ||
    !/^G21\s+G17\s+G90$/.test(normalized[0]) ||
    normalized[normalized.length - 1] !== "M30" ||
    (lines.length - 2) % 3 !== 0 ||
    lines.length < 14 ||
    lines.length > 1502
  )
    throw new Error(unsupported);
  const holes: Hole[] = [];
  let plane = NaN;
  for (let i = 1; i < lines.length - 1; i += 3) {
    const p = locate.exec(normalized[i]),
      f = plunge.exec(normalized[i + 1]),
      r = retract.exec(normalized[i + 2]);
    if (!p || !f || !r) throw new Error(unsupported);
    const x = Number(p[1]),
      y = Number(p[2]),
      z = Number(p[3]);
    if (!holes.length) plane = z;
    if (
      ![x, y, z, Number(f[1]), Number(f[2])].every((v) => Math.abs(v) <= 1e8) ||
      z !== plane ||
      Number(r[1]) !== plane ||
      Number(f[1]) >= z ||
      Number(f[2]) <= 0
    )
      throw new Error(unsupported);
    const hole = { x, y, block: lines.slice(i, i + 3) };
    if (holes.some((other) => distance(other, hole) <= program.diameter))
      throw new Error("孔位重叠或相切，无法确认各孔独立。");
    holes.push(hole);
  }
  let improved = false;
  for (let pass = 0; pass < 8; pass++) {
    let best = 0.001,
      first = 0,
      last = 0;
    for (let i = 1; i < holes.length - 2; i++) {
      const a = holes[i - 1],
        b = holes[i],
        before = distance(a, b);
      for (let j = i + 1; j < holes.length - 1; j++) {
        const c = holes[j],
          d = holes[j + 1];
        const saving =
          before + distance(c, d) - distance(a, c) - distance(b, d);
        if (saving > best) {
          best = saving;
          first = i;
          last = j;
        }
      }
    }
    if (!first) break;
    improved = true;
    holes.splice(
      first,
      last - first + 1,
      ...holes.slice(first, last + 1).reverse(),
    );
  }
  if (!improved) throw new Error("保留首尾孔时未找到更短的快移路径。");
  return {
    name: program.name.slice(0, 135) + " · 孔序优化",
    diameter: program.diameter,
    text: [
      lines[0],
      ...holes.flatMap((h) => h.block),
      lines[lines.length - 1],
    ].join("\n"),
  };
}
