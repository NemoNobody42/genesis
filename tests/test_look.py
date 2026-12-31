"""The owner can pick any hue and vibrancy, so text has to stay readable at all of them."""

import itertools
import math
import pathlib
import re
import unittest

CSS = (pathlib.Path(__file__).resolve().parent.parent / "static/glass.css").read_text(encoding="utf8")


def theme(selector):
    block = re.search(r"^" + re.escape(selector) + r" \{\n(.*?)^\}", CSS, re.M | re.S)[1]
    return dict(re.findall(r"--([\w-]+): (oklch\(.*\));", block))


def rgb(value, hue, vivid=1):
    """A color as linear light, clipped to what a screen shows, and its opacity."""
    value = re.sub(r"calc\(var\(--hue\) ([+-]) (\d+)\)", lambda m: str(hue + int(m[1] + m[2])), value).replace("var(--hue)", str(hue))
    value = re.sub(r"calc\(([\d.]+) \* var\(--vivid\)\)", lambda m: f"{float(m[1]) * vivid:.5f}", value)
    light, chroma, angle, alpha = re.fullmatch(r"oklch\(([\d.]+)% ([\d.]+) (-?[\d.]+)(?: / ([\d.]+))?\)", value).groups()
    light, a, b = float(light) / 100, float(chroma) * math.cos(math.radians(float(angle))), float(chroma) * math.sin(math.radians(float(angle)))
    l, m, s = ((light + x * a + y * b) ** 3 for x, y in ((0.3963377774, 0.2158037573), (-0.1055613458, -0.0638541728), (-0.0894841775, -1.291485548)))
    out = (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
           -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s)
    return [min(1, max(0, x)) for x in out], float(alpha or 1)


def over(top, under):
    encode = lambda x: 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
    decode = lambda x: x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4
    color, alpha = top
    return [decode(encode(a) * alpha + encode(b) * (1 - alpha)) for a, b in zip(color, under)]


def contrast(a, b):
    a, b = (0.2126 * x[0] + 0.7152 * x[1] + 0.0722 * x[2] for x in (a, b))
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


class Look(unittest.TestCase):
    def test_text_is_readable_at_every_setting(self):
        dark = theme("body")
        for name, colors, pane in (("dark", dark, "oklch(100% 0 0 / 0.105)"), ("light", {**dark, **theme("body.light")}, "oklch(100% 0 0 / 0.5)")):
            for hue, vivid in itertools.product(range(0, 361, 5), (0, 0.25, 0.5, 0.75, 1, 1.25, 1.5)):
                get = lambda key: rgb(colors[key], hue, vivid)
                plain = get("bg")[0]
                # The glows move, so any of them can cross. Each at its strongest, with and without a pane on it.
                backs = []
                for glows in itertools.product((False, True), repeat=3):
                    back = plain
                    for name_, on in zip(("glow-1", "glow-2", "glow-3"), glows):
                        back = over(get(name_), back) if on else back
                    backs.append(back)
                backs += [over(rgb(pane, hue), b) for b in backs]
                for text in ("ink", "sub", "accent"):
                    worst = min(contrast(get(text)[0], b) for b in backs)
                    self.assertGreaterEqual(worst, 4.5, f"{name} {text} at hue {hue}, vibrancy {vivid}")
                for button in ("btn", "btn-2"):
                    self.assertGreaterEqual(contrast(get("on-btn")[0], get(button)[0]), 4.5, f"{name} {button} at hue {hue}, vibrancy {vivid}")

    def test_fonts_ship_with_the_app(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        release = (root / "release.py").read_text(encoding="utf8")
        for font in re.findall(r'url\("(.+?)"\)', CSS):
            self.assertNotIn(":", font)  # nothing is fetched from elsewhere
            self.assertEqual((root / "static" / font).read_bytes()[:4], b"wOF2")
            self.assertIn("static/" + font, release)


if __name__ == "__main__":
    unittest.main()
