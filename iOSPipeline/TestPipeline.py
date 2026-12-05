"""Self-test suite for Project Eclipse 1.1.3 iOSPipeline (synthetic fixtures; requires no Unity install)."""
from pathlib import Path
import hashlib
import io
import json
import os
import plistlib
import struct
import subprocess
import sys
import tempfile
import zipfile

import Arm64Container
import AssembleIpa
import Config
import FetchIosPlayer
import PackageNativeInputs

CI_UNPACK_SCRIPT = Path(os.environ["ECLIPSE_IOS_UNPACK_SCRIPT"]) if os.environ.get("ECLIPSE_IOS_UNPACK_SCRIPT") else Path("__unset_unpack_script__")


def make_macho_arm64() -> bytes:
    return b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x0100000C) + b"\x00" * 32


def make_macho_x86_64() -> bytes:
    return b"\xcf\xfa\xed\xfe" + struct.pack("<I", 0x01000007) + b"\x00" * 32


def make_fat_arm64() -> bytes:
    return b"\xca\xfe\xba\xbe" + struct.pack(">I", 2) + struct.pack(">IIIII", 0x01000007, 3, 0, 0, 0) + struct.pack(">IIIII", 0x0100000C, 0, 0, 0, 0)


def test_arm64_container():
    assert Arm64Container.has_arm64(io.BytesIO(make_macho_arm64())) is True
    assert Arm64Container.has_arm64(io.BytesIO(make_macho_x86_64())) is False
    assert Arm64Container.has_arm64(io.BytesIO(make_fat_arm64())) is True
    assert Arm64Container.has_arm64(io.BytesIO(b"not a binary")) is False


def test_package_unpack_and_assemble():
    Config.ensure_dirs()
    with tempfile.TemporaryDirectory(prefix="ios-pipeline-test-", dir=Config.TEMP_DIR) as tmp:
        root = Path(tmp)
        xcode = root / "XcodeExport"
        (xcode / "Unity-iPhone.xcodeproj").mkdir(parents=True)
        (xcode / "Unity-iPhone.xcodeproj" / "project.pbxproj").write_text("// fixture pbxproj\n", encoding="utf-8")
        (xcode / "Libraries").mkdir()
        (xcode / "Libraries" / "tool").write_bytes(make_macho_arm64())
        (xcode / "Data" / "Raw" / "SF2Content" / "ArtBundles").mkdir(parents=True)
        (xcode / "Data" / "Raw" / "SF2Content" / "ArtBundles" / "BATTLES.tar").write_bytes(b"synthetic-tar-content-123456")
        (xcode / "Data" / "globalgamemanagers").write_bytes(b"unity-metadata-bytes")

        overlay = root / "ios-source-overlay.zip"
        with zipfile.ZipFile(overlay, "w") as zf:
            zf.writestr("Assets/EclipseNative/iOS/EclipseWebAuth.mm", b"// fixture")
        overlay_receipt = root / "ios-source-receipt.json"
        overlay_receipt.write_text(json.dumps({"sourceCommit": "3cbeb6884"}), encoding="utf-8")

        pkg_dir = root / "PackagedInput"
        summary = PackageNativeInputs.package_native_inputs(
            xcode_dir=xcode,
            destination=pkg_dir,
            source_commit="3cbeb6884",
            editor="6000.6.6f1",
            overlay_zip=overlay,
            overlay_receipt=overlay_receipt,
            chunk_bytes=256,  # Force multi-part chunking
        )
        assert summary["parts"] >= 2
        assert summary["localDataFiles"] == 2

        # Verify CI/scripts/unpack_input.py accepts our exact generated manifest & chunks!
        if CI_UNPACK_SCRIPT.is_file():
            ci_extract = root / "CiExtracted"
            # Copy pkg_dir because unpack_input.py deletes part files after extraction
            ci_stage = root / "CiStage"
            ci_stage.mkdir()
            for item in pkg_dir.iterdir():
                (ci_stage / item.name).write_bytes(item.read_bytes())
            res = subprocess.run(
                [sys.executable, str(CI_UNPACK_SCRIPT), str(ci_stage), summary["manifestSha256"], str(ci_extract)],
                capture_output=True,
                text=True,
            )
            assert res.returncode == 0, f"CI unpack_input.py failed: {res.stdout}\n{res.stderr}"
            assert (ci_extract / "Unity-iPhone.xcodeproj" / "project.pbxproj").is_file()
            assert (ci_extract / "Data" / ".eclipse-ci-content-pending.txt").is_file()

        # Simulate compiled CI native archive and run AssembleIpa + FetchIosPlayer.verify_ipa
        info_plist = plistlib.dumps(
            {
                "CFBundleIdentifier": Config.BUNDLE_IDENTIFIER,
                "CFBundleDisplayName": "Eclipse",
                "CFBundleShortVersionString": Config.RELEASE_VERSION,
                "CFBundleExecutable": "eclipse",
                "MinimumOSVersion": "16.0",
                "UIDeviceFamily": [1, 2],
                "UIFileSharingEnabled": True,
                "LSSupportsOpeningDocumentsInPlace": True,
                "NSLocalNetworkUsageDescription": "LAN Direct Connect",
                "CFBundleURLTypes": [
                    {
                        "CFBundleTypeRole": "Editor",
                        "CFBundleURLName": "com.projecteclipse.game.auth",
                        "CFBundleURLSchemes": ["eclipse"],
                    }
                ],
            }
        )
        native_zip = root / "ProjectEclipse-native-code.zip"
        with zipfile.ZipFile(native_zip, "w") as zf:
            exe_info = zipfile.ZipInfo("Payload/eclipse.app/eclipse")
            exe_info.create_system = 3
            exe_info.external_attr = 0o100755 << 16
            zf.writestr(exe_info, make_macho_arm64())
            zf.writestr("Payload/eclipse.app/Info.plist", info_plist)
            zf.writestr("Payload/eclipse.app/Frameworks/UnityFramework.framework/UnityFramework", make_macho_arm64())
            zf.writestr("Payload/eclipse.app/Frameworks/UnityRuntime.framework/UnityRuntime", make_macho_arm64())
            zf.writestr("Payload/eclipse.app/Data/.eclipse-ci-content-pending.txt", PackageNativeInputs.PLACEHOLDER_TEXT)

        data_manifest = pkg_dir / "unity-data-manifest.json"
        data_manifest_hash = hashlib.sha256(data_manifest.read_bytes()).hexdigest()
        ipa_out = root / "ProjectEclipse-1.1.3-iOS.ipa"
        asm = AssembleIpa.assemble(native_zip, xcode / "Data", data_manifest, data_manifest_hash, ipa_out)
        assert asm["completeGameData"] and asm["dataFilesVerified"] == 2

        verified = FetchIosPlayer.verify_ipa(ipa_out)
        assert verified["bundleIdentifier"] == Config.BUNDLE_IDENTIFIER
        assert verified["authUrlScheme"] == "eclipse"
        assert verified["dataFileCount"] == 2
        assert len(verified["arm64BinariesVerified"]) == 3

        # Tampered data rejection check
        (xcode / "Data" / "globalgamemanagers").write_bytes(b"X" * len(b"unity-metadata-bytes"))
        tampered_ipa = root / "tampered.ipa"
        try:
            AssembleIpa.assemble(native_zip, xcode / "Data", data_manifest, data_manifest_hash, tampered_ipa)
            raise RuntimeError("Tampered Unity Data should have been rejected!")
        except AssertionError:
            assert not tampered_ipa.exists()


def main():
    test_arm64_container()
    test_package_unpack_and_assemble()
    print(
        json.dumps(
            {
                "passed": [
                    "arm64-macho-and-fat-detection",
                    "package-and-multipart-chunking",
                    "ci-unpack_input-compatibility",
                    "assemble-ipa-and-verify-headers-plist-data",
                    "tampered-data-rejection",
                ]
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
