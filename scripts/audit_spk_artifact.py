"""Audit both bundled Python architectures in a Synology SPK.

Usage: python scripts/audit_spk_artifact.py <spk-glob> [--strict] [--max-mb N]
Exit 0 when the package passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import glob
import sys
import tarfile
from pathlib import Path

from audit_build_artifact import (
    RICH_GROUP_TOP_DIRS,
    _vr_assets_check,  # noqa: PLC2701 - shared asset check
    add_vendor_arguments,
    vendor_check,
    vendor_hash,
    vendor_manifest_argument,
    rich_group_dist_info_dirs,
)


ARCHS = ("aarch64", "x86_64")
MIN_DIST_INFO_RATIO = 0.5
SLIM_LEFTOVER_PREFIXES = (
    "lib/libpython3",
    "lib/python3.12/tkinter",
    "lib/python3.12/lib-dynload/_tkinter",
    "lib/libtcl",
    "lib/libtk",
)


def slim_leftovers(names, arch_prefix) -> list[str]:
    leftovers = []
    for name in names:
        if not name.startswith(arch_prefix):
            continue
        rel = name[len(arch_prefix):]
        if rel.startswith(SLIM_LEFTOVER_PREFIXES):
            leftovers.append(rel)
    return sorted(leftovers)


def audit(spk_path: str | Path, strict: bool = False, max_mb: float | None = None, vendor_manifest: str | Path | None = None) -> tuple[int, list[str]]:
    """Return an exit code and findings; all checks hard-fail regardless of strict."""
    path = Path(spk_path)
    messages: list[str] = []
    hashes = {}
    try:
        with tarfile.open(path, "r:*") as spk:
            member = spk.extractfile("package.tgz")
            if member is None:
                raise ValueError("package.tgz is missing")
            with member, tarfile.open(fileobj=member, mode="r|gz") as package:
                members = {}
                for item in package:
                    name = item.name.removeprefix("./").rstrip("/")
                    members[name] = item
                    if vendor_manifest is not None and not item.isdir():
                        vendor_hash(name, item.isfile(), package.extractfile(item) if item.isfile() and "/vendor/" in name else None, hashes)
    except (OSError, tarfile.TarError, ValueError, KeyError) as exc:
        return 1, [f"[FAIL] Invalid SPK {path.name}: {exc}"]

    size_mb = path.stat().st_size / (1024 * 1024)
    if max_mb is not None and size_mb > max_mb:
        messages.append(f"[FAIL] SPK exceeds size ceiling: {size_mb:.1f} MB > {max_mb} MB")

    missing: list[str] = []
    counts: dict[str, int] = {}
    for arch in ARCHS:
        prefix = f"python-{arch}/"
        binary = members.get(f"{prefix}bin/python3")
        executable = members.get(f"{prefix}bin/python3.12")
        if (
            binary is None
            or not (binary.isfile() or binary.issym())
            or executable is None
            or not executable.isfile()
        ):
            missing.append(arch)
        slim = slim_leftovers(members, prefix)
        if slim:
            messages.append(
                f"[FAIL] {arch}: {len(slim)} slimmed-out leftover(s) in python tree, "
                f"e.g. {', '.join(slim[:5])}"
            )
        site_prefix = f"{prefix}lib/python3.12/site-packages/"
        top_names = {
            name[len(site_prefix):].split("/", 1)[0]
            for name in members
            if name.startswith(site_prefix) and len(name[len(site_prefix):].split("/", 1)[0]) > 0
        }
        leftovers = sorted(RICH_GROUP_TOP_DIRS & top_names) + rich_group_dist_info_dirs(top_names)
        for leftover in leftovers:
            messages.append(f"[FAIL] {arch}: leftover rich-group '{leftover}' in site-packages")
        counts[arch] = len({
            name[len(site_prefix):].split("/", 1)[0]
            for name in members
            if name.startswith(site_prefix)
            and name[len(site_prefix):].split("/", 1)[0].endswith(".dist-info")
        })
        if counts[arch] == 0 and arch not in missing:
            messages.append(f"[FAIL] {arch}: site-packages has no dist-info directories")

    if missing:
        messages.append(f"[FAIL] Missing Python interpreter for: {', '.join(missing)}")
    if all(counts.values()):
        ratio = min(counts.values()) / max(counts.values())
        if ratio < MIN_DIST_INFO_RATIO:
            messages.append(
                f"[FAIL] site-packages dist-info count differs too much: "
                f"aarch64={counts['aarch64']}, x86_64={counts['x86_64']} "
                f"(ratio {ratio:.2f} < {MIN_DIST_INFO_RATIO:.2f})"
            )

    # Shared VR check; member names already drop ./ and /
    messages.extend(
        _vr_assets_check((name, member.size) for name, member in members.items())
    )

    if vendor_manifest is not None:
        messages.extend(vendor_check(vendor_manifest, hashes))

    if any(m.startswith("[FAIL]") for m in messages):
        return 1, messages
    if max_mb is not None:
        messages.append(f"[OK  ] Size within ceiling ({size_mb:.1f} MB <= {max_mb} MB)")
    return 0, messages + [
        f"[OK] {path.name}: both interpreters present; "
        f"dist-info counts aarch64={counts['aarch64']}, x86_64={counts['x86_64']}"
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spk_glob", help="Glob matching exactly one SPK")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Compatibility with audit_build_artifact.py; all checks already hard-fail",
    )
    parser.add_argument("--max-mb", type=float, default=None)
    add_vendor_arguments(parser)
    args = parser.parse_args(argv)
    matches = glob.glob(args.spk_glob)
    if len(matches) != 1:
        print(f"[FAIL] Expected exactly one SPK, got {len(matches)}: {args.spk_glob}")
        return 1
    code, messages = audit(matches[0], args.strict, args.max_mb, vendor_manifest_argument(args))
    for message in messages:
        print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
