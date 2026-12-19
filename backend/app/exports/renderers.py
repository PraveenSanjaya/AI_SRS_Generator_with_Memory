"""DOCX (python-docx) and PDF (reportlab) renderers for an SRS version."""
import io
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.exports.mdlite import Block, inline_runs, parse


def _banner(project_name: str, version: int, status: str, snapshot: dict) -> list[str]:
    lines = []
    if status != "approved":
        n = len(snapshot.get("open_questions", [])) + len(snapshot.get("open_conflicts", []))
        lines.append(f"DRAFT - version {version} is not approved" + (f"; {n} unresolved item(s) are listed in section 15." if n else "."))
    if snapshot.get("generation", {}).get("mock_ai"):
        lines.append("Generated with the MOCK AI provider (deterministic rules, not a language model).")
    if snapshot.get("project", {}).get("is_demo"):
        lines.append("FICTIONAL DEMO CONTENT - no real organisation or customer is described.")
    return lines


# ----------------------------------------------------------------------------- DOCX
def _shade(cell, hex_fill: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


def _runs(par, text: str) -> None:
    for t, b, i in inline_runs(text):
        r = par.add_run(t)
        r.bold, r.italic = b, i


def render_docx(project_name: str, version: int, status: str, sections: list[dict], snapshot: dict) -> bytes:
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    t = doc.add_heading("Software Requirements Specification", 0)
    t.alignment = WD_ALIGN_PARAGRAPH.LEFT
    doc.add_paragraph(f"{project_name} - version {version} ({status})")
    for line in _banner(project_name, version, status, snapshot):
        p = doc.add_paragraph()
        r = p.add_run(line)
        r.bold, r.font.color.rgb = True, RGBColor(0xB4, 0x23, 0x18)
    for sec in sections:
        h = doc.add_heading(sec["title"], 1)
        h.paragraph_format.keep_with_next = True
        for b in parse(sec["content"]):
            _docx_block(doc, b)
    sect = doc.sections[0]
    fp = sect.footer.paragraphs[0]
    fp.text = f"{project_name} - SRS v{version} - {status.upper()}"
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _docx_block(doc, b: Block) -> None:  # noqa: ANN001
    if b.kind == "h":
        h = doc.add_heading(b.text, 2)
        h.paragraph_format.keep_with_next = True
    elif b.kind == "p":
        _runs(doc.add_paragraph(), b.text)
    elif b.kind == "note":
        p = doc.add_paragraph()
        r = p.add_run(b.text.replace("**", ""))
        r.bold, r.font.color.rgb = True, RGBColor(0xB4, 0x23, 0x18)
    elif b.kind == "ul":
        for it in b.items:
            _runs(doc.add_paragraph(style="List Bullet"), it)
    elif b.kind == "table":
        ncol = len(b.header)
        tbl = doc.add_table(rows=1, cols=ncol)
        tbl.style = "Table Grid"
        for i, h in enumerate(b.header):
            c = tbl.rows[0].cells[i]
            c.text = ""
            c.paragraphs[0].add_run(h).bold = True
            _shade(c, "D9E2F3")
        for row in b.rows:
            cells = tbl.add_row().cells
            for i in range(ncol):
                cells[i].text = row[i] if i < len(row) else ""
        doc.add_paragraph()


# ----------------------------------------------------------------------------- PDF
def render_pdf(project_name: str, version: int, status: str, sections: list[dict], snapshot: dict) -> bytes:
    ss = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=ss["BodyText"], fontSize=9.5, leading=13)
    cell = ParagraphStyle("cell", parent=body, fontSize=8.5, leading=11)
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=15, spaceBefore=14, textColor=colors.HexColor("#1F3A5F"), keepWithNext=True)
    h2 = ParagraphStyle("h2", parent=ss["Heading3"], fontSize=11, spaceBefore=8, keepWithNext=True)
    warn = ParagraphStyle("warn", parent=body, textColor=colors.HexColor("#B42318"), fontName="Helvetica-Bold")

    def para(text: str, style: ParagraphStyle) -> Paragraph:
        out = ""
        for t, b, i in inline_runs(text):
            t = escape(t)
            out += f"<b>{t}</b>" if b else (f"<i>{t}</i>" if i else t)
        return Paragraph(out, style)

    buf = io.BytesIO()

    def footer(canvas, d):  # noqa: ANN001
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.drawString(18 * mm, 10 * mm, f"{project_name} - SRS v{version} - {status.upper()}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {d.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm, title=f"SRS - {project_name}", author="AI SRS Generator with Memory")
    avail = A4[0] - 36 * mm
    story: list = [Paragraph("Software Requirements Specification", ss["Title"]),
                   para(f"{project_name} - version {version} ({status})", body), Spacer(1, 4)]
    for line in _banner(project_name, version, status, snapshot):
        story.append(para(line, warn))
    for sec in sections:
        story.append(Paragraph(escape(sec["title"]), h1))
        for b in parse(sec["content"]):
            if b.kind == "h":
                story.append(Paragraph(escape(b.text), h2))
            elif b.kind == "p":
                story.append(para(b.text, body))
            elif b.kind == "note":
                story.append(para(b.text, warn))
            elif b.kind == "ul":
                for it in b.items:
                    story.append(para("• " + it, body))
            elif b.kind == "table":
                ncol = len(b.header)
                data = [[para(h, ParagraphStyle("th", parent=cell, fontName="Helvetica-Bold")) for h in b.header]]
                for row in b.rows:
                    data.append([para(row[i] if i < len(row) else "", cell) for i in range(ncol)])
                t = Table(data, colWidths=[avail / ncol] * ncol, repeatRows=1)
                t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                                       ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9E2F3")),
                                       ("VALIGN", (0, 0), (-1, -1), "TOP")]))
                story += [t, Spacer(1, 6)]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


# ----------------------------------------------------------------------------- Markdown
def render_markdown(project_name: str, version: int, status: str, sections: list[dict], snapshot: dict) -> bytes:
    lines = [
        "# Software Requirements Specification",
        "",
        f"**{project_name}** — version {version} ({status})",
        "",
    ]
    for banner in _banner(project_name, version, status, snapshot):
        lines.append(f"> **{banner}**")
    if _banner(project_name, version, status, snapshot):
        lines.append("")
    for sec in sections:
        lines.append(f"## {sec['title']}")
        lines.append("")
        lines.append((sec.get("content") or "").strip())
        lines.append("")
    return "\n".join(lines).encode("utf-8")
