"""Preflight check for Project Eclipse release-1.1.3 iOS export, CI access, and content integrity."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import sys

import Config


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_preflight(verify_tar_hashes: bool = False) -> dict:
    Config.ensure_dirs()
    report = {
        "projectDir": str(Config.PROJECT_DIR),
        "branch": Config.git_branch(),
        "commit": Config.git_head(),
        "readyForUnityExport": False,
        "blockers": [],
        "warnings": [],
    }

    # 1. Unity Editor + iOS Build Support
    editor = Config.find_unity_editor(require_ios_module=True)
    report["unityEditor"] = str(editor) if editor else None
    if editor is None:
        any_editor = Config.find_unity_editor(require_ios_module=False)
        if any_editor:
            report["blockers"].append(f"Unity Editor found at {any_editor} but PlaybackEngines\\iOSSupport is missing.")
        else:
            report["blockers"].append(
                "Unity 6000.6.6f1 (x86_64) + iOS Build Support is not installed yet "
                "(install via Unity Hub or elevated F:\\ToolchainCache installers)."
            )

    # 2. Native iOS bridges & Editor scripts
    required_project_files = [
        "Assets/EclipseNative/iOS/EclipseDocumentPicker.mm",
        "Assets/EclipseNative/iOS/EclipseDocumentPicker.mm.meta",
        "Assets/EclipseNative/iOS/EclipseWebAuth.mm",
        "Assets/EclipseNative/iOS/EclipseWebAuth.mm.meta",
        "Assets/Editor/EclipseIosBuild.cs",
        "Assets/Editor/EclipseIosBuild.cs.meta",
        "Assets/Editor/EclipseIosPostprocess.cs",
        "Assets/Editor/EclipseIosPostprocess.cs.meta",
    ]
    missing_native = [rel for rel in required_project_files if not (Config.PROJECT_DIR / rel).is_file()]
    report["nativeBridgeFilesOk"] = len(missing_native) == 0
    if missing_native:
        report["blockers"].append("Missing iOS bridge/editor files: " + ", ".join(missing_native))

    # 3. Packaged art bundles from Assets/Resources/SF2Content/Art/catalog.json
    catalog = Config.read_art_catalog()
    bundles = [b for b in catalog.get("bundles", []) if b.get("file")]
    art_root = Config.PROJECT_DIR / "Assets" / "StreamingAssets" / "SF2Content" / "ArtBundles"
    art_ok = 0
    art_lfs_pointers = []
    art_missing = []
    art_hash_mismatch = []
    for bundle in bundles:
        target = art_root / bundle["file"]
        if not target.is_file():
            art_missing.append(bundle["file"])
            continue
        size = target.stat().st_size
        if size < 1024 and b"git-lfs.github.com/spec/v1" in target.read_bytes():
            art_lfs_pointers.append(bundle["file"])
            continue
        if size != bundle["size"]:
            art_hash_mismatch.append(f"{bundle['file']} (size {size} != {bundle['size']})")
            continue
        if verify_tar_hashes and sha256_file(target) != bundle["sha256"]:
            art_hash_mismatch.append(f"{bundle['file']} (sha256 mismatch)")
            continue
        art_ok += 1

    report["artBundles"] = {
        "catalogVersion": catalog.get("version"),
        "expected": len(bundles),
        "verified": art_ok,
        "lfsPointers": art_lfs_pointers,
        "missing": art_missing,
        "mismatched": art_hash_mismatch,
        "localWinZipAvailable": Config.LOCAL_WIN_ZIP_SOURCE.is_file(),
    }
    if art_lfs_pointers or art_missing or art_hash_mismatch:
        report["blockers"].append(
            f"ArtBundles incomplete ({art_ok}/{len(bundles)} ready; {len(art_lfs_pointers)} LFS pointers). "
            "Run MaterializeReleaseContent.py to restore all 13 .tar bundles from F:\\Eclipse-1.0.0-windows-x64.zip."
        )

    # 4. Bundled mods required by BundledModsBuildProcessor
    bundled_list = Config.PROJECT_DIR / "BuildScripts" / "bundled-mods.txt"
    missing_mods = []
    if bundled_list.is_file():
        for raw in bundled_list.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or line.startswith("exclude "):
                continue
            mod_dir = (Config.PROJECT_DIR / line).resolve()
            if not (mod_dir / "mod.toml").is_file():
                missing_mods.append(line)
    report["missingBundledMods"] = missing_mods
    if missing_mods:
        report["blockers"].append(
            "Bundled mods missing mod.toml (needed by BundledModsBuildProcessor): " + ", ".join(missing_mods)
        )

    # 5. GitHub CLI & private iOS build repository
    try:
        gh = Config.find_gh()
        repo_info = json.loads(subprocess.check_output([str(gh), "api", "repos/" + Config.CI_REPO], text=True))
        report["ciRepo"] = {
            "repo": Config.CI_REPO,
            "private": bool(repo_info.get("private")),
            "defaultBranch": repo_info.get("default_branch"),
        }
        if not repo_info.get("private"):
            report["blockers"].append(f"CI repo {Config.CI_REPO} is NOT private! Refusing to upload inputs.")
    except Exception as exc:
        report["ciRepo"] = {"repo": Config.CI_REPO, "error": str(exc)}
        report["blockers"].append(f"GitHub CLI check for {Config.CI_REPO} failed: {exc}")

    # 6. Disk space (NTFS C: for Unity Library/Xcode export, exFAT F: for large IPA/chunks)
    c_free_gib = round(shutil.disk_usage(Config.PIPELINE_DIR).free / (1024**3), 2)
    f_free_gib = round(shutil.disk_usage("F:/").free / (1024**3), 2) if Path("F:/").exists() else 0.0
    report["diskFreeGiB"] = {"C": c_free_gib, "F": f_free_gib}
    if c_free_gib < 10.0:
        report["blockers"].append(f"C: free space ({c_free_gib} GiB) below 10 GiB safety floor.")
    if f_free_gib < 10.0:
        report["blockers"].append(f"F: free space ({f_free_gib} GiB) below 10 GiB safety floor.")

    report["readyForUnityExport"] = len(report["blockers"]) == 0
    (Config.EVIDENCE_DIR / "preflight-check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description="Preflight checks for Project Eclipse 1.1.3 iOS build")
    parser.add_argument("--verify-hashes", action="store_true", help="Compute full SHA-256 on all .tar art bundles")
    args = parser.parse_args()
    report = check_preflight(verify_tar_hashes=args.verify_hashes)
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["readyForUnityExport"] else 1)


if __name__ == "__main__":
    main()
