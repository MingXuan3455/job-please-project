from io import BytesIO
import unittest

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from job_please.resume import extract_resume, redact_contacts


class ResumeTests(unittest.TestCase):
    def test_extracts_docx_paragraphs_and_table_cells(self):
        document = Document()
        document.add_paragraph("Software Engineer")
        document.add_table(rows=1, cols=1).cell(0, 0).text = "Python"
        content = BytesIO()
        document.save(content)

        resume = extract_resume("resume.docx", content.getvalue())

        self.assertEqual(resume, "Software Engineer\nPython")

    def test_extracts_text_from_pdf(self):
        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        text = DecodedStreamObject()
        text.set_data(b"BT /F1 12 Tf 20 250 Td (Software Engineer) Tj ET")
        page.replace_contents(text)
        content = BytesIO()
        writer.write(content)

        self.assertEqual(extract_resume("resume.pdf", content.getvalue()), "Software Engineer")

    def test_redacts_contacts_and_preserves_employment_dates(self):
        resume = "Engineer (2020-2024)\nengineer@example.com\n+65 8123 4567\ngithub.com/example"

        self.assertEqual(
            redact_contacts(resume),
            "Engineer (2020-2024)\n[email removed]\n[phone removed]\n[link removed]",
        )
