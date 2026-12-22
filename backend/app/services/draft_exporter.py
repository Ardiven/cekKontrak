"""
Unduh draf kontrak hasil revisi sebagai Word (.docx), PDF, atau teks.

File .docx disusun langsung dengan zipfile (format Office Open XML) sehingga tidak perlu
dependensi tambahan. PDF memakai reportlab yang sudah dipakai fitur Ekspor PDF.
"""
import io
import re
import zipfile
from typing import List, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from backend.app.models.schemas import ContractDraft, DraftClause

_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
STATUS_NOTE = {"diubah": "Pasal ini diubah dalam revisi.", "baru": "Pasal ini ditambahkan dalam revisi."}


def _x(text: str) -> str:
    return escape(_INVALID_XML.sub("", text or ""))


def _paragraphs(text: str) -> List[str]:
    return [p.strip() for p in (text or "").replace("\r\n", "\n").split("\n") if p.strip()]


def _heading(clause: DraftClause) -> Tuple[str, str]:
    return f"PASAL {clause.nomor_pasal}", (clause.judul or "").strip().upper()


def safe_filename(title: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", title or "Kontrak").strip("_")[:40] or "Kontrak"
    return f"{base}_Revisi"


# ---------------------------------------------------------------------------
# Teks biasa
# ---------------------------------------------------------------------------
def to_txt(draft: ContractDraft, mark_changes: bool = False) -> bytes:
    lines = [draft.title.upper(), ""]
    for clause in draft.clauses:
        head, title = _heading(clause)
        lines.append(head)
        if title:
            lines.append(title)
        if mark_changes and clause.status in STATUS_NOTE:
            lines.append(f"[{STATUS_NOTE[clause.status]}]")
        lines.extend(_paragraphs(clause.isi))
        lines.append("")
    return "\n".join(lines).encode("utf-8")


# ---------------------------------------------------------------------------
# Word (.docx)
# ---------------------------------------------------------------------------
_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
</Types>"""

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
</Relationships>"""

_DOC_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults>
<w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/><w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="id-ID"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:pPr><w:jc w:val="both"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:pPr><w:jc w:val="center"/><w:spacing w:after="360"/></w:pPr><w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:jc w:val="center"/><w:spacing w:before="240" w:after="0"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:jc w:val="center"/><w:spacing w:after="120"/></w:pPr><w:rPr><w:b/></w:rPr></w:style>
</w:styles>"""


def _p(text: str, style: str = "", italic: bool = False, color: str = "") -> str:
    ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    rpr = ""
    if italic or color:
        rpr = "<w:rPr>" + ("<w:i/>" if italic else "") + (f'<w:color w:val="{color}"/>' if color else "") + "</w:rPr>"
    return f'<w:p>{ppr}<w:r>{rpr}<w:t xml:space="preserve">{_x(text)}</w:t></w:r></w:p>'


def to_docx(draft: ContractDraft, mark_changes: bool = False) -> bytes:
    body = [_p(draft.title.upper(), "Title")]
    for clause in draft.clauses:
        head, title = _heading(clause)
        body.append(_p(head, "Heading1"))
        if title:
            body.append(_p(title, "Subtitle"))
        if mark_changes and clause.status in STATUS_NOTE:
            body.append(_p(STATUS_NOTE[clause.status], italic=True, color="B45309"))
        for para in _paragraphs(clause.isi):
            body.append(_p(para))
    section = (
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="708" w:footer="708" w:gutter="0"/>'
        "</w:sectPr>"
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(body)}{section}</w:body></w:document>"
    )
    core = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{_x(draft.title)} (Revisi)</dc:title><dc:creator>CekKontrak</dc:creator>"
        "</cp:coreProperties>"
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES)
        zf.writestr("_rels/.rels", _ROOT_RELS)
        zf.writestr("word/_rels/document.xml.rels", _DOC_RELS)
        zf.writestr("word/document.xml", document)
        zf.writestr("word/styles.xml", _STYLES)
        zf.writestr("docProps/core.xml", core)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def to_pdf(draft: ContractDraft, mark_changes: bool = False) -> bytes:
    buffer = io.BytesIO()
    pdf = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=72, rightMargin=72, topMargin=72, bottomMargin=72,
                            title=f"{draft.title} (Revisi)", author="CekKontrak")
    base = getSampleStyleSheet()["Normal"]
    title_style = ParagraphStyle("T", parent=base, fontName="Times-Bold", fontSize=14, leading=18,
                                 alignment=TA_CENTER, spaceAfter=18)
    head_style = ParagraphStyle("H", parent=base, fontName="Times-Bold", fontSize=12, leading=16,
                                alignment=TA_CENTER, spaceBefore=12, keepWithNext=1)
    sub_style = ParagraphStyle("S", parent=head_style, spaceBefore=0, spaceAfter=6)
    body_style = ParagraphStyle("B", parent=base, fontName="Times-Roman", fontSize=12, leading=17,
                                alignment=TA_JUSTIFY, spaceAfter=6)
    note_style = ParagraphStyle("N", parent=body_style, fontName="Times-Italic", fontSize=10,
                                textColor=colors.HexColor("#B45309"))

    elements = [Paragraph(_x(draft.title.upper()), title_style)]
    for clause in draft.clauses:
        head, title = _heading(clause)
        elements.append(Paragraph(_x(head), head_style))
        if title:
            elements.append(Paragraph(_x(title), sub_style))
        else:
            elements.append(Spacer(1, 4))
        if mark_changes and clause.status in STATUS_NOTE:
            elements.append(Paragraph(_x(STATUS_NOTE[clause.status]), note_style))
        for para in _paragraphs(clause.isi):
            elements.append(Paragraph(_x(para), body_style))
    pdf.build(elements)
    return buffer.getvalue()
