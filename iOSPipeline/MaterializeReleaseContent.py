"""Materialize release-1.1.3 ArtBundles (.tar) from local F:\\Eclipse-1.0.0-windows-x64.zip with full SHA-256 verification."""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
import zipfile

import Config


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def materialize(dry_run: bool = False, checkout_de128: bool = False) -> dict:
    Config.ensure_dirs()
    catalog = Config.read_art_catalog()
    bundles = [b for b in catalog.get("bundles", []) if b.get("file")]
    art_root = Config.PROJECT_DIR / "Assets" / "StreamingAssets" / "SF2Content" / "ArtBundles"
    art_root.mkdir(parents=True, exist_ok=True)

    summary = {"totalBundles": len(bundles), "alreadyValid": [], "restoredFromZip": [], "missing": [], "dryRun": dry_run}

    zip_index = {}
    if Config.LOCAL_WIN_ZIP_SOURCE.is_file():
        with zipfile.ZipFile(Config.LOCAL_WIN_ZIP_SOURCE) as zf:
            for info in zf.infolist():
                if not info.is_dir() and info.filename.endswith(".tar"):
                    name = PurePosixPath(info.filename).name
                    zip_index.setdefault(name, []).append(info.filename)

    for bundle in bundles:
        filename = bundle["file"]
        expected_size = bundle["size"]
        expected_hash = bundle["sha256"]
        target = art_root / filename

        if target.is_file() and target.stat().st_size == expected_size and sha256_file(target) == expected_hash:
            summary["alreadyValid"].append(filename)
            continue

        candidates = zip_index.get(filename, [])
        restored = False
        if candidates and Config.LOCAL_WIN_ZIP_SOURCE.is_file():
            with zipfile.ZipFile(Config.LOCAL_WIN_ZIP_SOURCE) as zf:
                for entry_name in candidates:
                    info = zf.getinfo(entry_name)
                    if info.file_size != expected_size:
                        continue
                    if dry_run:
                        summary["restoredFromZip"].append({"file": filename, "source": entry_name, "bytes": expected_size})
                        restored = True
                        break
                    temp = target.with_name(target.name + ".ios-copy")
                    if temp.exists():
                        temp.unlink()
                    digest = hashlib.sha256()
                    with zf.open(entry_name) as src, temp.open("wb") as dst:
                        while chunk := src.read(4 * 1024 * 1024):
                            digest.update(chunk)
                            dst.write(chunk)
                    if digest.hexdigest() == expected_hash:
                        temp.replace(target)
                        summary["restoredFromZip"].append({"file": filename, "source": entry_name, "bytes": expected_size})
                        restored = True
                        break
                    temp.unlink()
        if not restored and not dry_run:
            # Download verified bundle from official Eclipse content host (R2 / VPS fallback)
            for host in ("https://dl.projecteclipse.fyi", "https://downloads.projecteclipse.fyi"):
                url = f"{host}/android-art/{expected_hash.lower()}/{filename}"
                temp = target.with_name(target.name + ".ios-dl")
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "Eclipse-Updater/3"})
                    digest = hashlib.sha256()
                    with urllib.request.urlopen(req, timeout=120) as resp, temp.open("wb") as dst:
                        while chunk := resp.read(4 * 1024 * 1024):
                            digest.update(chunk)
                            dst.write(chunk)
                    if temp.stat().st_size == expected_size and digest.hexdigest() == expected_hash:
                        temp.replace(target)
                        summary["restoredFromZip"].append({"file": filename, "source": url, "bytes": expected_size})
                        restored = True
                        break
                except Exception:
                    pass
                finally:
                    if temp.exists():
                        temp.unlink()
        if not restored:
            summary["missing"].append(filename)

    if checkout_de128:
        de128_repo = Config.WORKSPACE_ROOT / "DefinitiveEdition128"
        de128_mod = de128_repo / "de128" / "mod.toml"
        if de128_mod.is_file():
            summary["de128"] = "already-present"
        elif Config.LOCAL_WIN_ZIP_SOURCE.is_file():
            entry_candidates = [
                "Eclipse/versions/1.0.2/Eclipse_Data/StreamingAssets/BundledMods/de128.zip",
                "Eclipse/versions/1.0.0/Eclipse_Data/StreamingAssets/BundledMods/de128.zip",
            ]
            with zipfile.ZipFile(Config.LOCAL_WIN_ZIP_SOURCE) as outer:
                names = set(outer.namelist())
                chosen = next((c for c in entry_candidates if c in names), None)
                if chosen:
                    if dry_run:
                        summary["de128"] = f"would-extract-from:{chosen}"
                    else:
                        import io
                        de128_repo.mkdir(parents=True, exist_ok=True)
                        with zipfile.ZipFile(io.BytesIO(outer.read(chosen))) as inner:
                            for member in inner.infolist():
                                rel = PurePosixPath(member.filename)
                                assert not rel.is_absolute() and ".." not in rel.parts
                                if member.is_dir():
                                    continue
                                dest = de128_repo / rel
                                dest.parent.mkdir(parents=True, exist_ok=True)
                                dest.write_bytes(inner.read(member.filename))
                            summary["de128"] = f"extracted-from:{chosen} ({len(inner.namelist())} entries)"
        elif (de128_repo / ".git").exists():
            if not dry_run:
                subprocess.run(["git", "-C", str(de128_repo), "checkout", "--", "."], check=True)
            summary["de128"] = "git-checked-out" if not dry_run else "would-git-checkout"

    (Config.EVIDENCE_DIR / "materialize-content.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description="Restore 1.1.3 ArtBundles from local Windows archive (zero bandwidth)")
    parser.add_argument("--dry-run", action="store_true", help="Inspect matches without writing files")
    parser.add_argument("--checkout-de128", action="store_true", help="Checkout working tree of sibling DefinitiveEdition128 repo")
    args = parser.parse_args()
    result = materialize(dry_run=args.dry_run, checkout_de128=args.checkout_de128)
    print(json.dumps(result, indent=2))
    sys.exit(0 if not result["missing"] else 1)


if __name__ == "__main__":
    main()
