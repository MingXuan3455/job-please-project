from io import BytesIO
from pathlib import Path
import re

from docx import Document
from pypdf import PdfReader

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_RESUME_CHARS = 30_000

EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")
PHONE = re.compile(r"(?<![\w/#.])\+?\d[\d(). \t-]{6,}\d(?![\w/.])")
URL = re.compile(
    r"(?i)(?:(?:https?://|www\.)|(?<![\w.])(?:linkedin\.com|github\.com)/)[^\s<>]+"
)


def extract_resume(filename: str, content: bytes) -> str:
    if len(content) > MAX_UPLOAD_BYTES:
        raise ValueError("Choose a file up to 10 MB.")
    stream = BytesIO(content)
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        pages = PdfReader(stream).pages
        return "\n".join(page.extract_text() or "" for page in pages).strip()
    if suffix == ".docx":
        document = Document(stream)
        body = [paragraph.text for paragraph in document.paragraphs]
        body.extend(
            cell.text for table in document.tables for row in table.rows for cell in row.cells
        )
        return "\n".join(body).strip()
    raise ValueError("Choose a PDF or DOCX file.")


def redact_contacts(text: str) -> str:
    text = EMAIL.sub("[email removed]", text)
    text = URL.sub("[link removed]", text)
    return PHONE.sub(
        lambda match: "[phone removed]"
        if 8 <= sum(char.isdigit() for char in match[0]) <= 15
        and not re.fullmatch(r"(?:19|20)\d{2}\s*[-.]\s*(?:19|20)\d{2}", match[0])
        else match[0],
        text,
    )
