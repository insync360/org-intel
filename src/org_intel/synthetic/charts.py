"""Bar charts drawn as PNG images with Pillow.

The numbers end up as pixels, not text, so a plain PDF text extractor cannot read them.
That is exactly the `visual` failure type we want to test.
"""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 900, 500
MARGIN = 70


def bar_chart_png(title: str, labels: list[str], values: list[float], unit: str) -> bytes:
    img = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=22)
    small = ImageFont.load_default(size=18)

    draw.text((MARGIN, 15), title, fill="black", font=font)
    base_y, top_y = HEIGHT - MARGIN, MARGIN
    draw.line([(MARGIN, base_y), (WIDTH - MARGIN, base_y)], fill="black", width=2)

    top = max(values) * 1.15
    slot = (WIDTH - 2 * MARGIN) / len(values)
    for i, (label, value) in enumerate(zip(labels, values)):
        x0 = MARGIN + i * slot + slot * 0.2
        x1 = MARGIN + (i + 1) * slot - slot * 0.2
        y = base_y - (base_y - top_y) * value / top
        draw.rectangle([x0, y, x1, base_y], fill=(46, 110, 170))
        shown = f"{value:g} {unit}".strip()
        draw.text((x0, y - 26), shown, fill="black", font=small)
        draw.text((x0, base_y + 10), label, fill="black", font=small)

    out = BytesIO()
    img.save(out, format="PNG", optimize=False)
    return out.getvalue()
