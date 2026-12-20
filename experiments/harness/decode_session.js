const fs = require("fs");
const zlib = require("zlib");
const raw = fs.readFileSync(process.argv[2]);
const magic = Buffer.from([0x28, 0xb5, 0x2f, 0xfd]);
let offs = [], i = 0;
while (true) { const k = raw.indexOf(magic, i); if (k < 0) break; offs.push(k); i = k + 4; }
let parts = [];
if (offs.length === 0) { parts = [raw.toString("utf8")]; }
else {
  for (let k = 0; k < offs.length; k++) {
    const a = offs[k], b = k + 1 < offs.length ? offs[k + 1] : raw.length;
    try { parts.push(zlib.zstdDecompressSync(raw.subarray(a, b)).toString("utf8")); } catch (e) { console.error("frame err", k, e.message); }
  }
}
const out = parts.join("");
fs.writeFileSync(process.argv[3], out, "utf8");
const lines = out.trim().split(/\r?\n/).filter(Boolean).map(l => JSON.parse(l));
console.log(JSON.stringify({ frames: offs.length, lines: lines.length, types: lines.reduce((m, e) => (m[e.type] = (m[e.type] || 0) + 1, m), {}) }, null, 2));
