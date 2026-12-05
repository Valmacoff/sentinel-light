#!/usr/bin/env python3
"""Build a public release archive from an explicit source allow-list.

Unknown files are never included. Symlinks at allow-listed paths are rejected.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import tempfile
import zipfile

RELEASE_FILES = (
    ".gitignore",
    ".github/workflows/test.yml",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "Makefile",
    "README.md",
    "README.ru.md",
    "SECURITY.md",
    "VERSION",
    "app/admin_auth.py",
    "app/auth_lock.py",
    "app/app.js",
    "app/config.example.json",
    "app/index.html",
    "app/i18n.js",
    "app/server.py",
    "app/session_store.py",
    "app/styles.css",
    "app/assets/default-logo.svg",
    "docs/api.md",
    "docs/data-lifecycle.md",
    "docs/monitor-dsl.md",
    "install.sh",
    "package.sh",
    "requirements.txt",
    "reset-admin.sh",
    "tests/test_smoke.py",
    "tools/manage_admin.py",
    "tools/package_release.py",
    "uninstall.sh",
    "update.sh",
    "valmac-dashboard.service",
)


def _regular_file_without_symlink(root: pathlib.Path, relative: str) -> pathlib.Path:
    candidate = root
    for part in pathlib.PurePosixPath(relative).parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise ValueError(f"Refusing symbolic link in release input: {relative}")
    if not candidate.is_file():
        raise ValueError(f"Missing required release file: {relative}")
    info = candidate.lstat()
    if info.st_nlink != 1:
        raise ValueError(f"Refusing hard-linked release input: {relative}")
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as error:
        raise ValueError(f"Release input escapes source directory: {relative}") from error
    return resolved


def build_release(source_root: pathlib.Path, output_file: pathlib.Path) -> pathlib.Path:
    root = source_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Source root must be a directory")
    output = output_file.absolute()
    output.parent.mkdir(parents=True, exist_ok=True)
    resolved_parent = output.parent.resolve(strict=True)
    if resolved_parent != output.parent or not resolved_parent.is_dir():
        raise ValueError("Refusing a symlinked or invalid release output directory")
    output = resolved_parent / output.name
    try:
        output_relative = output.relative_to(root).as_posix()
    except ValueError:
        output_relative = None
    if output_relative in RELEASE_FILES:
        raise ValueError("Release output must not overwrite an allow-listed source file")
    if output.exists() or output.is_symlink():
        output_info = output.lstat()
        if not output.is_file() or output.is_symlink() or output_info.st_nlink != 1:
            raise ValueError("Refusing to overwrite a non-regular, symlink, or hard-linked output")

    files = [(relative, _regular_file_without_symlink(root, relative)) for relative in RELEASE_FILES]
    fd, temporary_name = tempfile.mkstemp(prefix=".sentinel-release-", suffix=".zip", dir=resolved_parent)
    os.close(fd)
    temporary = pathlib.Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for relative, source in files:
                member = (pathlib.PurePosixPath("sentinel-light") / relative).as_posix()
                if member.startswith("/") or ".." in pathlib.PurePosixPath(member).parts:
                    raise ValueError(f"Unsafe archive member path: {member}")
                archive.write(source, member)
        # Verify the completed archive contains exactly the allow-listed members.
        expected = {(pathlib.PurePosixPath("sentinel-light") / name).as_posix() for name in RELEASE_FILES}
        with zipfile.ZipFile(temporary, "r") as archive:
            actual = set(archive.namelist())
            bad = archive.testzip()
            if bad is not None:
                raise ValueError(f"Corrupt archive member: {bad}")
            if actual != expected:
                raise ValueError("Archive member list does not match the release allow-list")
        os.replace(temporary, output)
        return output
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=pathlib.Path, required=True)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()
    print(build_release(args.root, args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
