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
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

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


def _download_gcs_uri(gcs_uri: str, dest: Path) -> Path:
    from google.cloud import storage

    without_scheme = gcs_uri[len("gs://") :]
    bucket_name, _, blob_name = without_scheme.partition("/")
    client = storage.Client()
    client.bucket(bucket_name).blob(blob_name).download_to_filename(str(dest))
    return dest


def _materialize_part(part: Any, key: str) -> Path | None:
    """Persist an ADK Part (inline bytes or GCS file_uri) to a cached local PDF."""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    dest = _CACHE_DIR / f"{digest}.pdf"

    inline_data = getattr(part, "inline_data", None)
    if inline_data is not None and getattr(inline_data, "data", None):
        dest.write_bytes(inline_data.data)
        return dest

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

    return list_uploaded_files, extract_uploaded_pdf, search_uploaded_pdf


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
            fdf.download_file(service, file_id, mime_type, str(out_path))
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
    list_uploaded_files, extract_uploaded_pdf, search_uploaded_pdf = make_pdf_tools(
        resolved_skill_dir
    )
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
        ],
    )


root_agent = build_agent()
app = App(
    name="document_validator",
    root_agent=root_agent,
    plugins=[SaveFilesAsArtifactsPlugin()],
)
