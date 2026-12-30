"""Сборка релизного ZIP из onedir-каталога ZapretSmooth.

Используется локально и в GitHub Actions. Версия берётся из smooth/updates.py.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Консоль GitHub Actions на английской Windows использует cp1252.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def app_version() -> str:
    text = (ROOT / "smooth" / "updates.py").read_text(encoding="utf8")
    match = re.search(r"^APP_VERSION\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
    if not match:
        raise SystemExit("APP_VERSION не найден в smooth/updates.py")
    return match.group(1)


def check_version(tag: str) -> None:
    number = tag.strip().lstrip("vV")
    expected = app_version()
    if number != expected:
        raise SystemExit(f"Тег {tag!r} не совпадает с версией приложения {expected!r}")
    print(f"Версия подтверждена: {expected}")


def package(dist: Path, output: Path) -> None:
    dist = dist.resolve()
    output = output.resolve()
    if not (dist / "ZapretSmooth.exe").is_file() or not (dist / "_internal").is_dir():
        raise SystemExit("Нужна onedir-сборка: ZapretSmooth.exe и каталог _internal рядом")
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(dist.rglob("*")):
            if path.is_file() and path.resolve() != output:
                archive.write(path, path.relative_to(dist).as_posix())
    data = output.read_bytes()
    print(f"ZIP: {output}")
    print(f"Размер: {len(data)} байт")
    print(f"SHA-256: {hashlib.sha256(data).hexdigest().upper()}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Упаковка релиза Zapret Lite Smooth")
    parser.add_argument("--version", action="store_true", help="показать версию приложения")
    parser.add_argument("--check-version", metavar="TAG", help="проверить соответствие тега версии")
    parser.add_argument("--dist", default="dist/ZapretSmooth", help="каталог onedir-сборки")
    parser.add_argument("--output", help="путь к итоговому ZIP")
    args = parser.parse_args(argv)
    if args.version:
        print(app_version())
        return 0
    if args.check_version:
        check_version(args.check_version)
        return 0
    version = app_version()
    output = Path(args.output) if args.output else Path("dist") / f"Zapret-Smooth-{version}.zip"
    package(Path(args.dist), output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
