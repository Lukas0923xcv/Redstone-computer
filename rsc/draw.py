"""Top view of the floor plan with the real generated wiring: python -m rsc.draw"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import arch
from .interconnect import build, plan

S = 6
OUT = Path(__file__).resolve().parent.parent / "reports" / "floorplan.png"
LAYER = {1: (47, 125, 200), 3: (200, 60, 50), 5: (225, 150, 40)}


def main():
    p, (w, _, d) = plan(), plan().size()
    left, top = 30, 60
    im = Image.new("RGB", (w * S + 2 * left, d * S + top + 90), "white")
    dr = ImageDraw.Draw(im)
    font = lambda n: ImageFont.load_default(n)

    def xy(x, z):
        return left + x * S, top + z * S

    for (x, y, z), (name, _) in sorted(build().cells.items(), key=lambda c: c[0][1]):
        if name in ("redstone_wire", "repeater") and y in LAYER:
            a, b = xy(x, z)
            dr.rectangle((a + 1, b + 1, a + S - 2, b + S - 2), fill=LAYER[y])
    for n, (lo, hi) in p.boxes().items():
        m = arch.MODULES[n]
        a, b = xy(lo[0], lo[2]), xy(hi[0] + 1, hi[2] + 1)
        dr.rectangle((*a, *b), fill=(236, 239, 243), outline=(70, 80, 95), width=3)
        words, lines = m.title.split(), [""]
        for word in words:
            if dr.textlength(f"{lines[-1]} {word}", font(26)) > b[0] - a[0] - 24:
                lines.append("")
            lines[-1] = f"{lines[-1]} {word}".strip()
        text = "\n".join(lines) + "\n" + " x ".join(map(str, m.size))
        dr.multiline_text(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), text, (30, 36, 48), font(26),
                          "mm", align="center", spacing=10)
        for q in m.ports:
            (cx, _, cz), _ = p.port_cell((n, q.name))
            c = xy(cx, cz)
            dr.rectangle((c[0], c[1], c[0] + S, c[1] + S), fill=(30, 36, 48))
    dr.text((left, 14), f"Top view, {w} x {d} blocks. North is up, the player stands on the left (west).",
            (30, 36, 48), font(28))
    x = left
    for y, label in ((5, "upper branches, y = 5"), (3, "trunks, y = 3"), (1, "lower branches, y = 1")):
        dr.rectangle((x, d * S + top + 38, x + 24, d * S + top + 62), fill=LAYER[y])
        dr.text((x + 34, d * S + top + 34), label, (30, 36, 48), font(26))
        x += 400
    OUT.parent.mkdir(exist_ok=True)
    im.save(OUT)


if __name__ == "__main__":
    main()
