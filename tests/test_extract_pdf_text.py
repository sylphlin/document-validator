# tests/test_extract_pdf_text.py
import importlib.util
import time
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).parent.parent / "skills" / "document-validator" / "scripts" / "extract_pdf_text.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("extract_pdf_text", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def pdf_module():
    return _load_module()


class _WrappedError(Exception):
    """Simulates pdfplumber's PdfminerException, which catches *any* exception
    raised during lazy layout parsing — including our SIGALRM-raised
    _PageTimeoutError — and re-raises it as a different exception type."""


def test_timeout_is_detected_even_when_wrapped_by_another_exception_type(pdf_module, monkeypatch):
    monkeypatch.setattr(pdf_module, "PAGE_TIMEOUT_SECONDS", 1)

    class SlowWrappingPage:
        def __getattr__(self, name):
            # Mirrors pdfplumber/page.py's `layout` property: it wraps the
            # SIGALRM-raised _PageTimeoutError that interrupts time.sleep()
            # into a different exception type (PdfminerException in real
            # pdfplumber), which is the actual production crash.
            try:
                time.sleep(1.5)
            except Exception as e:
                raise _WrappedError(e)
            raise _WrappedError("page finished without being interrupted")

    md, likely_scanned, n_tables = pdf_module._extract_page_markdown_with_timeout(
        SlowWrappingPage(), page_num=1
    )

    assert "timed out" in md
    assert likely_scanned is True
    assert n_tables == 0


def test_non_timeout_exceptions_still_propagate(pdf_module, monkeypatch):
    monkeypatch.setattr(pdf_module, "PAGE_TIMEOUT_SECONDS", 30)

    class BrokenPage:
        def __getattr__(self, name):
            raise _WrappedError("a genuine parsing failure, not a timeout")

    with pytest.raises(_WrappedError):
        pdf_module._extract_page_markdown_with_timeout(BrokenPage(), page_num=1)


def test_page_finishing_well_within_timeout_is_unaffected(pdf_module, monkeypatch):
    monkeypatch.setattr(pdf_module, "PAGE_TIMEOUT_SECONDS", 30)
    monkeypatch.setattr(pdf_module, "extract_page_markdown", lambda page, pdfium_page=None: ("ok content", False, 0))

    md, likely_scanned, n_tables = pdf_module._extract_page_markdown_with_timeout(object(), page_num=1)

    assert md == "ok content"
    assert likely_scanned is False
    assert n_tables == 0


class _FakePdfiumObj:
    def __init__(self, obj_type):
        self.type = obj_type


class _FakePdfiumTextPage:
    def __init__(self, text):
        self._text = text

    def get_text_range(self):
        return self._text


class _FakePdfiumPage:
    def __init__(self, objects, text=""):
        self._objects = objects
        self._text = text

    def get_objects(self):
        return iter(self._objects)

    def get_textpage(self):
        return _FakePdfiumTextPage(self._text)


def test_is_drawing_page_stops_counting_once_past_threshold(pdf_module):
    # 1000 path objects with threshold 800 — early exit means we never need to
    # iterate all 1000; the reported count just needs to be > threshold.
    objects = [_FakePdfiumObj(pdf_module.PDFIUM_PATH_OBJECT_TYPE) for _ in range(1000)]
    is_drawing, count = pdf_module._is_drawing_page(_FakePdfiumPage(objects), threshold=800)
    assert is_drawing is True
    assert count == 801


def test_is_drawing_page_false_under_threshold(pdf_module):
    objects = [_FakePdfiumObj(pdf_module.PDFIUM_PATH_OBJECT_TYPE) for _ in range(5)]
    is_drawing, count = pdf_module._is_drawing_page(_FakePdfiumPage(objects), threshold=800)
    assert is_drawing is False
    assert count == 5


def test_is_drawing_page_ignores_non_path_objects(pdf_module):
    # Text/image objects shouldn't count toward the vector-density threshold.
    objects = [_FakePdfiumObj(1) for _ in range(2000)]  # type 1 == text, not path
    is_drawing, count = pdf_module._is_drawing_page(_FakePdfiumPage(objects), threshold=800)
    assert is_drawing is False
    assert count == 0


class _UntouchedPdfplumberPage:
    def __getattr__(self, name):
        raise AssertionError(f"pdfplumber page.{name} should not be touched on a drawing page")


def test_extract_page_markdown_drawing_page_with_real_text_is_not_likely_scanned(pdf_module, monkeypatch):
    # A drawing page with a substantial recovered paragraph is NOT "no usable
    # content" — likely_scanned should reflect actual text presence, not just
    # "this is a drawing page" (which used to be hardcoded True regardless).
    monkeypatch.setattr(pdf_module, "DRAWING_PAGE_VECTOR_THRESHOLD", 800)
    objects = [_FakePdfiumObj(pdf_module.PDFIUM_PATH_OBJECT_TYPE) for _ in range(900)]
    long_text = "基地面積7354.95平方公尺，使用分區為第一種產業專用區，建蔽率60%，容積率490%。"
    pdfium_page = _FakePdfiumPage(objects, text=long_text)

    md, likely_scanned, n_tables = pdf_module.extract_page_markdown(_UntouchedPdfplumberPage(), pdfium_page)

    assert long_text in md
    assert "technical drawing" in md  # the inline annotation still notes the unanalyzed diagram
    assert likely_scanned is False
    assert n_tables == 0


def test_extract_page_markdown_drawing_page_with_no_text_is_likely_scanned(pdf_module, monkeypatch):
    monkeypatch.setattr(pdf_module, "DRAWING_PAGE_VECTOR_THRESHOLD", 800)
    objects = [_FakePdfiumObj(pdf_module.PDFIUM_PATH_OBJECT_TYPE) for _ in range(900)]
    pdfium_page = _FakePdfiumPage(objects, text="")

    md, likely_scanned, n_tables = pdf_module.extract_page_markdown(_UntouchedPdfplumberPage(), pdfium_page)

    assert "technical drawing" in md
    assert likely_scanned is True
    assert n_tables == 0


def test_extract_page_markdown_falls_through_to_pdfplumber_when_not_drawing(pdf_module, monkeypatch):
    monkeypatch.setattr(pdf_module, "DRAWING_PAGE_VECTOR_THRESHOLD", 800)
    pdfium_page = _FakePdfiumPage([_FakePdfiumObj(pdf_module.PDFIUM_PATH_OBJECT_TYPE) for _ in range(3)])
    monkeypatch.setattr(
        pdf_module, "_is_drawing_page",
        lambda page, threshold: (False, 3) if page is pdfium_page else (True, 9999),
    )

    class _FakePdfplumberPage:
        lines = []
        curves = []
        rects = []
        images = []

        def find_tables(self, table_settings=None):
            return []

        def extract_text(self):
            return "normal paragraph text"

        def filter(self, fn):
            return self

    md, likely_scanned, n_tables = pdf_module.extract_page_markdown(_FakePdfplumberPage(), pdfium_page)

    assert md == "normal paragraph text"
    assert likely_scanned is False
    assert n_tables == 0


def _write_minimal_two_page_pdf(pdf_path: Path) -> None:
    """Create a valid minimal 2-page PDF (page 1 has text, page 2 is blank)."""
    objects = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog_id = add_obj(b"<< /Type /Catalog /Pages 2 0 R >>")
    pages_id = add_obj(b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>")
    page1_id = add_obj(
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>"
    )
    page2_id = add_obj(
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 7 0 R >>"
    )
    _ = (catalog_id, pages_id, page1_id, page2_id)
    add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    stream1 = b"BT /F1 12 Tf 72 720 Td (Article 1 Mandatory Compliance Requirement Checked) Tj ET"
    add_obj(b"<< /Length " + str(len(stream1)).encode() + b" >>\nstream\n" + stream1 + b"\nendstream")
    stream2 = b""
    add_obj(b"<< /Length 0 >>\nstream\n" + stream2 + b"\nendstream")

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode())
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    pdf_path.write_bytes(bytes(out))


def test_require_pdfplumber_raises_clear_error_when_missing(pdf_module, monkeypatch):
    pdf_module.require_pdfplumber()

    monkeypatch.setattr(pdf_module, "pdfplumber", None)
    with pytest.raises(RuntimeError, match="pdfplumber is not installed"):
        pdf_module.require_pdfplumber()


def test_fast_scan_summary_and_search_pdfium(pdf_module, tmp_path):
    pdf_path = tmp_path / "sample.pdf"
    _write_minimal_two_page_pdf(pdf_path)

    total_pages, scanned_pages, drawing_pages = pdf_module.fast_scan_summary_pdfium(str(pdf_path))
    assert total_pages == 2
    assert scanned_pages == [2]
    assert drawing_pages == []

    terms = pdf_module.parse_search_terms("mandatory, Compliance，absent、MANDATORY")
    assert terms == ["mandatory", "Compliance", "absent"]

    res = pdf_module.search_pdf_pages(str(pdf_path), terms)
    assert res["total_pages"] == 2
    assert res["matches"]["mandatory"]["pages"] == [1]
    assert res["matches"]["Compliance"]["pages"] == [1]
    assert res["matches"]["absent"]["pages"] == []
    assert res["all_pages"] == [1]
    assert "Mandatory Compliance Requirement" in res["matches"]["mandatory"]["snippets"][0][1]


def test_parse_page_spec_and_render_pdf_pages(pdf_module, tmp_path):
    assert pdf_module.parse_page_spec("2, 1-2, 5-4") == [1, 2, 4, 5]

    pdf_path = tmp_path / "sample.pdf"
    _write_minimal_two_page_pdf(pdf_path)
    out_dir = tmp_path / "rendered"

    rendered, failed = pdf_module.render_pdf_pages(str(pdf_path), [1, 2, 99], str(out_dir), scale=1.5)
    assert [p for p, _ in rendered] == [1, 2]
    assert 99 in failed
    for _, png_path in rendered:
        assert png_path.is_file()
        assert png_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

