"""Turns a DocSpec into a PDF with reportlab.

`invariant=1` makes output byte-identical across runs (no timestamps or random IDs),
so M3 can skip unchanged files by hash.
"""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    BaseDocTemplate,
    FrameBreak,
    Frame,
    Image,
    PageTemplate,
    Paragraph,
    Spacer,
    Table as RLTable,
    TableStyle,
)

from org_intel.synthetic import facts as F
from org_intel.synthetic.charts import bar_chart_png
from org_intel.synthetic.documents import H, P, Bullets, Chart, ColumnBreak, DocSpec, Table

STYLES = getSampleStyleSheet()
MARGIN = 2 * cm
HEADER_SPACE = 2.2 * cm
GAP = 0.8 * cm


def _header(spec: DocSpec):
    def draw(canvas, doc) -> None:
        width, height = A4
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(MARGIN, height - 1.2 * cm, F.COMPANY)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(MARGIN, height - 1.6 * cm,
                          f"Doc No: {spec.doc_no}   Rev: {spec.revision}   Effective: {spec.date}   "
                          f"Classification: {spec.access_level.capitalize()}")
        canvas.drawRightString(width - MARGIN, height - 1.2 * cm, F.PLANT)
        canvas.drawRightString(width - MARGIN, 1.2 * cm, f"Page {doc.page}")
        canvas.line(MARGIN, height - 1.8 * cm, width - MARGIN, height - 1.8 * cm)
        canvas.restoreState()

    return draw


def _frames(columns: int) -> list[Frame]:
    width, height = A4
    usable_w = width - 2 * MARGIN
    usable_h = height - MARGIN - HEADER_SPACE
    if columns == 1:
        return [Frame(MARGIN, MARGIN, usable_w, usable_h, id="body")]
    col_w = (usable_w - GAP) / 2
    return [Frame(MARGIN, MARGIN, col_w, usable_h, id="left"),
            Frame(MARGIN + col_w + GAP, MARGIN, col_w, usable_h, id="right")]


def _table(block: Table, width: float) -> RLTable:
    cell = STYLES["BodyText"].clone("cell", fontSize=8 if width < 10 * cm else 9, leading=11)
    data = [[Paragraph(f"<b>{escape(h)}</b>", cell) for h in block.header]]
    data += [[Paragraph(escape(v), cell) for v in row] for row in block.rows]
    t = RLTable(data, colWidths=[width / len(block.header)] * len(block.header), repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE6F0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def _flowables(spec: DocSpec, frame_width: float) -> list:
    out: list = [Paragraph(escape(spec.title), STYLES["Title"])]
    for b in spec.blocks:
        if isinstance(b, H):
            out.append(Paragraph(escape(b.text), STYLES["Heading2"]))
        elif isinstance(b, P):
            out.append(Paragraph(escape(b.text), STYLES["BodyText"]))
        elif isinstance(b, Bullets):
            out += [Paragraph(escape(i), STYLES["BodyText"], bulletText="•") for i in b.items]
        elif isinstance(b, Table):
            out += [_table(b, frame_width), Spacer(1, 0.3 * cm)]
        elif isinstance(b, Chart):
            png = bar_chart_png(b.title, b.labels, b.values, b.unit)
            w = min(frame_width, 15 * cm)
            out += [Image(BytesIO(png), width=w, height=w * 500 / 900), Spacer(1, 0.3 * cm)]
        elif isinstance(b, ColumnBreak):
            out.append(FrameBreak())
    return out


def render_pdf(spec: DocSpec, path: Path) -> None:
    frames = _frames(spec.columns)
    doc = BaseDocTemplate(
        str(path), pagesize=A4, invariant=1,
        title=spec.title, author=F.COMPANY, creator="org-intel synthetic generator", subject=spec.doc_no,
    )
    doc.addPageTemplates([PageTemplate(id="main", frames=frames, onPage=_header(spec))])
    doc.build(_flowables(spec, frames[0]._width))
