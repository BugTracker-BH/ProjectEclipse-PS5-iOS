"""
PS5 Firmware 13.60 Loose Homebrew Folder Packager & Optional USB / Console Deployer.

Produces `<dest>/PPSA88018` ready for `/data/homebrew/PPSA88018` (PS5Upload / ShadowMountPlus 1.7 / Kraken Mount / Itemzflow)
and `F:\\homebrew\\PPSA88018\\`:
  1. Verifies WSL UbuntuTest `ps5-native-tool` SHA-256 (`03cc6321cc8050a51dfae053e64c767893426ca2083803a49405e7004ad10ecd`).
  2. Applies 14-byte `NativeReadCompatibility` APR->pread ordinary-files patch + GNU Build-ID SHA-1 recomputation to `eboot.bin`.
  3. Fixes `Media/Modules/Il2cppUserAssemblies.prx` -> `Media/Modules/Il2CppUserAssemblies.prx` (capital C).
  4. Stamps `sce_sys/param.json` with `applicationDrmType: "free"`, `titleId: "PPSA88018"`,
     `contentId: "IV0000-PPSA88018_00-ECLIPSE000000000"` (stripping `versionFileUri`), custom 512x512 RGB `sce_sys/icon0.png`,
     `sce_sys/pic0.png`, and `Media/eclipse-version.txt` (`1.1.3`).
  5. Wraps all 4 native modules (`eboot.bin`, `sce_module/libc.prx`, `Media/Modules/PS5Util.prx`,
     `Media/Modules/Il2CppUserAssemblies.prx`) into PS5 13.60 FSELFs (`--magic 0x1D3D154F --no-normalize`)
     and verifies every loadable segment via `self --extract` round-trip proof!
  6. Supports `--stage-usb F:\\` (copies to `F:\\homebrew\\PPSA88018\\`) and `--deploy-console` (safe reconciliation
     to `/data/homebrew/PPSA88018` + `chmod 0755` + `/api/ps5/app/register` `patch_drm_type: false` via PS5Upload).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

import NativeReadCompatibility

PIPELINE_ROOT = Path(__file__).resolve().parent
WORKSPACE_ROOT = PIPELINE_ROOT.parent
DEFAULT_PS5_SETTINGS = WORKSPACE_ROOT / "ProjectEclipse/Assets/Settings/PS5"

WSL_DISTRO = "UbuntuTest"
WSL_NATIVE_TOOL = "/var/tmp/codex-prospero-win-custom/source/.deps/ps5-native-app-boilerplate/build/host/ps5-native-tool-9c0b994a048521af6fb84c73ded364504fe250e9"
EXPECTED_TOOL_SHA256 = "03cc6321cc8050a51dfae053e64c767893426ca2083803a49405e7004ad10ecd"
FSELF_MAGIC_BYTES = struct.pack("<I", 0x1D3D154F)

WRAP_MODULES = {
    "eboot.bin",
    "sce_module/libc.prx",
    "Media/Modules/PS5Util.prx",
    "Media/Modules/Il2CppUserAssemblies.prx",
}


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def win_to_wsl_path(path: Path) -> str:
    resolved = path.resolve()
    drive = resolved.drive[0].lower()
    return f"/mnt/{drive}{resolved.as_posix()[2:]}"


def run_wsl(args: list[str], timeout: int = 300) -> str:
    proc = subprocess.run(
        ["wsl.exe", "-d", WSL_DISTRO, "--exec", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
    )
    out = (proc.stdout + proc.stderr).decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"WSL command failed (rc={proc.returncode}): {args}\n{out}")
    return out


def verify_wsl_native_tool(tool_path: str = WSL_NATIVE_TOOL) -> str:
    out = run_wsl(["sha256sum", tool_path], timeout=120)
    parts = out.strip().split()
    if not parts or parts[0] != EXPECTED_TOOL_SHA256:
        raise RuntimeError(f"ps5-native-tool SHA-256 mismatch: expected {EXPECTED_TOOL_SHA256}, got: {out.strip()}")
    return parts[0]


def verify_elf_segment_roundtrip(original_elf: bytes, restored_elf: bytes, label: str) -> list[dict]:
    if original_elf[:64] != restored_elf[:64]:
        raise RuntimeError(f"FSELF round-trip altered 64-byte ELF header of {label}")
    phoff = struct.unpack_from("<Q", original_elf, 32)[0]
    phsize, phnum = struct.unpack_from("<HH", original_elf, 54)
    if original_elf[phoff : phoff + phsize * phnum] != restored_elf[phoff : phoff + phsize * phnum]:
        raise RuntimeError(f"FSELF round-trip altered ELF program headers of {label}")

    segments = []
    for idx in range(phnum):
        kind, _flags, start, _virt, _phys, length, _mem, _align = struct.unpack_from(
            "<IIQQQQQQ", original_elf, phoff + idx * phsize
        )
        if kind in (1, 2, 0x61000000, 0x61000001, 0x61000010) and length > 0:
            before = original_elf[start : start + length]
            after = restored_elf[start : start + length]
            if len(before) != length or before != after:
                raise RuntimeError(f"FSELF round-trip altered segment {idx} ({hex(kind)}) of {label}")
            segments.append({
                "index": idx,
                "type": hex(kind),
                "bytes": length,
                "sha256": hashlib.sha256(before).hexdigest(),
            })
    if not segments:
        raise RuntimeError(f"No loadable ELF segments found in {label}")
    return segments


def prepare_homebrew_folder(
    player_dir: Path,
    output_title_dir: Path,
    ps5_settings_dir: Path = DEFAULT_PS5_SETTINGS,
    release_version: str = "1.1.3",
    ordinary_files: bool = True,
    stage_usb_root: Path | None = None,
    allow_smoke_minimal: bool = False,
) -> dict:
    player_dir = player_dir.resolve()
    output_title_dir = output_title_dir.resolve()
    ps5_settings_dir = ps5_settings_dir.resolve()

    if output_title_dir.name != "PPSA88018":
        raise ValueError(f"Output directory leaf must be PPSA88018, got: {output_title_dir}")
    if output_title_dir == player_dir or output_title_dir in player_dir.parents or player_dir in output_title_dir.parents:
        raise ValueError("Output directory must be separate from source player build directory")

    tool_sha = verify_wsl_native_tool()

    mapped_sources: dict[str, Path] = {}
    for src in sorted(player_dir.rglob("*")):
        if src.is_symlink():
            raise ValueError(f"Unexpected symlink in player folder: {src}")
        if not src.is_file():
            continue
        rel = src.relative_to(player_dir).as_posix()
        if rel.endswith(".metadata.json"):
            continue
        if rel.lower() == "media/modules/il2cppuserassemblies.prx":
            rel = "Media/Modules/Il2CppUserAssemblies.prx"
        mapped_sources[rel] = src

    missing = WRAP_MODULES - set(mapped_sources.keys())
    if missing:
        raise ValueError(f"Player folder is missing required PS5 modules: {sorted(missing)}")

    if not allow_smoke_minimal:
        meta_dat = mapped_sources.get("Media/Metadata/global-metadata.dat")
        if meta_dat is None or meta_dat.read_bytes()[:4] != bytes.fromhex("af1bb1fa"):
            raise ValueError("Missing or invalid Media/Metadata/global-metadata.dat")

    if output_title_dir.exists():
        shutil.rmtree(output_title_dir)
    output_title_dir.mkdir(parents=True, exist_ok=True)

    # Prepare param.json with applicationDrmType="free" and no versionFileUri
    param_data = json.loads((ps5_settings_dir / "param.json").read_text(encoding="utf-8-sig"))
    param_data["applicationDrmType"] = "free"
    param_data.pop("versionFileUri", None)
    if param_data.get("titleId") != "PPSA88018" or param_data.get("contentId") != "IV0000-PPSA88018_00-ECLIPSE000000000":
        raise ValueError("param.json identity mismatch")

    wrapped_modules_report: list[dict] = []
    manifest_files: list[dict] = []

    # Override icons with our clean 512x512 RGB icon0.png & 4K pic0.png
    if (ps5_settings_dir / "icon0.png").is_file():
        mapped_sources["sce_sys/icon0.png"] = ps5_settings_dir / "icon0.png"
    if (ps5_settings_dir / "pic0.png").is_file():
        mapped_sources["sce_sys/pic0.png"] = ps5_settings_dir / "pic0.png"

    with tempfile.TemporaryDirectory(prefix="eclipse-fself-", dir=str(output_title_dir.parent)) as tmp_str:
        tmp_dir = Path(tmp_str)
        for rel in sorted(mapped_sources.keys()):
            src = mapped_sources[rel]
            dst = output_title_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)

            if rel in WRAP_MODULES:
                raw_bytes = src.read_bytes()
                compat_info = None
                if rel == "eboot.bin" and ordinary_files:
                    raw_bytes, compat_info = NativeReadCompatibility.apply(raw_bytes, ordinary_files=True)

                stem = rel.replace("/", "_")
                in_elf = tmp_dir / f"{stem}.in.elf"
                out_self = tmp_dir / f"{stem}.out.self"
                restored_elf = tmp_dir / f"{stem}.restored.elf"
                in_elf.write_bytes(raw_bytes)

                run_wsl([
                    WSL_NATIVE_TOOL,
                    "self", "--sign",
                    "--in", win_to_wsl_path(in_elf),
                    "--out", win_to_wsl_path(out_self),
                    "--magic", "0x1D3D154F",
                    "--no-normalize",
                ])
                run_wsl([
                    WSL_NATIVE_TOOL,
                    "self", "--extract",
                    "--file", win_to_wsl_path(out_self),
                    "--out", win_to_wsl_path(restored_elf),
                ])

                seg_proof = verify_elf_segment_roundtrip(raw_bytes, restored_elf.read_bytes(), rel)
                self_bytes = out_self.read_bytes()
                if self_bytes[:4] != FSELF_MAGIC_BYTES:
                    raise RuntimeError(f"Signed FSELF missing expected 0x1D3D154F magic: {rel}")

                dst.write_bytes(self_bytes)
                wrapped_modules_report.append({
                    "path": rel,
                    "sourceSha256": sha256_file(src),
                    "fselfSha256": hashlib.sha256(self_bytes).hexdigest(),
                    "fselfBytes": len(self_bytes),
                    "segmentsVerified": len(seg_proof),
                    "ioCompatibility": compat_info,
                })
            elif rel == "sce_sys/param.json":
                dst.write_text(json.dumps(param_data, indent=2) + "\n", encoding="utf-8", newline="\n")
            else:
                # Hardlink large immutable StreamingAssets archives when on same NTFS volume
                if "StreamingAssets" in rel and src.stat().st_size > 65536:
                    try:
                        os.link(src, dst)
                    except OSError:
                        shutil.copy2(src, dst)
                else:
                    shutil.copy2(src, dst)

            manifest_files.append({
                "path": rel,
                "bytes": dst.stat().st_size,
                "sha256": sha256_file(dst),
            })

    # Write Media/eclipse-version.txt release stamp
    stamp_rel = "Media/eclipse-version.txt"
    stamp_dst = output_title_dir / stamp_rel
    stamp_dst.parent.mkdir(parents=True, exist_ok=True)
    stamp_dst.write_text(release_version + "\n", encoding="utf-8", newline="\n")
    manifest_files = [m for m in manifest_files if m["path"] != stamp_rel]
    manifest_files.append({
        "path": stamp_rel,
        "bytes": stamp_dst.stat().st_size,
        "sha256": sha256_file(stamp_dst),
    })
    manifest_files.sort(key=lambda x: x["path"])

    usb_homebrew_dir: str | None = None
    if stage_usb_root is not None:
        usb_root = stage_usb_root.resolve()
        if not usb_root.is_dir():
            raise FileNotFoundError(f"USB root not mounted: {usb_root}")
        usb_target = usb_root / "homebrew/PPSA88018"
        if usb_target.exists():
            shutil.rmtree(usb_target)
        shutil.copytree(output_title_dir, usb_target)
        usb_homebrew_dir = str(usb_target)

    receipt = {
        "preparedUtc": datetime.now(timezone.utc).isoformat(),
        "format": "PS5 13.60 Loose Homebrew Folder (FSELF 0x1D3D154F --no-normalize + APR->pread 14-byte patch)",
        "destination": str(output_title_dir),
        "titleId": "PPSA88018",
        "contentId": "IV0000-PPSA88018_00-ECLIPSE000000000",
        "applicationDrmType": "free",
        "releaseVersion": release_version,
        "nativeToolSha256": tool_sha,
        "wrappedModules": wrapped_modules_report,
        "fileCount": len(manifest_files),
        "totalBytes": sum(m["bytes"] for m in manifest_files),
        "usbHomebrewPath": usb_homebrew_dir,
        "files": manifest_files,
    }
    (output_title_dir.parent / "PPSA88018-homebrew-1360-receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    return receipt


def deploy_to_console_via_ps5upload(
    prepared_folder: Path,
    ps5_addr: str | None = None,
    api_base: str = "http://127.0.0.1:19113",
    remote_dest: str = "/data/homebrew/PPSA88018",
) -> dict:
    def api_req(route: str, body: dict | None = None, query: dict | None = None, timeout: int = 30) -> dict:
        url = api_base + route
        if query:
            url += "?" + urllib.parse.urlencode(query)
        req = urllib.request.Request(
            url,
            data=None if body is None else json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)

    if not ps5_addr:
        settings_path = Path.home() / ".ps5upload/settings.json"
        if settings_path.is_file():
            st = json.loads(settings_path.read_text(encoding="utf-8"))
            host = st.get("ps5_host") or os.environ.get("ECLIPSE_PS5_HOST", "")
            port = st.get("ps5_port", 9113)
            ps5_addr = f"{host}:{port}"
        else:
            raise ValueError("--ps5-addr is required when ~/.ps5upload/settings.json is absent")

    procs = api_req("/api/ps5/process/list", query={"addr": ps5_addr}).get("processes", [])
    if any(p.get("title_id") == "PPSA88018" for p in procs):
        raise RuntimeError("Project Eclipse (PPSA88018) is currently running on the PS5; close it before updating.")

    receipt = api_req(
        "/api/transfer/dir-reconcile",
        body={
            "addr": ps5_addr,
            "dest_root": remote_dest,
            "src_dir": str(prepared_folder.resolve()),
            "mode": "safe",
            "streams": 4,
            "excludes": [],
            "bandwidth_cap_mbps": None,
        },
        timeout=45,
    )
    job_id = receipt["job_id"]
    deadline = time.monotonic() + 3600
    while time.monotonic() < deadline:
        job = api_req(f"/api/jobs/{job_id}")
        status = str(job.get("status", "")).lower()
        if status == "done":
            break
        if status in ("failed", "cancelled", "canceled"):
            raise RuntimeError(f"PS5Upload transfer failed: {job}")
        time.sleep(3)
    else:
        raise TimeoutError(f"PS5Upload transfer job {job_id} timed out")

    for mod_rel in sorted(WRAP_MODULES):
        api_req("/api/ps5/fs/chmod", body={"addr": ps5_addr, "path": f"{remote_dest}/{mod_rel}", "mode": "0755", "recursive": False})

    reg = api_req("/api/ps5/app/register", body={"addr": ps5_addr, "path": remote_dest, "patch_drm_type": False})
    return {"status": "deployed", "ps5Addr": ps5_addr, "remoteDest": remote_dest, "jobId": job_id, "register": reg}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=Path, required=True, help="Path to Unity PS5 Player/Build folder")
    parser.add_argument("--output", type=Path, default=PIPELINE_ROOT / "Output/Homebrew-1360/PPSA88018")
    parser.add_argument("--ps5-settings", type=Path, default=DEFAULT_PS5_SETTINGS)
    parser.add_argument("--release-version", default="1.1.3")
    parser.add_argument("--no-ordinary-files", action="store_true", help="Skip 14-byte APR->pread patch on eboot.bin")
    parser.add_argument("--stage-usb", type=Path, help="Also copy prepared folder to <USB>:\\homebrew\\PPSA88018")
    parser.add_argument("--deploy-console", action="store_true", help="Reconcile /data/homebrew/PPSA88018 over PS5Upload")
    parser.add_argument("--ps5-addr", help="PS5 host:port override for PS5Upload")
    parser.add_argument("--allow-smoke-minimal", action="store_true", help="Allow minimal smoke-test layout without global-metadata.dat")
    args = parser.parse_args()

    receipt = prepare_homebrew_folder(
        player_dir=args.player,
        output_title_dir=args.output,
        ps5_settings_dir=args.ps5_settings,
        release_version=args.release_version,
        ordinary_files=not args.no_ordinary_files,
        stage_usb_root=args.stage_usb,
        allow_smoke_minimal=args.allow_smoke_minimal,
    )
    deploy_res = None
    if args.deploy_console:
        deploy_res = deploy_to_console_via_ps5upload(args.output, ps5_addr=args.ps5_addr)

    print(json.dumps({
        "status": "ok",
        "destination": receipt["destination"],
        "fileCount": receipt["fileCount"],
        "totalBytes": receipt["totalBytes"],
        "wrappedModules": [m["path"] for m in receipt["wrappedModules"]],
        "usbHomebrewPath": receipt["usbHomebrewPath"],
        "consoleDeployment": deploy_res,
    }, indent=2))


if __name__ == "__main__":
    main()
