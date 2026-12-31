# tests/test_adk_bridge.py
import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / "skills" / "document-validator"
AGENT_PATH = REPO_ROOT / "adk-bridge" / "agent" / "agent.py"

google_adk = pytest.importorskip("google.adk")


def _load_bridge_module():
    spec = importlib.util.spec_from_file_location("docval_adk_bridge_agent", AGENT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_sample_pdf_bytes() -> bytes:
    """Create a valid minimal 2-page PDF (page 1 has text, page 2 is blank)."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 7 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    stream1 = b"BT /F1 12 Tf 72 720 Td (Article 7 Demolition Fee 80422000 NTD) Tj ET"
    objects.append(
        b"<< /Length " + str(len(stream1)).encode() + b" >>\nstream\n" + stream1 + b"\nendstream"
    )
    objects.append(b"<< /Length 0 >>\nstream\n\nendstream")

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
    return bytes(out)


class _FakeToolContext:
    def __init__(self, artifacts: dict[str, object], user_parts=None):
        self._artifacts = artifacts
        self.user_content = SimpleNamespace(parts=user_parts or [])

    async def list_artifacts(self):
        return list(self._artifacts.keys())

    async def load_artifact(self, filename: str):
        return self._artifacts.get(filename)


def test_adk_bridge_builds_agent_with_native_skill_toolset(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.delenv("MODEL", raising=False)
    mod = _load_bridge_module()

    assert mod.resolve_skill_dir() == SKILL_DIR
    agent = mod.build_agent(SKILL_DIR)
    assert agent.name == "document_validator"
    assert agent.model.model == "gemini-helium"
    assert len(agent.tools) == 6  # SkillToolset + list + drive + search + extract + inspect_image
    assert callable(agent.instruction)
    rendered = agent.instruction(None)
    assert datetime.now(timezone.utc).date().isoformat() in rendered
    assert mod.app.root_agent.name == "document_validator"


def test_adk_bridge_lists_and_extracts_uploaded_pdf_artifact(monkeypatch):
    mod = _load_bridge_module()
    (
        list_uploaded_files,
        extract_uploaded_pdf,
        search_uploaded_pdf,
        inspect_pdf_page_image,
    ) = mod.make_pdf_tools(SKILL_DIR)

    pdf_part = SimpleNamespace(
        inline_data=SimpleNamespace(display_name="plan.pdf", data=_make_sample_pdf_bytes()),
        file_data=None,
    )
    ctx = _FakeToolContext({"plan.pdf": pdf_part})

    listed = asyncio.run(list_uploaded_files(ctx))
    assert listed == {"files": ["plan.pdf"], "count": 1}

    summary = asyncio.run(extract_uploaded_pdf("plan.pdf", ctx, summary_only=True, workers=2))
    assert summary["status"] == "ok"
    assert "Total pages: 2" in summary["summary"]
    assert "Likely scanned/image-based pages (1): 2" in summary["summary"]

    search_res = asyncio.run(search_uploaded_pdf("plan.pdf", "80422000,MissingTerm", ctx))
    assert search_res["status"] == "ok"
    assert "p.1:" in search_res["matches"]
    assert "80422000" in search_res["matches"]
    assert "`MissingTerm` -> no matches" in search_res["matches"]

    extracted = asyncio.run(extract_uploaded_pdf("plan.pdf", ctx, start_page=1, end_page=2, workers=2))
    assert extracted["status"] == "ok"
    assert "## Page 1" in extracted["markdown"]
    assert "Article 7 Demolition Fee 80422000 NTD" in extracted["markdown"]
    assert "## Page 2" in extracted["markdown"]

    captured = {}

    class _FakeModels:
        def generate_content(self, model, contents):
            captured["model"] = model
            captured["contents"] = contents
            return SimpleNamespace(text="## Page 1\nVerified Demolition Fee 80,442,000 NTD")

    monkeypatch.setattr(mod.genai, "Client", lambda **kwargs: SimpleNamespace(models=_FakeModels()))
    vision_res = asyncio.run(
        inspect_pdf_page_image("plan.pdf", [1], "Verify demolition fee total", ctx)
    )
    assert vision_res["status"] == "ok"
    assert vision_res["inspected_pages"] == [1]
    assert "80,442,000" in vision_res["visual_findings"]
    assert any(
        getattr(getattr(part, "inline_data", None), "mime_type", None) == "image/png"
        for part in captured["contents"]
    )


def test_adk_bridge_staged_deploy_layout_loads_via_agent_loader(tmp_path: Path):
    import shutil
    import sys

    from google.adk.apps.app import App
    from google.adk.cli.utils.agent_loader import AgentLoader
    from google.adk.plugins.save_files_as_artifacts_plugin import SaveFilesAsArtifactsPlugin

    staged = tmp_path / "document_validator"
    staged_skill = staged / "skills" / "document-validator"
    (staged_skill / "scripts").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "adk-bridge" / "agent" / "__init__.py", staged / "__init__.py")
    shutil.copy(REPO_ROOT / "adk-bridge" / "agent" / "agent.py", staged / "agent.py")
    shutil.copy(SKILL_DIR / "SKILL.md", staged_skill / "SKILL.md")
    shutil.copytree(SKILL_DIR / "references", staged_skill / "references")
    shutil.copy(
        SKILL_DIR / "scripts" / "extract_pdf_text.py",
        staged_skill / "scripts" / "extract_pdf_text.py",
    )
    shutil.copy(
        SKILL_DIR / "scripts" / "fetch_drive_file.py",
        staged_skill / "scripts" / "fetch_drive_file.py",
    )

    try:
        loaded = AgentLoader(str(tmp_path)).load_agent("document_validator")
        assert isinstance(loaded, App)
        assert loaded.name == "document_validator"
        assert loaded.root_agent.name == "document_validator"
        assert any(isinstance(p, SaveFilesAsArtifactsPlugin) for p in loaded.plugins)
    finally:
        sys.modules.pop("document_validator", None)
        sys.modules.pop("document_validator.agent", None)
        if str(tmp_path) in sys.path:
            sys.path.remove(str(tmp_path))


def test_adk_bridge_extracts_gcs_uri_with_caching(monkeypatch, tmp_path: Path):
    mod = _load_bridge_module()
    monkeypatch.setattr(mod, "_CACHE_DIR", tmp_path)

    download_calls: list[str] = []

    def fake_download(uri: str, dest: Path) -> Path:
        download_calls.append(uri)
        dest.write_bytes(_make_sample_pdf_bytes())
        return dest

    monkeypatch.setattr(mod, "_download_gcs_uri", fake_download)
    _, extract_uploaded_pdf, _, _ = mod.make_pdf_tools(SKILL_DIR)
    ctx = _FakeToolContext({})

    gcs_uri = "gs://demo-bucket/large-urban-plan.pdf"
    summary = asyncio.run(extract_uploaded_pdf(gcs_uri, ctx, summary_only=True, workers=2))
    assert summary["status"] == "ok"
    assert "Total pages: 2" in summary["summary"]
    assert "Likely scanned/image-based pages (1): 2" in summary["summary"]

    extracted = asyncio.run(extract_uploaded_pdf(gcs_uri, ctx, start_page=1, end_page=1, workers=2))
    assert extracted["status"] == "ok"
    assert "Article 7 Demolition Fee 80422000 NTD" in extracted["markdown"]
    assert download_calls == [gcs_uri]  # Downloaded once and reused from cache


def test_adk_bridge_fetches_drive_pdf_text_and_folder(monkeypatch, tmp_path: Path):
    mod = _load_bridge_module()
    monkeypatch.setattr(mod, "_CACHE_DIR", tmp_path)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_SECRET", raising=False)

    fake_meta = {
        "pdfFileId12345": {"id": "pdfFileId12345", "name": "plan.pdf", "mimeType": "application/pdf"},
        "txtFileId12345": {"id": "txtFileId12345", "name": "notes.md", "mimeType": "text/markdown"},
        "folderId123456": {
            "id": "folderId123456",
            "name": "submission",
            "mimeType": "application/vnd.google-apps.folder",
        },
    }

    fake_fdf = SimpleNamespace(
        GOOGLE_NATIVE_MIME_PREFIX="application/vnd.google-apps.",
        extract_id=lambda s: s.rsplit("/", 2)[-2] if "/file/d/" in s else s,
        get_drive_service=lambda: object(),
        get_metadata=lambda _svc, fid: fake_meta[fid],
        list_folder=lambda _svc, _fid: [{"id": "pdfFileId12345", "name": "plan.pdf"}],
        is_text_mime=lambda m: m.startswith("text/"),
        download_text_content=lambda _svc, _fid: "# Criteria\n- Must include budget",
        download_file=lambda _svc, _fid, _mime, out: Path(out).write_bytes(_make_sample_pdf_bytes()),
    )
    monkeypatch.setattr(mod, "_load_drive_fetcher", lambda _dir: fake_fdf)

    fetch_drive_document = mod.make_drive_tool(SKILL_DIR)
    _, extract_uploaded_pdf, _, _ = mod.make_pdf_tools(SKILL_DIR)
    ctx = _FakeToolContext({})

    pdf_res = fetch_drive_document("https://drive.google.com/file/d/pdfFileId12345/view", ctx)
    assert pdf_res["status"] == "ok"
    assert Path(pdf_res["path"]).is_file()

    # Pass cached Drive path directly into extract_uploaded_pdf
    extracted = asyncio.run(
        extract_uploaded_pdf(pdf_res["path"], ctx, start_page=1, end_page=1, workers=1)
    )
    assert "Article 7 Demolition Fee 80422000 NTD" in extracted["markdown"]

    txt_res = fetch_drive_document("txtFileId12345", ctx)
    assert txt_res["status"] == "ok"
    assert "Must include budget" in txt_res["content"]

    folder_res = fetch_drive_document("folderId123456", ctx)
    assert folder_res["status"] == "folder"
    assert len(folder_res["files"]) == 1


def test_adk_bridge_inspect_pdf_page_image_is_thread_safe_under_parallel_calls(monkeypatch):
    mod = _load_bridge_module()
    _, _, _, inspect_pdf_page_image = mod.make_pdf_tools(SKILL_DIR)

    pdf_part = SimpleNamespace(
        inline_data=SimpleNamespace(display_name="plan.pdf", data=_make_sample_pdf_bytes()),
        file_data=None,
    )
    ctx = _FakeToolContext({"plan.pdf": pdf_part})

    class _FakeModels:
        def generate_content(self, model, contents):
            return SimpleNamespace(text="## Page OK")

    monkeypatch.setattr(mod.genai, "Client", lambda **kwargs: SimpleNamespace(models=_FakeModels()))

    async def _run_parallel():
        return await asyncio.gather(
            inspect_pdf_page_image("plan.pdf", [1, 2], "Check batch A", ctx),
            inspect_pdf_page_image("plan.pdf", [1, 2, 99], "Check batch B", ctx),
            inspect_pdf_page_image("plan.pdf", [2], "Check batch C", ctx),
        )

    res_a, res_b, res_c = asyncio.run(_run_parallel())
    assert res_a["status"] == "ok" and res_a["inspected_pages"] == [1, 2]
    assert res_b["status"] == "ok" and res_b["inspected_pages"] == [1, 2]
    assert 99 in res_b["failed_pages"]
    assert res_c["status"] == "ok" and res_c["inspected_pages"] == [2]

