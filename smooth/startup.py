import sys, subprocess
from pathlib import Path
AUTOSTART_TASK = "Zapret Lite Smooth"


def _autostart_target() -> tuple[Path, list[str]]:
    """Путь к программе и аргументы для запуска при входе в Windows."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve(), ["--autostart"]
    exe = Path(sys.executable).resolve()
    pyw = exe.with_name("pythonw.exe")
    if pyw.is_file():
        exe = pyw
    return exe, [str(Path(__file__).resolve().parents[1] / "app.py"), "--autostart"]


def autostart_command() -> str:
    exe, args = _autostart_target()
    return " ".join(f'"{part}"' for part in [str(exe), *args])


def _decode_console(data: bytes) -> str:
    for enc in ("utf-8", "utf-16", "oem", "mbcs"):
        try:
            text = data.decode(enc)
        except Exception:
            continue
        if "<Task" in text or "--autostart" in text or not text.strip():
            return text
    return data.decode("utf-8", errors="replace")


def _schtasks(*args: str, timeout: float = 20.0):
    flags = 0x08000000 if sys.platform == "win32" else 0
    return subprocess.run(
        ["schtasks", *args], capture_output=True, timeout=timeout,
        creationflags=flags, check=False,
    )


def autostart_enabled() -> bool:
    """Включён ли автозапуск (задача планировщика «Zapret Lite»)."""
    if sys.platform != "win32":
        return False
    try:
        return _schtasks("/Query", "/TN", AUTOSTART_TASK).returncode == 0
    except Exception:
        return False


def autostart_is_current() -> bool:
    """Указывает ли задача на этот exe и аргумент --autostart."""
    if sys.platform != "win32":
        return False
    try:
        res = _schtasks("/Query", "/TN", AUTOSTART_TASK, "/XML")
        if res.returncode != 0:
            return False
        xml = _decode_console(res.stdout)
    except Exception:
        return False
    exe, args = _autostart_target()
    return str(exe) in xml and all(arg in xml for arg in args)


def set_autostart(enabled: bool) -> tuple[bool, str]:
    """Включает/выключает автозапуск при входе в Windows (без UAC при старте)."""
    if sys.platform != "win32":
        return False, "автозапуск поддерживается только в Windows"
    try:
        if enabled:
            res = _schtasks(
                "/Create", "/TN", AUTOSTART_TASK, "/TR", autostart_command(),
                "/SC", "ONLOGON", "/RL", "HIGHEST", "/F",
            )
            ok = res.returncode == 0 and autostart_enabled() and autostart_is_current()
        else:
            res = _schtasks("/Delete", "/TN", AUTOSTART_TASK, "/F")
            ok = not autostart_enabled()
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    if ok:
        return True, ""
    detail = _decode_console(res.stderr or res.stdout).strip()
    return False, detail or f"код {res.returncode}"


def reconcile_autostart() -> tuple[bool, str]:
    """Проверяет задачу при запуске и обновляет устаревший путь к exe."""
    if not autostart_enabled():
        return False, ""
    if autostart_is_current():
        return True, ""
    ok, msg = set_autostart(True)
    if ok and autostart_is_current():
        return True, "Задача автозапуска обновлена под текущий путь"
    return False, "Автозапуск указывает на старый путь" + (f": {msg}" if msg else "")


