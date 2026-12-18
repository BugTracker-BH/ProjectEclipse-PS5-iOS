"""
Smoke test for PS5 FW 13.60 FPKG and loose FSELF homebrew packaging.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import struct

import PackagePs5Fpkg1360
import PackagePs5Homebrew1360

PIPELINE_ROOT = Path(__file__).resolve().parent
SMOKE_ROOT = PIPELINE_ROOT / "BuildChecks/PackagingSmoke"


def resolve_reference_player(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    env_path = os.environ.get("PS5_REFERENCE_PLAYER")
    if env_path:
        return Path(env_path)
    builds_dir = PIPELINE_ROOT / "Builds"
    if builds_dir.is_dir():
        candidates = sorted(
            (p / "Player/Build" for p in builds_dir.iterdir() if (p / "Player/Build/eboot.bin").is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            return candidates[0]
    raise FileNotFoundError(
        "No compiled PS5 player build found. Pass --player <dir> or set PS5_REFERENCE_PLAYER."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke-test PS5 FW 13.60 FPKG and homebrew packagers.")
    parser.add_argument("--player", type=Path, default=None, help="Path to compiled Player/Build directory")
    parser.add_argument("--release-version", default="1.2.3")
    args = parser.parse_args()

    ref_player = resolve_reference_player(args.player)

    if SMOKE_ROOT.exists():
        shutil.rmtree(SMOKE_ROOT)
    SMOKE_ROOT.mkdir(parents=True, exist_ok=True)

    fixture = SMOKE_ROOT / "MockLoosePlayer"
    (fixture / "sce_sys").mkdir(parents=True)
    (fixture / "sce_module").mkdir(parents=True)
    (fixture / "Media/Modules").mkdir(parents=True)

    if not (ref_player / "eboot.bin").is_file():
        raise FileNotFoundError(f"Raw eboot.bin not found at {ref_player / 'eboot.bin'}")

    shutil.copyfile(ref_player / "eboot.bin", fixture / "eboot.bin")
    shutil.copyfile(ref_player / "sce_module/libc.prx", fixture / "sce_module/libc.prx")
    shutil.copyfile(ref_player / "Media/Modules/PS5Util.prx", fixture / "Media/Modules/PS5Util.prx")
    shutil.copyfile(ref_player / "Media/Modules/PS5Util.prx", fixture / "Media/Modules/Il2cppUserAssemblies.prx")
    shutil.copyfile(ref_player / "sce_sys/param.json", fixture / "sce_sys/param.json")

    usb_sim = SMOKE_ROOT / "SimulatedUsb"
    usb_sim.mkdir(parents=True)

    fpkg_receipt = PackagePs5Fpkg1360.build_fpkg(
        player_dir=fixture,
        output_dir=SMOKE_ROOT / "FPKG",
        release_version=args.release_version,
        apply_io_compat=True,
        stage_usb_root=usb_sim,
        allow_smoke_minimal=True,
    )

    hb_receipt = PackagePs5Homebrew1360.prepare_homebrew_folder(
        player_dir=fixture,
        output_title_dir=SMOKE_ROOT / "Homebrew/PPSA88018",
        release_version=args.release_version,
        ordinary_files=True,
        stage_usb_root=usb_sim,
        allow_smoke_minimal=True,
    )

    pkg_root = usb_sim / PackagePs5Fpkg1360.CANONICAL_PKG_NAME
    pkg_etahen = usb_sim / "etaHEN/pkgs" / PackagePs5Fpkg1360.CANONICAL_PKG_NAME
    hb_usb = usb_sim / "homebrew/PPSA88018"
    assert pkg_root.is_file() and pkg_etahen.is_file(), "Expected .pkg at USB root and etaHEN/pkgs"
    assert (hb_usb / "eboot.bin").read_bytes()[:4] == struct.pack("<I", 0x1D3D154F), "Expected 0x1D3D154F FSELF eboot.bin"
    assert (hb_usb / "Media/Modules/Il2CppUserAssemblies.prx").is_file(), "Expected Il2CppUserAssemblies.prx"
    hb_param = json.loads((hb_usb / "sce_sys/param.json").read_text(encoding="utf-8"))
    assert hb_param["applicationDrmType"] == "free" and "versionFileUri" not in hb_param, "Expected free DRM param.json"
    assert (hb_usb / "Media/eclipse-version.txt").read_text(encoding="utf-8").strip() == args.release_version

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

    shutil.rmtree(SMOKE_ROOT)
    print(json.dumps({"status": "PASS", "report": str(evidence_path), "fpkgSha256": fpkg_receipt["packageSha256"], "wrappedFselfs": 4}, indent=2))


if __name__ == "__main__":
    main()
