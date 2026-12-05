"""Upload verified chunked native Xcode inputs to private <private-ios-ci-repo> release."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess
import sys

import Config


def upload_inputs(directory: Path, tag: str) -> dict:
    Config.ensure_dirs()
    gh = str(Config.find_gh())
    repo = Config.CI_REPO
    directory = Path(directory).resolve()
    assert re.fullmatch(r"ios-input-[a-zA-Z0-9-]+", tag), f"Invalid input tag (must match workflow regex): {tag}"

    def call(*args):
        return subprocess.run([gh, *args], capture_output=True, text=True)

    def api(endpoint):
        result = call("api", endpoint)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or f"gh api {endpoint} failed")
        return json.loads(result.stdout)

    assert api("repos/" + repo)["private"] is True, "REFUSING TO UPLOAD: repository is not private!"

    raw = (directory / "input-manifest.json").read_bytes()
    manifest_hash = hashlib.sha256(raw).hexdigest()
    manifest = json.loads(raw)

    expected = {}
    for name in ("input-manifest.json", "unity-data-manifest.json", "ios-source-overlay.zip", "ios-source-receipt.json"):
        path = directory / name
        with path.open("rb") as stream:
            expected[name] = {"sha256": hashlib.file_digest(stream, "sha256").hexdigest(), "bytes": path.stat().st_size}
    for index, part in enumerate(manifest["parts"], 1):
        assert part["name"] == f"xcode.zip.part{index:03d}"
        expected[part["name"]] = part

    endpoint = f"repos/{repo}/releases/tags/{tag}"
    lookup = call("api", endpoint)
    if lookup.returncode:
        assert "HTTP 404" in lookup.stderr, lookup.stderr
        notes = Config.EVIDENCE_DIR / f"{tag}-notes.txt"
        notes.write_text(
            f"Private native iOS compilation input for Project Eclipse {Config.RELEASE_VERSION}.\n\n"
            f"Source commit: {manifest['sourceCommit']}\n"
            f"Input manifest SHA256: {manifest_hash}\n\n"
            "All native code is compiled with Xcode on macOS. Hash-pinned Unity Data is restored locally before IPA delivery.\n",
            encoding="utf-8",
        )
        created = call(
            "release", "create", tag,
            "--repo", repo,
            "--target", "main",
            "--prerelease",
            "--title", "iOS native input " + tag.removeprefix("ios-input-"),
            "--notes-file", str(notes),
        )
        assert created.returncode == 0, created.stderr
        print(created.stdout.strip(), flush=True)

    release = api(endpoint)
    verified = {}
    for name, entry in expected.items():
        assets = {a["name"]: a for a in release["assets"]}
        if name not in assets:
            result = call("release", "upload", tag, "--repo", repo, str(directory / name))
            release = api(endpoint)
            assets = {a["name"]: a for a in release["assets"]}
            if name not in assets:
                raise RuntimeError(f"Upload failed for {name}: {result.stderr}")
        asset = assets[name]
        assert asset["state"] == "uploaded" and asset["size"] == entry["bytes"], f"Size/state mismatch: {name}"
        if asset.get("digest"):
            assert asset["digest"] == "sha256:" + entry["sha256"], f"Server digest mismatch for {name}"
        verified[name] = {"id": asset["id"], "bytes": asset["size"], "sha256": entry["sha256"]}
        print(f"Verified {len(verified)}/{len(expected)}: {name}", flush=True)
        release = api(endpoint)

    proof = {
        "repository": repo,
        "private": True,
        "tag": tag,
        "directory": str(directory),
        "url": release["html_url"],
        "manifestSha256": manifest_hash,
        "verifiedAssets": verified,
        "complete": True,
    }
    (Config.EVIDENCE_DIR / "private-input-upload.json").write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(json.dumps({"complete": True, "tag": tag, "manifestSha256": manifest_hash, "assets": len(verified)}, indent=2))
    return proof


def main():
    parser = argparse.ArgumentParser(description="Upload chunked iOS native inputs to private GitHub release")
    parser.add_argument("--directory", help="Path to packaged inputs directory (defaults to native-input-package.json)")
    parser.add_argument("--tag", help="Release tag matching ^ios-input-[a-zA-Z0-9-]+$")
    args = parser.parse_args()

    pkg = json.loads((Config.EVIDENCE_DIR / "native-input-package.json").read_text(encoding="utf-8"))
    directory = Path(args.directory) if args.directory else Path(pkg["directory"])
    if args.tag:
        tag = args.tag
    else:
        receipt = json.loads((Config.EVIDENCE_DIR / "ios-export.json").read_text(encoding="utf-8"))
        # Note workflow regex ^ios-input-[a-zA-Z0-9-]+$ disallows dots! Use 1-1-3 instead of 1.1.3.
        ver_slug = (receipt.get("releaseVersion") or Config.RELEASE_VERSION).replace(".", "-")
        tag = f"ios-input-{ver_slug}-{receipt['sourceCommit'][:8]}-001"
    upload_inputs(directory, tag)


if __name__ == "__main__":
    main()
