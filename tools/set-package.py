#!/usr/bin/env python3
"""Fill each entry's `package` / `packages` blocks from built `.app` artifacts.

Unsigned packages are fine (figcraft ships the same: `acowork-pack-app` output,
no signing block — install then needs `apps.allow_unsigned = true` or
`dev_mode`). What the entry must carry is the exact asset the release holds:

    <dir>/<app>-<version>-<platform>.app
    → https://github.com/acowork/<app>-app/releases/download/v<version>-acowork/<app>-<version>-<platform>.app.zip

One publisher, one app, several binaries is the normal case, so every platform
that has an artifact on disk goes into `packages`, keyed by its platform token.
`package` stays as the primary build — today the Windows one — because a client
that predates the `packages` map reads only that field, and dropping it would
take the entry away from those installs.

Usage:
    python tools/set-package.py --dir ../build/packages [--dry-run]

Only apps whose artifact is actually present are touched, so it is safe to run
once per app as each one finishes — and safe to run again when a second
platform's artifact lands.
"""

import argparse
import hashlib
import io
import json
import pathlib
import shutil
import sys

GALLERY = pathlib.Path(__file__).resolve().parent.parent / "apps" / "acowork"
REPO_OWNER = "acowork"
# The platform whose build `package` points at, for catalogs read by a client
# that does not know about `packages` yet.
PRIMARY_PLATFORM = "windows-x86_64"
KNOWN_PLATFORMS = ("windows-x86_64", "linux-x86_64", "macos-aarch64", "macos-x86_64")


def package_block(app: str, version: str, artifact: pathlib.Path, platform: str) -> dict:
    data = artifact.read_bytes()
    # The release asset is the `.app` renamed to `.app.zip` — no second compression:
    # install-url hashes the downloaded bytes, which are exactly the `.app` bytes.
    shutil.copyfile(artifact, pathlib.Path(str(artifact) + ".zip"))
    return {
        "url": (
            f"https://github.com/{REPO_OWNER}/{app}-app/releases/download/"
            f"v{version}-acowork/{app}-{version}-{platform}.app.zip"
        ),
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
        "platforms": [platform],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="directory holding the built .app files")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    art_dir = pathlib.Path(args.dir)

    touched = 0
    for entry in sorted(GALLERY.iterdir()):
        manifest_path = entry / "gallery.json"
        if not manifest_path.is_file():
            continue
        manifest = json.load(io.open(manifest_path, encoding="utf-8"))
        app = manifest["id"]
        version = manifest["latest_version"]

        builds: dict[str, dict] = {}
        for platform in KNOWN_PLATFORMS:
            artifact = art_dir / f"{app}-{version}-{platform}.app"
            if artifact.is_file():
                builds[platform] = package_block(app, version, artifact, platform)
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
        print(f"no artifacts found in {art_dir}", file=sys.stderr)
        return 1
    print(f"{touched} entr{'y' if touched == 1 else 'ies'} updated" + (" (dry run)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())