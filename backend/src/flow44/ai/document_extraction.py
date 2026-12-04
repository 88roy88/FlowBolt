"""Text extraction for PDF, DOCX, PPTX and XLSX attachments.

Extraction is CPU-heavy, so it runs once at upload time; the text is stored next to the original file.
"""

import io
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass

from docx import Document
from docx.document import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pypdf import PdfReader

PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

DOCUMENT_EXTENSION_TYPES = {"pdf": PDF_TYPE, "docx": DOCX_TYPE, "pptx": PPTX_TYPE, "xlsx": XLSX_TYPE}
DOCUMENT_TYPES = frozenset(DOCUMENT_EXTENSION_TYPES.values())

# Office files are zips that get parsed into memory, so a tiny upload must not be able to expand without bound.
_MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
# Sheets can hold huge runs of formatted but empty rows that add no text, so the scan is bounded too.
_MAX_XLSX_ROWS = 100_000


class DocumentExtractionError(Exception):
    """The file is corrupt, encrypted or otherwise unreadable."""


@dataclass(frozen=True)
class ExtractedText:
    text: str
    truncated: bool


class _Collector:
    def __init__(self, max_chars: int) -> None:
        self._max_chars = max_chars
        self._parts: list[str] = []
        self._length = 0
        self.truncated = False

    @property
    def full(self) -> bool:
        return self.truncated

    def add(self, text: str) -> None:
        text = text.strip()
        if not text or self.truncated:
            return
        room = self._max_chars - self._length
        if len(text) > room:
            text = text[:room]
            self.truncated = True
        self._parts.append(text)
        self._length += len(text) + 1  # the joining newline
        if self._length >= self._max_chars:
            self.truncated = True

    def result(self) -> ExtractedText:
        return ExtractedText(text="\n".join(self._parts), truncated=self.truncated)


def is_document(content_type: str) -> bool:
    return content_type in DOCUMENT_TYPES


def extract_text(content_type: str, body: bytes, max_chars: int) -> ExtractedText:
    """Raises DocumentExtractionError when the file can't be read."""
    collector = _Collector(max_chars)
    try:
        if content_type == PDF_TYPE:
            _extract_pdf(body, collector)
        elif content_type == DOCX_TYPE:
            _check_zip(body)
            _extract_docx(body, collector)
        elif content_type == PPTX_TYPE:
            _check_zip(body)
            _extract_pptx(body, collector)
        elif content_type == XLSX_TYPE:
            _check_zip(body)
            _extract_xlsx(body, collector)
        else:
            raise DocumentExtractionError(f"Unsupported document type {content_type}")
    except DocumentExtractionError:
        raise
    except Exception as exc:  # parsers raise a wide variety of errors on malformed input
        raise DocumentExtractionError(str(exc) or type(exc).__name__) from exc
    return collector.result()


def _check_zip(body: bytes) -> None:
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        if sum(info.file_size for info in archive.infolist()) > _MAX_UNCOMPRESSED_BYTES:
            raise DocumentExtractionError("The file expands to too much data")


def _extract_pdf(body: bytes, out: _Collector) -> None:
    reader = PdfReader(io.BytesIO(body))
    if reader.is_encrypted:
        raise DocumentExtractionError("The file is password protected")
    for page in reader.pages:
        if out.full:
            return
        out.add(page.extract_text())


def _docx_blocks(document: DocxDocument) -> Iterator[Paragraph | Table]:
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            yield Paragraph(child, document)  # type: ignore[arg-type]
        elif child.tag.endswith("}tbl"):
            yield Table(child, document)  # type: ignore[arg-type]


def _extract_docx(body: bytes, out: _Collector) -> None:
    document = Document(io.BytesIO(body))
    for block in _docx_blocks(document):
        if out.full:
            return
        if isinstance(block, Paragraph):
            out.add(block.text)
        else:
            for row in block.rows:
                out.add(" | ".join(cell.text.strip() for cell in row.cells))


def _shape_texts(shapes: object) -> Iterator[str]:
    for shape in shapes:  # type: ignore[attr-defined]
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from _shape_texts(shape.shapes)
        elif getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                yield " | ".join(cell.text.strip() for cell in row.cells)
        elif getattr(shape, "has_text_frame", False) and shape.has_text_frame:
            yield shape.text_frame.text


def _extract_pptx(body: bytes, out: _Collector) -> None:
    presentation = Presentation(io.BytesIO(body))
    for number, slide in enumerate(presentation.slides, start=1):
        if out.full:
            return
        out.add(f"--- Slide {number} ---")
        for text in _shape_texts(slide.shapes):
            out.add(text)
        if slide.has_notes_slide:
            out.add(f"Notes: {slide.notes_slide.notes_text_frame.text}")


def _extract_xlsx(body: bytes, out: _Collector) -> None:
    # Cached values, not formulas: the model needs what the sheet shows.
    workbook = load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    rows_left = _MAX_XLSX_ROWS
    try:
        for sheet in workbook.worksheets:
            if out.full:
                return
            out.add(f"--- Sheet: {sheet.title} ---")
            for row in sheet.iter_rows(values_only=True):
                if out.full:
                    return
                if rows_left == 0:
                    out.truncated = True
                    return
                rows_left -= 1
                cells = ["" if value is None else str(value).strip() for value in row]
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    out.add(" | ".join(cells))
    finally:
        workbook.close()
