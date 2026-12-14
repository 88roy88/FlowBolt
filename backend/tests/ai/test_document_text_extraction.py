import io

import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from openpyxl import Workbook
from pptx import Presentation
from pptx.util import Inches

from flow44.ai.document_text_extraction import (
    DOCX_TYPE,
    PDF_TYPE,
    PPTX_TYPE,
    XLSX_TYPE,
    DocumentExtractionError,
    extract_text,
)

LIMIT = 100_000


def _pdf(*page_texts: str) -> bytes:
    """A minimal PDF with one text line per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(page_texts)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(page_texts)} >>")
    font_id = 3 + 2 * len(page_texts)
    for i, text in enumerate(page_texts):
        content = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


def _docx() -> bytes:
    document = Document()
    document.add_heading("Report", level=0)
    document.add_heading("Summary", level=2)
    document.add_paragraph("Intro paragraph")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Name"
    table.rows[0].cells[1].text = "Price"
    document.add_paragraph("Closing paragraph")
    # Word wraps cover pages and template fields in content controls, which python-docx can't create.
    cover = parse_xml(
        f"<w:sdt {nsdecls('w')}><w:sdtContent><w:p><w:r><w:t>Cover page</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    )
    document.element.body.insert(0, cover)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _pptx() -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "Quarterly plan"
    box = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(4), Inches(1))
    box.text_frame.text = "Ship the thing"
    slide.notes_slide.notes_text_frame.text = "Mention the deadline"
    presentation.slides.add_slide(presentation.slide_layouts[6])
    out = io.BytesIO()
    presentation.save(out)
    return out.getvalue()


def _xlsx() -> bytes:
    workbook = Workbook()
    prices = workbook.active
    prices.title = "Prices"
    prices.append(["Item", "Price", None])
    prices.append(["Coffee", 3.5])
    prices.append([None, None])
    prices.append(["Total", "=SUM(B2:B2)"])
    workbook.create_sheet("Empty")
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def test_pdf_text_is_extracted_page_by_page() -> None:
    result = extract_text(PDF_TYPE, _pdf("First page", "Second page"), LIMIT)

    assert result.text.splitlines() == ["First page", "Second page"]
    assert not result.truncated


def test_docx_keeps_paragraphs_tables_headings_and_content_controls_in_order() -> None:
    result = extract_text(DOCX_TYPE, _docx(), LIMIT)

    assert result.text.splitlines() == [
        "Cover page",
        "# Report",
        "## Summary",
        "Intro paragraph",
        "Name | Price",
        "Closing paragraph",
    ]


def test_pptx_text_is_grouped_by_slide_with_notes() -> None:
    result = extract_text(PPTX_TYPE, _pptx(), LIMIT)

    assert result.text.splitlines() == [
        "--- Slide 1 ---",
        "Quarterly plan",
        "Ship the thing",
        "Notes: Mention the deadline",
        "--- Slide 2 ---",
    ]


def test_xlsx_rows_are_grouped_by_sheet_and_empty_cells_dropped() -> None:
    result = extract_text(XLSX_TYPE, _xlsx(), LIMIT)

    # A file saved by a library has no cached formula results, so the formula cell reads as empty.
    assert result.text.splitlines() == [
        "--- Sheet: Prices ---",
        "Item | Price",
        "Coffee | 3.5",
        "Total",
        "--- Sheet: Empty ---",
    ]


def test_long_documents_are_cut_at_the_limit() -> None:
    result = extract_text(PDF_TYPE, _pdf("a" * 50, "b" * 50), 60)

    assert result.truncated
    assert len(result.text) <= 60
    assert result.text.startswith("a" * 50)


def test_a_document_without_text_comes_back_empty() -> None:
    result = extract_text(PDF_TYPE, _pdf(""), LIMIT)

    assert result.text == ""


@pytest.mark.parametrize("content_type", [PDF_TYPE, DOCX_TYPE, PPTX_TYPE, XLSX_TYPE])
def test_unreadable_files_raise(content_type: str) -> None:
    with pytest.raises(DocumentExtractionError):
        extract_text(content_type, b"definitely not a document", LIMIT)
