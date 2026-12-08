"""Run official Unity 6000.6.6f1 batchmode iOS Xcode export for Project Eclipse release-1.1.3."""
from pathlib import Path
import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys

import Config
import PreflightCheck


def run_export(version: str = Config.RELEASE_VERSION, suffix: str = "001", il2cpp_release: bool = False) -> dict:
    Config.ensure_dirs()
    preflight = PreflightCheck.check_preflight(verify_tar_hashes=False)
    if not preflight["readyForUnityExport"]:
        raise RuntimeError("Preflight failed:\n- " + "\n- ".join(preflight["blockers"]))

    editor = Path(preflight["unityEditor"])
    commit = preflight["commit"]
    short_sha = commit[:8]
    output = Config.BUILDS_DIR / f"Xcode-{version}-{short_sha}-{suffix}"
    if output.exists():
        raise FileExistsError(f"Xcode output already exists (use a new --suffix): {output}")

    log_path = Config.EVIDENCE_DIR / f"unity-ios-export-{version}-{short_sha}-{suffix}.log"
    temp_dir = Config.TEMP_DIR / "unity-temp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("ECLIPSE_")}
    env.update(
        ECLIPSE_IOS_OUTPUT=str(output),
        ECLIPSE_BUILD_VERSION=version,
        ECLIPSE_IL2CPP_JOBS=os.environ.get("ECLIPSE_IL2CPP_JOBS", "1"),
        BEE_BUILD_THREADS="1",
        TEMP=str(temp_dir),
        TMP=str(temp_dir),
    )
    if il2cpp_release:
        env["ECLIPSE_IL2CPP_RELEASE"] = "1"

    command = [
        str(editor),
        "-batchmode",
        "-nographics",
        "-quit",
        "-job-worker-count",
        "2",
        "-projectPath",
        str(Config.PROJECT_DIR),
        "-buildTarget",
        "iOS",
        "-executeMethod",
        "EclipseIosBuild.Export",
        "-logFile",
        str(log_path),
    ]

    receipt = {
        "startedUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "command": command,
        "sourceCommit": commit,
        "sourceBranch": preflight["branch"],
        "releaseVersion": version,
        "editor": editor.parent.parent.name,
        "editorPath": str(editor),
        "xcodeOutput": str(output),
        "logFile": str(log_path),
        "compiledIpa": False,
        "deviceTested": False,
    }
    receipt_path = Config.EVIDENCE_DIR / "ios-export.json"
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")

    print(f"Exporting Unity iOS Xcode project ({version} @ {short_sha}) -> {output}", flush=True)
    print(f"Log: {log_path}", flush=True)
    result = subprocess.run(command, cwd=Config.PROJECT_DIR, env=env)
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    log_succeeded = "Build Finished, Result: Success." in log_text and "[EclipseIOS] Succeeded:" in log_text
    exported = (result.returncode == 0 or log_succeeded) and (output / "Unity-iPhone.xcodeproj" / "project.pbxproj").is_file()

    receipt.update(
        exitCode=result.returncode,
        endedUtc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        exported=exported,
    )
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(json.dumps(receipt, indent=2), flush=True)
    if not exported:
        raise RuntimeError(f"Unity iOS export failed (exit={result.returncode}). Inspect {log_path}")
    return receipt


def main():
    parser = argparse.ArgumentParser(description="Export Unity 6 iOS Xcode project for Project Eclipse")
    parser.add_argument("--version", default=Config.RELEASE_VERSION, help="Release version stamp (e.g. 1.1.3)")
    parser.add_argument("--suffix", default="001", help="Unique build suffix (e.g. 001, 002)")
    parser.add_argument("--il2cpp-release", action="store_true", help="Use IL2CPP Release instead of Master")
    args = parser.parse_args()
    try:
        run_export(version=args.version, suffix=args.suffix, il2cpp_release=args.il2cpp_release)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
