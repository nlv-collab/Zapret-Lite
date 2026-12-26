# -*- coding: utf-8 -*-
"""Zapret Lite — небольшой менеджер обхода DPI для zapret 2.0.0 (winws2).

Особенности:
  * один переключатель Discord (выкл. — Discord не обрабатывается zapret);
  * YouTube, Instagram и Twitch включены постоянно;
  * ручной выбор стратегии + однократный автоподбор по проверке YouTube;
  * собственные рабочие списки, оригинальные BAT-файлы не изменяются.

Требует прав администратора (манифест --uac-admin).
"""
from __future__ import annotations

import ctypes
import datetime as _dt
import json
import os
import queue
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

try:  # Трей: при отсутствии pystray программа работает и без него.
    import pystray
    from PIL import Image as _PilImage

    TRAY_AVAILABLE = True
except Exception:  # noqa: BLE001
    pystray = None  # type: ignore[assignment]
    _PilImage = None  # type: ignore[assignment]
    TRAY_AVAILABLE = False

APP_NAME = "Zapret Lite"
APP_VERSION = "1.5.0"
GITHUB_URL = "https://github.com/nlv-collab/Zapret-Lite"
DEFAULT_ROOT_NAME = "zapret-discord-youtube-2.0.0"
BUNDLED_ZAPRET_NAME = "zapret_base"
BUNDLED_ZAPRET_VERSION = "2.0.0-lite1"
# ASCII-путь без кириллицы (winws2/cygwin плохо переносят не-ASCII пути).
PROGRAM_DATA = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
BUNDLED_ZAPRET_INSTALL = PROGRAM_DATA / "ZapretLite" / "zapret"

LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
APP_DATA = LOCALAPPDATA / "ZapretLite"
CONFIG_PATH = APP_DATA / "config.json"
RUNTIME_DIR = APP_DATA / "runtime"
LOG_DIR = APP_DATA / "logs"
SELFTEST_PATH = APP_DATA / "selftest.txt"

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200

# ---------------------------------------------------------------------------
# Домены по сервисам
# ---------------------------------------------------------------------------

# Технические домены из оригинального list-general.txt (DNS/Cloudflare).
TECH_DOMAINS = [
    "^dns.google",
    "^dns.quad9.net",
    "^dns.nextdns.io",
    "^doh.opendns.com",
    "^doh.cleanbrowsing.org",
    "^freedns.controld.com",
    "^wikimedia-dns.org",
    "^cloudflare-dns.com",
    "cloudflare-ech.com",
    "encryptedsni.com",
    "cloudflareaccess.com",
    "cloudflareapps.com",
    "cloudflarebolt.com",
    "cloudflareclient.com",
    "cloudflareinsights.com",
    "cloudflareok.com",
    "cloudflarepartners.com",
    "cloudflareportal.com",
    "cloudflarepreview.com",
    "cloudflareresolve.com",
    "cloudflaressl.com",
    "cloudflarestatus.com",
    "cloudflarestorage.com",
    "cloudflarestream.com",
    "cloudflaretest.com",
    "cloudfront.net",
]

# Discord из list-general.txt, list-google.txt и списка исключений.
DISCORD_DOMAINS = [
    "dis.gd",
    "discord-attachments-uploads-prd.storage.googleapis.com",
    "discord.app",
    "discord.co",
    "discord.com",
    "discord.design",
    "discord.dev",
    "discord.gift",
    "discord.gifts",
    "discord.gg",
    "discord.media",
    "discord.new",
    "discord.store",
    "discord.status",
    "discord-activities.com",
    "discordactivities.com",
    "discordapp.com",
    "discordapp.net",
    "discordcdn.com",
    "discordmerch.com",
    "discordpartygames.com",
    "discordsays.com",
    "discordsez.com",
    "discordstatus.com",
    "stable.dl2.discordapp.net",
]

# Twitch и связанные расширения/плееры.
TWITCH_DOMAINS = [
    "twitch.tv",
    "ttvnw.net",
    "jtvnw.net",
    "live-video.net",
    "zendesk.com",
    "frankerfacez.com",
    "ffzap.com",
    "betterttv.net",
    "7tv.app",
    "7tv.io",
    "klipy.com",
]

INSTAGRAM_DOMAINS = [
    "instagram.com",
    "www.instagram.com",
    "i.instagram.com",
    "cdninstagram.com",
    "scontent.cdninstagram.com",
    "instagramstatic-a.akamaihd.net",
]

# list-google.txt без discord-строки stable.dl2.discordapp.net.
YOUTUBE_GOOGLE_DOMAINS = [
    "yt3.ggpht.com",
    "yt4.ggpht.com",
    "yt3.googleusercontent.com",
    "googlevideo.com",
    "jnn-pa.googleapis.com",
    "wide-youtube.l.google.com",
    "youtube-nocookie.com",
    "youtube-ui.l.google.com",
    "youtube.com",
    "youtubeembeddedplayer.googleapis.com",
    "youtubekids.com",
    "youtube.googleapis.com",
    "youtubei.googleapis.com",
    "youtu.be",
    "yt-video-upload.l.google.com",
    "ytimg.com",
    "ytimg.l.google.com",
    "play.google.com",
    "fonts.googleapis.com",
    "www.gstatic.com",
    "google.ru",
]

SAFE_EXCLUDE_DOMAINS = [
    "minecraftservices.com",
    "mojang.com",
    "minecraft-services.net",
]

# Deadlock / Better Builds: сайт и его CDN. Без обработки zapret большой app.js
# зависает на ~24 КБ, поэтому домены всегда идут через zapret (не исключаются).
DEADLOCK_DOMAINS = [
    "builds.braydendwyer.com",
    "relay.blackmore.academy",
    "relay-data.blackmore.academy",
    "builds.blackmore.academy",
]

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)


def normalize_domain(value: str) -> str | None:
    """Превращает ссылку или домен в имя хоста для списка Boost.

    Примеры: 'https://example.com/path?x=1' -> 'example.com',
    'example.com' -> 'example.com'.
    """
    value = (value or "").strip().strip('"\'')
    if not value:
        return None
    if "://" not in value:
        value = "http://" + value
    try:
        host = urllib.parse.urlsplit(value).hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.strip().rstrip(".").lower()
    try:
        if not host.isascii():
            host = host.encode("idna").decode("ascii").lower()
    except Exception:
        return None
    if not _HOST_RE.match(host):
        return None
    return host

# ---------------------------------------------------------------------------
# Ошибки
# ---------------------------------------------------------------------------


class EngineError(RuntimeError):
    pass


class UserCancelled(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Утилиты
# ---------------------------------------------------------------------------


def resource_dir(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def app_data_dirs() -> None:
    for p in (APP_DATA, RUNTIME_DIR, LOG_DIR):
        p.mkdir(parents=True, exist_ok=True)


def now_str() -> str:
    return _dt.datetime.now().strftime("%H:%M:%S")


def natural_key(text: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def is_zapret_root(path: Path) -> bool:
    try:
        return (path / "bin" / "winws2.exe").is_file() and (path / "lists").is_dir()
    except OSError:
        return False


def is_strategies_dir(path: Path) -> bool:
    try:
        return path.is_dir() and any(p.is_file() for p in path.glob("general*.bat"))
    except OSError:
        return False


_SCAN_SKIP_DIRS = {
    "$recycle.bin", "system volume information", "windows", "winsxs", "users",
    "program files", "program files (x86)", "programdata", "appdata", "msocache",
    "recovery", "perflogs", "$winreagent", "documents and settings", "config.msi",
    "node_modules", ".git", ".venv", "venv", "__pycache__", "cache", "temp", "tmp",
    "intel", "amd", "nvidia", "drivers", "onedrivetemp", "недавние места",
}


def _looks_like_zapret_dir(name: str) -> bool:
    n = name.lower()
    return "zapret" in n or ("discord" in n and "youtube" in n)


def _zapret_candidate_score(path: Path) -> tuple:
    name = path.name.lower()
    backup = any(w in name for w in ("backup", "резерв", "old", "copy", "копия"))
    return (
        1 if backup else 0,
        0 if is_zapret_root(path) else 1,
        0 if is_strategies_dir(path) else 1,
        len(path.parts),
        str(path).lower(),
    )


def auto_scan_zapret_roots(extra_bases: list[Path] | None = None, time_budget: float = 3.0) -> list[Path]:
    """Ищет папки zapret (bin\\winws2.exe и/или стратегии general*.bat)
    в Downloads, на рабочем столе, в документах, рядом с программой и на дисках."""
    results: list[Path] = []
    seen: set[str] = set()
    deadline = time.monotonic() + time_budget
    home = Path.home()
    level0: list[tuple[Path, int]] = []
    for base in (
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        home / "OneDrive" / "Desktop",
        home / "OneDrive" / "Documents",
        home / "Рабочий стол",
        home / "Документы",
    ):
        try:
            if base.is_dir():
                level0.append((base, 3))
        except OSError:
            pass
    exe_dir = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    level0.append((exe_dir, 1))
    level0.append((exe_dir.parent, 2))
    for drive in ("C:/", "D:/", "E:/", "F:/"):
        d = Path(drive)
        try:
            if d.is_dir():
                level0.append((d, 2))
        except OSError:
            pass
    for extra in extra_bases or []:
        try:
            if extra.is_dir():
                level0.append((extra, 3))
        except OSError:
            pass

    for base, max_depth in level0:
        stack: list[tuple[Path, int]] = [(base, 0)]
        while stack:
            if time.monotonic() > deadline:
                return sorted(results, key=_zapret_candidate_score)
            cur, depth = stack.pop()
            if depth > 0:
                try:
                    if is_zapret_root(cur) or is_strategies_dir(cur):
                        key = str(cur).lower()
                        if key not in seen:
                            seen.add(key)
                            results.append(cur)
                        continue
                except OSError:
                    continue
            if depth >= max_depth:
                continue
            try:
                entries = list(os.scandir(cur))
            except OSError:
                continue
            dirs: list[Path] = []
            for e in entries:
                try:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                nm = e.name.lower()
                if nm in _SCAN_SKIP_DIRS or nm.startswith(".") or nm.startswith("$"):
                    continue
                dirs.append(Path(e.path))
            dirs.sort(key=lambda q: (0 if _looks_like_zapret_dir(q.name) else 1, q.name.lower()))
            # Сначала проверяем «похожие на zapret» папки, затем остальные (в пределах лимита).
            for q in reversed(dirs[:300]):
                stack.append((q, depth + 1))
    return sorted(results, key=_zapret_candidate_score)


def bundled_zapret_source() -> Path | None:
    """Встроенная в exe копия zapret (bin, lua, lists, utils)."""
    src = resource_dir(BUNDLED_ZAPRET_NAME)
    try:
        if (src / "bin" / "winws2.exe").is_file() and (src / "lua").is_dir():
            return src
    except OSError:
        pass
    return None


def ensure_bundled_zapret(dest: Path | None = None) -> Path | None:
    """Распаковывает встроенный zapret в LOCALAPPDATA (один раз)."""
    src = bundled_zapret_source()
    if src is None:
        return None
    target = dest or BUNDLED_ZAPRET_INSTALL
    marker = target / ".bundled-version"
    try:
        if (
            is_zapret_root(target)
            and marker.is_file()
            and marker.read_text(encoding="utf-8").strip() == BUNDLED_ZAPRET_VERSION
        ):
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.parent / (target.name + ".tmp")
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        shutil.copytree(src, tmp)
        (tmp / ".bundled-version").write_text(BUNDLED_ZAPRET_VERSION, encoding="utf-8")
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        os.replace(tmp, target)
        if is_zapret_root(target):
            return target
    except Exception:
        pass
    return None


def detect_zapret_root(
    configured: str | None = None,
    allow_bundle: bool = True,
    allow_scan: bool = True,
) -> Path | None:
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))
    # Рядом с exe: папка zapret рядом с программой или сама программа внутри неё.
    exe_dir = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    candidates.extend([exe_dir / DEFAULT_ROOT_NAME, exe_dir / "zapret", exe_dir, exe_dir.parent])
    # Стандартная папка в Downloads (как у оригинального zapret).
    candidates.append(Path.home() / "Downloads" / DEFAULT_ROOT_NAME)
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        try:
            for p in sorted(downloads.glob("zapret-discord-youtube*")):
                if p.is_dir() and "backup" not in p.name.lower():
                    candidates.append(p)
        except OSError:
            pass
    # Уже распакованная встроенная копия (C:\ProgramData\ZapretLite\zapret).
    candidates.append(BUNDLED_ZAPRET_INSTALL)
    candidates.append(APP_DATA / "zapret")
    seen = set()
    for c in candidates:
        key = str(c).lower()
        if key in seen:
            continue
        seen.add(key)
        if is_zapret_root(c):
            return c
    # Автопоиск: Downloads/Desktop/Документы/диски/рядом с программой.
    if allow_scan:
        try:
            found = [p for p in auto_scan_zapret_roots() if is_zapret_root(p)]
        except Exception:
            found = []
        if found:
            return sorted(found, key=_zapret_candidate_score)[0]
    if allow_bundle:
        return ensure_bundled_zapret()
    return None


def _valid_strategy_names(templates_dir: Path, root: Path | None) -> list[str]:
    names = template_filenames(templates_dir)
    if root is None or templates_dir == EMBEDDED_TEMPLATES_DIR:
        return names
    valid: list[str] = []
    for fn in names:
        try:
            parse_template_args(fn, root, templates_dir)
            valid.append(fn)
        except Exception:
            pass
    return valid


def load_config(root_hint: str | None = None) -> dict:
    cfg = {
        "root": "",
        "strategy": "general (ALT11).bat",
        "discord_enabled": False,
        "last_good": "general (ALT11).bat",
        "boost_domains": [],
        "strategy_status": {},
        "strategies_source": "auto",
        "strategies_dir": "",
        "theme": "light",
        "window_geometry": "",
        "check_version": 1,
    }
    try:
        if CONFIG_PATH.is_file():
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                cfg.update({k: data[k] for k in cfg if k in data})
    except Exception:
        pass
    try:
        old_check_version = int(cfg.get("check_version") or 1)
    except (TypeError, ValueError):
        old_check_version = 1
    needs_migration = old_check_version < 2
    needs_ui_migration = old_check_version < 3
    cfg["check_version"] = 3
    root = detect_zapret_root(cfg.get("root") or root_hint)
    if root is not None:
        cfg["root"] = str(root)
    cfg["discord_enabled"] = bool(cfg.get("discord_enabled", False))
    # Раздел «Исключения» убран в 1.4.0: zapret и так обрабатывает только
    # явные списки сервисов, Deadlock и Boost. Внутренний SAFE_EXCLUDE_DOMAINS
    # (Minecraft) остаётся скрытым.
    cfg.pop("exclusions", None)

    raw_boost = cfg.get("boost_domains", [])
    if not isinstance(raw_boost, list):
        raw_boost = []
    clean_boost: list[str] = []
    for item in raw_boost:
        h = normalize_domain(str(item))
        if h and h not in clean_boost:
            clean_boost.append(h)
    cfg["boost_domains"] = clean_boost

    theme = str(cfg.get("theme") or "light").strip().lower()
    cfg["theme"] = theme if theme in ("light", "dark") else "light"
    cfg["window_geometry"] = str(cfg.get("window_geometry") or "").strip()

    # Папка стратегий: auto (искать рядом с zapret), folder (выбрана вручную)
    # или embedded (встроенные 24 стратегии).
    source = str(cfg.get("strategies_source") or "auto").strip().lower()
    if source not in ("auto", "folder", "embedded"):
        source = "auto"
    raw_dir = str(cfg.get("strategies_dir") or "").strip()
    chosen_dir = ""
    if source == "folder" and raw_dir and is_strategies_dir(Path(raw_dir)):
        chosen_dir = raw_dir
    elif source == "embedded":
        chosen_dir = ""
    else:
        source = "auto"
        if raw_dir and is_strategies_dir(Path(raw_dir)):
            chosen_dir = raw_dir
        elif root is not None and is_strategies_dir(root):
            chosen_dir = str(root)
    tdir = Path(chosen_dir) if chosen_dir else EMBEDDED_TEMPLATES_DIR
    names = _valid_strategy_names(tdir, root)
    if chosen_dir and not names:
        # Внешняя папка не подошла — возвращаемся к встроенным стратегиям.
        source, chosen_dir, tdir = "embedded", "", EMBEDDED_TEMPLATES_DIR
        names = _valid_strategy_names(tdir, root)
    if not names:
        names = template_filenames(EMBEDDED_TEMPLATES_DIR)
        source, chosen_dir = "embedded", ""
    cfg["strategies_source"] = source
    cfg["strategies_dir"] = chosen_dir

    if names:
        if cfg.get("strategy") not in names:
            cfg["strategy"] = "general (ALT11).bat" if "general (ALT11).bat" in names else names[0]
        if cfg.get("last_good") not in names:
            cfg["last_good"] = cfg["strategy"]
    raw_status = cfg.get("strategy_status")
    clean_status: dict = {}
    if isinstance(raw_status, dict):
        for key, rec in raw_status.items():
            if key not in names or not isinstance(rec, dict):
                continue
            ms = rec.get("ms")
            clean_status[key] = {
                "ok": bool(rec.get("ok")),
                "tested": str(rec.get("tested") or "—"),
                "ms": int(ms) if isinstance(ms, (int, float)) else None,
            }
    if needs_migration:
        # ALT11 не проходит рукопожатие с builds.braydendwyer.com; выбираем
        # проверенную FAKE TLS AUTO ALT (работают и YouTube, и Better Builds).
        if (
            cfg.get("strategy") == "general (ALT11).bat"
            and "general (FAKE TLS AUTO ALT).bat" in names
        ):
            cfg["strategy"] = "general (FAKE TLS AUTO ALT).bat"
            cfg["last_good"] = cfg["strategy"]
        clean_status = {}
    cfg["strategy_status"] = clean_status
    if needs_migration or needs_ui_migration:
        save_config(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    try:
        app_data_dirs()
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Разбор BAT-стратегий
# ---------------------------------------------------------------------------

EMBEDDED_TEMPLATES_DIR = resource_dir("templates")
TEMPLATES_DIR = EMBEDDED_TEMPLATES_DIR


def template_filenames(templates_dir: Path | None = None) -> list[str]:
    d = Path(templates_dir) if templates_dir else EMBEDDED_TEMPLATES_DIR
    if not d.is_dir():
        return []
    names = [p.name for p in d.glob("general*.bat") if p.is_file()]
    return sorted(names, key=natural_key)


def display_name(filename: str) -> str:
    return filename[:-4] if filename.lower().endswith(".bat") else filename


def short_display_name(filename: str) -> str:
    """Короткое имя для таблицы: 'general (FAKE TLS AUTO ALT).bat' -> 'FAKE TLS AUTO ALT'."""
    full = display_name(filename)
    if full.lower().startswith("general (") and full.endswith(")"):
        return full[9:-1]
    if full.lower() == "general":
        return "general (обычная)"
    return full


# Разделение командной строки Windows как в CRT.
_CommandLineToArgvW = ctypes.windll.shell32.CommandLineToArgvW
_CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
_CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
_kernel32 = ctypes.windll.kernel32
_kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
_kernel32.LocalFree.restype = wintypes.HLOCAL


def split_win_args(command_line: str) -> list[str]:
    if not command_line.strip():
        return []
    argc = ctypes.c_int(0)
    argv = _CommandLineToArgvW(command_line, ctypes.byref(argc))
    if not argv:
        return []
    try:
        return [argv[i] for i in range(argc.value)]
    finally:
        _kernel32.LocalFree(argv)


# Режимы YouTube WS из service.bat (запускаем winws2 напрямую, поэтому
# переменные %YoutubeWSOptions% и %YoutubeWSProfile% вычисляем сами).
_YT_WS_MODES = {
    "disabled": ("", ""),
    "ws-fake": (
        "--lua-desync=fake:blob=gz:tcp_seq=-10000:tcp_ack=-66000:ip_id=zero:repeats=5 "
        "--lua-desync=multidisorder:pos=1,midsld:ip_id=zero",
        "--blob=gz:0x00000000",
    ),
    "ws-disorder": ("--lua-desync=multidisorder:pos=1,midsld-1:ip_id=zero", ""),
    "ws-disorder2": ("--lua-desync=multidisorder:pos=1,sld+2,midsld+2,endhost-3:ip_id=zero", ""),
}


def youtube_ws_vars(root: Path) -> tuple[str, str]:
    mode = "ws-disorder"
    flag = root / "utils" / "youtube_ws.enabled"
    try:
        if flag.is_file():
            text = flag.read_text(encoding="utf-8-sig", errors="replace")
            m = re.search(r"(?im)^\s*mode\s*=\s*([a-z][a-z0-9-]*)\s*$", text)
            mode = m.group(1).lower() if m else ""
    except OSError:
        mode = "ws-disorder"
    if mode == "disabled" or mode not in _YT_WS_MODES:
        if mode == "disabled":
            return "", ""
        mode = "ws-disorder"
    actions, extra = _YT_WS_MODES[mode]
    options = (
        "--wf-tcp-empty=1 --ipcache-hostname=1 "
        '--lua-init=@"..\\lua\\wssize-compensate.lua" '
        '--lua-init=@"..\\lua\\wssize-retry.lua"'
    )
    if extra:
        options += " " + extra
    profile = (
        "--name=GooglevideoWS --filter-tcp=443 --hostlist-domains=googlevideo.com "
        "--payload=all --in-range=-s1 --lua-desync=wssize_first_retry "
        "--lua-desync=wssize_compensate --in-range=x --lua-desync=wssize:wsize=1:scale=1 "
        f"--payload=tls_client_hello {actions} --new"
    )
    return options, profile


def _extract_winws_command(text: str) -> str:
    lines = text.splitlines()
    start_idx = None
    for i, line in enumerate(lines):
        low = line.strip().lower()
        if low.startswith("start ") and "winws2.exe" in low:
            start_idx = i
            break
    if start_idx is None:
        raise EngineError("В BAT-файле не найдена строка запуска winws2.exe")

    logical = ""
    j = start_idx
    while j < len(lines):
        raw = lines[j].strip()
        cont = raw.endswith("^")
        part = raw[:-1].rstrip() if cont else raw
        if part:
            logical = (logical + " " + part) if logical else part
        if not cont:
            break
        j += 1
        while j < len(lines) and not lines[j].strip():
            j += 1

    m = re.search(r'winws2\.exe"?\s*(.*)$', logical, re.IGNORECASE | re.DOTALL)
    if not m:
        raise EngineError("Не удалось выделить аргументы winws2.exe")
    return m.group(1).replace("^", " ")


def parse_template_args(filename: str, root: Path, templates_dir: Path | None = None) -> list[str]:
    d = Path(templates_dir) if templates_dir else EMBEDDED_TEMPLATES_DIR
    path = d / filename
    if not path.is_file():
        raise EngineError(f"Шаблон стратегии не найден: {filename}")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    command = _extract_winws_command(text)

    yt_options, yt_profile = youtube_ws_vars(root)
    variables = {
        "BIN": str(root / "bin") + "\\",
        "LISTS": str(root / "lists") + "\\",
        "LUA": str(root / "lua") + "\\",
        # Игровой фильтр в Zapret Lite отключён всегда.
        "GameFilterTCP": "12",
        "GameFilterUDP": "12",
        "YoutubeWSOptions": yt_options,
        "YoutubeWSProfile": yt_profile,
    }

    def repl(m: re.Match) -> str:
        key = m.group(1)
        return variables[key] if key in variables else m.group(0)

    command = re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%", repl, command)
    args = split_win_args(command)
    result: list[str] = []
    for a in args:
        if not a or a == "^":
            continue
        if re.search(r"%[A-Za-z_][A-Za-z0-9_]*%", a):
            raise EngineError(f"Неизвестная переменная в стратегии {filename}: {a}")
        result.append(a)
    return result


# ---------------------------------------------------------------------------
# Генерация рабочих списков и аргументов
# ---------------------------------------------------------------------------


def _dedupe(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for x in items:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def write_runtime_lists(
    root: Path,
    discord_enabled: bool,
    boost_domains: list[str] | None = None,
) -> dict[str, Path]:
    app_data_dirs()
    boost_domains = list(boost_domains or [])
    general = list(TECH_DOMAINS)
    general += ["googlevideo.com"]
    general += INSTAGRAM_DOMAINS
    general += TWITCH_DOMAINS
    general += DEADLOCK_DOMAINS
    general += boost_domains
    if discord_enabled:
        general += DISCORD_DOMAINS
    general = _dedupe(general)
    files = {
        "general": RUNTIME_DIR / "list-active-general.txt",
        "google": RUNTIME_DIR / "list-active-google.txt",
        "exclude": RUNTIME_DIR / "list-exclude-active.txt",
        "ipset_exclude": RUNTIME_DIR / "ipset-exclude-active.txt",
    }
    files["general"].write_text("\n".join(general) + "\n", encoding="utf-8")
    files["google"].write_text("\n".join(_dedupe(YOUTUBE_GOOGLE_DOMAINS)) + "\n", encoding="utf-8")
    files["exclude"].write_text("\n".join(_dedupe(SAFE_EXCLUDE_DOMAINS)) + "\n", encoding="utf-8")
    # IP-профили отключены; файл нужен только для совместимости аргументов.
    ipset_lines = ["203.0.113.113/32"]
    base_ipset = root / "lists" / "ipset-exclude.txt"
    if base_ipset.is_file():
        try:
            ipset_lines += [
                line.strip()
                for line in base_ipset.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
        except OSError:
            pass
    files["ipset_exclude"].write_text("\n".join(_dedupe(ipset_lines)) + "\n", encoding="utf-8")
    return files


def _basename_arg(arg: str) -> str:
    val = arg.split("=", 1)[1] if "=" in arg else arg
    return val.replace("\\", "/").rsplit("/", 1)[-1].lower()


def _profile_name(segment: list[str]) -> str:
    for a in segment:
        if a.startswith("--name="):
            return a.split("=", 1)[1].strip('"')
    return ""


def _split_profiles(raw_args: list[str]) -> tuple[list[str], list[list[str]]]:
    if "--new" not in raw_args:
        return raw_args, []
    first_new = raw_args.index("--new")
    prefix = raw_args[:first_new]
    rest = raw_args[first_new + 1:]
    segments: list[list[str]] = []
    cur: list[str] = []
    for a in rest:
        if a == "--new":
            if cur:
                segments.append(cur)
                cur = []
        else:
            cur.append(a)
    if cur:
        segments.append(cur)
    return prefix, segments


def build_runtime_args(
    filename: str,
    root: Path,
    discord_enabled: bool,
    templates_dir: Path | None = None,
    boost_domains: list[str] | None = None,
) -> list[str]:
    files = write_runtime_lists(root, discord_enabled, boost_domains)
    exe = root / "bin" / "winws2.exe"
    if not exe.is_file():
        raise EngineError(f"Не найден {exe}")

    raw_args = parse_template_args(filename, root, templates_dir)
    if "--new" not in raw_args:
        raise EngineError(f"Стратегия {filename} не содержит профилей (--new)")
    prefix, segments = _split_profiles(raw_args)

    # Если внешняя стратегия была вручную «очищена» от Discord-профилей, при
    # включённом Discord берём недостающие профили Voice/Media из встроенного
    # шаблона с тем же именем.
    if discord_enabled:
        present = {_profile_name(seg).lower() for seg in segments}
        needed = [n for n in ("discord voice", "discord media") if n not in present]
        if needed:
            try:
                emb_raw = parse_template_args(filename, root, EMBEDDED_TEMPLATES_DIR)
                _emb_prefix, emb_segments = _split_profiles(emb_raw)
                for need in needed:
                    for eseg in emb_segments:
                        if _profile_name(eseg).lower() == need:
                            segments.append(eseg)
                            break
            except Exception:
                pass

    tcp_out = "80,443,8443" + (",2053,2083,2087,2096" if discord_enabled else "")
    udp_out = "443" + (",19294-19344,50000-50100" if discord_enabled else "")

    def rewrite(args: list[str]) -> list[str]:
        out: list[str] = []
        added: set[str] = set()
        for a in args:
            if not a or a == "^":
                continue
            low = a.lower()
            # GooglevideoWS/wssize отключён (ломает загрузку видео YouTube на ряде
            # сетей), поэтому его глобальные опции тоже не нужны.
            if low in ("--wf-tcp-empty=1", "--ipcache-hostname=1") or low.startswith("--ipcache-hostname="):
                continue
            if low.startswith("--lua-init="):
                base = _basename_arg(a)
                if base in ("wssize-compensate.lua", "wssize-retry.lua"):
                    continue
            if low.startswith("--wf-tcp-out="):
                if "wf-tcp-out" not in added:
                    out.append("--wf-tcp-out=" + tcp_out)
                    added.add("wf-tcp-out")
                continue
            if low.startswith("--wf-udp-out="):
                if "wf-udp-out" not in added:
                    out.append("--wf-udp-out=" + udp_out)
                    added.add("wf-udp-out")
                continue
            if low.startswith("--hostlist-exclude="):
                if "hostlist-exclude" not in added:
                    out.append("--hostlist-exclude=" + str(files["exclude"]))
                    added.add("hostlist-exclude")
                continue
            if low.startswith("--ipset-exclude="):
                if "ipset-exclude" not in added:
                    out.append("--ipset-exclude=" + str(files["ipset_exclude"]))
                    added.add("ipset-exclude")
                continue
            if low.startswith("--ipset="):
                # IP-профили не используются.
                continue
            if low.startswith("--hostlist="):
                base = _basename_arg(a)
                if base in ("list-general.txt", "list-general-user.txt"):
                    if "hostlist-general" not in added:
                        out.append("--hostlist=" + str(files["general"]))
                        added.add("hostlist-general")
                    continue
                if base == "list-google.txt":
                    if "hostlist-google" not in added:
                        out.append("--hostlist=" + str(files["google"]))
                        added.add("hostlist-google")
                    continue
                # Неизвестные hostlist-файлы не подключаем, чтобы не бустить лишнее.
                continue
            out.append(a)
        return out

    new_prefix = rewrite(prefix)
    new_segments: list[list[str]] = []
    for seg in segments:
        name = _profile_name(seg)
        low_name = name.lower()
        is_discord = low_name in ("discord voice", "discord media") or any(
            a.lower().startswith("--filter-l7=discord") for a in seg
        )
        is_ip = low_name in ("ip quic", "ip tls") or any(a.lower().startswith("--ipset=") for a in seg)
        is_game = low_name.startswith("gamefilter")
        # GooglevideoWS (wssize-фокусы для WebSocket) ломает обычную загрузку
        # видео с googlevideo.com: сайт открывается, а ролики — нет. Видео
        # обрабатывают профили Youtube (list-active-google) и Domain TLS.
        is_ws = low_name == "googlevideows"
        if is_discord and not discord_enabled:
            continue
        if is_ip or is_game or is_ws:
            continue
        rewritten = rewrite(seg)
        if not rewritten:
            continue
        # Профили, которые не импортируют шаблон h (Youtube, Discord Media и
        # т.п.), тоже подключают защитный список (Minecraft и т.п.).
        has_matcher = any(
            a.lower().startswith(("--hostlist=", "--hostlist-domains=")) for a in rewritten
        )
        has_exclude = any(a.lower().startswith("--hostlist-exclude=") for a in rewritten)
        has_import_h = any(a.lower() == "--import=h" for a in rewritten)
        if has_matcher and not has_exclude and not has_import_h:
            rewritten.append("--hostlist-exclude=" + str(files["exclude"]))
        new_segments.append(rewritten)

    args: list[str] = list(new_prefix)
    for seg in new_segments:
        args.append("--new")
        args.extend(seg)

    # Проверки безопасности.
    if not any(a.lower().startswith("--wf-tcp-out=") for a in args):
        raise EngineError(f"В стратегии {filename} отсутствует --wf-tcp-out")
    if not any(a.lower().startswith("--wf-udp-out=") for a in args):
        raise EngineError(f"В стратегии {filename} отсутствует --wf-udp-out")
    if not discord_enabled:
        root_low = str(root).lower()
        bad = [
            a for a in args
            if "discord" in a.lower().replace(root_low, "")
        ]
        if bad:
            raise EngineError(f"В выключенном режиме Discord остались параметры Discord: {bad[:2]}")
    return args


# ---------------------------------------------------------------------------
# Проверки сети
# ---------------------------------------------------------------------------


def _short_net_error(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None) or exc
    text = str(reason) or reason.__class__.__name__
    name = reason.__class__.__name__.lower()
    low = text.lower()
    if isinstance(reason, TimeoutError) or "timed out" in low or "timeout" in low:
        return "таймаут"
    if "incompleteread" in name or "incompleteread" in low:
        return "соединение оборвалось (файл недокачан)"
    if "ssl" in name or "certificate" in low or "ssl" in low:
        return "ошибка TLS/SSL"
    if "getaddrinfo" in low or "name or service" in low:
        return "DNS не отвечает"
    if "refused" in low or "forcibly closed" in low or "reset" in low or "10054" in low:
        return "соединение сброшено"
    return text[:80]


def http_get(url: str, timeout: float = 6.0, max_bytes: int = 65536) -> dict:
    """GET-запрос без прокси. Возвращает статус, байты, тело и время ответа."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ZapretLite/1.0",
            "Cache-Control": "no-cache",
        },
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )
    t0 = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 0))
            body = resp.read(max_bytes + 1)
            if len(body) > max_bytes:
                body = body[:max_bytes]
            return {
                "ok": 200 <= code < 400,
                "status": code,
                "bytes": len(body),
                "body": body,
                "ms": int((time.monotonic() - t0) * 1000),
                "error": "",
            }
    except urllib.error.HTTPError as e:
        try:
            e.read(64)
        except Exception:
            pass
        return {
            "ok": False,
            "status": int(e.code),
            "bytes": 0,
            "body": b"",
            "ms": int((time.monotonic() - t0) * 1000),
            "error": f"HTTP {e.code}",
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "status": 0,
            "bytes": 0,
            "body": b"",
            "ms": int((time.monotonic() - t0) * 1000),
            "error": _short_net_error(exc),
        }


def http_ok(url: str, timeout: float = 5.0) -> bool:
    return bool(http_get(url, timeout=timeout, max_bytes=64)["ok"])


def base_internet_ok(timeout: float = 4.0) -> bool:
    return http_ok("https://ya.ru", timeout=timeout)


def youtube_ok(timeout: float = 4.0) -> bool:
    targets = [
        "https://www.youtube.com/generate_204",
        "https://i.ytimg.com/generate_204",
        # Видео-CDNF: без рабочего googlevideo ролики не воспроизводятся,
        # даже если сайт YouTube и превью открываются.
        "https://redirector.googlevideo.com/generate_204",
        # Deadlock / Better Builds: некоторые стратегии ломают рукопожатие с сайтом.
        "https://builds.braydendwyer.com/",
        # Twitch включён всегда, поэтому стратегия считается рабочей только если
        # открываются и сайт, и плеер.
        "https://www.twitch.tv/",
        "https://player.twitch.tv/?channel=twitch&parent=localhost",
    ]
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = list(pool.map(lambda u: http_ok(u, timeout=timeout), targets))
    return all(results)


def _format_http_detail(res: dict) -> str:
    if res.get("ok"):
        size = ""
        if int(res.get("bytes") or 0) >= 1024:
            size = f" · {res['bytes'] / 1024:.0f} КБ"
        return f"HTTP {res.get('status', 0)}{size} · {res.get('ms', 0)} мс"
    err = res.get("error") or "нет ответа"
    return f"{err} · {res.get('ms', 0)} мс"


def _deadlock_diagnostic(timeout: float) -> list[dict]:
    """Проверяет сайт билдов Deadlock и загрузку его большого app.js."""
    site = "https://builds.braydendwyer.com/"
    page = http_get(site, timeout=timeout, max_bytes=400_000)
    out = [{
        "name": "Deadlock: сайт билдов",
        "ok": bool(page["ok"]),
        "detail": _format_http_detail(page),
    }]
    if not page["ok"]:
        out.append({"name": "Deadlock: скрипт билдов", "ok": False, "detail": "сайт не открылся"})
        return out
    # Страница описывает файл так: var BUILD_GEM_APP = {"src":"app.<hash>.js", ..., "size":295040};
    m = re.search(
        rb'BUILD_GEM_APP\s*=\s*\{[^}]*["\']src["\']\s*:\s*["\']([^"\']+\.js[^"\']*)["\']',
        page["body"],
    )
    if not m:
        m = re.search(rb'<script[^>]+src="([^"]+\.js[^"]*)"', page["body"])
    expected_size = 295_040
    size_m = re.search(rb'BUILD_GEM_APP\s*=\s*\{[^}]*["\']size["\']\s*:\s*(\d+)', page["body"])
    if size_m:
        try:
            expected_size = max(50_000, int(size_m.group(1)))
        except ValueError:
            pass
    if m:
        js_url = urllib.parse.urljoin(site, m.group(1).decode("utf-8", "ignore"))
    else:
        js_url = urllib.parse.urljoin(site, "app.js")
    js = http_get(js_url, timeout=timeout, max_bytes=1_000_000)
    # Полный app.js Better Builds — около 295 КБ. Если загрузилось ~24 КБ,
    # значит соединение оборвалось и билды в Deadlock не откроются.
    min_size = int(expected_size * 0.9)
    if js["ok"] and js["bytes"] >= min_size:
        js_ok = True
        js_detail = _format_http_detail(js)
    elif js["ok"]:
        js_ok = False
        js_detail = (
            f"загружено {js['bytes'] / 1024:.0f} КБ из {expected_size / 1024:.0f} КБ — "
            f"файл оборвался · {js['ms']} мс"
        )
    else:
        js_ok = False
        js_detail = _format_http_detail(js)
    out.append({"name": "Deadlock: скрипт билдов", "ok": js_ok, "detail": js_detail})
    return out


def diagnose_network(discord_enabled: bool, timeout: float = 6.0) -> list[dict]:
    """Разовая диагностика: интернет, YouTube, Twitch, билды Deadlock и Discord (если включён)."""
    jobs = [
        ("base", "Базовый интернет (ya.ru)", "https://ya.ru"),
        ("yt_site", "YouTube: сайт", "https://www.youtube.com/generate_204"),
        ("yt_img", "YouTube: превью", "https://i.ytimg.com/generate_204"),
        ("yt_video", "YouTube: видеосервер (googlevideo)", "https://redirector.googlevideo.com/generate_204"),
        ("twitch", "Twitch: сайт", "https://www.twitch.tv/"),
        ("twitch_player", "Twitch: плеер", "https://player.twitch.tv/?channel=twitch&parent=localhost"),
    ]
    if discord_enabled:
        jobs += [
            ("dc_api", "Discord: API", "https://discord.com/api/v10/gateway"),
            ("dc_gw", "Discord: Gateway", "https://gateway.discord.gg"),
        ]
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=len(jobs) + 1) as pool:
        futures = {
            pool.submit(http_get, url, timeout, 256): key for key, _name, url in jobs
        }
        deadlock_future = pool.submit(_deadlock_diagnostic, timeout)
        for fut, key in futures.items():
            results[key] = fut.result()
        deadlock = deadlock_future.result()
    out = [
        {"name": name, "ok": bool(results[key]["ok"]), "detail": _format_http_detail(results[key])}
        for key, name, _url in jobs
    ]
    out.extend(deadlock)
    return out


# ---------------------------------------------------------------------------
# Процессы
# ---------------------------------------------------------------------------


def _tasklist_has(image_names: list[str]) -> list[str]:
    found: list[str] = []
    for image in image_names:
        try:
            cp = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {image}", "/NH"],
                capture_output=True,
                timeout=5,
                creationflags=CREATE_NO_WINDOW,
            )
            text = (cp.stdout or b"").decode("cp866", errors="ignore").lower()
            if image.lower() in text:
                found.append(image)
        except Exception:
            pass
    return found


def official_manager_running() -> bool:
    return bool(_tasklist_has(["ZapretManager.exe", "ZapretManagerRS.exe"]))


def stop_official_manager() -> None:
    for image in ("ZapretManager.exe", "ZapretManagerRS.exe"):
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", image, "/T"],
                capture_output=True,
                timeout=8,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception:
            pass
    time.sleep(0.5)
    kill_external_winws()


def kill_external_winws() -> None:
    for image in ("winws2.exe", "winws.exe"):
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", image, "/T"],
                capture_output=True,
                timeout=8,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception:
            pass
    time.sleep(0.15)


def read_tail(path: Path, limit: int = 800) -> str:
    try:
        data = path.read_bytes()
        text = data.decode("utf-8", errors="replace")
        text = text.replace("\r\n", "\n").strip()
        return text[-limit:]
    except OSError:
        return ""


class WinwsEngine:
    def __init__(self, root: Path, log_cb=None, templates_dir: Path | None = None):
        self.root = root
        self.exe = root / "bin" / "winws2.exe"
        self.templates_dir = Path(templates_dir) if templates_dir else None
        self.log_cb = log_cb or (lambda _msg: None)
        self.proc: subprocess.Popen | None = None
        self.log_file = None
        self.log_path: Path | None = None
        self.current_strategy: str | None = None
        self.current_discord: bool | None = None
        self._lock = threading.RLock()

    def is_running(self) -> bool:
        with self._lock:
            return self.proc is not None and self.proc.poll() is None

    def _close_log(self) -> None:
        if self.log_file is not None:
            try:
                self.log_file.close()
            except Exception:
                pass
            self.log_file = None

    def stop(self) -> None:
        with self._lock:
            proc = self.proc
            self.proc = None
            self.current_strategy = None
            self.current_discord = None
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=1.5)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=1.5)
                    except Exception:
                        pass
            # Добиваем возможные оставшиеся процессы winws2 этого zapret.
            if proc is not None:
                kill_external_winws()
            self._close_log()

    def start(
        self,
        strategy_filename: str,
        discord_enabled: bool,
        boost_domains: list[str] | None = None,
    ) -> None:
        with self._lock:
            if not self.exe.is_file():
                raise EngineError(f"Не найден {self.exe}")
            if self.proc is not None or self.current_strategy is not None:
                self.stop()
            else:
                # Убираем осиротевший winws2 от предыдущего запуска/менеджера.
                kill_external_winws()
            args = build_runtime_args(
                strategy_filename,
                self.root,
                discord_enabled,
                self.templates_dir,
                boost_domains,
            )
            app_data_dirs()
            stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", strategy_filename)[:50]
            log_path = LOG_DIR / f"winws-{stamp}-{safe}.log"
            log_file = open(log_path, "ab", buffering=0)
            cmd = [str(self.exe)] + args
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.exe.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=log_file,
                    stderr=subprocess.STDOUT,
                    creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                    close_fds=True,
                )
            except Exception as exc:
                log_file.close()
                raise EngineError(f"Не удалось запустить winws2.exe: {exc}") from exc
            self.proc = proc
            self.log_file = log_file
            self.log_path = log_path
            self.current_strategy = strategy_filename
            self.current_discord = discord_enabled
            time.sleep(0.45)
            code = proc.poll()
            if code is not None:
                tail = read_tail(log_path)
                self.proc = None
                self.current_strategy = None
                self.current_discord = None
                self._close_log()
                raise EngineError(
                    f"winws2.exe завершился при запуске (код {code})."
                    + (f"\n\n{tail}" if tail else "")
                )
            self.log_cb(
                f"Запущено: {display_name(strategy_filename)} | Discord: "
                + ("вкл" if discord_enabled else "выкл")
            )

    def exit_code(self) -> int | None:
        """Код завершения процесса (None, если процесс ещё работает или не запущен)."""
        with self._lock:
            if self.proc is None:
                return None
            return self.proc.poll()

    def unexpected_exit_details(self) -> str:
        tail = read_tail(self.log_path) if self.log_path else ""
        return tail


# ---------------------------------------------------------------------------
# Автоподбор
# ---------------------------------------------------------------------------

AUTOSELECT_PRIORITY = [
    "general (FAKE TLS AUTO ALT).bat",
    "general (ALT5).bat",
    "general (ALT11).bat",
    "general (ALT4).bat",
    "general (FAKE TLS AUTO AL2).bat",  # на случай опечатки — отфильтруется
    "general (FAKE TLS AUTO ALT2).bat",
    "general (FAKE TLS AUTO ALT3).bat",
    "general (FAKE TLS AUTO ALT4).bat",
    "general (FAKE TLS AUTO).bat",
    "general (ALT5).bat",
    "general.bat",
]


def candidate_order(cfg: dict, names: list[str]) -> list[str]:
    out: list[str] = []

    def add(name: str) -> None:
        if name in names and name not in out:
            out.append(name)

    add(cfg.get("last_good", ""))
    add(cfg.get("strategy", ""))
    for n in AUTOSELECT_PRIORITY:
        add(n)
    for n in sorted(names, key=natural_key):
        add(n)
    return out


# ---------------------------------------------------------------------------
# Самопроверка (--selftest): без GUI и без запуска winws2
# ---------------------------------------------------------------------------


def run_selftest() -> int:
    app_data_dirs()
    lines: list[str] = []
    ok_all = True

    def report(ok: bool, text: str) -> None:
        nonlocal ok_all
        ok_all = ok_all and ok
        lines.append(("OK   " if ok else "FAIL ") + text)

    try:
        cfg = load_config()
        root = Path(cfg["root"]) if cfg.get("root") else None
        report(root is not None and is_zapret_root(root), f"root: {root}")
        names = template_filenames(EMBEDDED_TEMPLATES_DIR)
        report(len(names) == 24, f"embedded templates: {len(names)}")
        active_dir = Path(cfg["strategies_dir"]) if cfg.get("strategies_dir") else EMBEDDED_TEMPLATES_DIR
        active_names = template_filenames(active_dir)
        report(len(active_names) > 0, f"active strategies: {active_dir} ({len(active_names)})")
        boost = list(cfg.get("boost_domains") or [])
        report(isinstance(cfg.get("boost_domains"), list), "config: boost_domains list")
        report("exclusions" not in cfg, "config: user exclusions removed (1.4.0)")
        report(TRAY_AVAILABLE, "tray: pystray + Pillow available")

        def check_set(label: str, tdir: Path, set_names: list[str], require_discord_on: bool) -> None:
            for mode in (False, True):
                bad = []
                for fn in set_names:
                    try:
                        args = build_runtime_args(fn, root, mode, tdir, boost)
                        joined = " ".join(args).lower().replace(str(root).lower(), "")
                        if "googlevideows" in joined or "wssize" in joined:
                            bad.append(f"{fn}: остался GooglevideoWS/wssize")
                        if mode:
                            if require_discord_on and "discord" not in joined:
                                bad.append(f"{fn}: нет Discord")
                        else:
                            if "discord" in joined or "19294" in joined or "50000-50100" in joined:
                                bad.append(f"{fn}: остался Discord/порты")
                            if "--ipset=" in joined or "gamefilter" in joined:
                                bad.append(f"{fn}: остались IP/GameFilter")
                            if "12" in " ".join(a for a in args if a.startswith("--filter-")).split(","):
                                bad.append(f"{fn}: остался порт 12")
                    except Exception as exc:
                        bad.append(f"{fn}: {exc}")
                report(
                    not bad,
                    f"{label} strategies discord={'on' if mode else 'off'}: "
                    + ("; ".join(bad[:6]) if bad else "all valid"),
                )

        if root is not None:
            check_set("embedded", EMBEDDED_TEMPLATES_DIR, names, True)
            if active_dir != EMBEDDED_TEMPLATES_DIR:
                check_set("external", active_dir, active_names, False)
                bad = []
                for fn in active_names:
                    if fn not in names:
                        continue
                    try:
                        args = build_runtime_args(fn, root, True, active_dir, boost)
                        joined = " ".join(args).lower().replace(str(root).lower(), "")
                        if "discord" not in joined:
                            bad.append(fn)
                    except Exception as exc:
                        bad.append(f"{fn}: {exc}")
                report(
                    not bad,
                    "external strategies + Discord ON: "
                    + ("missing Discord in: " + ", ".join(bad[:5]) if bad else "voice/media restored"),
                )
            # Проверяем содержимое для обоих режимов ещё раз.
            test_boost = _dedupe(boost + ["example-boost.test"])
            write_runtime_lists(root, False, test_boost)
            gen_off = (RUNTIME_DIR / "list-active-general.txt").read_text(encoding="utf-8").lower()
            report("discord.com" not in gen_off and "stable.dl2.discordapp.net" not in gen_off,
                   "discord off: no Discord domains in active list")
            report("example-boost.test" in gen_off,
                   "custom boost domain present in list-active-general.txt")
            report("twitch.tv" in gen_off and "live-video.net" in gen_off,
                   "twitch domains always present in active general list")
            excl_lines = [
                ln.strip().lower()
                for ln in (RUNTIME_DIR / "list-exclude-active.txt").read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            report(set(excl_lines) == set(SAFE_EXCLUDE_DOMAINS),
                   "runtime exclude list: only built-in safe domains (no user exclusions)")
            write_runtime_lists(root, True, test_boost)
            gen_on = (RUNTIME_DIR / "list-active-general.txt").read_text(encoding="utf-8").lower()
            report("discord.com" in gen_on and "stable.dl2.discordapp.net" in gen_on,
                   "discord on: Discord domains present")
            google = (RUNTIME_DIR / "list-active-google.txt").read_text(encoding="utf-8").lower()
            report("stable.dl2.discordapp.net" not in google and "youtube.com" in google,
                   "active google list has no Discord and has YouTube")
            report(all(d in gen_on for d in DEADLOCK_DOMAINS)
                   and "builds.braydendwyer.com" in gen_on,
                   "deadlock domains always boosted")
            args_alt = build_runtime_args("general (ALT11).bat", root, False, active_dir, boost)
            report(any(a.endswith("list-exclude-active.txt") for a in args_alt),
                   "runtime args reference built-in exclude list")
            # Нормализация ссылок/доменов для Boost.
            report(normalize_domain("https://example.com/some/path?x=1") == "example.com"
                   and normalize_domain("example.com") == "example.com",
                   "boost URL normalization")
            report(short_display_name("general (FAKE TLS AUTO ALT).bat") == "FAKE TLS AUTO ALT"
                   and short_display_name("general.bat") == "general (обычная)",
                   "short strategy names")
            # Оставляем исходный режим из конфига.
            write_runtime_lists(root, bool(cfg.get("discord_enabled", False)), boost)
        # Встроенный zapret: проверяем наличие и распаковку во временную папку.
        bundle_src = bundled_zapret_source()
        report(bundle_src is not None, f"bundled zapret source: {bundle_src}")
        if bundle_src is not None:
            bundle_test_dest = APP_DATA / "selftest-bundle"
            try:
                extracted = ensure_bundled_zapret(bundle_test_dest)
                report(
                    extracted == bundle_test_dest
                    and is_zapret_root(bundle_test_dest)
                    and (bundle_test_dest / "lua" / "zapret-lib.lua").is_file()
                    and (bundle_test_dest / "utils" / "youtube_ws.enabled").is_file(),
                    "bundled zapret extraction",
                )
            finally:
                shutil.rmtree(bundle_test_dest, ignore_errors=True)
        args_alt = build_runtime_args("general (ALT11).bat", root, False, active_dir, boost) if root else []
        lines.append("WF: " + " ".join(a for a in args_alt if a.startswith(("--wf-", "--name="))))
    except Exception as exc:
        ok_all = False
        lines.append("FAIL exception: " + repr(exc))

    lines.insert(0, f"{APP_NAME} {APP_VERSION} selftest: {'PASS' if ok_all else 'FAIL'}")
    text = "\n".join(lines) + "\n"
    try:
        SELFTEST_PATH.write_text(text, encoding="utf-8")
    except Exception:
        pass
    try:
        sys.stdout.write(text)
    except Exception:
        pass
    return 0 if ok_all else 1


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------


def create_app_icon(path: Path) -> None:
    """Создаёт простую иконку (используется только при сборке)."""
    try:
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (256, 256), (24, 34, 54, 255))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((28, 28, 228, 228), radius=44, fill=(34, 48, 76, 255))
        d.polygon([(70, 130), (132, 68), (132, 102), (186, 102), (186, 158), (132, 158), (132, 192)],
                  fill=(64, 196, 140, 255))
        img.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    except Exception:
        pass


def run_gui() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    app_data_dirs()
    cfg = load_config()

    themes = {
        "light": {
            "bg": "#f1f4f9",
            "card": "#ffffff",
            "card2": "#f6f8fc",
            "border": "#dfe5ee",
            "text": "#182233",
            "muted": "#66758a",
            "accent": "#2f6fed",
            "accent_hover": "#245fd8",
            "accent_soft": "#e3edff",
            "green": "#17855a",
            "green_hover": "#126e4a",
            "red": "#cf4040",
            "red_hover": "#b53535",
            "orange": "#c97512",
            "orange_hover": "#ae630c",
            "grey": "#98a3b5",
            "blue": "#2f6fed",
            "selection": "#d6e5ff",
            "track": "#c9d2df",
            "ok_soft": "#e7f6ee",
            "on_accent": "#ffffff",
        },
        "dark": {
            "bg": "#11151c",
            "card": "#1a202b",
            "card2": "#141a23",
            "border": "#2b3443",
            "text": "#e9eef7",
            "muted": "#94a2b8",
            "accent": "#5b8ff5",
            "accent_hover": "#4a7fe8",
            "accent_soft": "#24344f",
            "green": "#2f9e6a",
            "green_hover": "#27885b",
            "red": "#d95757",
            "red_hover": "#c24747",
            "orange": "#c98424",
            "orange_hover": "#b2721c",
            "grey": "#647084",
            "blue": "#5b8ff5",
            "selection": "#2c405f",
            "track": "#3b4658",
            "ok_soft": "#1d342a",
            "on_accent": "#ffffff",
        },
    }

    class App:
        TEST_TASKS = ("auto", "check_all", "check_selected")

        def __init__(self, tk_root: tk.Tk):
            self.tk = tk_root
            self.cfg = cfg
            self.q: queue.Queue = queue.Queue()
            self.busy = False
            self.task: str | None = None
            self.cancel_event = threading.Event()
            self.last_running = False
            self.crashed = False
            self.official_checked = False
            self.pending_kill_official = False
            self.diag_visible = False
            self.engine: WinwsEngine | None = None
            self.root_path: Path | None = Path(self.cfg["root"]) if self.cfg.get("root") else None
            self.templates_dir: Path | None = (
                Path(self.cfg["strategies_dir"]) if self.cfg.get("strategies_dir") else None
            )
            if self.root_path is not None and is_zapret_root(self.root_path):
                self.engine = WinwsEngine(
                    self.root_path, log_cb=self.post_log, templates_dir=self.templates_dir
                )
            else:
                self.root_path = None

            self.names = template_filenames(self.templates_dir)
            if not self.names:
                self.templates_dir = None
                self.names = template_filenames(EMBEDDED_TEMPLATES_DIR)
            self._updating_tree = False
            self.theme = "dark" if self.cfg.get("theme") == "dark" else "light"
            self.p = themes[self.theme]
            self._cards: list[tk.Frame] = []
            self._status_key = "grey"
            self._discord_disabled = False
            self.filter_var = tk.StringVar(value="all")
            self.tray_icon = None
            self._hidden_in_tray = False
            self._tray_hint_shown = False
            self._recovery_times: list[float] = []
            self._quit_in_progress = False
            self._quit_done = False

            self._build_ui()
            self._refresh_idle()
            self._init_tray()
            self.post_log(f"{APP_NAME} {APP_VERSION} запущен.")
            src_text = str(self.templates_dir) if self.templates_dir is not None else "встроенные"
            self.post_log(f"Папка стратегий: {src_text} ({len(self.names)} шт.).")
            if self.root_path is not None:
                self.post_log(f"Папка zapret: {self.root_path}")
            if self.root_path is None:
                self.post_log("ОШИБКА: не найдена папка zapret с bin\\winws2.exe.")
                messagebox.showerror(
                    APP_NAME,
                    "Не найдена папка zapret 2.0.0 с bin\\winws2.exe.\n\n"
                    "Встроенная копия zapret в программе также отсутствует.\n"
                    "Скачайте программу заново целиком (один файл Zapret Lite.exe).\n\n"
                    f"Ожидается папка:\n{Path.home() / 'Downloads' / DEFAULT_ROOT_NAME}",
                )
            self.tk.after(100, self._poll_queue)
            self.tk.after(1000, self._tick)
            self.tk.after(350, self._startup_official_check)

        # ---------------- тема и стили ----------------

        def _configure_styles(self) -> None:
            p = self.p
            F = "Segoe UI"
            style = ttk.Style(self.tk)
            try:
                style.theme_use("clam")
            except Exception:
                pass

            style.configure("TFrame", background=p["bg"])
            style.configure("Card.TFrame", background=p["card"])
            style.configure("TLabel", background=p["bg"], foreground=p["text"], font=(F, 10))
            style.configure("Title.TLabel", background=p["bg"], foreground=p["text"], font=(F + " Semibold", 20))
            style.configure("Sub.TLabel", background=p["bg"], foreground=p["muted"], font=(F, 9))
            style.configure("Link.TLabel", background=p["bg"], foreground=p["accent"], font=(F, 9))
            style.configure("Card.TLabel", background=p["card"], foreground=p["text"], font=(F, 10))
            style.configure("CardTitle.TLabel", background=p["card"], foreground=p["text"], font=(F + " Semibold", 10))
            style.configure("CardMuted.TLabel", background=p["card"], foreground=p["muted"], font=(F, 9))
            style.configure("CardSmall.TLabel", background=p["card"], foreground=p["muted"], font=(F, 8))
            style.configure("Ok.TLabel", background=p["card"], foreground=p["green"], font=(F + " Semibold", 11))
            style.configure("Fail.TLabel", background=p["card"], foreground=p["red"], font=(F + " Semibold", 11))

            def btn_style(name, bg, fg, hover, padding, font):
                style.configure(
                    name,
                    background=bg,
                    foreground=fg,
                    padding=padding,
                    font=font,
                    borderwidth=0,
                    relief="flat",
                    focusthickness=0,
                    focuscolor=bg,
                    bordercolor=bg,
                    lightcolor=bg,
                    darkcolor=bg,
                    anchor="center",
                )
                style.map(
                    name,
                    background=[("disabled", p["card2"]), ("pressed", hover), ("active", hover)],
                    foreground=[("disabled", p["grey"])],
                )

            btn_style("TButton", p["card2"], p["text"], p["accent_soft"], (11, 6), (F, 9))
            btn_style("Primary.TButton", p["accent"], p["on_accent"], p["accent_hover"], (14, 7), (F + " Semibold", 10))
            btn_style("Start.TButton", p["green"], p["on_accent"], p["green_hover"], (16, 10), (F + " Semibold", 11))
            btn_style("Stop.TButton", p["red"], p["on_accent"], p["red_hover"], (16, 10), (F + " Semibold", 11))
            btn_style("Warn.TButton", p["orange"], p["on_accent"], p["orange_hover"], (16, 10), (F + " Semibold", 11))
            btn_style("Small.TButton", p["card2"], p["text"], p["accent_soft"], (8, 4), (F, 9))

            style.configure(
                "Filter.Toolbutton",
                background=p["card"],
                foreground=p["muted"],
                padding=(10, 4),
                font=(F, 9),
                borderwidth=0,
                relief="flat",
                focuscolor=p["card"],
                bordercolor=p["card"],
                lightcolor=p["card"],
                darkcolor=p["card"],
            )
            style.map(
                "Filter.Toolbutton",
                background=[("selected", p["accent_soft"]), ("active", p["card2"])],
                foreground=[("selected", p["accent"]), ("active", p["text"])],
            )

            style.configure(
                "TNotebook",
                background=p["bg"],
                borderwidth=0,
                tabmargins=(0, 0, 0, 0),
                bordercolor=p["bg"],
                lightcolor=p["bg"],
                darkcolor=p["bg"],
            )
            style.configure(
                "TNotebook.Tab",
                background=p["bg"],
                foreground=p["muted"],
                padding=(18, 8),
                font=(F + " Semibold", 10),
                borderwidth=0,
                focuscolor=p["bg"],
                bordercolor=p["border"],
                lightcolor=p["border"],
                darkcolor=p["border"],
            )
            style.map(
                "TNotebook.Tab",
                background=[("selected", p["card"]), ("active", p["card2"])],
                foreground=[("selected", p["accent"]), ("active", p["text"])],
                bordercolor=[("selected", p["card"]), ("!selected", p["border"])],
                lightcolor=[("selected", p["card"]), ("!selected", p["border"])],
                darkcolor=[("selected", p["card"]), ("!selected", p["border"])],
            )

            style.configure(
                "Treeview",
                background=p["card"],
                fieldbackground=p["card"],
                foreground=p["text"],
                rowheight=27,
                font=(F, 9),
                borderwidth=0,
                relief="flat",
                bordercolor=p["card"],
                lightcolor=p["card"],
                darkcolor=p["card"],
            )
            style.map(
                "Treeview",
                background=[("selected", p["selection"])],
                foreground=[("selected", p["text"])],
            )
            style.configure(
                "Treeview.Heading",
                background=p["card2"],
                foreground=p["muted"],
                font=(F + " Semibold", 9),
                padding=(6, 5),
                relief="flat",
                borderwidth=0,
            )
            style.map(
                "Treeview.Heading",
                background=[("active", p["card2"])],
                foreground=[("active", p["text"])],
                bordercolor=[("active", p["card2"])],
                lightcolor=[("active", p["card2"])],
                darkcolor=[("active", p["card2"])],
            )
            style.configure(
                "Treeview.Heading",
                bordercolor=p["card2"],
                lightcolor=p["card2"],
                darkcolor=p["card2"],
            )

            style.configure(
                "TEntry",
                fieldbackground=p["card2"],
                foreground=p["text"],
                insertcolor=p["text"],
                bordercolor=p["border"],
                lightcolor=p["border"],
                darkcolor=p["border"],
                padding=(8, 6),
                relief="flat",
            )
            style.map(
                "TEntry",
                bordercolor=[("focus", p["accent"])],
                lightcolor=[("focus", p["accent"])],
                darkcolor=[("focus", p["accent"])],
            )

            for sb in ("TScrollbar", "Vertical.TScrollbar", "Horizontal.TScrollbar"):
                style.configure(
                    sb,
                    background=p["track"],
                    troughcolor=p["card"],
                    bordercolor=p["card"],
                    arrowcolor=p["muted"],
                    lightcolor=p["card"],
                    darkcolor=p["card"],
                    borderwidth=0,
                    relief="flat",
                    gripcount=0,
                )
                style.map(
                    sb,
                    background=[("active", p["muted"]), ("pressed", p["muted"])],
                    troughcolor=[("active", p["card"])],
                    lightcolor=[("active", p["card"])],
                    darkcolor=[("active", p["card"])],
                )

            style.configure(
                "Accent.Horizontal.TProgressbar",
                troughcolor=p["card2"],
                background=p["accent"],
                bordercolor=p["card2"],
                lightcolor=p["accent"],
                darkcolor=p["accent"],
                thickness=5,
            )

        def _apply_theme(self) -> None:
            p = themes[self.theme]
            self.p = p
            self._configure_styles()
            self.tk.configure(bg=p["bg"])
            for wrap in self._cards:
                try:
                    wrap.configure(bg=p["card"], highlightbackground=p["border"])
                except Exception:
                    pass
            self.dot.configure(bg=p["card"])
            self._set_dot(self._status_key)
            self.sw_discord.configure(bg=p["card"])
            self._draw_switch()
            self.txt_log.configure(
                bg=p["card2"],
                fg=p["text"],
                insertbackground=p["text"],
                selectbackground=p["selection"],
                selectforeground=p["text"],
                highlightbackground=p["border"],
            )
            self.lst_boost.configure(
                bg=p["card2"],
                fg=p["text"],
                selectbackground=p["selection"],
                selectforeground=p["text"],
                highlightbackground=p["border"],
                highlightcolor=p["accent"],
            )
            self.tree_strategies.tag_configure("ok", foreground=p["green"])
            self.tree_strategies.tag_configure("fail", foreground=p["red"])
            self.tree_strategies.tag_configure("unknown", foreground=p["muted"])
            self.tree_strategies.tag_configure("running", background=p["ok_soft"], foreground=p["green"])
            self.btn_theme.configure(text="Светлая тема" if self.theme == "dark" else "Тёмная тема")
            self.tk.update_idletasks()

        def on_toggle_theme(self) -> None:
            self.theme = "dark" if self.theme == "light" else "light"
            self.cfg["theme"] = self.theme
            save_config(self.cfg)
            self._apply_theme()
            self._append_log("Тема: " + ("тёмная" if self.theme == "dark" else "светлая"))

        def _draw_switch(self) -> None:
            if not hasattr(self, "sw_discord"):
                return
            p = self.p
            c = self.sw_discord
            c.delete("all")
            on = bool(self.var_discord.get())
            track = p["border"] if self._discord_disabled else (p["accent"] if on else p["track"])
            pts = [
                13, 1, 33, 1, 45, 1, 45, 13, 45, 25, 33, 25, 13, 25, 1, 25, 1, 13, 1, 1,
            ]
            c.create_polygon(pts, smooth=True, fill=track, outline="")
            kx = 23 if on else 3
            c.create_oval(kx, 3, kx + 20, 23, fill="#ffffff", outline="")

        def _update_discord_note(self) -> None:
            if not hasattr(self, "var_discord_note"):
                return
            if self.var_discord.get():
                self.var_discord_note.set(
                    "Включено — Discord работает через zapret. GearUP для Discord можно не включать."
                )
            else:
                self.var_discord_note.set(
                    "Выключено — Discord идёт через GearUP и не затрагивается zapret."
                )

        # ---------------- построение интерфейса ----------------

        def _card(self, parent, pad=(14, 12)):
            wrap = tk.Frame(
                parent,
                bg=self.p["card"],
                highlightthickness=1,
                highlightbackground=self.p["border"],
            )
            self._cards.append(wrap)
            inner = ttk.Frame(wrap, style="Card.TFrame", padding=pad)
            inner.pack(fill="both", expand=True)
            return wrap, inner

        def _build_ui(self) -> None:
            p = self.p
            self.tk.title(APP_NAME)
            self.tk.configure(bg=p["bg"])
            self._configure_styles()

            self._saved_geom = None
            raw_geom = str(self.cfg.get("window_geometry") or "")
            m = re.match(r"^(\d+)x(\d+)(?:([+-]-?\d+)([+-]-?\d+))?$", raw_geom)
            if m:
                try:
                    w = max(660, int(m.group(1)))
                    h = max(680, int(m.group(2)))
                    x = int(m.group(3).replace("+-", "-")) if m.group(3) else None
                    y = int(m.group(4).replace("+-", "-")) if m.group(4) else None
                    self._saved_geom = (w, h, x, y)
                except ValueError:
                    self._saved_geom = None
            self.tk.minsize(660, 680)

            outer = ttk.Frame(self.tk, padding=(20, 16, 20, 10))
            outer.pack(fill="both", expand=True)

            head = ttk.Frame(outer)
            head.pack(fill="x", pady=(0, 12))
            head.columnconfigure(0, weight=1)
            head_left = ttk.Frame(head)
            head_left.grid(row=0, column=0, sticky="w")
            ttk.Label(head_left, text=APP_NAME, style="Title.TLabel").pack(anchor="w")
            ttk.Label(
                head_left,
                text="YouTube, Twitch, Instagram и билды Deadlock — всегда. Discord — по переключателю.",
                style="Sub.TLabel",
            ).pack(anchor="w", pady=(2, 0))
            head_right = ttk.Frame(head)
            head_right.grid(row=0, column=1, sticky="ne", padx=(12, 0), pady=(4, 0))
            self.btn_tray = ttk.Button(
                head_right,
                text="В трей" if TRAY_AVAILABLE else "Свернуть",
                style="Small.TButton",
                command=self.hide_to_tray,
            )
            self.btn_tray.pack(side="left", padx=(0, 6))
            self.btn_theme = ttk.Button(
                head_right, text="Тёмная тема", style="Small.TButton", command=self.on_toggle_theme
            )
            self.btn_theme.pack(side="left")

            self.nb = ttk.Notebook(outer)
            self.nb.pack(fill="both", expand=True)

            # ================= Вкладка «Обход» =================
            self.tab_main = ttk.Frame(self.nb, padding=(0, 12, 0, 0))
            self.nb.add(self.tab_main, text="Обход")

            # Статус и главная кнопка
            wrap, c1 = self._card(self.tab_main)
            wrap.pack(fill="x", pady=(0, 10))
            c1.columnconfigure(0, weight=1)
            status_row = ttk.Frame(c1, style="Card.TFrame")
            status_row.grid(row=0, column=0, sticky="w")
            self.dot = tk.Canvas(status_row, width=18, height=18, bg=p["card"], highlightthickness=0)
            self.dot.pack(side="left", padx=(0, 8))
            self.dot_id = self.dot.create_oval(4, 4, 14, 14, fill=p["grey"], outline="")
            st_text = ttk.Frame(status_row, style="Card.TFrame")
            st_text.pack(side="left")
            self.var_status = tk.StringVar(value="Остановлено")
            self.var_sub = tk.StringVar(value="Нажмите «Запустить»")
            ttk.Label(
                st_text, textvariable=self.var_status, style="Card.TLabel", font=("Segoe UI Semibold", 13)
            ).pack(anchor="w")
            ttk.Label(st_text, textvariable=self.var_sub, style="CardMuted.TLabel").pack(anchor="w")
            self.btn_main = ttk.Button(c1, text="Запустить", style="Start.TButton", width=17, command=self.on_main)
            self.btn_main.grid(row=0, column=1, sticky="e", padx=(12, 0))
            self.btn_auto_top = ttk.Button(
                c1, text="Подобрать и запустить", style="Primary.TButton", width=17, command=self.on_auto
            )
            self.btn_auto_top.grid(row=1, column=1, sticky="e", padx=(12, 0), pady=(6, 0))
            self.btn_diag = ttk.Button(
                c1, text="Диагностика", style="Small.TButton", width=17, command=self.on_diagnostics
            )
            self.btn_diag.grid(row=2, column=1, sticky="e", padx=(12, 0), pady=(6, 0))
            self.progress = ttk.Progressbar(
                c1, style="Accent.Horizontal.TProgressbar", mode="determinate", maximum=100
            )
            self.progress.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 0))
            self.progress.grid_remove()

            # Discord
            wrap, c2 = self._card(self.tab_main)
            wrap.pack(fill="x", pady=(0, 10))
            c2.columnconfigure(1, weight=1)
            self.var_discord = tk.BooleanVar(value=bool(self.cfg.get("discord_enabled", False)))
            self.var_discord_note = tk.StringVar(value="")
            self.sw_discord = tk.Canvas(
                c2, width=46, height=26, bg=p["card"], highlightthickness=0, cursor="hand2"
            )
            self.sw_discord.grid(row=0, column=0, sticky="w", padx=(0, 10))
            self.sw_discord.bind("<Button-1>", self._click_discord_switch)
            self.lbl_discord_title = ttk.Label(
                c2, text="Обрабатывать Discord через zapret", style="CardTitle.TLabel", cursor="hand2"
            )
            self.lbl_discord_title.grid(row=0, column=1, sticky="w")
            self.lbl_discord_title.bind("<Button-1>", self._click_discord_switch)
            ttk.Label(
                c2,
                textvariable=self.var_discord_note,
                style="CardMuted.TLabel",
                justify="left",
                wraplength=575,
            ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
            self._update_discord_note()
            self._draw_switch()

            # Область стратегий / встроенной диагностики
            self.strategy_host = ttk.Frame(self.tab_main)
            self.strategy_host.pack(fill="both", expand=True)

            self.c3_wrap, c3 = self._card(self.strategy_host)
            self.c3_wrap.pack(fill="both", expand=True)
            c3.columnconfigure(0, weight=1)
            self.c3_header = ttk.Frame(c3, style="Card.TFrame")
            self.c3_header.grid(row=0, column=0, sticky="ew")
            self.c3_header.columnconfigure(0, weight=1)
            self.var_strat_title = tk.StringVar(value="Стратегия")
            ttk.Label(
                self.c3_header, textvariable=self.var_strat_title, style="CardTitle.TLabel"
            ).grid(row=0, column=0, sticky="w")
            filt = ttk.Frame(self.c3_header, style="Card.TFrame")
            filt.grid(row=0, column=1, sticky="e")
            self._filter_buttons: list[ttk.Radiobutton] = []
            for val, label in (("all", "Все"), ("ok", "Рабочие"), ("fail", "Нерабочие")):
                rb = ttk.Radiobutton(
                    filt,
                    text=label,
                    value=val,
                    variable=self.filter_var,
                    style="Filter.Toolbutton",
                    command=self._on_filter_change,
                )
                rb.pack(side="left", padx=(4, 0))
                self._filter_buttons.append(rb)

            tree_frame = ttk.Frame(c3, style="Card.TFrame")
            tree_frame.grid(row=1, column=0, sticky="ew", pady=(8, 0))
            tree_frame.columnconfigure(0, weight=1)
            self.tree_strategies = ttk.Treeview(
                tree_frame,
                columns=("name", "status", "tested"),
                show="headings",
                height=7,
                selectmode="browse",
            )
            self.tree_strategies.heading("name", text="Стратегия", anchor="w")
            self.tree_strategies.heading("status", text="Статус проверки", anchor="w")
            self.tree_strategies.heading("tested", text="Проверена", anchor="center")
            self.tree_strategies.column("name", width=225, minwidth=170, anchor="w", stretch=True)
            self.tree_strategies.column("status", width=225, minwidth=180, anchor="w", stretch=False)
            self.tree_strategies.column("tested", width=85, minwidth=70, anchor="center", stretch=False)
            tree_sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree_strategies.yview)
            self.tree_strategies.configure(yscrollcommand=tree_sb.set)
            self.tree_strategies.grid(row=0, column=0, sticky="ew")
            tree_sb.grid(row=0, column=1, sticky="ns")
            self.tree_strategies.bind("<<TreeviewSelect>>", self.on_strategy_selected)
            self.tree_strategies.bind("<Double-1>", self.on_strategy_double_click)

            btn_row = ttk.Frame(c3, style="Card.TFrame")
            btn_row.grid(row=2, column=0, sticky="ew", pady=(10, 0))
            self.btn_auto = ttk.Button(
                btn_row, text="Подобрать и запустить", style="Primary.TButton", command=self.on_auto
            )
            self.btn_auto.pack(side="left")
            self.btn_check_sel = ttk.Button(
                btn_row, text="Проверить выбранную", style="TButton", command=self.on_check_selected
            )
            self.btn_check_sel.pack(side="left", padx=(8, 0))
            self.btn_check_all = ttk.Button(
                btn_row, text="Проверить все", style="TButton", command=self.on_check_all
            )
            self.btn_check_all.pack(side="left", padx=(8, 0))

            src_row = ttk.Frame(c3, style="Card.TFrame")
            src_row.grid(row=3, column=0, sticky="ew", pady=(10, 0))
            src_row.columnconfigure(0, weight=1)
            self.var_tpl = tk.StringVar(value="")
            self.lbl_tpl = ttk.Label(
                src_row,
                textvariable=self.var_tpl,
                style="CardMuted.TLabel",
                justify="left",
                wraplength=330,
            )
            self.lbl_tpl.grid(row=0, column=0, sticky="w", padx=(0, 8))
            src_btns = ttk.Frame(src_row, style="Card.TFrame")
            src_btns.grid(row=0, column=1, sticky="e")
            self.btn_tpl_browse = ttk.Button(
                src_btns, text="Выбрать папку…", style="Small.TButton", command=self.on_choose_folder
            )
            self.btn_tpl_browse.pack(side="left")
            self.btn_tpl_auto = ttk.Button(
                src_btns, text="Найти", style="Small.TButton", command=self.on_auto_find_folder
            )
            self.btn_tpl_auto.pack(side="left", padx=(6, 0))
            self.btn_tpl_embedded = ttk.Button(
                src_btns, text="Встроенные", style="Small.TButton", command=self.on_use_embedded
            )
            self.btn_tpl_embedded.pack(side="left", padx=(6, 0))
            self._refresh_source_label()

            ttk.Label(
                c3,
                text="✓ работает · ✗ не работает · — не проверялась. Проверка: YouTube, видеосервер, Twitch и билды Deadlock.\n"
                     "Двойной клик по стратегии — переключиться на неё (если обход выключен — запустить).\n"
                     "«Проверить все» занимает 1–2 минуты; «Подобрать и запустить» идёт по списку до первой рабочей.",
                style="CardSmall.TLabel",
                justify="left",
            ).grid(row=4, column=0, sticky="w", pady=(8, 0))

            # Встроенная панель диагностики (показывается вместо карточки стратегий)
            self.diag_wrap, diag = self._card(self.strategy_host)
            diag.columnconfigure(0, weight=1)
            diag_head = ttk.Frame(diag, style="Card.TFrame")
            diag_head.grid(row=0, column=0, sticky="ew")
            diag_head.columnconfigure(0, weight=1)
            ttk.Label(diag_head, text="Диагностика", style="CardTitle.TLabel").grid(row=0, column=0, sticky="w")
            self.var_diag_summary = tk.StringVar(value="")
            ttk.Label(
                diag_head, textvariable=self.var_diag_summary, style="CardMuted.TLabel"
            ).grid(row=0, column=1, sticky="e")
            self.diag_rows_frame = ttk.Frame(diag, style="Card.TFrame")
            self.diag_rows_frame.grid(row=1, column=0, sticky="ew", pady=(10, 0))
            self.diag_rows_frame.columnconfigure(0, weight=1)
            self.var_diag_note = tk.StringVar(value="")
            ttk.Label(
                diag,
                textvariable=self.var_diag_note,
                style="CardMuted.TLabel",
                justify="left",
                wraplength=600,
            ).grid(row=2, column=0, sticky="w", pady=(8, 0))
            diag_btns = ttk.Frame(diag, style="Card.TFrame")
            diag_btns.grid(row=3, column=0, sticky="ew", pady=(12, 0))
            self.btn_diag_again = ttk.Button(
                diag_btns, text="Повторить", style="TButton", command=self.on_diagnostics
            )
            self.btn_diag_again.pack(side="left")
            self.btn_diag_back = ttk.Button(
                diag_btns, text="Назад к стратегиям", style="Primary.TButton", command=self._hide_diag_panel
            )
            self.btn_diag_back.pack(side="left", padx=(8, 0))

            # ================= Вкладка «Домены» =================
            tab_dom = ttk.Frame(self.nb, padding=(0, 12, 0, 0))
            self.nb.add(tab_dom, text="Домены")
            tab_dom.columnconfigure(0, weight=1)
            tab_dom.rowconfigure(0, weight=1)
            wrap, c4 = self._card(tab_dom)
            wrap.grid(row=0, column=0, sticky="nsew")
            c4.columnconfigure(0, weight=1)
            c4.rowconfigure(3, weight=1)
            ttk.Label(c4, text="Boost — обрабатывать через zapret", style="CardTitle.TLabel").grid(
                row=0, column=0, sticky="w"
            )
            ttk.Label(
                c4,
                text="Ссылка или домен — сайт пойдёт через zapret. YouTube, Twitch, Instagram и билды Deadlock "
                     "уже включены всегда. Изменения применяются сразу.",
                style="CardMuted.TLabel",
                justify="left",
                wraplength=600,
            ).grid(row=1, column=0, sticky="w", pady=(4, 10))
            entry_row = ttk.Frame(c4, style="Card.TFrame")
            entry_row.grid(row=2, column=0, sticky="ew")
            entry_row.columnconfigure(0, weight=1)
            self.var_boost = tk.StringVar()
            self.ent_boost = ttk.Entry(entry_row, textvariable=self.var_boost)
            self.ent_boost.grid(row=0, column=0, sticky="ew", padx=(0, 8))
            self.ent_boost.bind("<Return>", lambda _e: self.on_add_boost())
            self.btn_add_boost = ttk.Button(
                entry_row, text="Добавить", style="Primary.TButton", command=self.on_add_boost
            )
            self.btn_add_boost.grid(row=0, column=1, sticky="e")
            list_row = ttk.Frame(c4, style="Card.TFrame")
            list_row.grid(row=3, column=0, sticky="nsew", pady=(10, 0))
            list_row.columnconfigure(0, weight=1)
            list_row.rowconfigure(0, weight=1)
            self.lst_boost = tk.Listbox(
                list_row,
                height=9,
                selectmode=tk.BROWSE,
                exportselection=False,
                bg=p["card2"],
                fg=p["text"],
                selectbackground=p["selection"],
                selectforeground=p["text"],
                relief="flat",
                highlightthickness=1,
                highlightbackground=p["border"],
                highlightcolor=p["accent"],
                font=("Consolas", 10),
                activestyle="none",
            )
            self.lst_boost.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
            self.btn_del_boost = ttk.Button(
                list_row, text="Удалить выбранное", style="TButton", command=self.on_remove_boost
            )
            self.btn_del_boost.grid(row=0, column=1, sticky="nw")
            self.var_boost_empty = tk.StringVar(value="")
            ttk.Label(
                c4, textvariable=self.var_boost_empty, style="CardMuted.TLabel"
            ).grid(row=4, column=0, sticky="w", pady=(6, 0))
            ttk.Label(
                c4,
                text="Встроено: builds.braydendwyer.com · relay.blackmore.academy · "
                     "relay-data.blackmore.academy · builds.blackmore.academy",
                style="CardSmall.TLabel",
                justify="left",
                wraplength=600,
            ).grid(row=5, column=0, sticky="w", pady=(4, 0))
            self._refresh_boost_list()

            # ================= Вкладка «Журнал» =================
            self.tab_log = ttk.Frame(self.nb, padding=(0, 12, 0, 0))
            self.nb.add(self.tab_log, text="Журнал")
            self.tab_log.columnconfigure(0, weight=1)
            self.tab_log.rowconfigure(0, weight=1)
            wrap, c5 = self._card(self.tab_log)
            wrap.grid(row=0, column=0, sticky="nsew")
            c5.columnconfigure(0, weight=1)
            c5.rowconfigure(1, weight=1)
            log_head = ttk.Frame(c5, style="Card.TFrame")
            log_head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
            ttk.Label(log_head, text="Журнал", style="CardTitle.TLabel").pack(side="left")
            self.btn_copy_log = ttk.Button(
                log_head, text="Копировать", style="Small.TButton", command=self.on_copy_log
            )
            self.btn_copy_log.pack(side="right")
            text_frame = ttk.Frame(c5, style="Card.TFrame")
            text_frame.grid(row=1, column=0, sticky="nsew")
            text_frame.columnconfigure(0, weight=1)
            text_frame.rowconfigure(0, weight=1)
            self.txt_log = tk.Text(
                text_frame,
                height=20,
                wrap="none",
                bg=p["card2"],
                fg=p["text"],
                selectbackground=p["selection"],
                selectforeground=p["text"],
                insertbackground=p["text"],
                relief="flat",
                font=("Consolas", 9),
                padx=10,
                pady=8,
                state="disabled",
                highlightthickness=1,
                highlightbackground=p["border"],
                highlightcolor=p["border"],
            )
            log_vsb = ttk.Scrollbar(text_frame, orient="vertical", command=self.txt_log.yview)
            log_hsb = ttk.Scrollbar(text_frame, orient="horizontal", command=self.txt_log.xview)
            self.txt_log.configure(yscrollcommand=log_vsb.set, xscrollcommand=log_hsb.set)
            self.txt_log.grid(row=0, column=0, sticky="nsew")
            log_vsb.grid(row=0, column=1, sticky="ns")
            log_hsb.grid(row=1, column=0, columnspan=2, sticky="ew")

            # Нижняя строка: версия и ссылка на GitHub
            foot = ttk.Frame(outer)
            foot.pack(fill="x", pady=(8, 0))
            ttk.Label(
                foot,
                text=f"{APP_NAME} {APP_VERSION} · zapret 2.0.0 / winws2 ·",
                style="Sub.TLabel",
            ).pack(side="left")
            link = ttk.Label(foot, text="GitHub", style="Link.TLabel", cursor="hand2")
            link.pack(side="left", padx=(4, 0))
            link.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_URL))

            self._apply_theme()
            self._apply_window_geometry()

        def _apply_window_geometry(self) -> None:
            self.tk.update_idletasks()
            req_w = self.tk.winfo_reqwidth()
            req_h = self.tk.winfo_reqheight()
            sw = self.tk.winfo_screenwidth()
            sh = self.tk.winfo_screenheight()
            w = max(720, req_w + 8)
            h = max(740, req_h + 8)
            x = y = None
            if self._saved_geom is not None:
                sw_, sh_, sx_, sy_ = self._saved_geom
                w = max(w, sw_)
                h = max(h, sh_)
                x, y = sx_, sy_
            w = min(w, sw)
            h = min(h, sh)
            if x is None or y is None:
                x = max(0, (sw - w) // 2)
                y = max(0, (sh - h) // 2 - 30)
            else:
                x = max(0, min(x, max(0, sw - w)))
                y = max(0, min(y, max(0, sh - h)))
            self.tk.geometry(f"{w}x{h}+{x}+{y}")

        # ---------------- очередь событий из потоков ----------------

        def post_log(self, msg: str) -> None:
            self.q.put(("log", msg))

        def post_call(self, fn) -> None:
            self.q.put(("call", fn))

        def post_ok(self, fn, result) -> None:
            self.q.put(("ok", fn, result))

        def post_err(self, fn, exc: Exception) -> None:
            self.q.put(("err", fn, exc))

        def submit(self, work, on_ok, on_err=None) -> None:
            def runner():
                try:
                    result = work()
                except Exception as exc:  # noqa: BLE001
                    self.post_err(on_err, exc)
                else:
                    self.post_ok(on_ok, result)

            threading.Thread(target=runner, daemon=True).start()

        def _poll_queue(self) -> None:
            try:
                while True:
                    item = self.q.get_nowait()
                    typ = item[0]
                    if typ == "log":
                        self._append_log(item[1])
                    elif typ == "call":
                        try:
                            item[1]()
                        except Exception:
                            pass
                    elif typ == "ok":
                        cb, result = item[1], item[2]
                        if cb is not None:
                            cb(result)
                    elif typ == "err":
                        cb, exc = item[1], item[2]
                        if cb is not None:
                            cb(exc)
                        else:
                            self._handle_error(exc)
            except queue.Empty:
                pass
            self.tk.after(100, self._poll_queue)

        def _append_log(self, msg: str) -> None:
            try:
                APP_DATA.mkdir(parents=True, exist_ok=True)
                day = _dt.datetime.now().strftime("%Y-%m-%d")
                with open(LOG_DIR / f"app-{day}.log", "a", encoding="utf-8") as f:
                    f.write(f"[{now_str()}] {msg}\n")
            except Exception:
                pass
            self.txt_log.configure(state="normal")
            self.txt_log.insert("end", f"[{now_str()}] {msg}\n")
            # Ограничиваем журнал в окне 400 строками.
            try:
                line_count = int(self.txt_log.index("end-1c").split(".")[0])
                if line_count > 400:
                    self.txt_log.delete("1.0", f"{line_count - 400}.0")
            except Exception:
                pass
            self.txt_log.see("end")
            self.txt_log.configure(state="disabled")

        def on_copy_log(self) -> None:
            try:
                text = self.txt_log.get("1.0", "end-1c")
                self.tk.clipboard_clear()
                self.tk.clipboard_append(text)
                self._append_log("Журнал скопирован в буфер обмена.")
            except Exception:
                pass

        # ---------------- папка zapret / стратегий ----------------

        def _refresh_source_label(self) -> None:
            if not hasattr(self, "var_tpl"):
                return
            if self.templates_dir is not None and self.templates_dir != EMBEDDED_TEMPLATES_DIR:
                where = self.templates_dir.name
            else:
                where = "встроенные"
            self.var_tpl.set(f"Папка стратегий: {where} ({len(self.names)} шт.)")

        def _filtered_names(self) -> list[str]:
            mode = self.filter_var.get() if hasattr(self, "filter_var") else "all"
            if mode == "all":
                return list(self.names)
            statuses = self.cfg.get("strategy_status") or {}
            out: list[str] = []
            for fn in self.names:
                rec = statuses.get(fn)
                if not isinstance(rec, dict):
                    continue
                if mode == "ok" and rec.get("ok"):
                    out.append(fn)
                elif mode == "fail" and not rec.get("ok"):
                    out.append(fn)
            return out

        def _on_filter_change(self) -> None:
            if self.busy:
                return
            self._refresh_strategy_tree()

        def _rebuild_strategy_tree(self) -> None:
            if not hasattr(self, "tree_strategies"):
                return
            self._updating_tree = True
            try:
                self.tree_strategies.delete(*self.tree_strategies.get_children())
            finally:
                self._updating_tree = False
            self._refresh_strategy_tree()

        def _apply_source(self, new_root: Path | None, new_tdir: Path | None, source: str) -> None:
            if new_root is None or not is_zapret_root(new_root):
                messagebox.showerror(
                    APP_NAME,
                    "Не найдена рабочая папка zapret с bin\\winws2.exe и lists.\n"
                    "Встроенная копия zapret также недоступна.",
                    parent=self.tk,
                )
                return
            if new_tdir is not None:
                new_tdir = Path(new_tdir)
                if new_tdir == EMBEDDED_TEMPLATES_DIR:
                    new_tdir = None
            if new_tdir is not None and not is_strategies_dir(new_tdir):
                messagebox.showerror(
                    APP_NAME,
                    "В выбранной папке нет стратегий general*.bat.",
                    parent=self.tk,
                )
                return
            valid: list[str] = []
            for fn in template_filenames(new_tdir):
                try:
                    parse_template_args(fn, new_root, new_tdir)
                    valid.append(fn)
                except Exception:
                    pass
            if not valid:
                messagebox.showerror(
                    APP_NAME,
                    "В выбранной папке не найдено подходящих стратегий general*.bat.",
                    parent=self.tk,
                )
                return
            changed = (new_root != self.root_path) or (new_tdir != self.templates_dir)
            was_running = bool(self.engine is not None and self.engine.is_running())
            if was_running:
                self._append_log("Останавливаю winws2 для смены папки…")
                try:
                    self.engine.stop()
                except Exception:
                    pass
            self.crashed = False
            self.root_path = new_root
            self.templates_dir = new_tdir
            self.engine = WinwsEngine(new_root, log_cb=self.post_log, templates_dir=new_tdir)
            self.names = valid
            if changed:
                self.cfg["strategy_status"] = {}
                self.filter_var.set("all")
            if self.cfg.get("strategy") not in valid:
                pref = self.cfg.get("last_good")
                if pref in valid:
                    self.cfg["strategy"] = pref
                elif "general (FAKE TLS AUTO ALT).bat" in valid:
                    self.cfg["strategy"] = "general (FAKE TLS AUTO ALT).bat"
                elif "general (ALT11).bat" in valid:
                    self.cfg["strategy"] = "general (ALT11).bat"
                else:
                    self.cfg["strategy"] = valid[0]
            if self.cfg.get("last_good") not in valid:
                self.cfg["last_good"] = self.cfg["strategy"]
            self.cfg["root"] = str(new_root)
            self.cfg["strategies_dir"] = str(new_tdir) if new_tdir is not None else ""
            self.cfg["strategies_source"] = (
                "embedded" if new_tdir is None else (source or "folder")
            )
            save_config(self.cfg)
            self._hide_diag_panel()
            self._rebuild_strategy_tree()
            self._refresh_source_label()
            where = str(new_tdir) if new_tdir is not None else "встроенные"
            self._append_log(f"Папка стратегий: {where} ({len(valid)} шт.).")
            if was_running:
                self._begin_start()
            else:
                self._refresh_idle()

        def _choose_folder_path(self, path: Path) -> None:
            try:
                p = Path(path).resolve()
            except OSError:
                p = Path(path)
            if not p.is_dir():
                messagebox.showerror(APP_NAME, "Папка не найдена.", parent=self.tk)
                return
            root_ok = is_zapret_root(p)
            strat_ok = is_strategies_dir(p)
            if root_ok:
                if strat_ok:
                    self._apply_source(p, p, "folder")
                else:
                    # Папка zapret без .bat — движок берём из неё, стратегии встроенные.
                    self._apply_source(p, None, "auto")
                return
            if strat_ok:
                new_root = self.root_path
                if new_root is None or not is_zapret_root(new_root):
                    try:
                        new_root = ensure_bundled_zapret()
                    except Exception:
                        new_root = None
                if new_root is None:
                    messagebox.showerror(
                        APP_NAME,
                        "Найдены только стратегии .bat, но нет движка zapret (bin\\winws2.exe)\n"
                        "и встроенная копия недоступна.",
                        parent=self.tk,
                    )
                    return
                self._apply_source(new_root, p, "folder")
                return
            messagebox.showerror(
                APP_NAME,
                "В выбранной папке нет ни zapret (bin\\winws2.exe), ни стратегий general*.bat.\n\n"
                "Укажите папку zapret-discord-youtube-… или папку с файлами general*.bat.",
                parent=self.tk,
            )

        def on_choose_folder(self) -> None:
            if self.busy:
                return
            start_dir = ""
            if self.templates_dir is not None and self.templates_dir.is_dir():
                start_dir = str(self.templates_dir)
            elif self.root_path is not None and self.root_path.is_dir():
                start_dir = str(self.root_path)
            else:
                dl = Path.home() / "Downloads"
                if dl.is_dir():
                    start_dir = str(dl)
            chosen = filedialog.askdirectory(
                title="Выберите папку zapret или папку со стратегиями general*.bat",
                initialdir=start_dir or None,
                parent=self.tk,
            )
            if chosen:
                self._choose_folder_path(Path(chosen))

        def _find_folder_work(self) -> str:
            extra: list[Path] = []
            if self.root_path is not None and self.root_path.exists():
                extra.append(self.root_path.parent)
            extra.append(Path.home() / "Downloads")
            found = auto_scan_zapret_roots(extra_bases=extra)
            return str(found[0]) if found else ""

        def _on_folder_found(self, result) -> None:
            self.busy = False
            self.task = None
            self._refresh_idle()
            if not result:
                self._append_log("Автопоиск: папка zapret не найдена.")
                messagebox.showinfo(
                    APP_NAME,
                    "Папка zapret не найдена.\n\n"
                    "Укажите её вручную кнопкой «Выбрать папку…».",
                    parent=self.tk,
                )
                return
            p = Path(result)
            self._append_log(f"Автопоиск: найдена папка {p}")
            self._choose_folder_path(p)

        def on_auto_find_folder(self) -> None:
            if self.busy:
                return
            self._set_busy(
                "find_folder",
                "Поиск папки zapret…",
                "Проверяю Downloads, диск и папки рядом…",
                "blue",
            )
            self.submit(self._find_folder_work, self._on_folder_found, self._on_worker_error)

        def on_use_embedded(self) -> None:
            if self.busy:
                return
            if self.templates_dir is None:
                self._append_log("Уже используются встроенные стратегии.")
                return
            if self.root_path is None:
                return
            self._apply_source(self.root_path, None, "embedded")

        # ---------------- состояние интерфейса ----------------

        def _set_dot(self, key: str) -> None:
            self._status_key = key
            self.dot.itemconfigure(self.dot_id, fill=self.p.get(key, self.p["grey"]))

        def _set_controls(self, enabled: bool) -> None:
            state_btn = "normal" if enabled else "disabled"
            for w in (
                self.btn_main, self.btn_diag, self.btn_check_all, self.btn_check_sel,
                self.btn_tpl_browse, self.btn_tpl_auto, self.btn_tpl_embedded,
                self.ent_boost, self.btn_add_boost, self.btn_del_boost, self.lst_boost,
                self.btn_diag_again, self.btn_diag_back,
                *getattr(self, "_filter_buttons", []),
            ):
                w.configure(state=state_btn)
            self._discord_disabled = not enabled
            self._draw_switch()
            if self.task in self.TEST_TASKS:
                self.btn_auto.configure(state="normal", text="Отмена")
            else:
                self.btn_auto.configure(state=state_btn, text="Подобрать и запустить")
            # Верхняя кнопка автоподбора: во время «Проверить все»/диагностики недоступна,
            # во время самого автоподбора превращается в «Отмена».
            if self.task == "auto":
                self.btn_auto_top.configure(state="normal", text="Отмена")
            else:
                self.btn_auto_top.configure(state=state_btn, text="Подобрать и запустить")

        def _refresh_idle(self) -> None:
            if self.busy:
                return
            self.task = None
            self._set_controls(True)
            try:
                self.progress.grid_remove()
            except Exception:
                pass
            running = bool(self.engine and self.engine.is_running())
            self.last_running = running
            if running:
                self.crashed = False
                self._set_dot("green")
                self.var_status.set("Работает")
                st = self.cfg.get("strategy", "")
                disc = "вкл" if self.var_discord.get() else "выкл (GearUP)"
                self.var_sub.set(f"{short_display_name(st)} · Discord: {disc}")
                self.btn_main.configure(text="Остановить", style="Stop.TButton")
            elif self.crashed:
                self._set_dot("red")
                self.var_status.set("Обход остановился")
                self.var_sub.set("winws2 завершился неожиданно — нажмите «Перезапустить»")
                self.btn_main.configure(text="Перезапустить", style="Warn.TButton")
            else:
                self._set_dot("grey")
                self.var_status.set("Остановлено")
                st = self.cfg.get("strategy", "")
                chosen = short_display_name(st) if st else "Стратегия не выбрана"
                self.var_sub.set(f"{chosen} · нажмите «Запустить»")
                self.btn_main.configure(text="Запустить", style="Start.TButton")
            self._refresh_strategy_tree()

        def _set_busy(self, task: str, status: str, sub: str = "", color: str | None = None) -> None:
            self.busy = True
            self.task = task
            self.var_status.set(status)
            self.var_sub.set(sub)
            if color:
                self._set_dot(color)
            if task in self.TEST_TASKS:
                self.progress.configure(maximum=100, value=0)
                self.progress.grid()
            else:
                self.progress.grid_remove()
            self._set_controls(False)
            if task in self.TEST_TASKS:
                self.btn_auto.configure(state="normal", text="Отмена")
            self.tk.update_idletasks()

        def _clear_busy(self) -> None:
            self.busy = False
            self.task = None
            self._refresh_idle()

        def _update_progress(self, done: int, total: int) -> None:
            if self.busy and self.task in self.TEST_TASKS and total > 0:
                try:
                    self.progress.configure(maximum=total, value=max(0, min(done, total)))
                except Exception:
                    pass

        def _handle_error(self, exc: Exception) -> None:
            if isinstance(exc, UserCancelled):
                self._clear_busy()
                return
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("ОШИБКА: " + msg.replace("\n", " "))
            messagebox.showerror(APP_NAME, msg)

        # ---------------- трей ----------------

        def _init_tray(self) -> None:
            if not TRAY_AVAILABLE:
                return
            try:
                ico = resource_dir("app.ico")
                image = _PilImage.open(ico).convert("RGBA")

                def on_show(icon=None, item=None):
                    self.post_call(self.show_from_tray)

                def on_toggle(icon=None, item=None):
                    self.post_call(self._tray_toggle_bypass)

                def on_quit(icon=None, item=None):
                    self.post_call(self._quit_from_tray)

                menu = pystray.Menu(
                    pystray.MenuItem("Открыть Zapret Lite", on_show, default=True),
                    pystray.MenuItem(
                        lambda item: "Остановить обход" if self._engine_running() else "Запустить обход",
                        on_toggle,
                    ),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem("Выход", on_quit),
                )
                self.tray_icon = pystray.Icon("ZapretLite", image, APP_NAME, menu)
                threading.Thread(target=self._run_tray, daemon=True, name="ZapretLiteTray").start()
            except Exception as exc:  # noqa: BLE001
                self.tray_icon = None
                self.post_log("Трей недоступен: " + str(exc)[:160])

        def _run_tray(self) -> None:
            try:
                icon = self.tray_icon
                if icon is not None:
                    icon.run()
            except Exception:
                pass

        def _engine_running(self) -> bool:
            try:
                return bool(self.engine is not None and self.engine.is_running())
            except Exception:
                return False

        def _stop_tray(self) -> None:
            icon = self.tray_icon
            self.tray_icon = None
            if icon is not None:
                try:
                    icon.stop()
                except Exception:
                    pass

        def _notify_tray(self, text: str, title: str = APP_NAME) -> None:
            icon = self.tray_icon
            if icon is None:
                return
            try:
                icon.notify(text, title)
            except Exception:
                pass

        def hide_to_tray(self) -> None:
            if self.tray_icon is None:
                try:
                    self.tk.iconify()
                except Exception:
                    pass
                return
            try:
                self.tk.withdraw()
            except Exception:
                pass
            self._hidden_in_tray = True
            self._append_log("Окно свёрнуто в трей.")
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self._notify_tray(
                    "Zapret Lite работает в трее. Двойной клик по значку — открыть окно."
                )

        def show_from_tray(self) -> None:
            self._hidden_in_tray = False
            try:
                self.tk.deiconify()
                self.tk.state("normal")
                self.tk.lift()
                self.tk.focus_force()
            except Exception:
                pass
            self._refresh_idle()

        def _tray_toggle_bypass(self) -> None:
            if self.busy:
                return
            self.on_main()

        def _quit_from_tray(self) -> None:
            if self._quit_in_progress:
                return
            self._quit_in_progress = True
            self._append_log("Выход из программы…")
            if self.busy:
                if self.task in self.TEST_TASKS:
                    self.cancel_event.set()
                self.tk.after(150, self._finish_quit_when_idle)
            else:
                self._quit_app()

        def _finish_quit_when_idle(self) -> None:
            if self.busy:
                self.tk.after(150, self._finish_quit_when_idle)
                return
            self._quit_app()

        def _save_window_state(self) -> None:
            try:
                g = self.tk.geometry()
                if re.match(r"^\d+x\d+(?:[+-]-?\d+[+-]-?\d+)?$", g):
                    self.cfg["window_geometry"] = g
            except Exception:
                pass

        def _quit_app(self) -> None:
            if self._quit_done:
                return
            self._quit_done = True
            try:
                if self.engine is not None and self.engine.is_running():
                    self._append_log("Завершение работы: останавливаю winws2…")
                    self.engine.stop()
            except Exception:
                pass
            self._stop_tray()
            self._save_window_state()
            save_config(self.cfg)
            try:
                self.tk.destroy()
            except Exception:
                pass

        # ---------------- проверка официального менеджера ----------------

        def _official_prompt(self) -> bool:
            """True — можно продолжать (официальный менеджер закрыт/не запущен)."""
            if not official_manager_running():
                return True
            ans = messagebox.askyesno(
                APP_NAME,
                "Обнаружен запущенный официальный Zapret Manager.\n\n"
                "Два менеджера не могут работать одновременно. Закрыть его сейчас?",
                parent=self.tk,
            )
            if not ans:
                self._append_log("Официальный Zapret Manager не закрыт — запуск отменён.")
                return False
            self.pending_kill_official = True
            return True

        def _startup_official_check(self) -> None:
            if self.official_checked:
                return
            self.official_checked = True
            if official_manager_running():
                self._append_log("Обнаружен официальный Zapret Manager.")
                if self._official_prompt():
                    if self.busy:
                        return
                    kill = self.pending_kill_official
                    self.pending_kill_official = False
                    self._set_busy("close_official", "Закрываю Zapret Manager…", "", "blue")

                    def work():
                        if kill:
                            stop_official_manager()
                        self.pending_kill_official = False

                    self.submit(work, self._on_closed_official, self._on_worker_error)

        def _on_closed_official(self, _result) -> None:
            self._append_log("Официальный Zapret Manager закрыт.")
            self._clear_busy()

        def _consume_kill_flag(self) -> bool:
            flag = bool(getattr(self, "pending_kill_official", False))
            self.pending_kill_official = False
            return flag

        # ---------------- запуск / остановка ----------------

        def on_main(self) -> None:
            if self.busy:
                return
            if self.root_path is None or self.engine is None:
                messagebox.showerror(APP_NAME, "Не найдена папка zapret 2.0.0 с bin\\winws2.exe.")
                return
            if self.engine.is_running():
                self._begin_stop()
            else:
                if not self._official_prompt():
                    return
                self._begin_start(self._consume_kill_flag())

        def _begin_start(self, kill_official: bool = False) -> None:
            self.cfg["discord_enabled"] = bool(self.var_discord.get())
            strategy = self.cfg.get("strategy", "")
            save_config(self.cfg)
            self.crashed = False
            self.cancel_event.clear()
            self._set_busy("start", "Запуск…", short_display_name(strategy), "blue")

            def work():
                if kill_official:
                    stop_official_manager()
                assert self.engine is not None
                self.engine.start(
                    strategy,
                    bool(self.cfg["discord_enabled"]),
                    list(self.cfg.get("boost_domains") or []),
                )
                return True

            self.submit(work, self._on_started, self._on_worker_error)

        def _on_started(self, _result) -> None:
            self.crashed = False
            self._clear_busy()

        def _begin_stop(self) -> None:
            self._set_busy("stop", "Останавливаю…", short_display_name(self.cfg.get("strategy", "")), "blue")

            def work():
                assert self.engine is not None
                self.engine.stop()
                return True

            self.submit(work, self._on_stopped, self._on_worker_error)

        def _on_stopped(self, _result) -> None:
            self.crashed = False
            self._append_log("Обход остановлен.")
            self._clear_busy()

        def _on_worker_error(self, exc: Exception) -> None:
            # Ошибка фоновой операции запуска/остановки/закрытия.
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("ОШИБКА: " + msg.replace("\n", " "))
            self.var_status.set("Ошибка")
            self._set_dot("red")
            messagebox.showerror(APP_NAME, msg)

        # ---------------- встроенная диагностика ----------------

        def _clear_diag_rows(self) -> None:
            for child in self.diag_rows_frame.winfo_children():
                child.destroy()

        def _show_diag_panel(self) -> None:
            if self.diag_visible:
                return
            self.c3_wrap.pack_forget()
            self.diag_wrap.pack(fill="both", expand=True)
            self.diag_visible = True

        def _hide_diag_panel(self) -> None:
            if not self.diag_visible:
                return
            self.diag_wrap.pack_forget()
            self.c3_wrap.pack(fill="both", expand=True)
            self.diag_visible = False
            self._refresh_strategy_tree()

        def _render_diag_loading(self) -> None:
            self._clear_diag_rows()
            self.var_diag_summary.set("Проверка…")
            self.var_diag_note.set("Проверяю сайты и сервисы…")
            ttk.Label(
                self.diag_rows_frame, text="Подождите, идёт проверка…", style="CardMuted.TLabel"
            ).grid(row=0, column=0, sticky="w", pady=6)

        def _render_diag_results(self, items: list[dict], header: str, note: str) -> None:
            self._clear_diag_rows()
            failed = [it for it in items if not it.get("ok")]
            if failed:
                self.var_diag_summary.set(f"✗ проблем: {len(failed)} из {len(items)}")
            else:
                self.var_diag_summary.set(f"✓ всё работает ({len(items)}/{len(items)})")
            for i, it in enumerate(items):
                ok = bool(it.get("ok"))
                rf = ttk.Frame(self.diag_rows_frame, style="Card.TFrame")
                rf.grid(row=i, column=0, sticky="ew", pady=2)
                rf.columnconfigure(1, weight=1)
                ttk.Label(
                    rf, text="✓" if ok else "✗", style="Ok.TLabel" if ok else "Fail.TLabel", width=2
                ).grid(row=0, column=0, sticky="w")
                ttk.Label(rf, text=str(it.get("name") or ""), style="Card.TLabel").grid(
                    row=0, column=1, sticky="w", padx=(4, 0)
                )
                ttk.Label(
                    rf, text=str(it.get("detail") or ""), style="CardMuted.TLabel"
                ).grid(row=0, column=2, sticky="e", padx=(12, 0))
            self.var_diag_note.set(note)
            self._append_log(header)

        def on_diagnostics(self) -> None:
            if self.busy:
                return
            discord = bool(self.var_discord.get())
            running = bool(self.engine is not None and self.engine.is_running())
            self.cancel_event.clear()
            try:
                self.nb.select(self.tab_main)
            except Exception:
                pass
            self._show_diag_panel()
            self._render_diag_loading()
            self._set_busy("diagnostics", "Диагностика…", "Проверяю сайты и сервисы", "blue")
            self._append_log(
                "Диагностика: проверяю сервисы"
                + ("…" if running else " (обход выключен — проверка напрямую)…")
            )

            def work():
                return diagnose_network(discord, 6.0)

            self.submit(work, self._on_diagnostics_done, self._on_diagnostics_error)

        def _on_diagnostics_done(self, result) -> None:
            items = list(result or [])
            self._clear_busy()
            failed = [it for it in items if not it.get("ok")]
            if failed:
                header = f"Диагностика: найдены проблемы ({len(failed)})."
                note = ""
            else:
                header = "Диагностика: всё работает."
                note = ""
            lines_out: list[str] = []
            for it in items:
                self._append_log(
                    ("OK: " if it.get("ok") else "FAIL: ")
                    + f"{it.get('name')} — {it.get('detail')}"
                )
                lines_out.append(
                    ("✓ " if it.get("ok") else "✗ ")
                    + f"{it.get('name')} — {it.get('detail')}"
                )
            if self.last_running:
                note = "Проверка шла при работающем обходе."
            else:
                note = "Обход выключен: проверка шла напрямую, без zapret."
            if not self.var_discord.get():
                note += "\nDiscord выключен в zapret — проверка Discord не выполнялась."
            # _render_diag_results сам пишет header в журнал.
            self._render_diag_results(items, header, note)

        def _on_diagnostics_error(self, exc: Exception) -> None:
            self._on_worker_error(exc)
            self._hide_diag_panel()

        # ---------------- переключатель Discord ----------------

        def _click_discord_switch(self, _event=None) -> None:
            if self._discord_disabled or self.busy:
                return
            self.var_discord.set(not self.var_discord.get())
            self._update_discord_note()
            self._draw_switch()
            self.on_discord_toggle()

        def on_discord_toggle(self) -> None:
            if self.busy:
                return
            enabled = bool(self.var_discord.get())
            self._update_discord_note()
            self._draw_switch()
            self.cfg["discord_enabled"] = enabled
            save_config(self.cfg)
            self._append_log("Discord через zapret: " + ("ВКЛЮЧЁН" if enabled else "ВЫКЛЮЧЕН (GearUP)"))
            if self.engine is not None and self.engine.is_running():
                self._begin_restart()
            else:
                self._refresh_idle()

        # ---------------- стратегии: выбор, проверка, статусы ----------------

        def on_strategy_selected(self, _event=None) -> None:
            """Одиночный клик только выделяет строку.

            При работающем обходе стратегия не меняется (переключение — двойным кликом).
            При остановленном обходе выбранная строка запоминается для кнопки «Запустить».
            """
            if self.busy or self._updating_tree:
                return
            sel = self.tree_strategies.selection()
            if not sel:
                return
            filename = sel[0]
            if filename not in self.names:
                return
            if self.engine is not None and self.engine.is_running():
                return
            if filename == self.cfg.get("strategy"):
                return
            self.cfg["strategy"] = filename
            save_config(self.cfg)
            chosen = short_display_name(filename)
            if not self.crashed:
                self.var_sub.set(f"{chosen} · нажмите «Запустить»")

        def on_strategy_double_click(self, event) -> None:
            """Двойной клик — вручную переключиться на стратегию (или запустить её)."""
            if self.busy:
                return
            row = self.tree_strategies.identify_row(event.y)
            if not row or row not in self.names:
                return
            self._updating_tree = True
            try:
                self.tree_strategies.selection_set(row)
                self.tree_strategies.focus(row)
            finally:
                self._updating_tree = False
            self._switch_to_strategy(row)

        def _switch_to_strategy(self, filename: str) -> None:
            if self.busy or filename not in self.names:
                return
            changed = filename != self.cfg.get("strategy")
            self.cfg["strategy"] = filename
            save_config(self.cfg)
            if changed:
                self._append_log("Переключение на стратегию: " + display_name(filename))
            if self.engine is not None and self.engine.is_running():
                self._begin_restart()
                return
            if not self._official_prompt():
                return
            self._begin_start(self._consume_kill_flag())

        def _strategy_status_text(self, filename: str) -> tuple[str, str, str]:
            rec = (self.cfg.get("strategy_status") or {}).get(filename)
            running = bool(
                self.engine is not None
                and self.engine.is_running()
                and self.cfg.get("strategy") == filename
            )
            if isinstance(rec, dict):
                if rec.get("ok"):
                    txt = "✓ работает"
                    ms = rec.get("ms")
                    if isinstance(ms, (int, float)):
                        txt += f" ({ms / 1000:.1f} с)"
                    tag = "ok"
                else:
                    txt = "✗ не работает"
                    tag = "fail"
                tested = str(rec.get("tested") or "—")
            else:
                txt, tag, tested = "— не проверялась", "unknown", "—"
            if running:
                txt += " · запущена"
                tag = "running"
            return txt, tested, tag

        def _refresh_strategy_tree(self) -> None:
            if not hasattr(self, "tree_strategies"):
                return
            self._updating_tree = True
            try:
                statuses = self.cfg.get("strategy_status") or {}
                ok_count = sum(
                    1 for fn in self.names
                    if isinstance(statuses.get(fn), dict) and statuses[fn].get("ok")
                )
                self.var_strat_title.set(f"Стратегия · рабочих {ok_count} из {len(self.names)}")
                want = self._filtered_names()
                for iid in list(self.tree_strategies.get_children()):
                    if iid not in want:
                        self.tree_strategies.delete(iid)
                for idx, fn in enumerate(want):
                    txt, tested, tag = self._strategy_status_text(fn)
                    vals = (short_display_name(fn), txt, tested)
                    if self.tree_strategies.exists(fn):
                        self.tree_strategies.item(fn, values=vals, tags=(tag,))
                        self.tree_strategies.move(fn, "", idx)
                    else:
                        self.tree_strategies.insert("", idx, iid=fn, values=vals, tags=(tag,))
                # Сохраняем выбор пользователя (одиночный клик), если строка ещё видна
                # в текущем фильтре. Если выбора нет — выделяем текущую стратегию.
                cur = self.cfg.get("strategy")
                sel = self.tree_strategies.selection()
                if sel and sel[0] in want:
                    pass
                elif cur in want:
                    self.tree_strategies.selection_set(cur)
                    self.tree_strategies.see(cur)
                elif sel:
                    self.tree_strategies.selection_remove(*sel)
            finally:
                self._updating_tree = False

        def _record_strategy_status(self, filename: str, ok: bool, ms: int | None = None) -> None:
            statuses = dict(self.cfg.get("strategy_status") or {})
            statuses[filename] = {
                "ok": bool(ok),
                "tested": _dt.datetime.now().strftime("%H:%M"),
                "ms": int(ms) if ms is not None else None,
            }
            self.cfg["strategy_status"] = statuses
            save_config(self.cfg)
            self._refresh_strategy_tree()

        def _stop_for_tests(self, kill_official: bool) -> None:
            if kill_official:
                stop_official_manager()
            assert self.engine is not None
            self.engine.stop()

        def _test_one_strategy(self, fn: str, discord: bool, boost: list[str]):
            """Возвращает (ok, ms, error). ok=None — проверка отменена."""
            assert self.engine is not None
            try:
                self.engine.start(fn, discord, boost)
            except EngineError as exc:
                self.engine.stop()
                return False, None, str(exc).replace("\n", " ")
            if self.cancel_event.wait(1.4):
                self.engine.stop()
                return None, None, None
            if not self.engine.is_running():
                self.engine.stop()
                return False, None, "winws2 не запустился"
            t1 = time.monotonic()
            ok = youtube_ok(3.2)
            ms = int((time.monotonic() - t1) * 1000)
            if self.cancel_event.is_set():
                self.engine.stop()
                return None, None, None
            self.engine.stop()
            return ok, ms, None if ok else "YouTube/Twitch недоступны"

        def _apply_test_result(self, fn: str, ok: bool, ms: int | None) -> None:
            self._record_strategy_status(fn, ok, ms)

        def _cancel_test_task(self) -> None:
            if self.task in self.TEST_TASKS and self.busy:
                self.cancel_event.set()
                self.btn_auto.configure(text="Отмена…", state="disabled")
                self.btn_auto_top.configure(text="Отмена…", state="disabled")
                self._append_log("Отмена проверки…")

        def _begin_restart(self) -> None:
            self.cancel_event.clear()
            self._set_busy("restart", "Перезапуск…", short_display_name(self.cfg.get("strategy", "")), "blue")
            strategy = self.cfg.get("strategy", "")
            discord = bool(self.cfg.get("discord_enabled", False))
            boost = list(self.cfg.get("boost_domains") or [])

            def work():
                assert self.engine is not None
                self.engine.stop()
                self.engine.start(strategy, discord, boost)
                return True

            self.submit(work, self._on_started, self._on_worker_error)

        # ---------------- Boost ----------------

        def _refresh_boost_list(self) -> None:
            if not hasattr(self, "lst_boost"):
                return
            self.lst_boost.delete(0, "end")
            items = list(self.cfg.get("boost_domains") or [])
            for host in items:
                self.lst_boost.insert("end", host)
            if hasattr(self, "var_boost_empty"):
                self.var_boost_empty.set("" if items else "Пока пусто — добавьте домен или ссылку выше.")

        def _domain_restart_or_idle(self) -> None:
            if self.engine is not None and self.engine.is_running():
                self._begin_restart()
            else:
                self._refresh_idle()

        def on_add_boost(self) -> None:
            if self.busy:
                return
            raw = self.var_boost.get()
            host = normalize_domain(raw)
            if not host:
                messagebox.showwarning(
                    APP_NAME,
                    "Не удалось распознать адрес.\n\n"
                    "Введите домен или ссылку, например:\n"
                    "example.com\n"
                    "https://example.com/",
                    parent=self.tk,
                )
                return
            boost = list(self.cfg.get("boost_domains") or [])
            if host in boost:
                self._append_log(f"Уже в Boost: {host}")
                self.var_boost.set("")
                return
            if host in DEADLOCK_DOMAINS:
                self._append_log(f"Уже обрабатывается автоматически (домен Deadlock): {host}")
                self.var_boost.set("")
                return
            boost.append(host)
            self.cfg["boost_domains"] = boost
            save_config(self.cfg)
            self.var_boost.set("")
            self._refresh_boost_list()
            self._append_log(f"Добавлено в Boost: {host} (zapret обрабатывает этот сайт)")
            self._domain_restart_or_idle()

        def on_remove_boost(self) -> None:
            if self.busy:
                return
            sel = self.lst_boost.curselection()
            if not sel:
                return
            idx = int(sel[0])
            boost = list(self.cfg.get("boost_domains") or [])
            if idx < 0 or idx >= len(boost):
                return
            removed = boost.pop(idx)
            self.cfg["boost_domains"] = boost
            save_config(self.cfg)
            self._refresh_boost_list()
            self._append_log(f"Удалено из Boost: {removed}")
            self._domain_restart_or_idle()

        # ---------------- проверка стратегий и автоподбор ----------------

        def _begin_scan(self, task: str, names_to_test: list[str], status_text: str) -> None:
            if self.busy or not names_to_test:
                return
            if self.root_path is None or self.engine is None:
                messagebox.showerror(APP_NAME, "Не найдена папка zapret 2.0.0 с bin\\winws2.exe.")
                return
            if not self._official_prompt():
                return
            kill_official = self._consume_kill_flag()
            self.cfg["discord_enabled"] = bool(self.var_discord.get())
            save_config(self.cfg)
            discord = bool(self.cfg["discord_enabled"])
            boost = list(self.cfg.get("boost_domains") or [])
            prev_strategy = self.cfg.get("strategy", "")
            was_running = bool(self.engine.is_running())
            total = len(names_to_test)
            self.cancel_event.clear()
            self._set_busy(task, status_text, "Проверяю доступность интернета", "blue")

            def work():
                self._stop_for_tests(kill_official)
                if self.cancel_event.is_set():
                    return {"cancelled": True, "count": 0, "ok": 0, "total": total}
                self.post_log("Проверка стратегий: проверяю базовый интернет…")
                if not base_internet_ok(4.0):
                    raise EngineError(
                        "Базовый интернет недоступен (ya.ru не отвечает).\n"
                        "Проверьте подключение к сети и повторите."
                    )
                ok_count = 0
                tested_count = 0
                for idx, fn in enumerate(names_to_test, 1):
                    if self.cancel_event.is_set():
                        break

                    def show_step(i=idx, name=fn, t=total):
                        self.var_sub.set(
                            f"Проверено {i - 1} из {t}: проверяю {short_display_name(name)}…"
                        )
                        self._update_progress(i - 1, t)

                    self.post_call(show_step)
                    ok, ms, err = self._test_one_strategy(fn, discord, boost)
                    if ok is None:
                        break
                    tested_count += 1
                    if ok:
                        ok_count += 1

                    def finish_step(name=fn, res=ok, t=ms, i=idx):
                        self._apply_test_result(name, res, t)
                        self._update_progress(i, total)

                    self.post_call(finish_step)
                    if ok:
                        suffix = f" ({ms / 1000:.1f} с)" if ms is not None else ""
                        self.post_log(f"Проверка: «{short_display_name(fn)}» — работает{suffix}")
                    else:
                        suffix = f" ({err})" if err else ""
                        self.post_log(f"Проверка: «{short_display_name(fn)}» — не работает{suffix}")
                cancelled = self.cancel_event.is_set()
                if not cancelled and was_running and prev_strategy and self.engine is not None:
                    # Возвращаем обход в рабочее состояние, если он был запущен до проверки.
                    try:
                        self.engine.start(prev_strategy, discord, boost)
                    except Exception as exc:  # noqa: BLE001
                        self.post_log("Не удалось вернуть прежнюю стратегию: " + str(exc).replace("\n", " "))
                return {"cancelled": cancelled, "count": tested_count, "ok": ok_count, "total": total}

            self.submit(work, self._on_scan_done, self._on_scan_error)

        def on_check_all(self) -> None:
            if self.busy:
                if self.task in self.TEST_TASKS:
                    self._cancel_test_task()
                return
            names = candidate_order(self.cfg, self.names)
            self._begin_scan("check_all", names, "Проверка всех стратегий…")

        def on_check_selected(self) -> None:
            if self.busy:
                return
            sel = self.tree_strategies.selection()
            if not sel:
                messagebox.showinfo(APP_NAME, "Сначала выберите стратегию в списке.", parent=self.tk)
                return
            self._begin_scan("check_selected", [sel[0]], "Проверка стратегии…")

        def _on_scan_done(self, result) -> None:
            res = result or {}
            self._clear_busy()
            if res.get("cancelled"):
                self.var_sub.set("Проверка отменена")
                self._append_log(
                    f"Проверка отменена (проверено {res.get('count', 0)} из {res.get('total', 0)})."
                )
            else:
                self._append_log(
                    f"Проверка завершена: работают {res.get('ok', 0)} из {res.get('count', 0)} стратегий."
                )
            self._refresh_strategy_tree()

        def _on_scan_error(self, exc: Exception) -> None:
            self._on_worker_error(exc)

        def on_auto(self) -> None:
            if self.busy:
                self._cancel_test_task()
                return
            if self.root_path is None or self.engine is None:
                messagebox.showerror(APP_NAME, "Не найдена папка zapret 2.0.0 с bin\\winws2.exe.")
                return
            if not self._official_prompt():
                return
            self._start_auto_select(self._consume_kill_flag(), recovery=False)

        def _start_auto_select(self, kill_official: bool, recovery: bool = False) -> None:
            if self.root_path is None or self.engine is None:
                return
            self.cfg["discord_enabled"] = bool(self.var_discord.get())
            save_config(self.cfg)
            discord = bool(self.cfg["discord_enabled"])
            boost = list(self.cfg.get("boost_domains") or [])
            crashed_strategy = self.cfg.get("strategy", "")
            prefix = "Автовосстановление" if recovery else "Автоподбор"
            self.cancel_event.clear()
            if recovery:
                self._set_busy(
                    "auto",
                    "Автовосстановление…",
                    "Обход остановился — подбираю другую стратегию",
                    "orange",
                )
            else:
                self._set_busy("auto", "Подбор стратегии…", "Проверяю доступность интернета", "blue")

            def work():
                self._stop_for_tests(kill_official)
                if self.cancel_event.is_set():
                    return None
                self.post_log(f"{prefix}: проверяю базовый интернет…")
                if not base_internet_ok(4.0):
                    raise EngineError(
                        "Базовый интернет недоступен (ya.ru не отвечает).\n"
                        "Проверьте подключение к сети и повторите."
                    )
                order = candidate_order(self.cfg, self.names)
                if recovery and crashed_strategy:
                    # Сначала пробуем все остальные стратегии, упавшую — в последнюю очередь.
                    order = [x for x in order if x != crashed_strategy] + (
                        [crashed_strategy] if crashed_strategy in order else []
                    )
                total = len(order)
                for idx, fn in enumerate(order, 1):
                    if self.cancel_event.is_set():
                        return None

                    def show_step(i=idx, name=fn, t=total):
                        self.var_sub.set(
                            f"Проверено {i - 1} из {t}: проверяю {short_display_name(name)}…"
                        )
                        self._update_progress(i - 1, t)

                    self.post_call(show_step)
                    ok, ms, err = self._test_one_strategy(fn, discord, boost)
                    if ok is None:
                        return None

                    def finish_step(name=fn, res=ok, t=ms, i=idx):
                        self._apply_test_result(name, res, t)
                        self._update_progress(i, total)

                    self.post_call(finish_step)
                    if ok:
                        self.post_log(
                            f"{prefix}: YouTube и Twitch работают на «{short_display_name(fn)}» (проверено {idx}/{total})."
                        )
                        return fn
                    suffix = f" ({err})" if err else ""
                    self.post_log(f"{prefix}: «{short_display_name(fn)}» не подошла{suffix}.")
                if self.cancel_event.is_set():
                    return None
                raise EngineError(
                    "Не удалось подобрать стратегию: YouTube и Twitch не открылись ни с одной из "
                    f"{total} стратегий.\nПроверьте интернет или попробуйте позже."
                )

            if recovery:
                self.submit(work, self._on_recovery_done, self._on_recovery_error)
            else:
                self.submit(work, self._on_auto_done, self._on_auto_error)

        def _apply_auto_choice(self, result: str) -> None:
            self.cfg["strategy"] = result
            self.cfg["last_good"] = result
            save_config(self.cfg)
            self.filter_var.set("all")
            self._refresh_strategy_tree()
            self._updating_tree = True
            try:
                if self.tree_strategies.exists(result):
                    self.tree_strategies.selection_set(result)
                    self.tree_strategies.see(result)
            finally:
                self._updating_tree = False

        def _on_auto_done(self, result) -> None:
            self.busy = False
            self.task = None
            if result is None:
                self._refresh_idle()
                self.var_sub.set("Подбор отменён")
                self._append_log("Автоподбор отменён.")
                return
            self._apply_auto_choice(result)
            self._append_log("Автоподбор выбрал стратегию: " + display_name(result))
            # Запускаем найденную стратегию (официальный менеджер уже закрыт).
            self._begin_start(kill_official=False)

        def _can_auto_recover(self) -> bool:
            now = time.monotonic()
            self._recovery_times = [t for t in self._recovery_times if now - t < 600.0]
            return len(self._recovery_times) < 3

        def _on_recovery_done(self, result) -> None:
            self.busy = False
            self.task = None
            if result is None:
                self.crashed = True
                self.last_running = False
                self._refresh_idle()
                self.var_status.set("Обход остановился")
                self.var_sub.set("Автовосстановление отменено — нажмите «Перезапустить»")
                self._set_dot("red")
                self._append_log("Автовосстановление отменено.")
                return
            self._apply_auto_choice(result)
            self._append_log("Автовосстановление: переключился на стратегию " + display_name(result))
            self._notify_tray("Обход восстановлен: " + short_display_name(result))
            self._begin_start(kill_official=False)

        def _on_recovery_error(self, exc: Exception) -> None:
            self.crashed = True
            self.last_running = False
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("Автовосстановление не удалось: " + msg.replace("\n", " "))
            self.var_status.set("Обход остановился")
            self.var_sub.set("Не удалось переключиться — нажмите «Перезапустить»")
            self._set_dot("red")
            self._notify_tray(
                "Не удалось восстановить обход. Откройте Zapret Lite и нажмите «Перезапустить»."
            )

        def _on_auto_error(self, exc: Exception) -> None:
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("ОШИБКА автоподбора: " + msg.replace("\n", " "))
            self.var_status.set("Ошибка")
            self.var_sub.set("Подбор не удался")
            self._set_dot("red")
            messagebox.showerror(APP_NAME, msg)

        # ---------------- периодический мониторинг процесса ----------------

        def _tick(self) -> None:
            if not self.busy and self.engine is not None:
                running = self.engine.is_running()
                if self.last_running and not running:
                    # winws2 работал и завершился сам (не через кнопку «Остановить»).
                    code = self.engine.exit_code()
                    tail = self.engine.unexpected_exit_details()
                    self.crashed = True
                    self.last_running = False
                    suffix = f" (код {code})" if code is not None else ""
                    self._append_log(f"winws2 неожиданно завершился{suffix} — обход остановлен.")
                    if tail:
                        last_line = next(
                            (ln.strip() for ln in reversed(tail.splitlines()) if ln.strip()), ""
                        )
                        if last_line:
                            self._append_log("winws2: " + last_line[:300])
                    if self._can_auto_recover():
                        self._recovery_times.append(time.monotonic())
                        self._append_log(
                            "Автовосстановление: подбираю другую рабочую стратегию…"
                        )
                        self._notify_tray(
                            "Обход неожиданно остановился. Подбираю другую рабочую стратегию…"
                        )
                        self._refresh_idle()
                        self._start_auto_select(False, recovery=True)
                    else:
                        self._append_log(
                            "Автовосстановление: слишком частые остановки — нужно выбрать стратегию вручную."
                        )
                        self._notify_tray(
                            "Обход остановился. Откройте Zapret Lite и выберите стратегию вручную."
                        )
                        self._refresh_idle()
                        try:
                            self.tk.bell()
                        except Exception:
                            pass
                elif running != self.last_running:
                    self._refresh_idle()
            self.tk.after(1000, self._tick)

        # ---------------- закрытие и трей ----------------

        def on_close(self) -> None:
            # Крестик окна прячет программу в трей: обход продолжает работать.
            if self.tray_icon is not None and not self._quit_in_progress:
                self.hide_to_tray()
                return
            if self.busy:
                if not getattr(self, "_close_wait_logged", False):
                    self._close_wait_logged = True
                    self._append_log("Дожидаюсь завершения операции…")
                if self.task in self.TEST_TASKS:
                    self.cancel_event.set()
                self.tk.after(150, self.on_close)
                return
            if self._quit_in_progress:
                return
            if self.engine is not None and self.engine.is_running():
                if not messagebox.askyesno(
                    APP_NAME, "Остановить обход и закрыть Zapret Lite?", parent=self.tk
                ):
                    return
            self._quit_app()

    root = tk.Tk()
    try:
        ico = resource_dir("app.ico")
        if ico.is_file():
            root.iconbitmap(default=str(ico))
    except Exception:
        pass
    app = App(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()
    return 0


_SINGLE_MUTEX = None


def acquire_single_instance():
    """Не даёт запустить две копии Zapret Lite одновременно."""
    try:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        handle = kernel32.CreateMutexW(None, False, r"Local\ZapretLiteManager_SingleInstance_v1")
        if not handle:
            return True
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    except Exception:
        return True


def show_info_box(text: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, 0x40)
    except Exception:
        pass


def main() -> int:
    global _SINGLE_MUTEX
    if "--selftest" in sys.argv:
        return run_selftest()
    mutex = acquire_single_instance()
    if mutex is None:
        show_info_box("Zapret Lite уже запущен.\n\nПереключитесь на открытое окно программы.")
        return 0
    _SINGLE_MUTEX = mutex
    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
