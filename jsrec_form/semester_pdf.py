"""Vector composition using the official two-page college template."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from threading import RLock
import unicodedata

import regex
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont, ShapedStr, shapeStr
from reportlab.pdfgen.canvas import Canvas

from .semester_documents import SemesterDocumentError


TEMPLATE = Path(__file__).resolve().parents[1] / "references" / "official-semester-template.pdf"
FONT_DIRECTORY = Path(__file__).with_name("pdf_fonts")
FONTS = ("NotoSerif", "NotoSerifTamil", "NotoSerifDevanagari")
PAGE_SIZE = (612, 792)
COMPOSITION_LOCK = RLock()


@dataclass(frozen=True)
class TemplatePage:
    index: int
    title: str
    header_baselines: tuple
    serial_baselines: tuple
    row_limits: tuple
    columns: tuple


# Coordinates measured on the source pages. Text placement uses points from
# the top; source Tm and serial analysis below use native PDF coordinates.
LAYOUTS = {
    "leave": TemplatePage(
        0, "Leave Details", (211.08, 241.33, 271.83),
        (356.10, 306.10, 255.58, 205.08, 154.55, 104.28),
        ((408.12, 456.40), (458.65, 506.65), (508.90, 556.92),
         (559.17, 607.45), (609.70, 657.70), (659.95, 708.22)),
        ((70.78, 113.56), (115.80, 340.15), (342.40, 397.40),
         (399.67, 468.47), (470.70, 529.20)),
    ),
    "od": TemplatePage(
        1, "On-Duty Details", (226.33, 256.83, 286.85),
        (355.60, 308.85, 262.58, 215.82, 169.05, 122.28),
        ((410.62, 455.15), (457.40, 501.65), (503.90, 548.42),
         (550.67, 594.95), (597.20, 641.70), (643.95, 688.23)),
        ((70.78, 114.05), (116.30, 341.88), (344.13, 400.18),
         (402.43, 471.45), (473.70, 532.22)),
    ),
}


def _fonts():
    for font in FONTS:
        if font not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(font, FONT_DIRECTORY / f"{font}-Regular.ttf"))


def _shaped_runs(value, size):
    runs = []
    faces = [(name, pdfmetrics.getFont(name).face.charWidths) for name in FONTS]
    for cluster in regex.findall(r"\X", unicodedata.normalize("NFC", value)):
        if any(unicodedata.category(char) in ("Cc", "Cf") and char not in "\u200c\u200d" for char in cluster):
            raise SemesterDocumentError("The semester contains unsupported control characters.")
        font = next((name for name, mapping in faces if all(
            ord(char) in mapping or char in "\u200c\u200d" for char in cluster
        )), None)
        if font is None:
            points = ", ".join(f"U+{ord(char):04X}" for char in cluster)
            raise SemesterDocumentError(f"The semester contains characters unsupported by the embedded PDF fonts ({points}).")
        if runs and runs[-1][0] == font:
            runs[-1][1].append(cluster)
        else:
            runs.append((font, [cluster]))
    result = []
    for font, clusters in runs:
        value = "".join(clusters)
        text = shapeStr(value, font, size) if font != FONTS[0] else value
        if isinstance(text, ShapedStr):
            width = sum(item.x_advance for item in text.__shapeData__) * size / 1000
        else:
            width = pdfmetrics.stringWidth(text, font, size)
        result.append((font, text, width))
    return result


def _width(value, size):
    return sum(width for _, _, width in _shaped_runs(value, size))


def _wrap(value, width, size):
    if any(unicodedata.category(char) in ("Cc", "Cf") and char not in "\n\r\t\u200c\u200d" for char in value):
        raise SemesterDocumentError("The semester contains unsupported control characters.")
    lines = []
    for paragraph in value.splitlines():
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}" if line else word
            if _width(candidate, size) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
            line = ""
            for cluster in regex.findall(r"\X", word):
                if _width(line + cluster, size) > width:
                    if not line:
                        raise SemesterDocumentError("A text character is too wide for the printed layout.")
                    lines.append(line)
                    line = cluster
                else:
                    line += cluster
        if line:
            lines.append(line)
    return lines


def _draw(canvas, value, x, top, size, *, centered=False):
    runs = _shaped_runs(value, size)
    if centered:
        x -= sum(width for _, _, width in runs) / 2
    shaped = any(isinstance(text, ShapedStr) for _, text, _ in runs)
    if shaped:
        # Shaping can use private glyph codes. Keep the original text for PDF readers and copy/paste.
        source = unicodedata.normalize("NFC", value).encode("utf-16-be").hex()
        canvas.addLiteral(f"/Span << /ActualText <FEFF{source}> >> BDC")
    for font, text, width in runs:
        canvas.setFont(font, size)
        canvas.drawString(x, PAGE_SIZE[1] - top, text)
        x += width
    if shaped:
        canvas.addLiteral("EMC")


def _fixed(canvas, value, x, top, size, *, centered=False, bold=False):
    canvas.setFont("Times-Bold" if bold else "Times-Roman", size)
    draw = canvas.drawCentredString if centered else canvas.drawString
    draw(x, PAGE_SIZE[1] - top, value)


def _background(writer, template_bytes, layout, continuation):
    source = PdfReader(BytesIO(template_bytes)).pages[layout.index]
    if tuple(map(float, source.mediabox)) != (0, 0, *PAGE_SIZE) or source.rotation:
        raise SemesterDocumentError("The official template page geometry has changed.")
    page = writer.add_page(source, excluded_keys=("/Annots", "/StructParents", "/Metadata"))
    contents = page.get_contents()
    operations, x, y = [], 0, 0
    removed_headings = False
    removed_sample = False
    for operands, operator in contents.operations:
        if operator == b"Tm":
            x, y = map(float, operands[4:])
        if operator in (b"Tj", b"TJ"):
            if abs(y - 638.70) < .04 or abs(y - 625.95) < .04:
                removed_headings = True
                continue
            if abs(y - (PAGE_SIZE[1] - layout.header_baselines[2])) < .04 and x >= 144:
                removed_sample = True
                continue
            if continuation and 50 < x < 62 and any(abs(y - target) < .04 for target in layout.serial_baselines):
                continue
        operations.append((operands, operator))
    if not removed_headings or not removed_sample:
        raise SemesterDocumentError("The official template's academic fields could not be located.")
    contents.operations = operations
    page.replace_contents(contents)
    return page


class Overflow:
    """Pack explicitly referenced long values into readable print appendices."""

    def __init__(self, table_pages):
        self.table_pages = table_pages
        self.pages = []
        self.references = {}

    def add(self, title, content):
        key = (title, content)
        if key in self.references:
            return self.references[key]
        lines = _wrap(content, 475, 11)
        while lines:
            if not self.pages or self.pages[-1][0] >= 39:
                self.pages.append((0, []))
            used, entries = self.pages[-1]
            capacity = 41 - used - 2
            if key not in self.references:
                self.references[key] = self.table_pages + len(self.pages)
                heading = title
            else:
                heading = f"{title} (continued)"
            entries.append((heading, lines[:capacity]))
            lines = lines[capacity:]
            self.pages[-1] = (used + len(entries[-1][1]) + 2, entries)
        return self.references[key]


def _print_field(canvas, overflow, title, value, x, top, width, *,
                 size=10.5, max_lines=2, centered=False, prefer_template=False):
    if prefer_template and value.isprintable():
        try:
            value.encode("cp1252")
        except UnicodeEncodeError:
            pass
        else:
            if pdfmetrics.stringWidth(value, "Times-Bold", size) <= width:
                _fixed(canvas, value, x, top, size, centered=centered, bold=True)
                return 1
    lines = _wrap(value, width, size)
    if len(lines) > max_lines:
        number = overflow.add(title, value)
        lines = [f"{title}: see page {number}" if centered else f"See page {number} for full text"]
    for index, line in enumerate(lines):
        _draw(canvas, line, x, top + index * 11.5, size, centered=centered)
    return len(lines)


def _academic_fields(canvas, details, layout, overflow):
    department = details.department
    title = department.upper()
    if not title.startswith("DEPARTMENT"):
        title = f"DEPARTMENT OF {title}"
    department_lines = _print_field(canvas, overflow, "Department", title, 281.5, 153.30, 490,
                                    centered=True, size=11, prefer_template=True)
    year = f"ACADEMIC YEAR {details.academic_year}"
    if details.parity:
        year = f"{year} ({details.parity})"
    else:
        year = f"{year} — {details.semester}"
    _print_field(canvas, overflow, "Academic year and semester", year, 281.5, 166.05 if department_lines == 1 else 177.5, 490,
                 centered=True, size=11, prefer_template=True)
    fields = (
        ("Register number", details.registration, 207, layout.header_baselines[0]),
        ("Student name", details.student_name, 121, layout.header_baselines[1]),
        ("Year, section and semester", f"{details.year_level} / {details.section} / {details.semester}",
         147, layout.header_baselines[2]),
    )
    for title, value, x, top in fields:
        _print_field(canvas, overflow, title, value, x, top, 525-x, prefer_template=True)


def _signature(canvas, approval, bounds, top, bottom):
    if approval is None:
        return
    left, right = bounds
    middle = (left + right) / 2
    if approval.image is not None:
        image = ImageReader(BytesIO(approval.image))
        width, height = image.getSize()
        box_height = bottom - top - 17
        scale = min((right-left-8)/width, box_height/height)
        width, height = width * scale, height * scale
        y = PAGE_SIZE[1] - (top + 4 + (box_height + height) / 2)
        canvas.drawImage(image, middle-width/2, y, width, height, mask="auto")
    _fixed(canvas, approval.day.strftime("%d/%m/%Y"), middle, bottom-4, 8, centered=True)


def _application_row(canvas, layout, bounds, app, number, continuation, overflow):
    top, bottom = bounds
    dates, reason, *signatures = layout.columns
    if continuation:
        _fixed(canvas, str(number), 52.7, (top + bottom) / 2 + 3, 10, centered=True, bold=True)
    date_values = [app.from_date.strftime("%d/%m/%Y")]
    if app.to_date != app.from_date:
        date_values.extend(("to", app.to_date.strftime("%d/%m/%Y")))
    for index, value in enumerate(date_values):
        y = (top + bottom) / 2 + 2 + (index - (len(date_values)-1)/2) * 10
        _fixed(canvas, value, sum(dates)/2, y, 7.5, centered=True)
    left, right = reason
    marker = {
        "pending_mentor": "INCOMPLETE - Pending mentor approval",
        "pending_advisor": "INCOMPLETE - Pending class advisor approval",
        "pending_hod": "INCOMPLETE - Pending HOD approval",
        "rejected": "REJECTED",
        "approved": "",
    }[app.status]
    legacy_marker = "LEGACY UNSIGNED APPROVAL" if any(
        item and item.image is None for item in app.approvals
    ) else ""
    baseline = top + 11
    for label in (marker, legacy_marker):
        if label:
            _fixed(canvas, label, left+4, baseline, 8, bold=True)
            baseline += 9
    lines = _wrap(app.description, right-left-8, 9.5)
    if baseline + (len(lines)-1)*11 > bottom-4:
        note = overflow.add(f"{layout.title} · row {number} · application #{app.id}", app.description)
        lines = [f"Full reason on page {note}"]
    for line in lines:
        _draw(canvas, line, left+4, baseline, 9.5)
        baseline += 11
    for approval, column in zip(app.approvals, signatures, strict=True):
        _signature(canvas, approval, column, top, bottom)


def _page_marks(canvas, page_number, preview, synthetic):
    _fixed(canvas, str(page_number), 568, 758, 9)
    if preview:
        canvas.setFillColorRGB(.52, .12, .12)
        label = "NON-FINAL SYNTHETIC PREVIEW" if synthetic else "NON-FINAL PREVIEW"
        _fixed(canvas, f"{label} - NOT FOR SUBMISSION", 306, 44, 11,
               centered=True, bold=True)
        _fixed(canvas, label, 306, 758, 10, centered=True, bold=True)
        canvas.setFillColorRGB(0, 0, 0)


def _appendix(writer, overflow, preview, synthetic):
    for index, (_, entries) in enumerate(overflow.pages, overflow.table_pages + 1):
        output = BytesIO()
        canvas = Canvas(output, pagesize=PAGE_SIZE)
        _page_marks(canvas, index, preview, synthetic)
        _fixed(canvas, "JAI SHRIRAM ENGINEERING COLLEGE", 306, 85, 13, centered=True, bold=True)
        _fixed(canvas, "SEMESTER SHEET - EXTENDED TEXT", 306, 108, 13, centered=True, bold=True)
        top = 140
        for title, lines in entries:
            _draw(canvas, title, 68, top, 11)
            top += 17
            for line in lines:
                _draw(canvas, line, 68, top, 11)
                top += 13
            top += 9
        canvas.save()
        writer.add_page(PdfReader(output).pages[0])


def _generate(document, preview, synthetic):
    _fonts()
    template = TEMPLATE.read_bytes()
    encountered = {kind: [row for row in document.rows if row.kind == kind] for kind in LAYOUTS}
    groups = {kind: [rows[i:i+6] for i in range(0, len(rows), 6)] or [[]]
              for kind, rows in encountered.items()}
    order = [(kind, 0) for kind in LAYOUTS] + [
        (kind, index) for kind, pages in groups.items() for index in range(1, len(pages))
    ]
    overflow = Overflow(len(order))
    writer = PdfWriter()
    writer.add_metadata({"/Title": "Semester Sheet - Non-final Preview" if preview else "Semester Sheet"})
    for page_number, (kind, index) in enumerate(order, 1):
        layout = LAYOUTS[kind]
        page = _background(writer, template, layout, index > 0)
        drawing = BytesIO()
        canvas = Canvas(drawing, pagesize=PAGE_SIZE)
        _page_marks(canvas, page_number, preview, synthetic)
        _academic_fields(canvas, document.details, layout, overflow)
        if index:
            _fixed(canvas, f"{layout.title.upper()} CONTINUATION {index}",
                   281.5, 730, 11, centered=True, bold=True)
        for slot, (row, bounds) in enumerate(zip(groups[kind][index], layout.row_limits), 1):
            _application_row(canvas, layout, bounds, row, index*6+slot, index > 0, overflow)
        canvas.save()
        page.merge_page(PdfReader(drawing).pages[0])
    _appendix(writer, overflow, preview, synthetic)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def generate_semester_pdf(document, *, preview=True, synthetic=True):
    """Generate one document in memory from immutable, verified print inputs."""
    try:
        # ReportLab's TrueType registry and shaping state are process-wide.
        with COMPOSITION_LOCK:
            return _generate(document, preview, synthetic)
    except (OSError, PdfReadError, IndexError, ValueError) as error:
        if isinstance(error, SemesterDocumentError):
            raise
        raise SemesterDocumentError("The official template or its print assets could not be processed.") from error
