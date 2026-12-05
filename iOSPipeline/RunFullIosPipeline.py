"""End-to-end turnkey orchestrator for Project Eclipse 1.1.3 iOS build -> verified F:\\ProjectEclipse-1.1.3-iOS.ipa."""
from pathlib import Path
import argparse
import json
import sys

import AuditXcodeExport
import Config
import DispatchIosBuild
import FetchIosPlayer
import FollowNativeBuild
import MaterializeReleaseContent
import PackageNativeInputs
import PreflightCheck
import RunIosExport
import SnapshotIosSource
import UploadPrivateInputs


def main():
    parser = argparse.ArgumentParser(description="Project Eclipse 1.1.3 end-to-end iOS build orchestrator")
    parser.add_argument(
        "--step",
        choices=["preflight", "materialize", "export", "audit", "package", "upload", "dispatch", "follow", "fetch", "all"],
        default="all",
    )
    parser.add_argument("--version", default=Config.RELEASE_VERSION)
    parser.add_argument("--suffix", default="001")
    parser.add_argument("--il2cpp-release", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    Config.ensure_dirs()

    if args.step == "preflight":
        report = PreflightCheck.check_preflight(verify_tar_hashes=False)
        print(json.dumps(report, indent=2))
        sys.exit(0 if report["readyForUnityExport"] else 1)

    if args.step == "materialize":
        res = MaterializeReleaseContent.materialize(dry_run=False, checkout_de128=True)
        print(json.dumps(res, indent=2))
        sys.exit(0 if not res["missing"] else 1)

    steps = (
        ["materialize", "export", "audit", "package", "upload", "dispatch", "follow", "fetch"]
        if args.step == "all"
        else [args.step]
    )

    run_id = None
    for step in steps:
        print(f"\n========== [iOSPipeline] STEP: {step.upper()} ==========", flush=True)
        if step == "materialize":
            res = MaterializeReleaseContent.materialize(dry_run=False, checkout_de128=True)
            assert not res["missing"], f"Missing art bundles: {res['missing']}"
        elif step == "export":
            RunIosExport.run_export(version=args.version, suffix=args.suffix, il2cpp_release=args.il2cpp_release)
        elif step == "audit":
            AuditXcodeExport.audit_export()
        elif step == "package":
            SnapshotIosSource.snapshot_source(overwrite=args.overwrite)
            receipt = json.loads((Config.EVIDENCE_DIR / "ios-export.json").read_text(encoding="utf-8"))
            short_sha = receipt["sourceCommit"][:8]
            dest_root = Config.F_ARTIFACTS_ROOT / "Inputs"
            dest_root.mkdir(parents=True, exist_ok=True)
            destination = dest_root / f"PrivateNativeInput-{args.version}-{short_sha}-{args.suffix}"
            summary = PackageNativeInputs.package_native_inputs(
                xcode_dir=Path(receipt["xcodeOutput"]),
                destination=destination,
                source_commit=receipt["sourceCommit"],
                editor=receipt["editor"],
                overlay_zip=Config.EVIDENCE_DIR / "ios-source-overlay.zip",
                overlay_receipt=Config.EVIDENCE_DIR / "ios-source-receipt.json",
            )
            (Config.EVIDENCE_DIR / "native-input-package.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
            print(json.dumps(summary, indent=2), flush=True)
        elif step == "upload":
            pkg = json.loads((Config.EVIDENCE_DIR / "native-input-package.json").read_text(encoding="utf-8"))
            receipt = json.loads((Config.EVIDENCE_DIR / "ios-export.json").read_text(encoding="utf-8"))
            ver_slug = (receipt.get("releaseVersion") or args.version).replace(".", "-")
            tag = f"ios-input-{ver_slug}-{receipt['sourceCommit'][:8]}-{args.suffix}"
            UploadPrivateInputs.upload_inputs(Path(pkg["directory"]), tag)
        elif step == "dispatch":
            rec = DispatchIosBuild.dispatch_build(wait_for_run_id=True)
            run_id = rec.get("runId")
        elif step == "follow":
            if run_id is None:
                rec = json.loads((Config.EVIDENCE_DIR / "workflow-dispatch-receipt.json").read_text(encoding="utf-8"))
                run_id = int(rec["runId"])
            FollowNativeBuild.follow_run(run_id)
        elif step == "fetch":
            if run_id is None:
                rec = json.loads((Config.EVIDENCE_DIR / "workflow-dispatch-receipt.json").read_text(encoding="utf-8"))
                run_id = int(rec["runId"])
            FetchIosPlayer.fetch_and_assemble(run_id, final_ipa=Config.FINAL_IPA_PATH, overwrite_final=args.overwrite)


if __name__ == "__main__":
    main()
