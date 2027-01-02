import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = r"""
const fs = require("fs"); eval(fs.readFileSync("static/layout.js", "utf8") + ";globalThis.arrange=arrange");
const out = {};
for (const n of [1, 2, 3, 4, 5, 6, 8, 12, 20]) for (const lead of ["0", String(n - 1), "none"]) for (const [w, h] of [[1280, 390], [420, 300], [1280, 520]]) {
  if (n > 8 && w < 500) continue;
  const names = [...Array(n).keys()].map(String), p = arrange(names, w, h, lead);
  for (const k in p) (p[k].x *= w), (p[k].y *= h);
  let close = 1e9, lopsided = 0;
  names.forEach((a, i) => names.slice(i + 1).forEach((b) => (close = Math.min(close, Math.hypot(p[a].x - p[b].x, p[a].y - p[b].y)))));
  const others = names.filter((k) => k !== lead);
  if (others.length > 1) lopsided = Math.abs(others.reduce((sum, k) => sum + p[k].x - w / 2, 0));
  const inside = names.every((k) => p[k].x >= 40 && p[k].x <= w - 40 && p[k].y >= 40 && p[k].y <= h - 40);
  out[[n, lead, w, h]] = { close, inside, lopsided, head: p[lead] && [p[lead].x - w / 2, p[lead].y - h / 2] };
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs Node")
class Layout(unittest.TestCase):
    def test_the_overseer_is_in_the_middle_of_an_even_circle(self):
        run = subprocess.run(["node", "-e", CHECK], cwd=ROOT, capture_output=True, text=True, check=True, timeout=60)
        for key, got in json.loads(run.stdout).items():
            with self.subTest(key):
                self.assertTrue(got["inside"])
                self.assertGreater(got["close"], 30 if int(key.split(",")[0]) > 8 else 60)
                self.assertLess(got["lopsided"], 0.01)
                if got.get("head"):
                    self.assertEqual(got["head"], [0, 0])


if __name__ == "__main__":
    unittest.main()
