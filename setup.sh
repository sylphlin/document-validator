#!/usr/bin/env bash
# ==============================================================================
# Local Setup for Document Validator (Antigravity / Local CLI Plugin)
#
# Installs local Python dependencies needed by skills/document-validator/scripts:
#   - pdfplumber & pypdfium2 (PDF and CAD drawing extraction)
#   - Optional Google Drive API client (for fetch_drive_file.py fallback when no
#     built-in Drive connector is available)
#
# Note: Gemini Enterprise (Gemini Agent) users do NOT need this script. Upload
# the packaged Skill zip directly in Gemini Enterprise (Customize > Skills).
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WITH_DRIVE=true

usage() {
    cat <<EOF
Usage: ./setup.sh [OPTIONS]

Install local Python dependencies for running Document Validator as an
Antigravity / local CLI Agent Plugin.

Options:
  --no-drive    Skip optional Google Drive API dependencies
  -h, --help    Show this help message and exit
EOF
    exit 0
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-drive)
            WITH_DRIVE=false
            shift
            ;;
        -h|--help)
            usage
            ;;
        *)
            echo "[!] Unknown option: $1"
            usage
            ;;
    esac
done

cd "$SCRIPT_DIR"

if [ ! -d ".venv" ]; then
    echo "[*] Creating virtual environment in .venv..."
    python3 -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate

EXTRAS="dev"
if [ "$WITH_DRIVE" = true ]; then
    EXTRAS="drive,dev"
fi

echo "[*] Installing Python dependencies (.[${EXTRAS}])..."
pip install --upgrade pip >/dev/null
pip install -e ".[${EXTRAS}]"

if [ "$WITH_DRIVE" = true ]; then
    echo ""
    echo "[*] Optional Google Drive ADC check:"
    if command -v gcloud &>/dev/null; then
        if gcloud auth application-default print-access-token &>/dev/null; then
            echo "[OK] Application Default Credentials detected."
        else
            echo "[!] ADC not configured. If you need fetch_drive_file.py, run:"
            echo "    gcloud auth application-default login --scopes=\"https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/drive.readonly\""
        fi
    else
        echo "[i] gcloud CLI not found; skip ADC check unless using fetch_drive_file.py."
    fi
fi

echo ""
echo "[OK] Local setup complete."
echo "     To build the Gemini Enterprise upload package, run:"
echo "     .venv/bin/python scripts/build_ge_skill_zip.py"
