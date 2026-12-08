"""Shared paths, constants, and editor/tool discovery for the Project Eclipse 1.1.3 iOS pipeline."""
from pathlib import Path
import json
import os
import shutil
import subprocess

PIPELINE_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = PIPELINE_DIR.parent
PROJECT_DIR = WORKSPACE_ROOT / "ProjectEclipse"
EVIDENCE_DIR = PIPELINE_DIR / "Evidence"
BUILDS_DIR = PIPELINE_DIR / "Builds"  # NTFS on C: keeps loose Xcode files off exFAT F:
TEMP_DIR = PIPELINE_DIR / "Temp"

# Large monolithic artifacts (16 MiB chunks, compiled archives, final IPA) live on F:
# avoiding exFAT 128 KiB cluster bloat on loose small files.
F_ARTIFACTS_ROOT = Path("F:/Eclipse-iOS-1.2.2")
FINAL_IPA_PATH = Path("F:/ProjectEclipse-1.2.2-iOS.ipa")
LOCAL_WIN_ZIP_SOURCE = Path("F:/Eclipse-1.0.0-windows-x64.zip")

CI_REPO = "BugTracker-BH/project-eclipse-ios-build"
CI_WORKFLOW = "ios-native.yml"
RELEASE_VERSION = "1.2.2"
BUNDLE_IDENTIFIER = "com.projecteclipse.game"
MINIMUM_IOS = "16.0"
AUTH_URL_SCHEME = "eclipse"

EDITOR_CANDIDATES = [
    Path(r"C:\Users\Kinan\.gemini\antigravity\scratch\EclipseToolchains\Unity6\Editor\Unity.exe"),
    Path(r"C:\Users\Kinan\.gemini\antigravity\scratch\EclipseToolchains\Unity6\6000.6.6f1\Editor\Unity.exe"),
    Path(r"C:\Program Files\Unity\Hub\Editor\6000.6.6f1\Editor\Unity.exe"),
    Path(r"C:\Program Files\Unity\Hub\Editor\6000.6.0f1\Editor\Unity.exe"),
]


def ensure_dirs():
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    BUILDS_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)


def find_gh() -> Path:
    candidates = [
        Path(r"C:\Program Files\GitHub CLI\gh.exe"),
        Path(shutil.which("gh") or ""),
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate
    raise FileNotFoundError("GitHub CLI (gh.exe) not found.")


def find_unity_editor(require_ios_module: bool = True) -> Path | None:
    env_override = os.environ.get("ECLIPSE_UNITY_EDITOR")
    candidates = ([Path(env_override)] if env_override else []) + EDITOR_CANDIDATES
    for editor in candidates:
        if not editor.is_file():
            continue
        if not require_ios_module:
            return editor
        ios_support = editor.parent / "Data" / "PlaybackEngines" / "iOSSupport"
        if ios_support.is_dir():
            return editor
    return None


def git_head(repo: Path = PROJECT_DIR) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()


def git_branch(repo: Path = PROJECT_DIR) -> str:
    return subprocess.check_output(["git", "-C", str(repo), "branch", "--show-current"], text=True).strip()


def read_art_catalog(project_dir: Path = PROJECT_DIR) -> dict:
    catalog_path = project_dir / "Assets" / "Resources" / "SF2Content" / "Art" / "catalog.json"
    return json.loads(catalog_path.read_text(encoding="utf-8"))
