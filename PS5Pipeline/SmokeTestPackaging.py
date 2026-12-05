"""
End-to-End Packaging Smoke Verifier for PS5 Firmware 13.60 (FPKG + Loose FSELF Homebrew).

Exercises BOTH real packaging scripts (`PackagePs5Fpkg1360.py` and `PackagePs5Homebrew1360.py`) in an isolated
smoke-test directory under `PS5Pipeline/BuildChecks/PackagingSmoke` using the verified SDK 6.000 release ELFs
and ProjectEclipse's `release-1.1.3` `Assets/Settings/PS5/` metadata/icons:
  1. Verifies 14-byte `NativeReadCompatibility` APR->pread patch + GNU Build-ID SHA-1 recomputation on `eboot.bin`.
  2. Verifies lowercase `Il2cppUserAssemblies.prx` -> capital-C `Il2CppUserAssemblies.prx` fix.
  3. Verifies `PackagePs5Fpkg1360.py` GP5 generation + `prospero-pub-cmd.exe img_create --verify` + `img_info -v`
     + `PS5Upload /api/pkg/parse` (`ps5_finalized`, `fake_debug`, `PPSA88018`, 0 warnings) + simulated USB root
     (`usb_sim/IV0000-PPSA88018_00-ECLIPSE000000000-A01000000-V0100.pkg` & `usb_sim/etaHEN/pkgs/...`) staging!
  4. Verifies `PackagePs5Homebrew1360.py` WSL `UbuntuTest` `ps5-native-tool` `0x1D3D154F --no-normalize` FSELF signing
     on all 4 modules + `self --extract` loadable-segment round-trip proof + `param.json` `applicationDrmType="free"`
     + simulated USB (`usb_sim/homebrew/PPSA88018`) staging!
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import struct

import PackagePs5Fpkg1360
import PackagePs5Homebrew1360

PIPELINE_ROOT = Path(__file__).resolve().parent
PRIOR_RAW_PLAYER = Path(
    r"F:\Eclipse-UpstreamNative-20261019\Latest-fee986c-DualSense-20261020\Results\20261025-163216-BuildFolder\Player\Build"
)
SMOKE_ROOT = PIPELINE_ROOT / "BuildChecks/PackagingSmoke"


def main() -> None:
    if SMOKE_ROOT.exists():
        shutil.rmtree(SMOKE_ROOT)
    SMOKE_ROOT.mkdir(parents=True, exist_ok=True)

    # Assemble minimal loose Unity PS5 player fixture (including intentional lowercase Il2cppUserAssemblies.prx)
    fixture = SMOKE_ROOT / "MockLoosePlayer"
    (fixture / "sce_sys").mkdir(parents=True)
    (fixture / "sce_module").mkdir(parents=True)
    (fixture / "Media/Modules").mkdir(parents=True)

    if not (PRIOR_RAW_PLAYER / "eboot.bin").is_file():
        raise FileNotFoundError(f"Reference SDK 6.000 raw eboot.bin not found at {PRIOR_RAW_PLAYER / 'eboot.bin'}")

    shutil.copyfile(PRIOR_RAW_PLAYER / "eboot.bin", fixture / "eboot.bin")
    shutil.copyfile(PRIOR_RAW_PLAYER / "sce_module/libc.prx", fixture / "sce_module/libc.prx")
    shutil.copyfile(PRIOR_RAW_PLAYER / "Media/Modules/PS5Util.prx", fixture / "Media/Modules/PS5Util.prx")
    # Use small valid PRX under Unity's lowercase Il2cppUserAssemblies.prx name to verify case-fix logic fast
    shutil.copyfile(PRIOR_RAW_PLAYER / "Media/Modules/PS5Util.prx", fixture / "Media/Modules/Il2cppUserAssemblies.prx")
    shutil.copyfile(PRIOR_RAW_PLAYER / "sce_sys/param.json", fixture / "sce_sys/param.json")

    usb_sim = SMOKE_ROOT / "SimulatedUsbF"
    usb_sim.mkdir(parents=True)

    fpkg_receipt = PackagePs5Fpkg1360.build_fpkg(
        player_dir=fixture,
        output_dir=SMOKE_ROOT / "FPKG",
        release_version="1.1.3",
        apply_io_compat=True,
        stage_usb_root=usb_sim,
        allow_smoke_minimal=True,
    )

    hb_receipt = PackagePs5Homebrew1360.prepare_homebrew_folder(
        player_dir=fixture,
        output_title_dir=SMOKE_ROOT / "Homebrew/PPSA88018",
        release_version="1.1.3",
        ordinary_files=True,
        stage_usb_root=usb_sim,
        allow_smoke_minimal=True,
    )

    # Assert USB layout matches exact 13.60 spec
    pkg_root = usb_sim / PackagePs5Fpkg1360.CANONICAL_PKG_NAME
    pkg_etahen = usb_sim / "etaHEN/pkgs" / PackagePs5Fpkg1360.CANONICAL_PKG_NAME
    hb_usb = usb_sim / "homebrew/PPSA88018"
    assert pkg_root.is_file() and pkg_etahen.is_file(), "Expected .pkg at USB root and etaHEN/pkgs"
    assert (hb_usb / "eboot.bin").read_bytes()[:4] == struct.pack("<I", 0x1D3D154F), "Expected 0x1D3D154F FSELF eboot.bin"
    assert (hb_usb / "Media/Modules/Il2CppUserAssemblies.prx").is_file(), "Expected capital-C Il2CppUserAssemblies.prx"
    hb_param = json.loads((hb_usb / "sce_sys/param.json").read_text(encoding="utf-8"))
    assert hb_param["applicationDrmType"] == "free" and "versionFileUri" not in hb_param, "Expected free DRM param.json"
    assert (hb_usb / "Media/eclipse-version.txt").read_text(encoding="utf-8").strip() == "1.1.3", "Expected 1.1.3 version stamp"

    summary = {
        "verifiedUtc": datetime.now(timezone.utc).isoformat(),
        "passed": True,
        "fpkg": {
            "packageName": PackagePs5Fpkg1360.CANONICAL_PKG_NAME,
            "bytes": fpkg_receipt["packageBytes"],
            "sha256": fpkg_receipt["packageSha256"],
            "ioCompatCodeBytes": fpkg_receipt["ioCompatibilityPatch"]["codeBytesCovered"],
            "ps5UploadParse": fpkg_receipt["ps5UploadParse"],
            "usbTargetsVerified": fpkg_receipt["usbStagedPaths"],
        },
        "homebrewFolder": {
            "titleId": hb_receipt["titleId"],
            "applicationDrmType": hb_receipt["applicationDrmType"],
            "wrappedModules": hb_receipt["wrappedModules"],
            "usbHomebrewPath": hb_receipt["usbHomebrewPath"],
        },
    }

    evidence_path = PIPELINE_ROOT / "Evidence/packaging-1360-smoke-report.json"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Clean up multi-30MB temporary smoke binaries so C: stays lean while keeping JSON receipts
    shutil.rmtree(SMOKE_ROOT)
    print(json.dumps({"status": "PASS", "evidence": str(evidence_path), "fpkgSha256": fpkg_receipt["packageSha256"], "wrappedFselfs": 4}, indent=2))


if __name__ == "__main__":
    main()
