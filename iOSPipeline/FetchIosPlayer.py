"""Fetch compiled arm64 player from private CI release, assemble local Unity Data, verify, and deliver to F:\\ProjectEclipse-1.1.3-iOS.ipa."""
from pathlib import Path
import argparse
import hashlib
import json
import plistlib
import shutil
import subprocess
import sys
import zipfile

import Config
from Arm64Container import has_arm64
from AssembleIpa import assemble
from AuditXcodeExport import has_url_scheme


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_ipa(ipa_path: Path, expected_bundle_id: str = Config.BUNDLE_IDENTIFIER, expected_min_ios: str = Config.MINIMUM_IOS) -> dict:
    with zipfile.ZipFile(ipa_path) as archive:
        assert archive.testzip() is None, "IPA zip CRC verification failed"
        names = archive.namelist()
        plists = [
            name
            for name in names
            if name.startswith("Payload/") and len(name.split("/")) == 3 and name.endswith("/Info.plist")
        ]
        assert len(plists) == 1, f"Expected 1 app Info.plist, found {plists}"
        info = plistlib.loads(archive.read(plists[0]))

        assert info.get("CFBundleIdentifier") == expected_bundle_id, f"Wrong bundle ID: {info.get('CFBundleIdentifier')}"
        min_os = info.get("MinimumOSVersion", "")
        assert tuple(map(int, min_os.split(".")[:2])) <= tuple(map(int, expected_min_ios.split(".")[:2])), (
            f"MinimumOSVersion {min_os} > {expected_min_ios}"
        )
        assert set(info.get("UIDeviceFamily") or []) == {1, 2}, f"UIDeviceFamily mismatch: {info.get('UIDeviceFamily')}"
        assert info.get("UIFileSharingEnabled") is True, "UIFileSharingEnabled missing in IPA Info.plist"
        assert info.get("NSLocalNetworkUsageDescription"), "NSLocalNetworkUsageDescription missing in IPA Info.plist"
        assert has_url_scheme(info, Config.AUTH_URL_SCHEME), f"Missing {Config.AUTH_URL_SCHEME}:// CFBundleURLTypes in IPA"

        prefix = plists[0].rsplit("/", 1)[0] + "/"
        checked_binaries = []
        for rel in (info["CFBundleExecutable"], "Frameworks/UnityFramework.framework/UnityFramework"):
            full_name = prefix + rel
            assert full_name in names, f"Missing expected Mach-O binary: {full_name}"
            with archive.open(full_name) as binary:
                assert has_arm64(binary), f"Mach-O lacks arm64 slice: {full_name}"
            checked_binaries.append(rel)

        runtime = prefix + "Frameworks/UnityRuntime.framework/UnityRuntime"
        if runtime in names:
            with archive.open(runtime) as binary:
                assert has_arm64(binary), f"Mach-O lacks arm64 slice: {runtime}"
            checked_binaries.append("Frameworks/UnityRuntime.framework/UnityRuntime")

        data_files = [n for n in names if n.startswith(prefix + "Data/") and not n.endswith("/")]
        assert prefix + "Data/.eclipse-ci-content-pending.txt" not in names, "CI placeholder leaked into final IPA"

    return {
        "bundleIdentifier": info["CFBundleIdentifier"],
        "bundleDisplayName": info.get("CFBundleDisplayName"),
        "bundleShortVersion": info.get("CFBundleShortVersionString"),
        "minimumOSVersion": min_os,
        "deviceFamily": info.get("UIDeviceFamily"),
        "authUrlScheme": Config.AUTH_URL_SCHEME,
        "arm64BinariesVerified": checked_binaries,
        "dataFileCount": len(data_files),
        "ipaBytes": ipa_path.stat().st_size,
        "ipaSha256": digest_file(ipa_path),
    }


def fetch_and_assemble(run_id: int, final_ipa: Path = Config.FINAL_IPA_PATH, overwrite_final: bool = False) -> dict:
    Config.ensure_dirs()
    gh = str(Config.find_gh())
    repo = Config.CI_REPO
    assert run_id > 0

    def query(*args):
        return json.loads(subprocess.check_output([gh, *args], text=True))

    assert query("api", "repos/" + repo)["private"] is True
    run = query("api", f"repos/{repo}/actions/runs/{run_id}")
    assert run["status"] == "completed" and run["conclusion"] == "success", "Native build did not succeed"

    export = json.loads((Config.EVIDENCE_DIR / "ios-export.json").read_text(encoding="utf-8"))
    upload = json.loads((Config.EVIDENCE_DIR / "private-input-upload.json").read_text(encoding="utf-8"))
    inputs_dir = Path(upload["directory"])

    dest_dir = Config.F_ARTIFACTS_ROOT / "Compiled" / f"Native-{run_id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    if not (dest_dir / "build-receipt.json").is_file():
        subprocess.run(
            [gh, "release", "download", f"ios-build-{run_id}", "--repo", repo, "--dir", str(dest_dir)],
            check=True,
        )

    receipt = json.loads((dest_dir / "build-receipt.json").read_text(encoding="utf-8"))
    assert receipt["sourceCommit"] == export["sourceCommit"], "CI receipt sourceCommit mismatch"
    assert receipt["arm64Verified"] and not receipt["signedForInstallation"]
    assert receipt["playerArchiveFile"] in ("ProjectEclipse-native-code.zip", "ProjectEclipse-unsigned.ipa")

    player = dest_dir / receipt["playerArchiveFile"]
    assert player.stat().st_size == receipt["playerArchiveBytes"]
    assert digest_file(player) == receipt["playerArchiveSha256"]

    proof = {}
    assembled_ipa = dest_dir / f"ProjectEclipse-{export.get('releaseVersion', Config.RELEASE_VERSION)}-unsigned.ipa"
    if receipt["requiresLocalUnityData"]:
        manifest = json.loads((inputs_dir / "input-manifest.json").read_text(encoding="utf-8"))
        assert manifest["archiveSha256"] == receipt["inputArchiveSha256"]
        assert manifest["sourceOverlaySha256"] == receipt["sourceOverlaySha256"]
        assert manifest["unityDataManifestSha256"] == receipt["unityDataManifestSha256"]
        proof.update(
            assemble(
                player,
                Path(export["xcodeOutput"]) / "Data",
                inputs_dir / "unity-data-manifest.json",
                receipt["unityDataManifestSha256"],
                assembled_ipa,
                overwrite=overwrite_final,
            )
        )
    else:
        assembled_ipa = player
        proof["completeGameData"] = True

    ipa_check = verify_ipa(assembled_ipa, expected_bundle_id=receipt["bundleIdentifier"], expected_min_ios=receipt["minimumIos"])
    proof.update(ipa_check)

    # Deliver verified final IPA to F:\ProjectEclipse-1.1.3-iOS.ipa (atomic copy + SHA-256 verify)
    final_ipa = Path(final_ipa)
    if final_ipa.exists() and not overwrite_final:
        raise FileExistsError(f"Final IPA already exists (pass --overwrite to replace): {final_ipa}")
    final_tmp = final_ipa.with_suffix(".ipa.partial")
    shutil.copy2(assembled_ipa, final_tmp)
    assert digest_file(final_tmp) == ipa_check["ipaSha256"], "Final F: copy SHA-256 mismatch!"
    final_tmp.replace(final_ipa)

    proof.update(
        runId=run_id,
        runUrl=run["html_url"],
        assembledIpa=str(assembled_ipa),
        deliveredIpa=str(final_ipa),
        payloadVerified=True,
        sourceCommit=receipt["sourceCommit"],
        releaseVersion=export.get("releaseVersion", Config.RELEASE_VERSION),
        sourceOverlaySha256=receipt["sourceOverlaySha256"],
        signedForInstallation=False,
        deviceTested=False,
    )
    (dest_dir / "local-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    (Config.EVIDENCE_DIR / "final-ipa-verification.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps(proof, indent=2))
    return proof


def main():
    parser = argparse.ArgumentParser(description="Fetch compiled iOS player, assemble complete Data, verify & deliver IPA")
    parser.add_argument("run_id", nargs="?", type=int, help="GitHub Actions run ID (defaults to workflow-dispatch-receipt.json)")
    parser.add_argument("--out", default=str(Config.FINAL_IPA_PATH), help="Final verified IPA destination")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing final IPA")
    args = parser.parse_args()

    run_id = args.run_id
    if not run_id:
        receipt = json.loads((Config.EVIDENCE_DIR / "workflow-dispatch-receipt.json").read_text(encoding="utf-8"))
        run_id = int(receipt["runId"])
    fetch_and_assemble(run_id, final_ipa=Path(args.out), overwrite_final=args.overwrite)


if __name__ == "__main__":
    main()
