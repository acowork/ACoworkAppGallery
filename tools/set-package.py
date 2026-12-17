#!/usr/bin/env python3
"""Fill each entry's `package` / `packages` blocks from the GitHub release.

The release is the source of truth: the three platform builds are made on three
different machines and only meet there, so nothing is read from a local build
directory. `size` and `digest` (sha256) come from the release assets API — no
asset is downloaded.

Unsigned packages are fine (figcraft ships the same: `acowork-pack-app` output,
no signing block — install then needs `apps.allow_unsigned = true` or
`dev_mode`). What the entry must carry is the exact asset the release holds:

    <app>-<version>-<platform>.app.zip
    → https://github.com/acowork/<app>-app/releases/download/v<version>-acowork/...

One publisher, one app, several binaries is the normal case, so every platform
asset the release carries goes into `packages`, keyed by its platform token.
`package` stays as the primary build — today the Windows one — because a client
that predates the `packages` map reads only that field, and dropping it would
take the entry away from those installs.

Usage:
    python tools/set-package.py [--dry-run]
    GITHUB_TOKEN=... python tools/set-package.py     # only if rate-limited

Needs the release to exist and hold the asset: upload the Linux build to
`v<version>-acowork` first, then run this.
"""

import argparse
import io
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

GALLERY = pathlib.Path(__file__).resolve().parent.parent / "apps" / "acowork"
REPO_OWNER = "acowork"
# The platform whose build `package` points at, for catalogs read by a client
# that does not know about `packages` yet.
PRIMARY_PLATFORM = "windows-x86_64"
KNOWN_PLATFORMS = ("windows-x86_64", "linux-x86_64", "macos-aarch64", "macos-x86_64")


def release_assets(app: str, version: str) -> list[dict]:
    """The assets of `v<version>-acowork`, or an empty list when there is no such release."""
    url = f"https://api.github.com/repos/{REPO_OWNER}/{app}-app/releases/tags/v{version}-acowork"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp).get("assets", [])
    except urllib.error.HTTPError as e:
        print(f"{app} {version}: release v{version}-acowork not readable ({e.code})", file=sys.stderr)
        return []
    except urllib.error.URLError as e:
        print(f"{app} {version}: cannot reach GitHub ({e.reason})", file=sys.stderr)
        return []


def package_block(app: str, version: str, asset: dict, platform: str) -> dict:
    digest = (asset.get("digest") or "").lower()
    if not digest.startswith("sha256:"):
        raise SystemExit(
            f"{asset['name']}: the release asset carries no sha256 digest — "
            "re-upload it, or the catalog would publish an unverified checksum"
        )
    return {
        "url": asset["browser_download_url"],
        "sha256": digest[len("sha256:"):],
        "size_bytes": asset["size"],
        "platforms": [platform],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    touched = 0
    for entry in sorted(GALLERY.iterdir()):
        manifest_path = entry / "gallery.json"
        if not manifest_path.is_file():
            continue
        manifest = json.load(io.open(manifest_path, encoding="utf-8"))
        app = manifest["id"]
        version = manifest["latest_version"]

        assets = {a["name"]: a for a in release_assets(app, version)}
        builds: dict[str, dict] = {}
        for platform in KNOWN_PLATFORMS:
            asset = assets.get(f"{app}-{version}-{platform}.app.zip")
            if asset:
                builds[platform] = package_block(app, version, asset, platform)
        if not builds:
            continue

        # Keep the primary where it already points when that platform is still
        # present; otherwise fall back to the Windows build, then to whatever is
        # the only one there.
        previous = (manifest.get("package") or {}).get("platforms") or []
        primary = next((p for p in previous if p in builds), None)
        if primary is None:
            primary = PRIMARY_PLATFORM if PRIMARY_PLATFORM in builds else next(iter(builds))

        manifest["package"] = builds[primary]
        manifest["packages"] = builds
        for platform, block in sorted(builds.items()):
            print(f"{app} {version} [{platform}]: {block['size_bytes']} bytes, sha256 {block['sha256']}")
        print(f"  primary: {primary}")
        if not args.dry_run:
            io.open(manifest_path, "w", encoding="utf-8", newline="\n").write(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
            )
        touched += 1

    if not touched:
        print("no release assets found for any entry", file=sys.stderr)
        return 1
    print(f"{touched} entr{'y' if touched == 1 else 'ies'} updated" + (" (dry run)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
