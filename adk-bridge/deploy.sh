#!/usr/bin/env bash
# ==============================================================================
# Deploy Document Validator ADK 2.x Bridge to Vertex AI Agent Engine
# (For Classic Gemini Enterprise / GCP Project deployments)
#
# Dynamically stages adk-bridge/agent/ + skills/document-validator/ at deploy
# time so Git maintains a single SSOT with zero mirrored skill folders.
#
# Usage:
#   ./adk-bridge/deploy.sh --project <PROJECT_ID> --region us-central1 \
#       --staging-bucket gs://<STAGING_BUCKET> [--ge <GE_APP_ID>] [--dry-run]
# ==============================================================================
set -euo pipefail

BRIDGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${BRIDGE_DIR}/.." && pwd)"
CANONICAL_SKILL_DIR="${REPO_ROOT}/skills/document-validator"

if [ -f "${REPO_ROOT}/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    source "${REPO_ROOT}/.env"
    set +a
fi

PROJECT_ID="${GOOGLE_CLOUD_PROJECT:-}"
REGION="${GOOGLE_CLOUD_LOCATION:-us-central1}"
[ "${REGION}" = "global" ] && REGION="us-central1"
STAGING_BUCKET="${STAGING_BUCKET:-}"
AGENT_ENGINE_ID="${AGENT_ENGINE_ID:-}"
GE_APP="${GEMINI_ENTERPRISE_APP_ID:-}"
GE_LOCATION="${GEMINI_ENTERPRISE_LOCATION:-global}"
AGENT_NAME="document_validator"
AGENT_CPU="${AGENT_CPU:-4}"
AGENT_MEMORY="${AGENT_MEMORY:-16Gi}"
MODEL="${MODEL:-gemini-helium}"
MODEL_LOCATION="${MODEL_LOCATION:-global}"
THINKING_LEVEL="${THINKING_LEVEL:-MEDIUM}"
SKIP_GE=false
DRY_RUN=false

usage() {
    cat <<EOF
Usage: ./adk-bridge/deploy.sh [OPTIONS]

Deploy the thin ADK 2.x bridge (reusing skills/document-validator/ SSOT) to
Vertex AI Agent Engine and optionally register it with Classic Gemini Enterprise.

Options:
  -p, --project PROJECT_ID       GCP Project ID (default: active gcloud project)
  -r, --region REGION            Agent Engine region (default: us-central1)
  -b, --staging-bucket BUCKET    GCS staging/artifact bucket (default: gs://document-validator-staging-<PROJECT_ID>)
  -e, --engine-id ENGINE_ID      Existing Agent Engine ID to update in place
      --ge APP_ID                Classic Gemini Enterprise App ID / resource path
      --skip-ge                  Skip Gemini Enterprise registration step
  -n, --dry-run                  Preview staging & deploy commands without executing
  -h, --help                     Show this help message
EOF
    exit 0
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        -p|--project) PROJECT_ID="$2"; shift 2 ;;
        -r|--region) REGION="$2"; shift 2 ;;
        -b|--staging-bucket) STAGING_BUCKET="$2"; shift 2 ;;
        -e|--engine-id) AGENT_ENGINE_ID="$2"; shift 2 ;;
        --ge) GE_APP="$2"; shift 2 ;;
        --skip-ge) SKIP_GE=true; shift ;;
        -n|--dry-run) DRY_RUN=true; shift ;;
        -h|--help) usage ;;
        *) echo "[!] Unknown argument: $1"; usage ;;
    esac
done

if [ -z "${PROJECT_ID}" ]; then
    PROJECT_ID="$(gcloud config get-value project 2>/dev/null || true)"
fi
if [ -z "${PROJECT_ID}" ]; then
    echo "[!] Error: --project (or GOOGLE_CLOUD_PROJECT / gcloud default project) is required."
    exit 1
fi

if [ -z "${STAGING_BUCKET}" ]; then
    STAGING_BUCKET="gs://document-validator-staging-${PROJECT_ID}"
elif [[ "${STAGING_BUCKET}" != gs://* ]]; then
    STAGING_BUCKET="gs://${STAGING_BUCKET}"
fi

ENGINE_ID_ARGS=()
if [ -n "${AGENT_ENGINE_ID}" ]; then
    ENGINE_ID_ARGS=(--agent_engine_id="${AGENT_ENGINE_ID}")
fi

echo "=================================================================="
echo "Document Validator ADK 2.x Bridge Deployment (Classic GE)"
echo "  Project:        ${PROJECT_ID}"
echo "  Region:         ${REGION}"
echo "  Staging Bucket: ${STAGING_BUCKET}"
echo "  Skill SSOT:     ${CANONICAL_SKILL_DIR}"
echo "  Resources:      cpu=${AGENT_CPU}, memory=${AGENT_MEMORY}"
echo "  Model:          ${MODEL} (location=${MODEL_LOCATION}, thinking=${THINKING_LEVEL})"
echo "=================================================================="

if [ "${DRY_RUN}" = true ]; then
    echo "[Dry-Run] Would stage adk-bridge/agent/ + skills/document-validator/ (SKILL.md, references/, scripts/extract_pdf_text.py, scripts/fetch_drive_file.py)"
    echo "[Dry-Run] Would run: adk deploy agent_engine --project=${PROJECT_ID} --region=${REGION} --display_name=${AGENT_NAME} --artifact_service_uri=${STAGING_BUCKET} ${ENGINE_ID_ARGS[*]}"
    if [ "${SKIP_GE}" = false ] && [ -n "${GE_APP}" ]; then
        echo "[Dry-Run] Would register with Classic Gemini Enterprise app: ${GE_APP}"
    fi
    exit 0
fi

# Ensure staging bucket exists and Agent Engine default service agent can read/write artifacts
if ! gcloud storage buckets describe "${STAGING_BUCKET}" --project="${PROJECT_ID}" &>/dev/null; then
    echo "[*] Creating staging/artifact bucket ${STAGING_BUCKET}..."
    gcloud storage buckets create "${STAGING_BUCKET}" \
        --project="${PROJECT_ID}" \
        --location="${REGION}" \
        --uniform-bucket-level-access \
        --public-access-prevention \
        --quiet
fi
PROJECT_NUMBER_FOR_IAM="$(gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)" 2>/dev/null || true)"
if [ -n "${PROJECT_NUMBER_FOR_IAM}" ]; then
    gcloud storage buckets add-iam-policy-binding "${STAGING_BUCKET}" \
        --member="serviceAccount:service-${PROJECT_NUMBER_FOR_IAM}@gcp-sa-aiplatform-re.iam.gserviceaccount.com" \
        --role="roles/storage.objectUser" \
        --quiet >/dev/null 2>&1 || true
fi

# Stage thin ADK agent + canonical skill SSOT (excluding local-only fetch_drive_file.py)
# AgentLoader requires <staging_parent>/<app_name>/agent.py (matching App.name),
# and ADK load_skill_from_dir() requires the skill folder name to match frontmatter name
# (skills/document-validator/).
STAGING_PARENT="$(mktemp -d /tmp/docval_adk_deploy_XXXXXX)"
STAGING_DIR="${STAGING_PARENT}/${AGENT_NAME}"
STAGED_SKILL_DIR="${STAGING_DIR}/skills/document-validator"
DEPLOY_LOG="$(mktemp)"
trap 'rm -rf "${STAGING_PARENT}" "${DEPLOY_LOG}"' EXIT

mkdir -p "${STAGED_SKILL_DIR}/scripts"
cp "${BRIDGE_DIR}/agent/__init__.py" "${BRIDGE_DIR}/agent/agent.py" "${STAGING_DIR}/"
cp "${CANONICAL_SKILL_DIR}/SKILL.md" "${STAGED_SKILL_DIR}/"
if [ -d "${CANONICAL_SKILL_DIR}/references" ]; then
    cp -r "${CANONICAL_SKILL_DIR}/references" "${STAGED_SKILL_DIR}/references"
fi
cp "${CANONICAL_SKILL_DIR}/scripts/extract_pdf_text.py" "${STAGED_SKILL_DIR}/scripts/"
cp "${CANONICAL_SKILL_DIR}/scripts/fetch_drive_file.py" "${STAGED_SKILL_DIR}/scripts/"
cp "${BRIDGE_DIR}/requirements.txt" "${STAGING_DIR}/requirements.txt"

cat > "${STAGING_DIR}/.env" <<EOF
GOOGLE_CLOUD_PROJECT=${PROJECT_ID}
GOOGLE_CLOUD_LOCATION=${REGION}
MODEL=${MODEL}
MODEL_LOCATION=${MODEL_LOCATION}
THINKING_LEVEL=${THINKING_LEVEL}
EOF
if [ -n "${GOOGLE_OAUTH_CLIENT_ID:-}" ] && [ -n "${GOOGLE_OAUTH_CLIENT_SECRET:-}" ]; then
    cat >> "${STAGING_DIR}/.env" <<EOF
GOOGLE_OAUTH_CLIENT_ID=${GOOGLE_OAUTH_CLIENT_ID}
GOOGLE_OAUTH_CLIENT_SECRET=${GOOGLE_OAUTH_CLIENT_SECRET}
EOF
fi

cat > "${STAGING_DIR}/.agent_engine_config.json" <<EOF
{
  "resource_limits": {
    "cpu": "${AGENT_CPU}",
    "memory": "${AGENT_MEMORY}"
  }
}
EOF

ADK_BIN="${REPO_ROOT}/.venv/bin/adk"
if [ ! -x "${ADK_BIN}" ]; then
    ADK_BIN="$(command -v adk || true)"
fi
if [ -z "${ADK_BIN}" ]; then
    echo "[!] Error: 'adk' CLI not found. Install ADK dependencies first:"
    echo "    pip install -e '.[adk]'   (or: uv sync --extra adk)"
    exit 1
fi

echo "[*] Deploying to Vertex AI Agent Engine..."
"${ADK_BIN}" deploy agent_engine \
    --project="${PROJECT_ID}" \
    --region="${REGION}" \
    --display_name="${AGENT_NAME}" \
    --artifact_service_uri="${STAGING_BUCKET}" \
    "${ENGINE_ID_ARGS[@]}" \
    "${STAGING_DIR}" 2>&1 | tee "${DEPLOY_LOG}"

REASONING_ENGINE_ID="$(grep -oE 'projects/[^/]+/locations/[a-z0-9-]+/reasoningEngines/[0-9]+' "${DEPLOY_LOG}" | tail -1 || true)"

echo ""
echo "[OK] Vertex AI Agent Engine deployment finished."
echo "     Reasoning Engine ID: ${REASONING_ENGINE_ID:-<check output above>}"

if [ "${SKIP_GE}" = false ] && [ -n "${GE_APP}" ] && [ -n "${REASONING_ENGINE_ID}" ]; then
    if command -v agents-cli &>/dev/null; then
        PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format="value(projectNumber)" 2>/dev/null || true)"
        if [[ "${GE_APP}" != projects/* ]] && [ -n "${PROJECT_NUMBER}" ]; then
            GE_APP="projects/${PROJECT_NUMBER}/locations/${GE_LOCATION}/collections/default_collection/engines/${GE_APP}"
        fi
        echo "[*] Registering ADK agent with Classic Gemini Enterprise (${GE_APP})..."
        agents-cli publish gemini-enterprise \
            --gemini-enterprise-app-id "${GE_APP}" \
            --registration-type adk \
            --agent-runtime-id "${REASONING_ENGINE_ID}" \
            --project-id "${PROJECT_ID}" \
            --display-name "Document Validator" \
            --description "Systematic document compliance and audit agent with confidence-scored gap analysis." \
            --tool-description "Validates pending PDF documents against criteria documents and produces structured compliance audit reports."
    else
        echo "[i] 'agents-cli' not installed; register ${REASONING_ENGINE_ID} manually in Gemini Enterprise console."
    fi
fi
