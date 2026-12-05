"""Audit exported Unity 6 iOS Xcode project before uploading native inputs to macOS CI."""
from pathlib import Path
import hashlib
import json
import plistlib
import re
import sys

import Config
from Arm64Container import has_arm64


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def has_url_scheme(info: dict, expected_scheme: str) -> bool:
    for entry in info.get("CFBundleURLTypes") or []:
        schemes = entry.get("CFBundleURLSchemes") or []
        if any(str(s).lower() == expected_scheme.lower() for s in schemes):
            return True
    return False


def audit_export() -> dict:
    receipt = json.loads((Config.EVIDENCE_DIR / "ios-export.json").read_text(encoding="utf-8"))
    assert receipt.get("exported") and receipt["exitCode"] == 0, "Export receipt does not record success"

    project = Config.PROJECT_DIR
    output = Path(receipt["xcodeOutput"])
    info = plistlib.loads((output / "Info.plist").read_bytes())

    assert info.get("UIFileSharingEnabled") is True, "UIFileSharingEnabled missing"
    assert info.get("LSSupportsOpeningDocumentsInPlace") is True, "LSSupportsOpeningDocumentsInPlace missing"
    assert info.get("UIRequiresFullScreen") is True, "UIRequiresFullScreen missing"
    assert info.get("NSLocalNetworkUsageDescription"), "NSLocalNetworkUsageDescription missing"
    ats = info.get("NSAppTransportSecurity") or {}
    assert ats.get("NSAllowsLocalNetworking") is True, "NSAppTransportSecurity.NSAllowsLocalNetworking missing"
    assert has_url_scheme(info, Config.AUTH_URL_SCHEME), f"CFBundleURLTypes missing {Config.AUTH_URL_SCHEME}://"
    assert set(info.get("UISupportedInterfaceOrientations") or []) == {
        "UIInterfaceOrientationLandscapeLeft",
        "UIInterfaceOrientationLandscapeRight",
    }, f"Unexpected orientations: {info.get('UISupportedInterfaceOrientations')}"

    pbx = (output / "Unity-iPhone.xcodeproj" / "project.pbxproj").read_text(encoding="utf-8")
    assert f"PRODUCT_BUNDLE_IDENTIFIER = {Config.BUNDLE_IDENTIFIER};" in pbx, "Bundle identifier mismatch"
    assert f"IPHONEOS_DEPLOYMENT_TARGET = {Config.MINIMUM_IOS};" in pbx, "Deployment target mismatch"
    assert "ENABLE_BITCODE = NO;" in pbx, "ENABLE_BITCODE=NO missing"
    assert "CLANG_ENABLE_OBJC_ARC = YES;" in pbx, "CLANG_ENABLE_OBJC_ARC=YES missing"
    assert 'TARGETED_DEVICE_FAMILY = "1,2";' in pbx, "iPhone + iPad device family missing"

    for fw in ("UIKit.framework", "UniformTypeIdentifiers.framework", "AuthenticationServices.framework"):
        assert f"{fw} in Frameworks" in pbx, f"Missing framework linkage: {fw}"

    native_matches = {}
    for mm_name in ("EclipseDocumentPicker.mm", "EclipseWebAuth.mm"):
        assert f"{mm_name} in Sources" in pbx, f"Missing native source in Xcode project: {mm_name}"
        exported_mm = output / "Libraries" / "EclipseNative" / "iOS" / mm_name
        source_mm = project / "Assets" / "EclipseNative" / "iOS" / mm_name
        assert exported_mm.is_file(), f"Exported file missing: {exported_mm}"
        assert exported_mm.read_bytes() == source_mm.read_bytes(), f"Exported {mm_name} differs from source"
        native_matches[mm_name] = sha256_file(exported_mm)

    # Verify all ArtBundles listed in catalog.json made it into Data/Raw byte-for-byte
    catalog = Config.read_art_catalog(project)
    bundles = [b for b in catalog.get("bundles", []) if b.get("file")]
    total_art_bytes = 0
    for bundle in bundles:
        target = output / "Data" / "Raw" / "SF2Content" / "ArtBundles" / bundle["file"]
        assert target.is_file(), f"Exported ArtBundle missing: {target}"
        assert target.stat().st_size == bundle["size"], f"ArtBundle size mismatch: {target}"
        assert sha256_file(target) == bundle["sha256"], f"ArtBundle sha256 mismatch: {target}"
        total_art_bytes += bundle["size"]

    # Verify UnityRuntime (Unity 6) or libiPhone-lib has ARM64 code
    runtime_verified = False
    runtime_bin = output / "Frameworks" / "UnityRuntime.framework" / "UnityRuntime"
    if runtime_bin.is_file():
        with runtime_bin.open("rb") as binary:
            assert has_arm64(binary), "UnityRuntime.framework lacks ARM64 slice"
        engine_info = plistlib.loads((runtime_bin.parent / "Info.plist").read_bytes())
        min_ver = tuple(map(int, engine_info["MinimumOSVersion"].split(".")[:2]))
        assert min_ver <= (16, 0), f"UnityRuntime MinimumOSVersion too high: {engine_info['MinimumOSVersion']}"
        assert "UnityRuntime.framework in Embed Frameworks" in pbx
        runtime_verified = True
    else:
        static_lib = output / "Libraries" / "libiPhone-lib.a"
        assert static_lib.is_file(), "Neither UnityRuntime.framework nor libiPhone-lib.a found"
        with static_lib.open("rb") as binary:
            assert has_arm64(binary), "libiPhone-lib.a lacks ARM64 slice"
        runtime_verified = True

    assert (output / "Il2CppOutputProject").is_dir(), "Il2CppOutputProject missing"

    scenes = re.findall(
        r"^\s+path: (.+)$",
        (project / "ProjectSettings" / "EditorBuildSettings.asset").read_text(encoding="utf-8"),
        re.M,
    )
    assert len(scenes) >= 7, f"Expected >= 7 canonical scenes, found {len(scenes)}"

    log_text = Path(receipt["logFile"]).read_text(encoding="utf-8", errors="replace")
    assert "Build Finished, Result: Success." in log_text and "[EclipseIOS] Succeeded:" in log_text

    result = {
        "exportVerified": True,
        "sourceCommit": receipt["sourceCommit"],
        "releaseVersion": receipt.get("releaseVersion"),
        "bundleShortVersion": info.get("CFBundleShortVersionString"),
        "bundleDisplayName": info.get("CFBundleDisplayName"),
        "editor": receipt["editor"],
        "scenes": scenes,
        "artArchivesVerified": len(bundles),
        "artArchiveBytes": total_art_bytes,
        "nativeBridgesVerified": native_matches,
        "authUrlSchemeVerified": Config.AUTH_URL_SCHEME,
        "engineArm64Verified": runtime_verified,
        "landscapePhoneAndTablet": True,
    }
    (Config.EVIDENCE_DIR / "xcode-export-audit.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    try:
        audit_export()
    except Exception as exc:
        print(f"AUDIT FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
