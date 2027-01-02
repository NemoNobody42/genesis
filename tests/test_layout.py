import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = r"""
const fs = require("fs"); eval(fs.readFileSync("static/layout.js", "utf8") + ";globalThis.arrange=arrange");
const side = (a, b, c) => (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
const names = (n) => [...Array(n).keys()].map(String), all = (n) => names(n).flatMap((a, i) => names(n).slice(i + 1).map((b) => [a, b]));
const star = (n) => names(n).slice(1).map((b) => ["0", b]);
const out = {};
for (const [kind, make] of [["all", all], ["star", star]]) for (const n of [1, 2, 3, 4, 5, 6]) for (const [w, h] of [[1280, 390], [420, 300]]) {
  const p = arrange(names(n), make(n), w, h), again = JSON.stringify(arrange(names(n), make(n), w, h)) === JSON.stringify(p);
  for (const k in p) (p[k].x *= w), (p[k].y *= h);
  let cross = 0, close = 1e9, inside = true;
  make(n).forEach(([a, b], i) => make(n).slice(i + 1).forEach(([c, d]) => {
    if (new Set([a, b, c, d]).size === 4 && side(p[a], p[b], p[c]) * side(p[a], p[b], p[d]) < 0 && side(p[c], p[d], p[a]) * side(p[c], p[d], p[b]) < 0) cross++; }));
  for (const [a, b] of all(n)) close = Math.min(close, Math.hypot(p[a].x - p[b].x, p[a].y - p[b].y));
  for (const k in p) inside = inside && p[k].x >= 40 && p[k].x <= w - 40 && p[k].y >= 40 && p[k].y <= h - 40;
  out[[kind, n, w]] = { cross, close, inside, again };
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Layout(unittest.TestCase):
    def test_lines_stay_apart(self):
        run = subprocess.run(["node", "-e", CHECK], cwd=ROOT, capture_output=True, text=True, check=True, timeout=60)
        for key, got in json.loads(run.stdout).items():
            kind, n, width = key.split(",")
            # With five or six agents that all talk to each other, some crossings cannot be avoided.
            least = {"5": 1, "6": 3}.get(n, 0) if kind == "all" else 0
            with self.subTest(key):
                self.assertEqual(least, got["cross"])
                self.assertTrue(got["inside"] and got["again"])
                self.assertGreater(got["close"], 60)


if __name__ == "__main__":
    unittest.main()
