import io
import logging
import threading
from typing import List, Optional

from pypdf import PdfReader

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif")
TEXT_EXTENSIONS = (".txt", ".md", ".markdown")
SUPPORTED_EXTENSIONS = (".pdf", ".docx", ".pptx") + TEXT_EXTENSIONS + IMAGE_EXTENSIONS

MAX_OCR_PDF_PAGES = 30      # scanned/image-only PDF pages we will OCR per file
MAX_OCR_TIFF_FRAMES = 30    # frames we will OCR in a multi-page TIFF
MAX_IMAGE_SIDE = 3000       # larger images are scaled down before OCR (speed)
MIN_OCR_CONFIDENCE = 0.4    # ignore OCR lines the engine is unsure about


class DocumentLoadError(ValueError):
    """The file could not be read or contained no readable text."""


class UnsupportedFileTypeError(DocumentLoadError):
    """The file type is not supported."""


class LoadedPage:
    def __init__(self, text: str, page_number: Optional[int] = None):
        self.text = text
        self.page_number = page_number


# ---------------------------------------------------------------- OCR

_ocr_engine = None
_ocr_lock = threading.Lock()


def _get_ocr_engine():
    global _ocr_engine
    with _ocr_lock:
        if _ocr_engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:
                raise DocumentLoadError(
                    "OCR is not installed on the server. Run: pip install rapidocr-onnxruntime"
                ) from exc
            _ocr_engine = RapidOCR()
        return _ocr_engine


def _ocr_pil_image(img) -> str:
    """Run OCR on a PIL image and return the recognized text, one line per detected text line."""
    import numpy as np
    from PIL import ImageOps

    img = ImageOps.exif_transpose(img).convert("RGB")
    longest = max(img.size)
    if longest > MAX_IMAGE_SIDE:
        scale = MAX_IMAGE_SIDE / longest
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))))

    result, _ = _get_ocr_engine()(np.array(img))
    if not result:
        return ""
    lines = [text.strip() for _box, text, score in result if text and float(score) >= MIN_OCR_CONFIDENCE]
    return "\n".join(line for line in lines if line)


# ---------------------------------------------------------------- loaders

def _load_pdf(content_bytes: bytes) -> List[LoadedPage]:
    try:
        reader = PdfReader(io.BytesIO(content_bytes))
        page_texts = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        raise DocumentLoadError(f"Could not read this PDF: {exc}") from exc

    pages: List[LoadedPage] = []
    empty_indexes = []
    for idx, text in enumerate(page_texts):
        if text.strip():
            pages.append(LoadedPage(text=text, page_number=idx + 1))
        else:
            empty_indexes.append(idx)

    # Scanned / image-only pages have no text layer: read them with OCR instead
    if empty_indexes:
        try:
            import pypdfium2 as pdfium
        except ImportError:
            logger.warning("pypdfium2 not installed; skipping OCR of %d image-only PDF pages", len(empty_indexes))
        else:
            pdf = pdfium.PdfDocument(content_bytes)
            try:
                for idx in empty_indexes[:MAX_OCR_PDF_PAGES]:
                    pil_image = pdf[idx].render(scale=2).to_pil()
                    text = _ocr_pil_image(pil_image)
                    if text.strip():
                        pages.append(LoadedPage(text=text, page_number=idx + 1))
            finally:
                pdf.close()
            pages.sort(key=lambda p: p.page_number or 0)
    return pages


def _load_docx(content_bytes: bytes) -> List[LoadedPage]:
    try:
        from docx import Document as DocxDocument
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        doc = DocxDocument(io.BytesIO(content_bytes))
    except Exception as exc:
        raise DocumentLoadError(
            f"Could not read this Word file. Make sure it is a valid .docx file ({type(exc).__name__})."
        ) from exc

    lines: List[str] = []
    # Walk the body in order so paragraphs and tables stay where the author put them
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name if para.style is not None else "") or ""
            if style.startswith("Heading ") and style[8:].isdigit():
                text = f"{'#' * min(int(style[8:]), 6)} {text}"
            elif style == "Title":
                text = f"# {text}"
            elif style.startswith("List"):
                text = f"- {text}"
            lines.append(text)
        elif tag == "tbl":
            for row in Table(child, doc).rows:
                cells = []
                for cell in row.cells:
                    cell_text = " ".join(cell.text.split())
                    if not cells or cell_text != cells[-1]:  # merged cells repeat; keep one copy
                        cells.append(cell_text)
                if any(cells):
                    lines.append(" | ".join(cells))
            lines.append("")

    text = "\n".join(lines).strip()
    # Word files have no fixed page numbers, so no page is recorded
    return [LoadedPage(text=text, page_number=None)] if text else []


def _iter_pptx_shapes(shapes):
    for shape in shapes:
        if shape.shape_type == 6 and hasattr(shape, "shapes"):  # group shape
            yield from _iter_pptx_shapes(shape.shapes)
        else:
            yield shape


def _load_pptx(content_bytes: bytes) -> List[LoadedPage]:
    try:
        from pptx import Presentation

        prs = Presentation(io.BytesIO(content_bytes))
    except Exception as exc:
        raise DocumentLoadError(
            f"Could not read this PowerPoint file. Make sure it is a valid .pptx file ({type(exc).__name__})."
        ) from exc

    pages: List[LoadedPage] = []
    for slide_no, slide in enumerate(prs.slides, start=1):
        title_shape = slide.shapes.title if slide.shapes.title is not None else None
        title_text = title_shape.text_frame.text.strip() if title_shape is not None and title_shape.has_text_frame else ""

        lines: List[str] = []
        if title_text:
            lines.append(f"# {title_text}")

        title_id = title_shape.shape_id if title_shape is not None else None
        shapes = [s for s in _iter_pptx_shapes(slide.shapes) if s.shape_id != title_id]
        # reading order: top to bottom, then left to right
        shapes.sort(key=lambda s: ((s.top or 0), (s.left or 0)))
        for shape in shapes:
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    cells = [" ".join(c.text.split()) for c in row.cells]
                    if any(cells):
                        lines.append(" | ".join(cells))
            elif getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    text = "".join(run.text for run in para.runs).strip() or para.text.strip()
                    if text:
                        lines.append(("  " * para.level + "- " + text) if para.level or len(shape.text_frame.paragraphs) > 1 else text)

        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.notes_slide.notes_text_frame else ""
            if notes:
                lines.append(f"Speaker notes: {notes}")

        text = "\n".join(lines).strip()
        if text:
            pages.append(LoadedPage(text=text, page_number=slide_no))
    return pages


def _load_image(content_bytes: bytes, lower_name: str) -> List[LoadedPage]:
    try:
        from PIL import Image, ImageSequence

        img = Image.open(io.BytesIO(content_bytes))
        img.load()
    except Exception as exc:
        raise DocumentLoadError(f"Could not open this image ({type(exc).__name__}).") from exc

    frames = [img]
    if lower_name.endswith((".tif", ".tiff")) and getattr(img, "n_frames", 1) > 1:
        frames = [f.copy() for f in ImageSequence.Iterator(img)][:MAX_OCR_TIFF_FRAMES]

    pages: List[LoadedPage] = []
    for number, frame in enumerate(frames, start=1):
        text = _ocr_pil_image(frame)
        if text.strip():
            pages.append(LoadedPage(text=text, page_number=number))
    return pages


def _load_text(content_bytes: bytes) -> List[LoadedPage]:
    text = content_bytes.decode("utf-8", errors="replace")
    return [LoadedPage(text=text, page_number=1)] if text.strip() else []


def load_file_content(filename: str, content_bytes: bytes) -> List[LoadedPage]:
    """Extract text (with page/slide numbers where they exist) from PDF, DOCX, PPTX, image, MD or TXT bytes."""
    lower_name = filename.lower()

    if lower_name.endswith(".pdf"):
        pages = _load_pdf(content_bytes)
    elif lower_name.endswith(".docx"):
        pages = _load_docx(content_bytes)
    elif lower_name.endswith(".pptx"):
        pages = _load_pptx(content_bytes)
    elif lower_name.endswith(IMAGE_EXTENSIONS):
        pages = _load_image(content_bytes, lower_name)
    elif lower_name.endswith(TEXT_EXTENSIONS):
        pages = _load_text(content_bytes)
    elif lower_name.endswith((".doc", ".ppt")):
        raise UnsupportedFileTypeError(
            "Old Office formats (.doc, .ppt) are not supported. Please save the file as .docx or .pptx and upload again."
        )
    elif b"\x00" in content_bytes[:4096]:
        raise UnsupportedFileTypeError(
            "This file type is not supported. Upload a PDF, DOCX, PPTX, TXT, MD, or an image (PNG, JPG, WEBP, TIFF, BMP)."
        )
    else:
        pages = _load_text(content_bytes)  # unknown extension but looks like plain text

    if not pages:
        if lower_name.endswith(IMAGE_EXTENSIONS):
            raise DocumentLoadError("No readable text was found in this image.")
        raise DocumentLoadError("No readable text was found in this file.")
    return pages
