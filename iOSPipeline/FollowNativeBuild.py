"""Follow a dispatched macOS iOS arm64 GitHub Actions run to completion."""
from pathlib import Path
import argparse
import datetime
import json
import subprocess
import sys
import time

import Config


def follow_run(run_id: int, poll_seconds: int = 30) -> dict:
    Config.ensure_dirs()
    gh = str(Config.find_gh())
    repo = Config.CI_REPO
    previous = None
    while True:
        run = json.loads(subprocess.check_output([gh, "api", f"repos/{repo}/actions/runs/{run_id}"], text=True))
        jobs = json.loads(subprocess.check_output([gh, "api", f"repos/{repo}/actions/runs/{run_id}/jobs"], text=True))
        active = [
            step["name"]
            for job in jobs.get("jobs", [])
            for step in job.get("steps", [])
            if step.get("status") == "in_progress"
        ]
        state = (run["status"], run["conclusion"], active)
        if state != previous:
            print(
                json.dumps(
                    {
                        "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        "runId": run_id,
                        "status": state[0],
                        "conclusion": state[1],
                        "activeSteps": active,
                    }
                ),
                flush=True,
            )
            previous = state
        if run["status"] == "completed":
            out_path = Config.EVIDENCE_DIR / f"native-run-{run_id}.json"
            out_path.write_text(json.dumps({"run": run, "jobs": jobs}, indent=2), encoding="utf-8")
            if run["conclusion"] != "success":
                result = subprocess.run(
                    [gh, "run", "view", str(run_id), "--repo", repo, "--log-failed"],
                    capture_output=True,
                )
                log_path = Config.EVIDENCE_DIR / f"native-run-{run_id}-failed.log"
                log_path.write_bytes(result.stdout + result.stderr)
                raise RuntimeError(f"CI run {run_id} failed ({run['conclusion']}). Failure log: {log_path}")
            return run
        time.sleep(poll_seconds)


def main():
    parser = argparse.ArgumentParser(description="Follow macOS iOS CI run to completion")
    parser.add_argument("run_id", nargs="?", type=int, help="GitHub Actions run ID (defaults to workflow-dispatch-receipt.json)")
    parser.add_argument("--poll-seconds", type=int, default=30)
    args = parser.parse_args()

    run_id = args.run_id
    if not run_id:
        receipt = json.loads((Config.EVIDENCE_DIR / "workflow-dispatch-receipt.json").read_text(encoding="utf-8"))
        run_id = int(receipt["runId"])
    follow_run(run_id, poll_seconds=args.poll_seconds)


if __name__ == "__main__":
    main()
