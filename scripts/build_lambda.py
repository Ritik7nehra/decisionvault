"""Build the AWS Lambda zip: pinned Linux packages plus the application and its migrations."""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_NAMES = {".DS_Store"}


def install_packages(target: Path) -> None:
    # Wheels for Lambda's Linux, whatever machine this runs on. Source builds are refused
    # because they would compile for the build machine instead.
    subprocess.run(
        [
            sys.executable, "-m", "pip", "install", "--quiet",
            "--requirement", str(ROOT / "requirements.txt"),
            "--constraint", str(ROOT / "requirements-lambda.txt"),
            "--target", str(target),
            "--platform", "manylinux2014_x86_64",
            "--platform", "manylinux_2_28_x86_64",
            "--implementation", "cp",
            "--python-version", "3.12",
            "--only-binary=:all:",
        ],
        check=True,
    )


def application_files() -> list[Path]:
    return [
        *(ROOT / "app").rglob("*"),
        *(ROOT / "migrations").glob("*.sql"),
        ROOT / "scripts" / "migrate.py",
    ]


def require_web_page() -> None:
    if not (ROOT / "app" / "static" / "index.html").is_file():
        raise SystemExit(
            "The web page is not built. Run: npm --prefix web ci && npm --prefix web run build"
        )


def build(output: Path, packages: Path) -> int:
    require_web_page()
    files = [(path, path.relative_to(packages)) for path in packages.rglob("*")]
    files += [(path, path.relative_to(ROOT)) for path in application_files()]
    files = [
        (path, name)
        for path, name in files
        if path.is_file()
        and path.suffix != ".pyc"
        and path.name not in SKIP_NAMES
        and "__pycache__" not in name.parts
    ]
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, name in sorted(files, key=lambda item: str(item[1])):
            archive.write(path, str(name))
    return len(files)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--packages", type=Path, help="already installed packages to reuse")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as scratch:
        packages = args.packages
        if packages is None:
            packages = Path(scratch)
            install_packages(packages)
        count = build(args.output, packages.resolve())
    print(f"{args.output}: {count} files, {args.output.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
