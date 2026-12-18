"""Dispatch macOS arm64 Xcode archive workflow on private BugTracker-BH/project-eclipse-ios-build."""
from pathlib import Path
import argparse
import datetime
import hashlib
import json
import subprocess
import sys
import time

import Config


def dispatch_build(wait_for_run_id: bool = True) -> dict:
    Config.ensure_dirs()
    gh = str(Config.find_gh())
    repo = Config.CI_REPO
    upload = json.loads((Config.EVIDENCE_DIR / "private-input-upload.json").read_text(encoding="utf-8"))
    assert upload.get("complete") and upload.get("private"), "Input upload is not complete/private"

    input_manifest = Path(upload["directory"]) / "input-manifest.json"
    assert hashlib.sha256(input_manifest.read_bytes()).hexdigest() == upload["manifestSha256"], (
        "Local input-manifest.json differs from uploaded manifestSha256"
    )

    def query(endpoint):
        return json.loads(subprocess.check_output([gh, "api", endpoint], text=True))

    assert query("repos/" + repo)["private"] is True, "CI repo is not private!"
    main_sha = query(f"repos/{repo}/commits/main")["sha"]
    before_runs = {r["id"] for r in query(f"repos/{repo}/actions/runs?event=workflow_dispatch&per_page=20")["workflow_runs"]}

    payload = {
        "ref": "main",
        "inputs": {
            "input_tag": upload["tag"],
            "manifest_sha256": upload["manifestSha256"],
            "free_usage_confirmed": True,
        },
    }
    payload_path = Config.EVIDENCE_DIR / "workflow-dispatch.json"
    payload_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    requested_utc = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result = subprocess.run(
        [gh, "api", f"repos/{repo}/actions/workflows/{Config.CI_WORKFLOW}/dispatches", "--method", "POST", "--input", str(payload_path)],
        capture_output=True,
        text=True,
    )
    record = {
        "requestedUtc": requested_utc,
        "ciCommit": main_sha,
        "repository": repo,
        "inputTag": upload["tag"],
        "manifestSha256": upload["manifestSha256"],
        "exitCode": result.returncode,
        "error": result.stderr.strip(),
        "outcome": "accepted" if result.returncode == 0 else "failed",
    }
    assert result.returncode == 0, f"Dispatch failed: {result.stderr}"

    if wait_for_run_id:
        for _ in range(20):
            time.sleep(3)
            runs = query(f"repos/{repo}/actions/runs?event=workflow_dispatch&per_page=10")["workflow_runs"]
            new_runs = [r for r in runs if r["id"] not in before_runs]
            if new_runs:
                newest = sorted(new_runs, key=lambda r: r["created_at"], reverse=True)[0]
                record["runId"] = newest["id"]
                record["runUrl"] = newest["html_url"]
                break

    (Config.EVIDENCE_DIR / "workflow-dispatch-receipt.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(json.dumps(record, indent=2))
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Dispatch macOS iOS arm64 compilation workflow")
    parser.add_argument("--no-wait-id", action="store_true", help="Do not poll for newly created runId")
    args = parser.parse_args()
    dispatch_build(wait_for_run_id=not args.no_wait_id)
