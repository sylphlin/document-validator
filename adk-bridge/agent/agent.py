"""Ultra-thin ADK 2.x wrapper for Classic Gemini Enterprise (Agent Engine).

Reuses the canonical skill under skills/document-validator/ via ADK 2.x's
native SkillToolset (SKILL.md + references/) and exposes uploaded PDF artifacts
directly to extract_pdf_text.py without custom GCS state buckets, job polling,
or duplicated skill mirrors.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import os
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

from google import genai
from google.adk.agents import LlmAgent
from google.adk.apps.app import App
from google.adk.models import Gemini
from google.adk.plugins.save_files_as_artifacts_plugin import SaveFilesAsArtifactsPlugin
from google.adk.skills import load_skill_from_dir
from google.adk.tools import ToolContext
from google.adk.tools.skill_toolset import SkillToolset
from google.genai import types

os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true")
os.environ["GOOGLE_CLOUD_LOCATION"] = os.getenv("MODEL_LOCATION", "global")

_CACHE_DIR = Path(tempfile.gettempdir()) / "docval_artifacts"
_DRIVE_FETCH_MOD = None
_DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
_MAX_VISION_PAGES_PER_CALL = 6
_VISION_RENDER_SCALE = 2.0
# libpdfium is not thread-safe; serialize PDFium rendering across concurrent ADK tool calls.
_PDFIUM_LOCK = threading.Lock()


def resolve_skill_dir() -> Path:
    """Resolve the canonical skill directory in both local repo and staged deploys."""
    env_dir = os.getenv("SKILL_DIR")
    if env_dir:
        return Path(env_dir)
    here = Path(__file__).resolve().parent
    candidates = [
        here / "skills" / "document-validator",
        here.parent.parent / "skills" / "document-validator",
    ]
    for candidate in candidates:
        if (candidate / "SKILL.md").is_file():
            return candidate
    raise FileNotFoundError(
        f"Cannot locate SKILL.md in {[str(c) for c in candidates]}. Set SKILL_DIR explicitly."
    )


def _load_drive_fetcher(skill_dir: Path):
    global _DRIVE_FETCH_MOD
    if _DRIVE_FETCH_MOD is None:
        script_path = skill_dir / "scripts" / "fetch_drive_file.py"
        spec = importlib.util.spec_from_file_location("docval_fetch_drive_file", script_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _DRIVE_FETCH_MOD = mod
    return _DRIVE_FETCH_MOD


def _atomic_write_bytes(dest: Path, data: bytes) -> Path:
    """Write bytes to a unique temp file and atomically replace dest."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.stem}_", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return dest


def _download_gcs_uri(gcs_uri: str, dest: Path) -> Path:
    from google.cloud import storage

    without_scheme = gcs_uri[len("gs://") :]
    bucket_name, _, blob_name = without_scheme.partition("/")
    client = storage.Client()
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.stem}_", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        client.bucket(bucket_name).blob(blob_name).download_to_filename(str(tmp_path))
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return dest


def _materialize_part(part: Any, key: str) -> Path | None:
    """Persist an ADK Part (inline bytes or GCS file_uri) to a cached local PDF."""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    dest = _CACHE_DIR / f"{digest}.pdf"

    inline_data = getattr(part, "inline_data", None)
    if inline_data is not None and getattr(inline_data, "data", None):
        return _atomic_write_bytes(dest, inline_data.data)

    file_data = getattr(part, "file_data", None)
    file_uri = getattr(file_data, "file_uri", None) if file_data is not None else None
    if file_uri:
        if file_uri.startswith("gs://"):
            if not dest.is_file():
                _download_gcs_uri(file_uri, dest)
            return dest
        local = Path(file_uri.removeprefix("file://"))
        if local.is_file():
            return local

    return None


async def _find_uploaded_file_path(filename: str, tool_context: ToolContext) -> Path:
    """Locate a document from a gs:// URI, cached local path, ADK artifacts, or turn parts."""
    if filename.startswith("gs://"):
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(filename.encode("utf-8")).hexdigest()[:16]
        dest = _CACHE_DIR / f"gcs_{digest}.pdf"
        if not dest.is_file():
            await asyncio.to_thread(_download_gcs_uri, filename, dest)
        return dest

    direct = Path(filename.removeprefix("file://"))
    if direct.is_file():
        return direct

    # 1. Check ADK ArtifactService (primary path for Classic GE & SaveFilesAsArtifactsPlugin)
    try:
        artifact = await tool_context.load_artifact(filename)
    except Exception:
        artifact = None
    if artifact is not None:
        materialized = _materialize_part(artifact, f"artifact:{filename}")
        if materialized is not None:
            return materialized

    # 2. Fallback: scan current user message parts (handles large file_data URIs)
    user_content = getattr(tool_context, "user_content", None)
    for idx, part in enumerate(getattr(user_content, "parts", None) or []):
        inline_data = getattr(part, "inline_data", None)
        file_data = getattr(part, "file_data", None)
        candidates = [
            getattr(inline_data, "display_name", None),
            getattr(file_data, "display_name", None),
            getattr(file_data, "file_uri", None),
        ]
        if any(c and (c == filename or Path(str(c)).name == filename) for c in candidates):
            materialized = _materialize_part(part, f"turn:{idx}:{filename}")
            if materialized is not None:
                return materialized

    available = await _list_available_names(tool_context)
    raise FileNotFoundError(
        f"Uploaded file {filename!r} not found. Available files: {available}"
    )


async def _list_available_names(tool_context: ToolContext) -> list[str]:
    names: list[str] = []
    try:
        names.extend(await tool_context.list_artifacts())
    except Exception:
        pass

    user_content = getattr(tool_context, "user_content", None)
    for part in getattr(user_content, "parts", None) or []:
        inline_data = getattr(part, "inline_data", None)
        file_data = getattr(part, "file_data", None)
        for cand in (
            getattr(inline_data, "display_name", None),
            getattr(file_data, "display_name", None),
            getattr(file_data, "file_uri", None),
        ):
            if cand and cand not in names:
                names.append(cand)
    return names


def make_pdf_tools(skill_dir: Path):
    """Create lightweight Artifact-aware PDF tools backed by extract_pdf_text.py."""

    async def list_uploaded_files(tool_context: ToolContext) -> dict[str, Any]:
        """List all files uploaded by the user in this session."""
        files = await _list_available_names(tool_context)
        return {"files": files, "count": len(files)}

    async def extract_uploaded_pdf(
        filename: str,
        tool_context: ToolContext,
        start_page: int = 1,
        end_page: int | None = None,
        summary_only: bool = False,
        workers: int = 2,
    ) -> dict[str, Any]:
        """Extract page-numbered Markdown (or summary) from a PDF document.

        Args:
          filename: Artifact name from list_uploaded_files, a `gs://bucket/path.pdf`
            URI, or a local `path` returned by fetch_drive_document.
          start_page: 1-indexed first page to extract (ignored when summary_only=True).
          end_page: 1-indexed inclusive last page (defaults to start_page + 19).
          summary_only: If True, returns page count, table count, and scanned pages.
          workers: Parallel worker count (use 1 if memory is constrained).
        """
        try:
            pdf_path = await _find_uploaded_file_path(filename, tool_context)
        except Exception as e:
            return {"status": "error", "filename": filename, "message": str(e)}

        script_path = skill_dir / "scripts" / "extract_pdf_text.py"
        cmd = [sys.executable, str(script_path), str(pdf_path), "--workers", str(max(1, workers))]
        if summary_only:
            cmd.append("--summary-only")
        else:
            start = max(1, start_page)
            end = end_page if end_page and end_page >= start else start + 19
            cmd.extend(["--start", str(start), "--end", str(end)])

        # Run extract_pdf_text.py as an async subprocess so ProcessPoolExecutor
        # runs in a real __main__ module (avoiding PicklingError on dynamic imports),
        # never blocks the Uvicorn event loop, and releases C heap memory on exit.
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_bytes, stderr_bytes = await proc.communicate()
        stdout = stdout_bytes.decode("utf-8", errors="replace")
        stderr = stderr_bytes.decode("utf-8", errors="replace")

        if proc.returncode != 0:
            return {
                "status": "error",
                "filename": filename,
                "returncode": proc.returncode,
                "message": stderr.strip() or stdout.strip() or "PDF extraction failed.",
            }

        if summary_only:
            return {
                "status": "ok",
                "filename": filename,
                "summary": stdout.strip(),
                "progress_log": stderr.strip(),
            }

        return {
            "status": "ok",
            "filename": filename,
            "requested_range": f"{start}-{end}",
            "markdown": stdout,
            "progress_log": stderr.strip(),
        }

    async def search_uploaded_pdf(
        filename: str,
        queries: str,
        tool_context: ToolContext,
    ) -> dict[str, Any]:
        """Fast full-PDF keyword locator returning exact 1-indexed PDF page numbers and snippets.

        Args:
          filename: Artifact name from list_uploaded_files, a `gs://bucket/path.pdf`
            URI, or a local `path` returned by fetch_drive_document.
          queries: Comma-separated keywords/terms derived from the Criteria Checklist
            (e.g. "拆遷補償,歷史建築,34條,共同負擔,選配").
        """
        try:
            pdf_path = await _find_uploaded_file_path(filename, tool_context)
        except Exception as e:
            return {"status": "error", "filename": filename, "message": str(e)}

        script_path = skill_dir / "scripts" / "extract_pdf_text.py"
        cmd = [sys.executable, str(script_path), str(pdf_path), "--search", queries]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout_bytes, stderr_bytes = await proc.communicate()
        stdout = stdout_bytes.decode("utf-8", errors="replace")
        stderr = stderr_bytes.decode("utf-8", errors="replace")

        if proc.returncode != 0:
            return {
                "status": "error",
                "filename": filename,
                "returncode": proc.returncode,
                "message": stderr.strip() or stdout.strip() or "PDF search failed.",
            }
        return {"status": "ok", "filename": filename, "matches": stdout.strip()}

    def _render_pages_to_pngs(
        pdf_path: Path, page_numbers: list[int]
    ) -> tuple[list[tuple[int, bytes]], dict[int, str]]:
        import pypdfium2 as pdfium

        rendered: list[tuple[int, bytes]] = []
        failed: dict[int, str] = {}
        with _PDFIUM_LOCK:
            with pdfium.PdfDocument(str(pdf_path)) as doc:
                total = len(doc)
                for p_num in page_numbers:
                    if not (1 <= p_num <= total):
                        failed[p_num] = f"out of range (1-{total})"
                        continue
                    page = None
                    try:
                        page = doc[p_num - 1]
                        bitmap = page.render(scale=_VISION_RENDER_SCALE)
                        pil_image = bitmap.to_pil()
                        buf = io.BytesIO()
                        pil_image.save(buf, format="PNG")
                        rendered.append((p_num, buf.getvalue()))
                    except Exception as exc:
                        failed[p_num] = str(exc)
                    finally:
                        if page is not None:
                            page.close()
        return rendered, failed

    def _call_vision_model(rendered_pages: list[tuple[int, bytes]], question: str) -> str:
        project = os.getenv("GOOGLE_CLOUD_PROJECT")
        location = os.getenv("MODEL_LOCATION", "global")
        model_name = os.getenv("MODEL", "gemini-helium")
        client = genai.Client(vertexai=True, project=project, location=location)
        parts: list[Any] = [
            types.Part.from_text(
                text=(
                    "You are performing a forensic visual audit of scanned/image PDF pages.\n"
                    f"Focus question: {question}\n\n"
                    "For each page below, output a `## Page N` heading and transcribe all legible "
                    "details faithfully: table rows/totals, engineering dimensions/thresholds, "
                    "official letter numbers/dates, stamps, signatures, and any handwritten notes "
                    "(such as disclaimers like 'for reference only'). If any region is blurred or "
                    "illegible, state that explicitly; never guess or fabricate values."
                )
            )
        ]
        for p_num, png_bytes in rendered_pages:
            parts.append(types.Part.from_text(text=f"--- Page {p_num} ---"))
            parts.append(types.Part.from_bytes(data=png_bytes, mime_type="image/png"))

        response = client.models.generate_content(
            model=model_name,
            contents=parts,
        )
        return (response.text or "").strip()

    async def inspect_pdf_page_image(
        filename: str,
        page_numbers: list[int],
        question: str,
        tool_context: ToolContext,
    ) -> dict[str, Any]:
        """Render scanned/image PDF pages to PNG and visually inspect them with multimodal Gemini.

        Use this whenever `extract_uploaded_pdf` flags key evidence pages (such as scanned
        official letters, fee quotes, or engineering drawings) as image-based/scanned so you
        can verify their actual content instead of leaving them unread.

        Args:
          filename: Artifact name from list_uploaded_files, a `gs://bucket/path.pdf`
            URI, or a local `path` returned by fetch_drive_document.
          page_numbers: 1-indexed PDF page numbers to inspect (max 6 pages per call).
          question: Specific compliance details, figures, dates, or notes to check.
        """
        if not page_numbers:
            return {"status": "error", "filename": filename, "message": "page_numbers must not be empty."}
        unique_pages = sorted({int(p) for p in page_numbers if int(p) >= 1})[:_MAX_VISION_PAGES_PER_CALL]
        if not unique_pages:
            return {"status": "error", "filename": filename, "message": "No valid 1-indexed page numbers provided."}
        try:
            pdf_path = await _find_uploaded_file_path(filename, tool_context)
            rendered, failed_pages = await asyncio.to_thread(
                _render_pages_to_pngs, pdf_path, unique_pages
            )
            if not rendered:
                return {
                    "status": "error",
                    "filename": filename,
                    "message": f"Failed to render requested pages {unique_pages}: {failed_pages}",
                }
            findings = await asyncio.to_thread(_call_vision_model, rendered, question)
            result: dict[str, Any] = {
                "status": "ok",
                "filename": filename,
                "inspected_pages": [p for p, _ in rendered],
                "visual_findings": findings,
            }
            if failed_pages:
                result["failed_pages"] = failed_pages
            return result
        except Exception as e:
            return {"status": "error", "filename": filename, "message": str(e)}

    return list_uploaded_files, extract_uploaded_pdf, search_uploaded_pdf, inspect_pdf_page_image


def _build_drive_oauth_config():
    from fastapi.openapi.models import OAuth2, OAuthFlowAuthorizationCode, OAuthFlows
    from google.adk.auth import AuthConfig, AuthCredential, AuthCredentialTypes
    from google.adk.auth.auth_credential import OAuth2Auth

    auth_scheme = OAuth2(
        flows=OAuthFlows(
            authorizationCode=OAuthFlowAuthorizationCode(
                authorizationUrl="https://accounts.google.com/o/oauth2/v2/auth",
                tokenUrl="https://oauth2.googleapis.com/token",
                scopes={_DRIVE_SCOPE: "Read-only access to Google Drive"},
            )
        )
    )
    raw_credential = AuthCredential(
        auth_type=AuthCredentialTypes.OAUTH2,
        oauth2=OAuth2Auth(
            client_id=os.environ["GOOGLE_OAUTH_CLIENT_ID"],
            client_secret=os.environ["GOOGLE_OAUTH_CLIENT_SECRET"],
        ),
    )
    return AuthConfig(auth_scheme=auth_scheme, raw_auth_credential=raw_credential)


def make_drive_tool(skill_dir: Path):
    """Create a Drive fetch tool reusing skills/document-validator/scripts/fetch_drive_file.py."""

    def fetch_drive_document(url_or_id: str, tool_context: ToolContext) -> dict[str, Any]:
        """Fetch a Google Drive file (or list a Drive folder) by URL or file ID.

        Use this for any Google Drive link—especially large PDFs (> 24 MiB) that
        exceed Vertex AI Agent Engine's inline chat upload limit. For PDFs and
        Google Docs/Sheets/Slides (exported as PDF), returns a cached local `path`
        that you can pass directly to `extract_uploaded_pdf(filename=path, ...)`.
        For plain-text/Markdown files, returns `content` directly. For folders,
        returns the list of child files.
        """
        fdf = _load_drive_fetcher(skill_dir)
        use_oauth = bool(
            os.getenv("GOOGLE_OAUTH_CLIENT_ID") and os.getenv("GOOGLE_OAUTH_CLIENT_SECRET")
        )
        if use_oauth:
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build

            auth_config = _build_drive_oauth_config()
            auth_response = tool_context.get_auth_response(auth_config)
            if (
                auth_response is None
                or not auth_response.oauth2
                or not auth_response.oauth2.access_token
            ):
                tool_context.request_credential(auth_config)
                return {
                    "status": "pending_auth",
                    "message": (
                        "Waiting for the user to sign in and grant read-only Google Drive "
                        "access. Ask the user to complete the sign-in prompt, then retry."
                    ),
                }
            creds = Credentials(token=auth_response.oauth2.access_token)
            service = build("drive", "v3", credentials=creds, cache_discovery=False)
        else:
            service = fdf.get_drive_service()

        try:
            file_id = fdf.extract_id(url_or_id)
            meta = fdf.get_metadata(service, file_id)
        except Exception as e:
            return {
                "status": "error",
                "message": (
                    f"Could not access Drive item '{url_or_id}': {e}. "
                    "Ensure the file is shared with the deployed Agent Engine service "
                    "account (or configure per-user OAuth), or pass a gs:// GCS URI."
                ),
            }

        mime_type = meta["mimeType"]
        if mime_type == "application/vnd.google-apps.folder":
            return {
                "status": "folder",
                "name": meta["name"],
                "files": fdf.list_folder(service, file_id),
            }

        if fdf.is_text_mime(mime_type):
            return {
                "status": "ok",
                "name": meta["name"],
                "mimeType": mime_type,
                "content": fdf.download_text_content(service, file_id),
            }

        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        out_path = _CACHE_DIR / f"drive_{file_id}.pdf"
        if not out_path.is_file():
            fd, tmp_name = tempfile.mkstemp(
                dir=_CACHE_DIR, prefix=f".drive_{file_id}_", suffix=".tmp"
            )
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                fdf.download_file(service, file_id, mime_type, str(tmp_path))
                os.replace(tmp_path, out_path)
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
        return {
            "status": "ok",
            "name": meta["name"],
            "mimeType": "application/pdf"
            if mime_type.startswith(fdf.GOOGLE_NATIVE_MIME_PREFIX)
            else mime_type,
            "path": str(out_path),
        }

    return fetch_drive_document


_BRIDGE_INSTRUCTION = """You are the Document Validator agent.

Always load the `document-validator` skill first via your skill tools, and load
its bundled references (`references/scoring-and-guidelines.md` for Phase 2 and
`references/report-template.md` for Phase 3) before scoring and reporting.

How to read documents in this Vertex AI Agent Engine environment:
1. Chat attachments (< 24 MiB total): Call `list_uploaded_files` to inspect
   available attachments, then pass each filename to `extract_uploaded_pdf` or
   `search_uploaded_pdf`.
2. Google Cloud Storage (`gs://bucket/path.pdf`): Pass the `gs://...` URI
   directly as `filename` (supports large PDFs > 24 MiB).
3. Google Drive links or file/folder IDs: Call `fetch_drive_document(url_or_id)`
   first (supports large PDFs > 24 MiB). For PDFs and Google Docs/Sheets/Slides,
   pass the returned `path` to `extract_uploaded_pdf` or `search_uploaded_pdf`.
4. Dual-tier PDF reading:
   - Phase 0: Call `extract_uploaded_pdf(filename, summary_only=True)` (fast
     full-PDF scan) and read the first ~20 pages for TOC/criteria.
   - Phase 2: For short PDFs (<= 40 pages), extract all pages directly. For long
     PDFs (> 40 pages), first call `search_uploaded_pdf(filename, queries=...)`
     with a batched comma-separated list of key terms from the Criteria Checklist
     to locate every hit page across the entire document, then extract the union
     of TOC-referenced chapters and search-hit pages in 20-40 page chunks with
     `extract_uploaded_pdf(filename, start_page=..., end_page=...)`.
   - Scanned / image-based appendices: When key evidence pages (such as scanned
     official letters, fee quotes, or engineering drawings) are flagged as
     scanned/image-based, call `inspect_pdf_page_image(filename, page_numbers=[...], question=...)`
     (up to 6 pages per call) to visually verify their contents, totals, dates,
     and handwritten notes before deciding whether Manual Review is still needed.
5. Follow every rule in `document-validator` strictly, including the mandatory
   Phase 1 Criteria Checklist confirmation checkpoint before Phase 2 scoring,
   and render all outputs in clean standard Markdown (never wrap prose or
   summaries in fenced code blocks).
"""


def _build_instruction(_ctx: Any) -> str:
    today = datetime.now(timezone.utc).date().isoformat()
    return f"Current date (UTC): {today}\n\n{_BRIDGE_INSTRUCTION}"


def build_agent(skill_dir: Path | None = None) -> LlmAgent:
    resolved_skill_dir = skill_dir or resolve_skill_dir()
    skill = load_skill_from_dir(resolved_skill_dir)
    (
        list_uploaded_files,
        extract_uploaded_pdf,
        search_uploaded_pdf,
        inspect_pdf_page_image,
    ) = make_pdf_tools(resolved_skill_dir)
    fetch_drive_document = make_drive_tool(resolved_skill_dir)

    return LlmAgent(
        name="document_validator",
        model=Gemini(
            model=os.getenv("MODEL", "gemini-helium"),
            retry_options=types.HttpRetryOptions(
                attempts=5,
                initial_delay=1,
                max_delay=30,
                exp_base=2,
                jitter=1,
                http_status_codes=[429, 500, 502, 503, 504],
            ),
        ),
        generate_content_config=types.GenerateContentConfig(
            thinking_config=types.ThinkingConfig(
                thinking_level=getattr(
                    types.ThinkingLevel,
                    os.getenv("THINKING_LEVEL", "MEDIUM").upper(),
                    types.ThinkingLevel.MEDIUM,
                ),
            ),
        ),
        instruction=_build_instruction,
        tools=[
            SkillToolset(skills=[skill]),
            list_uploaded_files,
            fetch_drive_document,
            search_uploaded_pdf,
            extract_uploaded_pdf,
            inspect_pdf_page_image,
        ],
    )


root_agent = build_agent()
app = App(
    name="document_validator",
    root_agent=root_agent,
    plugins=[SaveFilesAsArtifactsPlugin()],
)
