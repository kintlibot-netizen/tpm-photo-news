"""Round 19 (Kint: the Leica firmware 5.0.0 carousel): an official PDF, such as a brand's firmware release notes,
is read as a plain page so its quotes are checked word for word like any other official page."""
import shutil

import pytest

import official

pytestmark = pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext (poppler) is not installed")


def _pdf(lines):
    """A tiny one page PDF with one text line per entry (no PDF library needed)."""
    text = "BT /F1 12 Tf 72 720 Td 14 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


def test_pdf_release_notes_read_as_page_text():
    data = _pdf(["FIRMWARE UPDATE 5.0.0", "Two options have been added to the menu AF Detection to allow for ve-",
                 "hicle detection."])
    text = official.page_text(official.pdf_markup(data))
    assert "FIRMWARE UPDATE 5.0.0" in text
    assert "to allow for vehicle detection." in text  # a word broken across two lines is joined again


def test_fetch_html_plain_turns_a_pdf_response_into_markup(monkeypatch):
    data = _pdf(["LEICA SL3 FIRMWARE UPDATE 5.0.0"])

    class Response:
        encoding = None

        def raise_for_status(self):
            return None

        def iter_content(self, size):
            yield data

    monkeypatch.setattr(official.requests, "get", lambda *a, **k: Response())
    markup = official.fetch_html_plain("https://leica-camera.com/sites/default/files/notes.pdf")
    assert markup.startswith("<html>") and "LEICA SL3 FIRMWARE UPDATE 5.0.0" in official.page_text(markup)
