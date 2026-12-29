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
APP_VERSION = "1.6.0"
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

# Популярные каналы Twitch для проверки реального HLS-потока.
# Автоподбор берёт из них те, что сейчас в эфире, и проверяет плейлист и сегмент.
TWITCH_HLS_CHANNELS = [
    "xqc",
    "kaicenat",
    "jynxzi",
    "caseoh_",
    "tarik",
    "shroud",
    "summit1g",
    "lirik",
    "zackrawrr",
    "asmongold",
    "hasanabi",
    "ishowspeed",
    "fanum",
    "s0mcs",
    "stableronaldo",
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
            clean_rec = {
                "ok": bool(rec.get("ok")),
                "tested": str(rec.get("tested") or "—"),
                "ms": int(ms) if isinstance(ms, (int, float)) and not isinstance(ms, bool) else None,
            }
            ping = rec.get("ping_ms")
            if isinstance(ping, (int, float)) and not isinstance(ping, bool):
                clean_rec["ping_ms"] = int(ping)
            clean_status[key] = clean_rec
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


def http_get(
    url: str,
    timeout: float = 6.0,
    max_bytes: int = 65536,
    headers: dict[str, str] | None = None,
) -> dict:
    """GET-запрос без прокси. Возвращает статус, байты, тело и время ответа."""
    request_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ZapretLite/1.0",
        "Cache-Control": "no-cache",
    }
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, headers=request_headers)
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


TWITCH_GQL_URL = "https://gql.twitch.tv/gql"
TWITCH_GQL_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"


def _http_post_json(url: str, payload: dict, timeout: float, headers: dict[str, str]) -> dict:
    """POST JSON без прокси (для публичного GraphQL Twitch)."""
    all_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ZapretLite/1.0",
        "Content-Type": "application/json",
        **headers,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=all_headers,
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )
    t0 = time.monotonic()
    try:
        with opener.open(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 0))
            body = resp.read(262144)
            return {
                "ok": 200 <= code < 300,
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


def _twitch_parse_variant_urls(master_text: str) -> list[str]:
    """Достаёт URL вариантов качества из master-плейлиста Twitch."""
    urls: list[str] = []
    expect_variant = False
    for raw in master_text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-STREAM-INF"):
            expect_variant = True
            continue
        if line.startswith("#"):
            # На случай EXT-X-MEDIA с отдельным URI аудио/видео.
            m = re.search(r'URI="([^"]+)"', line)
            if m and ".m3u8" in m.group(1) and m.group(1) not in urls:
                urls.append(m.group(1))
            continue
        if expect_variant or ".m3u8" in line:
            if line not in urls:
                urls.append(line)
            expect_variant = False
    return urls


def _twitch_first_segment(variant_text: str) -> str:
    """Первый сегмент из variant-плейлиста (строки без #)."""
    for raw in variant_text.splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            return line
    return ""


def _twitch_master_url(channel: str, token: dict) -> str:
    params = {
        "allow_source": "true",
        "allow_audio_only": "true",
        "fast_bread": "true",
        "p": "1234567",
        "player_backend": "mediaplayer",
        "playlist_include_framerate": "true",
        "reassignments_supported": "true",
        "supported_codecs": "avc1",
        "transcode_mode": "cbr_v1",
        "sig": str(token.get("signature") or ""),
        "token": str(token.get("value") or ""),
    }
    return (
        "https://usher.ttvnw.net/api/channel/hls/"
        + urllib.parse.quote(channel)
        + ".m3u8?"
        + urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    )


def _twitch_hls_probe(timeout: float = 4.0) -> dict:
    """Проверяет реальный поток Twitch: токен → master → variant → сегмент.

    Сайт и плеер Twitch могут открываться, даже когда HLS-поток не грузится
    (например, стратегия ломает TLS у *.playlist.ttvnw.net). Возвращает
    {"ok": bool, "detail": str, "skipped": bool}.
    """
    t0 = time.monotonic()
    # Twitch usher/edge-серверы периодически отвечают 5–10 секунд, особенно
    # на пиковой нагрузке. Слишком тесный общий бюджет давал ложные сбои.
    budget = max(8.0, min(14.0, timeout + 6.0))
    deadline = t0 + budget

    def remaining(cap: float) -> float:
        return max(0.6, min(cap, deadline - time.monotonic()))

    def elapsed_ms() -> int:
        return int((time.monotonic() - t0) * 1000)

    # 1. Один запрос GraphQL сразу по всем каналам-кандидатам.
    parts = []
    for i, channel in enumerate(TWITCH_HLS_CHANNELS):
        name = json.dumps(channel)
        parts.append(
            f"c{i}: streamPlaybackAccessToken(channelName: {name}, "
            'params: {platform: "web", playerBackend: "mediaplayer", playerType: "site"}) '
            "{ value signature }"
        )
    query = "query PlaybackAccessTokens {\n" + "\n".join(parts) + "\n}"
    gql = _http_post_json(
        TWITCH_GQL_URL,
        {"query": query},
        timeout=remaining(4.0),
        headers={
            "Client-ID": TWITCH_GQL_CLIENT_ID,
            "Origin": "https://www.twitch.tv",
            "Referer": "https://www.twitch.tv/",
        },
    )
    if not gql["ok"]:
        return {
            "ok": False,
            "detail": f"Twitch GQL: {gql['error'] or 'HTTP ' + str(gql['status'])} · {elapsed_ms()} мс",
            "skipped": False,
        }
    try:
        data = json.loads(gql["body"].decode("utf-8", "ignore")).get("data") or {}
    except Exception:  # noqa: BLE001
        return {"ok": False, "detail": f"Twitch GQL: некорректный ответ · {elapsed_ms()} мс", "skipped": False}
    tokens: list[tuple[str, dict]] = []
    for i, channel in enumerate(TWITCH_HLS_CHANNELS):
        tok = data.get(f"c{i}")
        if isinstance(tok, dict) and tok.get("value") and tok.get("signature"):
            tokens.append((channel, tok))
    if not tokens:
        return {"ok": True, "detail": "Twitch: нет данных о трансляциях (проверка потока пропущена)", "skipped": True}

    # 2. Параллельно запрашиваем master-плейлисты: 404 = канал не в эфире.
    with ThreadPoolExecutor(max_workers=min(16, len(tokens))) as pool:
        master_results = list(
            pool.map(
                lambda item: (
                    item[0],
                    http_get(_twitch_master_url(item[0], item[1]), timeout=remaining(5.0), max_bytes=262144),
                ),
                tokens,
            )
        )
    live_masters: list[tuple[str, list[str]]] = []
    master_errors: list[tuple[str, dict]] = []
    for channel, res in master_results:
        if res["ok"]:
            urls = _twitch_parse_variant_urls(res["body"].decode("utf-8", "ignore"))
            if urls:
                live_masters.append((channel, urls))
        elif res["status"] != 404:
            master_errors.append((channel, res))
    if not live_masters:
        # Каналы не в эфире — проверка потока невозможна, стратегию не штрафуем.
        # Ошибки сети/TLS у usher считаем проблемой стратегии.
        if master_errors and not any(res["status"] == 404 for _ch, res in master_results):
            ch, res = master_errors[0]
            return {
                "ok": False,
                "detail": f"Twitch usher ({ch}): {res['error'] or 'HTTP ' + str(res['status'])} · {elapsed_ms()} мс",
                "skipped": False,
            }
        return {"ok": True, "detail": "Twitch: нет активных трансляций (проверка потока пропущена)", "skipped": True}

    # 3. Проверяем variant-плейлисты (до трёх живых каналов, у каждого —
    # первые два варианта качества). Именно здесь чаще всего ломается
    # стратегия: TLS-рукопожатие с *.playlist.ttvnw.net висит по таймауту,
    # хотя сайт и плеер открыты. Один и тот же канал может отдавать разные
    # варианты на разные edge-серверы: один висит, другой открывается.
    chosen: list[tuple[str, str]] = []
    for channel, urls in live_masters[:3]:
        for url in urls[:2]:
            chosen.append((channel, url))
    with ThreadPoolExecutor(max_workers=max(1, len(chosen))) as pool:
        variant_results = list(
            pool.map(
                lambda item: (
                    item[0],
                    item[1],
                    http_get(item[1], timeout=remaining(5.0), max_bytes=262144),
                ),
                chosen,
            )
        )
    valid_variants: list[tuple[str, str, str]] = []
    variant_error = ""
    for channel, var_url, res in variant_results:
        if res["ok"]:
            text = res["body"].decode("utf-8", "ignore")
            seg = _twitch_first_segment(text)
            if "#EXTM3U" in text and seg:
                valid_variants.append((channel, var_url, seg))
            elif not variant_error:
                variant_error = f"пустой плейлист потока ({channel})"
        elif not variant_error:
            variant_error = f"{res['error'] or 'HTTP ' + str(res['status'])} ({channel})"
    if not valid_variants:
        return {
            "ok": False,
            "detail": f"Twitch: плейлист потока не открылся — {variant_error or 'нет ответа'} · {elapsed_ms()} мс",
            "skipped": False,
        }

    # 4. Тянем начало первого видеосегмента — подтверждаем, что поток реально идёт.
    with ThreadPoolExecutor(max_workers=min(2, len(valid_variants))) as pool:
        segment_results = list(
            pool.map(
                lambda item: (
                    item[0],
                    http_get(
                        urllib.parse.urljoin(item[1], item[2]),
                        timeout=remaining(5.0),
                        max_bytes=4096,
                        headers={"Range": "bytes=0-2047"},
                    ),
                ),
                valid_variants[:2],
            )
        )
    for channel, res in segment_results:
        if res["ok"] and int(res.get("bytes") or 0) >= 188:
            return {
                "ok": True,
                "detail": f"Twitch: поток загружается ({channel}) · {elapsed_ms()} мс",
                "skipped": False,
            }
    ch, res = segment_results[0]
    return {
        "ok": False,
        "detail": f"Twitch: видеосегмент не загрузился ({ch}) — {res['error'] or 'HTTP ' + str(res['status'])} · {elapsed_ms()} мс",
        "skipped": False,
    }


def youtube_ok(timeout: float = 4.0, include_deadlock: bool = True) -> bool:
    targets = [
        "https://www.youtube.com/generate_204",
        "https://i.ytimg.com/generate_204",
        # Внутренний API YouTube: без него сайт открывается, а плеер не может
        # получить данные для воспроизведения (например, на ALT7).
        "https://youtubei.googleapis.com/generate_204",
        # Видео-CDNF: без рабочего googlevideo ролики не воспроизводятся,
        # даже если сайт YouTube и превью открываются.
        "https://redirector.googlevideo.com/generate_204",
        # Twitch включён всегда: сайт и плеер — быстрая проверка.
        "https://www.twitch.tv/",
        "https://player.twitch.tv/?channel=twitch&parent=localhost",
    ]
    if include_deadlock:
        # Deadlock / Better Builds: некоторые стратегии ломают рукопожатие с сайтом.
        # При фоновой проверке потока сайт билдов не учитываем: его временный
        # таймаут не должен перезапускать winws2 и рвать воспроизведение.
        targets.append("https://builds.braydendwyer.com/")
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = list(pool.map(lambda u: http_ok(u, timeout=timeout), targets))
    if not all(results):
        return False
    # Сайт/плеер Twitch открываются и без рабочего видео, поэтому отдельно
    # проверяем настоящий HLS-поток (master → variant → сегмент). Без этого
    # автоподбор выбирал ALT7, где Twitch открывается, но видео не грузится.
    return bool(_twitch_hls_probe(timeout).get("ok"))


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
        ("yt_api", "YouTube: API (youtubei)", "https://youtubei.googleapis.com/generate_204"),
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
    with ThreadPoolExecutor(max_workers=len(jobs) + 3) as pool:
        futures = {
            pool.submit(http_get, url, timeout, 256): key for key, _name, url in jobs
        }
        deadlock_future = pool.submit(_deadlock_diagnostic, timeout)
        twitch_video_future = pool.submit(_twitch_hls_probe, timeout)
        for fut, key in futures.items():
            results[key] = fut.result()
        deadlock = deadlock_future.result()
        twitch_video = twitch_video_future.result()
    out: list[dict] = []
    for key, name, _url in jobs:
        out.append({"name": name, "ok": bool(results[key]["ok"]), "detail": _format_http_detail(results[key])})
        if key == "twitch_player":
            out.append({
                "name": "Twitch: видеопоток",
                "ok": bool(twitch_video.get("ok")),
                "detail": str(twitch_video.get("detail") or ""),
            })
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
    "general (EXP).bat",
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
        sample_master = (
            "#EXTM3U\n"
            "#EXT-X-STREAM-INF:BANDWIDTH=6000000,RESOLUTION=1920x1080\n"
            "https://euc13.playlist.ttvnw.net/v1/playlist/example.m3u8\n"
        )
        sample_variant = (
            "#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2.000,\n"
            "https://video-weaver.example.ttvnw.net/v1/segment/abc.ts\n"
        )
        report(
            _twitch_parse_variant_urls(sample_master) == ["https://euc13.playlist.ttvnw.net/v1/playlist/example.m3u8"]
            and _twitch_first_segment(sample_variant) == "https://video-weaver.example.ttvnw.net/v1/segment/abc.ts"
            and len(TWITCH_HLS_CHANNELS) >= 8,
            "twitch HLS parser + live channel list",
        )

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
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox, ttk

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    def _hex_to_rgb(color: str) -> tuple[int, int, int]:
        color = color.strip()
        if color.startswith("#") and len(color) == 7:
            return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)
        return 0, 0, 0

    def blend(c1: str, c2: str, t: float) -> str:
        t = max(0.0, min(1.0, t))
        r1, g1, b1 = _hex_to_rgb(c1)
        r2, g2, b2 = _hex_to_rgb(c2)
        return "#%02x%02x%02x" % (
            int(round(r1 + (r2 - r1) * t)),
            int(round(g1 + (g2 - g1) * t)),
            int(round(b1 + (b2 - b1) * t)),
        )

    def round_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw):
        r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
        if r <= 0.5:
            return canvas.create_rectangle(x1, y1, x2, y2, **kw)
        pts = [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]
        return canvas.create_polygon(pts, smooth=True, **kw)

    app_data_dirs()
    cfg = load_config()

    themes = {
        "light": {
            "bg": "#eef2f8",
            "card": "#ffffff",
            "card2": "#f4f7fc",
            "border": "#dde4ef",
            "text": "#182233",
            "muted": "#68778c",
            "accent": "#3b76f6",
            "accent_hover": "#2c63dd",
            "accent_soft": "#e4edff",
            "green": "#17855a",
            "green_hover": "#126e4a",
            "red": "#d64a4a",
            "red_hover": "#bd3a3a",
            "orange": "#c97512",
            "orange_hover": "#ae630c",
            "grey": "#98a3b5",
            "blue": "#3b76f6",
            "selection": "#d9e7ff",
            "track": "#c8d2e0",
            "ok_soft": "#e7f6ee",
            "on_accent": "#ffffff",
        },
        "dark": {
            "bg": "#10141b",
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

    def _rounded_window_attrs(root: tk.Tk, dark: bool | None = None) -> None:
        try:
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            if dark is not None:
                pref = ctypes.c_int(2)  # DWMWCP_ROUND (Windows 11)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
                val = ctypes.c_int(1 if dark else 0)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass

    class RoundButton(tk.Canvas):
        """Кнопка с округлыми углами, плавным hover и плавной сменой состояния."""

        def __init__(
            self, parent, app, text, command, kind="secondary", surface="card",
            width=None, height=36, radius=12, font=None, padx=14, state="normal",
            active=False,
        ):
            self.app = app
            self._text = str(text)
            self._command = command
            self._kind = kind
            self._surface = surface
            self._fixed_width = width
            self._height = height
            self._radius = radius
            self._padx = padx
            self._state = state
            self._active = bool(active)
            self._hover = 0.0
            self._anim_id = None
            self._font_spec = font or ("Segoe UI", 10)
            self._font = tkfont.Font(font=self._font_spec)
            super().__init__(
                parent, width=100, height=height, bg=app.p[surface],
                highlightthickness=0, bd=0,
            )
            app._buttons.append(self)
            self._recalc()
            self.bind("<Configure>", lambda _e: self._draw())
            self.bind("<Enter>", lambda _e: self._animate_hover(1.0))
            self.bind("<Leave>", lambda _e: self._animate_hover(0.0))
            self.bind("<ButtonRelease-1>", self._on_click)

        def _recalc(self) -> None:
            tw = self._font.measure(self._text)
            w = self._fixed_width or (tw + 2 * self._padx)
            tk.Canvas.configure(self, width=int(w), height=int(self._height))
            tk.Canvas.configure(self, cursor="hand2" if self._state == "normal" else "arrow")
            self._draw()

        def _colors(self):
            p = self.app.p
            surface = p[self._surface]
            if self._state == "disabled":
                return surface, p["card2"], p["card2"], p["grey"], True
            k = self._kind
            if k == "primary":
                base, hover, fg = p["accent"], p["accent_hover"], p["on_accent"]
            elif k == "stop":
                base, hover, fg = p["red"], p["red_hover"], p["on_accent"]
            elif k == "secondary":
                base, hover, fg = p["card2"], p["accent_soft"], p["text"]
            elif k == "header":
                base, hover, fg = p["card"], p["accent_soft"], p["text"]
            elif k == "tab":
                if self._active:
                    base = hover = p["accent_soft"]
                    fg = p["accent"]
                else:
                    base = surface
                    hover = p["card2"]
                    fg = p["muted"]
            else:
                base, hover, fg = p["card"], p["accent_soft"], p["text"]
            return surface, base, hover, fg, False

        def _draw(self) -> None:
            try:
                if not self.winfo_exists():
                    return
            except Exception:
                return
            p = self.app.p
            surface, base, hover, fg, disabled = self._colors()
            try:
                tk.Canvas.configure(self, bg=surface)
            except Exception:
                return
            w = max(self.winfo_width(), int(float(super().cget("width"))))
            h = max(self.winfo_height(), self._height)
            if w < 2 or h < 2:
                return
            self.delete("all")
            t = self._hover if not disabled else 0.0
            fill = blend(base, hover, t)
            r = min(self._radius, h / 2)
            x2, y2 = w - 0.5, h - 0.5
            if disabled:
                border = p["card2"]
            elif self._kind in ("secondary", "header"):
                border = blend(p["border"], fill, 0.25)
            elif self._kind == "tab" and not self._active:
                border = surface
            else:
                border = fill
            round_rect(self, 0.5, 0.5, x2, y2, r, fill=border, outline="")
            round_rect(self, 1.5, 1.5, x2 - 1, y2 - 1, max(1.0, r - 1), fill=fill, outline="")
            self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font_spec)

        def _animate_hover(self, target: float) -> None:
            if self._state == "disabled":
                return
            if self._anim_id is not None:
                try:
                    self.after_cancel(self._anim_id)
                except Exception:
                    pass
                self._anim_id = None
            start = self._hover
            steps = 6

            def step(i: int) -> None:
                try:
                    if not self.winfo_exists():
                        return
                except Exception:
                    return
                self._hover = start + (target - start) * (i / steps)
                self._draw()
                if i < steps:
                    self._anim_id = self.after(14, lambda: step(i + 1))
                else:
                    self._anim_id = None
                    self._hover = target

            step(1)

        def _on_click(self, event) -> None:
            if self._state != "normal":
                return
            try:
                if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
                    self.invoke()
            except Exception:
                pass

        def invoke(self):
            if self._state == "normal" and callable(self._command):
                return self._command()
            return None

        def configure(self, cnf=None, **kw):
            redraw = False
            recalc = False
            for key in ("text", "state", "active", "command"):
                if key in kw:
                    val = kw.pop(key)
                    if key == "text":
                        val = str(val)
                        if val != self._text:
                            self._text = val
                            recalc = True
                    elif key == "state":
                        self._state = str(val)
                        try:
                            tk.Canvas.configure(self, cursor="hand2" if self._state == "normal" else "arrow")
                        except Exception:
                            pass
                    elif key == "active":
                        self._active = bool(val)
                    elif key == "command":
                        self._command = val
                    redraw = True
            if recalc:
                self._recalc()
            elif redraw:
                self._draw()
            if cnf is not None:
                return super().configure(cnf)
            if kw:
                return super().configure(**kw)
            return None

        config = configure

        def cget(self, key):
            if key == "text":
                return self._text
            if key == "state":
                return self._state
            if key == "active":
                return self._active
            if key == "command":
                return self._command
            return super().cget(key)

        def set_theme(self) -> None:
            self._draw()

    class RoundedCard(tk.Canvas):
        """Карточка с округлыми углами; inner — обычный ttk.Frame для содержимого."""

        def __init__(self, parent, app, expand=False, padding=(16, 14), radius=18):
            self.app = app
            self.expand = expand
            self.radius = radius
            p = app.p
            super().__init__(parent, bg=p["bg"], highlightthickness=0, bd=0, height=44)
            self.inner = ttk.Frame(self, style="Card.TFrame", padding=padding)
            self._win = self.create_window(2, 2, anchor="nw", window=self.inner)
            self.bind("<Configure>", self._on_canvas)
            self.inner.bind("<Configure>", self._on_inner)

        def _draw_shape(self, w: int, h: int) -> None:
            if w < 4 or h < 4:
                return
            p = self.app.p
            self.delete("shape")
            r = min(self.radius, w / 2, h / 2)
            round_rect(self, 0.5, 0.5, w - 0.5, h - 0.5, r, fill=p["border"], outline="", tags="shape")
            round_rect(self, 1.5, 1.5, w - 1.5, h - 1.5, max(1.0, r - 1), fill=p["card"], outline="", tags="shape")
            self.tag_lower("shape")

        def _on_canvas(self, event) -> None:
            w, h = max(event.width, 4), max(event.height, 4)
            self._draw_shape(w, h)
            self.coords(self._win, 2, 2)
            if self.expand:
                self.itemconfigure(self._win, width=max(1, w - 4), height=max(1, h - 4))
            else:
                self.itemconfigure(self._win, width=max(1, w - 4))

        def _on_inner(self, _event) -> None:
            if self.expand:
                return
            need = self.inner.winfo_reqheight() + 4
            if need != int(float(super().cget("height"))):
                tk.Canvas.configure(self, height=need)
            w = max(self.winfo_width(), 4)
            self._draw_shape(w, need)
            self.coords(self._win, 2, 2)
            self.itemconfigure(self._win, width=max(1, w - 4))

        def set_colors(self) -> None:
            p = self.app.p
            tk.Canvas.configure(self, bg=p["bg"])
            w, h = max(self.winfo_width(), 4), max(self.winfo_height(), 4)
            self._draw_shape(w, h)

    class App:
        TEST_TASKS = ("auto",)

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
            self._cards: list[RoundedCard] = []
            self._buttons: list[RoundButton] = []
            self._status_key = "grey"
            self._discord_disabled = False
            self._switch_t = 1.0 if self.cfg.get("discord_enabled") else 0.0
            self._switch_anim_id = None
            self.active_tab = "main"
            self.tray_icon = None
            self._hidden_in_tray = False
            self._tray_hint_shown = False
            self._recovery_times: list[float] = []
            self._quit_in_progress = False
            self._quit_done = False
            self._saved_geom = self._parse_geometry(str(self.cfg.get("window_geometry") or ""))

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
            self.tk.after(50, self._late_init)
            self.tk.after(100, self._poll_queue)
            self.tk.after(1000, self._tick)
            self.tk.after(350, self._startup_official_check)

        def _late_init(self) -> None:
            self._apply_window_geometry()
            _rounded_window_attrs(self.tk, dark=(self.theme == "dark"))

        @staticmethod
        def _parse_geometry(raw: str):
            m = re.match(r"^(\d+)x(\d+)(?:([+-]-?\d+)([+-]-?\d+))?$", raw)
            if not m:
                return None
            w = max(660, int(m.group(1)))
            h = max(680, int(m.group(2)))
            try:
                x = int(m.group(3).replace("+-", "-")) if m.group(3) else None
                y = int(m.group(4).replace("+-", "-")) if m.group(4) else None
            except ValueError:
                x = y = None
            return w, h, x, y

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

            style.configure(
                "Treeview",
                background=p["card"], fieldbackground=p["card"], foreground=p["text"],
                rowheight=30, font=(F, 9), borderwidth=0, relief="flat",
                lightcolor=p["card"], darkcolor=p["card"], bordercolor=p["card"],
            )
            style.map(
                "Treeview",
                background=[("selected", p["selection"])],
                foreground=[("selected", p["text"])],
            )
            style.configure(
                "Treeview.Heading",
                background=p["card2"], foreground=p["muted"],
                font=(F + " Semibold", 9), padding=(8, 6), relief="flat", borderwidth=0,
                lightcolor=p["card2"], darkcolor=p["card2"], bordercolor=p["card2"],
            )
            style.map(
                "Treeview.Heading",
                background=[("active", p["card2"])],
                foreground=[("active", p["text"])],
            )
            style.configure(
                "TEntry",
                fieldbackground=p["card2"], foreground=p["text"], insertcolor=p["text"],
                bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"],
                padding=(10, 7), relief="flat", borderwidth=0,
            )
            style.map(
                "TEntry",
                bordercolor=[("focus", p["accent"])],
                lightcolor=[("focus", p["accent"])],
                darkcolor=[("focus", p["accent"])],
            )
            for sb in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
                style.configure(
                    sb, background=p["track"], troughcolor=p["card"], bordercolor=p["card"],
                    arrowcolor=p["muted"], lightcolor=p["track"], darkcolor=p["track"],
                    relief="flat", gripcount=0,
                )
                style.map(sb, background=[("active", p["muted"])])
            style.configure(
                "Accent.Horizontal.TProgressbar",
                troughcolor=p["card2"], background=p["accent"], bordercolor=p["card2"],
                lightcolor=p["accent"], darkcolor=p["accent"], thickness=6,
            )

        def _apply_theme(self) -> None:
            p = themes[self.theme]
            self.p = p
            self._configure_styles()
            self.tk.configure(bg=p["bg"])
            for card in self._cards:
                try:
                    card.set_colors()
                except Exception:
                    pass
            self.dot.configure(bg=p["card"])
            self._set_dot(self._status_key)
            self.sw_discord.configure(bg=p["card"])
            self._draw_switch()
            self.txt_log.configure(
                bg=p["card2"], fg=p["text"], insertbackground=p["text"],
                selectbackground=p["selection"], selectforeground=p["text"],
                highlightbackground=p["border"],
            )
            self.lst_boost.configure(
                bg=p["card2"], fg=p["text"], selectbackground=p["selection"],
                selectforeground=p["text"], highlightbackground=p["border"],
                highlightcolor=p["accent"],
            )
            self.tree_strategies.tag_configure("ok", foreground=p["green"])
            self.tree_strategies.tag_configure("fail", foreground=p["red"])
            self.tree_strategies.tag_configure("unknown", foreground=p["muted"])
            self.tree_strategies.tag_configure("running", background=p["ok_soft"], foreground=p["green"])
            for btn in self._buttons:
                try:
                    btn.set_theme()
                except Exception:
                    pass
            self.btn_theme.configure(text="Светлая тема" if self.theme == "dark" else "Тёмная тема")
            _rounded_window_attrs(self.tk, dark=(self.theme == "dark"))
            # Пересчитать высоту карточек после смены шрифтов/цветов.
            self._recalc_cards()

        def _recalc_cards(self) -> None:
            try:
                self.tk.update_idletasks()
                for card in self._cards:
                    if not card.expand and card.winfo_exists():
                        card._on_inner(None)
            except Exception:
                pass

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
            t = max(0.0, min(1.0, float(self._switch_t)))
            off_col = p["track"]
            on_col = p["accent"]
            track = blend(off_col, on_col, t)
            if self._discord_disabled:
                track = blend(p["border"], p["border"], 1.0)
            round_rect(c, 1, 2, 49, 28, 13, fill=track, outline="")
            kx = 4 + 22 * t
            c.create_oval(kx, 5, kx + 20, 25, fill="#ffffff", outline="")

        def _animate_switch(self, target: float) -> None:
            if self._switch_anim_id is not None:
                try:
                    self.after_cancel(self._switch_anim_id)
                except Exception:
                    pass
                self._switch_anim_id = None
            start = float(self._switch_t)
            steps = 10

            def step(i: int) -> None:
                try:
                    if not self.tk.winfo_exists():
                        return
                except Exception:
                    return
                t = i / steps
                eased = 1 - (1 - t) * (1 - t)
                self._switch_t = start + (target - start) * eased
                self._draw_switch()
                if i < steps:
                    self._switch_anim_id = self.after(16, lambda: step(i + 1))
                else:
                    self._switch_anim_id = None
                    self._switch_t = target
                    self._draw_switch()

            step(1)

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

        def _card(self, parent, expand=False, padding=(16, 14)):
            card = RoundedCard(parent, self, expand=expand, padding=padding)
            self._cards.append(card)
            return card, card.inner

        def _rbutton(self, parent, text, command, **kw) -> RoundButton:
            return RoundButton(parent, self, text, command, **kw)

        def _build_ui(self) -> None:
            p = self.p
            self.tk.title(APP_NAME)
            self.tk.configure(bg=p["bg"])
            self._configure_styles()
            self.tk.geometry("700x800")
            self.tk.minsize(660, 700)

            outer = ttk.Frame(self.tk, padding=(22, 18, 22, 12))
            outer.pack(fill="both", expand=True)

            head = ttk.Frame(outer)
            head.pack(fill="x", pady=(0, 14))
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
            self.btn_tray = self._rbutton(
                head_right, "В трей" if TRAY_AVAILABLE else "Свернуть", self.hide_to_tray,
                kind="header", surface="bg", height=32, radius=11, font=("Segoe UI", 9), padx=12,
            )
            self.btn_tray.pack(side="left", padx=(0, 6))
            self.btn_theme = self._rbutton(
                head_right, "Тёмная тема", self.on_toggle_theme,
                kind="header", surface="bg", height=32, radius=11, font=("Segoe UI", 9), padx=12,
            )
            self.btn_theme.pack(side="left")

            # Плавные округлые вкладки
            tab_bar = ttk.Frame(outer)
            tab_bar.pack(fill="x", pady=(0, 12))
            self.tab_buttons: dict[str, RoundButton] = {}
            for key, label in (("main", "Обход"), ("domains", "Домены"), ("log", "Журнал")):
                b = self._rbutton(
                    tab_bar, label, lambda k=key: self._select_tab(k),
                    kind="tab", surface="bg", height=34, radius=13,
                    font=("Segoe UI Semibold", 10), padx=18, active=(key == "main"),
                )
                b.pack(side="left", padx=(0, 6))
                self.tab_buttons[key] = b

            self.tab_body = ttk.Frame(outer)
            self.tab_body.pack(fill="both", expand=True)
            self.tab_body.columnconfigure(0, weight=1)
            self.tab_body.rowconfigure(0, weight=1)

            # ================= Вкладка «Обход» =================
            self.page_main = ttk.Frame(self.tab_body)
            self.page_domains = ttk.Frame(self.tab_body)
            self.page_log = ttk.Frame(self.tab_body)

            # Верхняя карточка: статус + «Подобрать и запустить» + «Остановить»
            card, c1 = self._card(self.page_main, padding=(18, 16))
            card.pack(fill="x", pady=(0, 12))
            c1.columnconfigure(0, weight=1)
            status_row = ttk.Frame(c1, style="Card.TFrame")
            status_row.grid(row=0, column=0, sticky="w")
            self.dot = tk.Canvas(status_row, width=20, height=20, bg=p["card"], highlightthickness=0)
            self.dot.pack(side="left", padx=(0, 10))
            self.dot_id = self.dot.create_oval(5, 5, 15, 15, fill=p["grey"], outline="")
            st_text = ttk.Frame(status_row, style="Card.TFrame")
            st_text.pack(side="left")
            self.var_status = tk.StringVar(value="Остановлено")
            self.var_sub = tk.StringVar(value="Нажмите «Подобрать и запустить»")
            ttk.Label(
                st_text, textvariable=self.var_status, style="Card.TLabel",
                font=("Segoe UI Semibold", 14),
            ).pack(anchor="w")
            ttk.Label(st_text, textvariable=self.var_sub, style="CardMuted.TLabel").pack(anchor="w")

            top_actions = ttk.Frame(c1, style="Card.TFrame")
            top_actions.grid(row=0, column=1, sticky="e", padx=(16, 0))
            self.btn_auto_top = self._rbutton(
                top_actions, "Подобрать и запустить", self.on_auto,
                kind="primary", surface="card", width=212, height=42, radius=15,
                font=("Segoe UI Semibold", 10), padx=16,
            )
            self.btn_auto_top.pack(side="top", fill="x")
            self.btn_stop = self._rbutton(
                top_actions, "Остановить", self.on_stop,
                kind="stop", surface="card", width=212, height=42, radius=15,
                font=("Segoe UI Semibold", 10), padx=16, state="disabled",
            )
            self.btn_stop.pack(side="top", fill="x", pady=(8, 0))
            self.progress = ttk.Progressbar(
                c1, style="Accent.Horizontal.TProgressbar", mode="determinate", maximum=100
            )
            self.progress.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(12, 0))
            self.progress.grid_remove()

            # Discord
            card, c2 = self._card(self.page_main, padding=(18, 14))
            card.pack(fill="x", pady=(0, 12))
            c2.columnconfigure(1, weight=1)
            self.var_discord = tk.BooleanVar(value=bool(self.cfg.get("discord_enabled", False)))
            self.var_discord_note = tk.StringVar(value="")
            self.sw_discord = tk.Canvas(
                c2, width=50, height=30, bg=p["card"], highlightthickness=0, cursor="hand2"
            )
            self.sw_discord.grid(row=0, column=0, sticky="w", padx=(0, 10))
            self.sw_discord.bind("<Button-1>", self._click_discord_switch)
            self.lbl_discord_title = ttk.Label(
                c2, text="Обрабатывать Discord через zapret", style="CardTitle.TLabel", cursor="hand2"
            )
            self.lbl_discord_title.grid(row=0, column=1, sticky="w")
            self.lbl_discord_title.bind("<Button-1>", self._click_discord_switch)
            ttk.Label(
                c2, textvariable=self.var_discord_note, style="CardMuted.TLabel",
                justify="left", wraplength=575,
            ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
            self._update_discord_note()

            # Стратегии: только таблица и выбор папки
            card, c3 = self._card(self.page_main, expand=True, padding=(18, 16))
            card.pack(fill="both", expand=True)
            c3.columnconfigure(0, weight=1)
            c3.rowconfigure(1, weight=1)
            self.var_strat_title = tk.StringVar(value="Стратегии")
            ttk.Label(
                c3, textvariable=self.var_strat_title, style="CardTitle.TLabel"
            ).grid(row=0, column=0, sticky="w")

            tree_frame = ttk.Frame(c3, style="Card.TFrame")
            tree_frame.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
            tree_frame.columnconfigure(0, weight=1)
            tree_frame.rowconfigure(0, weight=1)
            self.tree_strategies = ttk.Treeview(
                tree_frame,
                columns=("name", "status", "tested"),
                show="headings",
                height=8,
                selectmode="browse",
            )
            self.tree_strategies.heading("name", text="Стратегия", anchor="w")
            self.tree_strategies.heading("status", text="Статус проверки", anchor="w")
            self.tree_strategies.heading("tested", text="Проверена", anchor="center")
            self.tree_strategies.column("name", width=230, minwidth=170, anchor="w", stretch=True)
            self.tree_strategies.column("status", width=230, minwidth=180, anchor="w", stretch=False)
            self.tree_strategies.column("tested", width=90, minwidth=70, anchor="center", stretch=False)
            tree_sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree_strategies.yview)
            self.tree_strategies.configure(yscrollcommand=tree_sb.set)
            self.tree_strategies.grid(row=0, column=0, sticky="nsew")
            tree_sb.grid(row=0, column=1, sticky="ns")
            self.tree_strategies.bind("<<TreeviewSelect>>", self.on_strategy_selected)
            self.tree_strategies.bind("<Double-1>", self.on_strategy_double_click)

            src_row = ttk.Frame(c3, style="Card.TFrame")
            src_row.grid(row=2, column=0, sticky="ew", pady=(12, 0))
            src_row.columnconfigure(0, weight=1)
            self.var_tpl = tk.StringVar(value="")
            self.lbl_tpl = ttk.Label(
                src_row, textvariable=self.var_tpl, style="CardMuted.TLabel",
                justify="left", wraplength=300,
            )
            self.lbl_tpl.grid(row=0, column=0, sticky="w", padx=(0, 8))
            src_btns = ttk.Frame(src_row, style="Card.TFrame")
            src_btns.grid(row=0, column=1, sticky="e")
            self.btn_tpl_browse = self._rbutton(
                src_btns, "Выбрать папку…", self.on_choose_folder,
                kind="secondary", surface="card", height=30, radius=11, font=("Segoe UI", 9), padx=11,
            )
            self.btn_tpl_browse.pack(side="left")
            self.btn_tpl_auto = self._rbutton(
                src_btns, "Найти", self.on_auto_find_folder,
                kind="secondary", surface="card", height=30, radius=11, font=("Segoe UI", 9), padx=12,
            )
            self.btn_tpl_auto.pack(side="left", padx=(6, 0))
            self.btn_tpl_embedded = self._rbutton(
                src_btns, "Встроенные", self.on_use_embedded,
                kind="secondary", surface="card", height=30, radius=11, font=("Segoe UI", 9), padx=12,
            )
            self.btn_tpl_embedded.pack(side="left", padx=(6, 0))
            self._refresh_source_label()

            # ================= Вкладка «Домены» =================
            self.page_domains.columnconfigure(0, weight=1)
            self.page_domains.rowconfigure(0, weight=1)
            card, c4 = self._card(self.page_domains, expand=True, padding=(18, 16))
            card.grid(row=0, column=0, sticky="nsew")
            c4.columnconfigure(0, weight=1)
            c4.rowconfigure(3, weight=1)
            ttk.Label(c4, text="Boost — обрабатывать через zapret", style="CardTitle.TLabel").grid(
                row=0, column=0, sticky="w"
            )
            ttk.Label(
                c4,
                text="Ссылка или домен — сайт пойдёт через zapret. YouTube, Twitch, Instagram и билды Deadlock "
                     "уже включены всегда. Изменения применяются сразу.",
                style="CardMuted.TLabel", justify="left", wraplength=600,
            ).grid(row=1, column=0, sticky="w", pady=(4, 12))
            entry_row = ttk.Frame(c4, style="Card.TFrame")
            entry_row.grid(row=2, column=0, sticky="ew")
            entry_row.columnconfigure(0, weight=1)
            self.var_boost = tk.StringVar()
            self.ent_boost = ttk.Entry(entry_row, textvariable=self.var_boost)
            self.ent_boost.grid(row=0, column=0, sticky="ew", padx=(0, 8))
            self.ent_boost.bind("<Return>", lambda _e: self.on_add_boost())
            self.btn_add_boost = self._rbutton(
                entry_row, "Добавить", self.on_add_boost,
                kind="primary", surface="card", height=38, radius=13,
                font=("Segoe UI Semibold", 10), padx=16,
            )
            self.btn_add_boost.grid(row=0, column=1, sticky="e")
            list_row = ttk.Frame(c4, style="Card.TFrame")
            list_row.grid(row=3, column=0, sticky="nsew", pady=(12, 0))
            list_row.columnconfigure(0, weight=1)
            list_row.rowconfigure(0, weight=1)
            self.lst_boost = tk.Listbox(
                list_row, height=9, selectmode=tk.BROWSE, exportselection=False,
                bg=p["card2"], fg=p["text"], selectbackground=p["selection"],
                selectforeground=p["text"], relief="flat", highlightthickness=1,
                highlightbackground=p["border"], highlightcolor=p["accent"],
                font=("Consolas", 10), activestyle="none",
            )
            self.lst_boost.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
            self.btn_del_boost = self._rbutton(
                list_row, "Удалить выбранное", self.on_remove_boost,
                kind="secondary", surface="card", height=34, radius=12, font=("Segoe UI", 9), padx=12,
            )
            self.btn_del_boost.grid(row=0, column=1, sticky="nw")
            self.var_boost_empty = tk.StringVar(value="")
            ttk.Label(
                c4, textvariable=self.var_boost_empty, style="CardMuted.TLabel"
            ).grid(row=4, column=0, sticky="w", pady=(8, 0))
            ttk.Label(
                c4,
                text="Встроено: builds.braydendwyer.com · relay.blackmore.academy · "
                     "relay-data.blackmore.academy · builds.blackmore.academy",
                style="CardSmall.TLabel", justify="left", wraplength=600,
            ).grid(row=5, column=0, sticky="w", pady=(4, 0))
            self._refresh_boost_list()

            # ================= Вкладка «Журнал» =================
            self.page_log.columnconfigure(0, weight=1)
            self.page_log.rowconfigure(0, weight=1)
            card, c5 = self._card(self.page_log, expand=True, padding=(18, 16))
            card.grid(row=0, column=0, sticky="nsew")
            c5.columnconfigure(0, weight=1)
            c5.rowconfigure(1, weight=1)
            log_head = ttk.Frame(c5, style="Card.TFrame")
            log_head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
            ttk.Label(log_head, text="Журнал", style="CardTitle.TLabel").pack(side="left")
            self.btn_copy_log = self._rbutton(
                log_head, "Копировать", self.on_copy_log,
                kind="secondary", surface="card", height=30, radius=11, font=("Segoe UI", 9), padx=12,
            )
            self.btn_copy_log.pack(side="right")
            text_frame = ttk.Frame(c5, style="Card.TFrame")
            text_frame.grid(row=1, column=0, sticky="nsew")
            text_frame.columnconfigure(0, weight=1)
            text_frame.rowconfigure(0, weight=1)
            self.txt_log = tk.Text(
                text_frame, height=20, wrap="none", bg=p["card2"], fg=p["text"],
                selectbackground=p["selection"], selectforeground=p["text"],
                insertbackground=p["text"], relief="flat", font=("Consolas", 9),
                padx=10, pady=8, state="disabled", highlightthickness=1,
                highlightbackground=p["border"], highlightcolor=p["border"],
            )
            log_vsb = ttk.Scrollbar(text_frame, orient="vertical", command=self.txt_log.yview)
            log_hsb = ttk.Scrollbar(text_frame, orient="horizontal", command=self.txt_log.xview)
            self.txt_log.configure(yscrollcommand=log_vsb.set, xscrollcommand=log_hsb.set)
            self.txt_log.grid(row=0, column=0, sticky="nsew")
            log_vsb.grid(row=0, column=1, sticky="ns")
            log_hsb.grid(row=1, column=0, columnspan=2, sticky="ew")

            foot = ttk.Frame(outer)
            foot.pack(fill="x", pady=(10, 0))
            ttk.Label(
                foot, text=f"{APP_NAME} {APP_VERSION} · zapret 2.0.0 / winws2 ·", style="Sub.TLabel"
            ).pack(side="left")
            link = ttk.Label(foot, text="GitHub", style="Link.TLabel", cursor="hand2")
            link.pack(side="left", padx=(4, 0))
            link.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_URL))

            self._select_tab("main")
            self._apply_theme()
            self._draw_switch()

        def _select_tab(self, key: str) -> None:
            pages = {"main": self.page_main, "domains": self.page_domains, "log": self.page_log}
            if key not in pages:
                return
            for page in pages.values():
                page.pack_forget()
            pages[key].pack(fill="both", expand=True)
            self.active_tab = key
            for k, b in self.tab_buttons.items():
                b.configure(active=(k == key))
            self._refresh_strategy_tree()

        def _apply_window_geometry(self) -> None:
            try:
                self.tk.update_idletasks()
                req_w = self.tk.winfo_reqwidth()
                req_h = self.tk.winfo_reqheight()
                sw = self.tk.winfo_screenwidth()
                sh = self.tk.winfo_screenheight()
                w = max(700, req_w + 8)
                h = max(780, req_h + 8)
                x = y = None
                if self._saved_geom:
                    sw0, sh0, x, y = self._saved_geom
                    w = max(w, sw0)
                    h = max(h, sh0)
                w = min(w, max(640, sw - 40))
                h = min(h, max(640, sh - 80))
                if x is None or y is None:
                    x = max(0, (sw - w) // 2)
                    y = max(0, (sh - h) // 2 - 20)
                x = max(0, min(x, max(0, sw - w)))
                y = max(0, min(y, max(0, sh - h - 40)))
                self.tk.geometry(f"{w}x{h}+{x}+{y}")
            except Exception:
                pass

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
                    APP_NAME, "В выбранной папке нет стратегий general*.bat.", parent=self.tk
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
                    APP_NAME, "В выбранной папке не найдено подходящих стратегий general*.bat.",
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
            self.cfg["strategies_source"] = "embedded" if new_tdir is None else (source or "folder")
            save_config(self.cfg)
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
                initialdir=start_dir or None, parent=self.tk,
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
                    "Папка zapret не найдена.\n\nУкажите её вручную кнопкой «Выбрать папку…».",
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
                "find_folder", "Поиск папки zapret…", "Проверяю Downloads, диск и папки рядом…", "blue"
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
                self.btn_tpl_browse, self.btn_tpl_auto, self.btn_tpl_embedded,
                self.btn_add_boost, self.btn_del_boost,
            ):
                w.configure(state=state_btn)
            self.ent_boost.configure(state=state_btn)
            self.lst_boost.configure(state=state_btn)
            self._discord_disabled = not enabled
            self._draw_switch()
            if self.task == "auto":
                self.btn_auto_top.configure(state="normal", text="Отмена")
            else:
                self.btn_auto_top.configure(state=state_btn, text="Подобрать и запустить")
            running = bool(self.engine is not None and self.engine.is_running())
            self.btn_stop.configure(state="normal" if (enabled and running) else "disabled")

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
            cur_strategy = self.cfg.get("strategy", "")
            if running:
                self.crashed = False
                self._set_dot("green")
                self.var_status.set("Работает")
                disc = "вкл" if self.var_discord.get() else "выкл (GearUP)"
                self.var_sub.set(f"{short_display_name(cur_strategy)} · Discord: {disc}")
            elif self.crashed:
                self._set_dot("red")
                self.var_status.set("Обход остановился")
                self.var_sub.set("winws2 завершился неожиданно — нажмите «Подобрать и запустить»")
            else:
                self._set_dot("grey")
                self.var_status.set("Остановлено")
                if cur_strategy:
                    self.var_sub.set(
                        f"{short_display_name(cur_strategy)} · двойной клик по стратегии — запустить"
                    )
                else:
                    self.var_sub.set("Нажмите «Подобрать и запустить»")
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
                self.btn_auto_top.configure(state="normal", text="Отмена")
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
                image = _PilImage.open(resource_dir("app.ico")).convert("RGBA")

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
                threading.Thread(
                    target=self._run_tray, daemon=True, name="ZapretLiteTray"
                ).start()
            except Exception as exc:  # noqa: BLE001
                self.tray_icon = None
                self.post_log("Трей недоступен: " + str(exc)[:120])

        def _run_tray(self) -> None:
            try:
                self.tray_icon.run()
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
                self._notify_tray("Zapret Lite работает в трее. Двойной клик по значку — открыть окно.")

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
                if self._hidden_in_tray:
                    return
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

        def on_stop(self) -> None:
            if self.busy:
                return
            if self.engine is not None and self.engine.is_running():
                self._begin_stop()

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
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("ОШИБКА: " + msg.replace("\n", " "))
            self.var_status.set("Ошибка")
            self.var_sub.set("Нажмите «Подобрать и запустить» или выберите стратегию двойным кликом")
            self._set_dot("red")
            messagebox.showerror(APP_NAME, msg)

        # ---------------- переключатель Discord ----------------

        def _click_discord_switch(self, _event=None) -> None:
            if self._discord_disabled or self.busy:
                return
            new_val = not self.var_discord.get()
            self.var_discord.set(new_val)
            self._update_discord_note()
            self._animate_switch(1.0 if new_val else 0.0)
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

        # ---------------- стратегии: выбор, переключение, статусы ----------------

        def on_strategy_selected(self, _event=None) -> None:
            if self.busy or self._updating_tree:
                return
            sel = self.tree_strategies.selection()
            if not sel:
                return
            filename = sel[0]
            if filename not in self.names:
                return
            if self.engine is not None and self.engine.is_running():
                # При работающем обходе одиночный клик только выделяет; переключение — двойным кликом.
                return
            if filename == self.cfg.get("strategy"):
                return
            self.cfg["strategy"] = filename
            save_config(self.cfg)
            if not self.crashed:
                self.var_sub.set(
                    f"{short_display_name(filename)} · двойной клик по стратегии — запустить"
                )

        def on_strategy_double_click(self, event) -> None:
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
            else:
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
                self.var_strat_title.set(f"Стратегии · рабочих {ok_count} из {len(self.names)}")
                want = list(self.names)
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

        # ---------------- автоподбор и автовосстановление ----------------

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
            self.cfg["discord_enabled"] = bool(self.var_discord.get())
            save_config(self.cfg)
            discord = bool(self.cfg["discord_enabled"])
            boost = list(self.cfg.get("boost_domains") or [])
            crashed_strategy = str(self.cfg.get("strategy") or "")
            prefix = "Автовосстановление" if recovery else "Автоподбор"
            self.cancel_event.clear()
            if recovery:
                self._set_busy(
                    "auto", "Автовосстановление…", "Обход остановился — подбираю другую стратегию", "orange"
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
                if recovery and crashed_strategy and crashed_strategy in order:
                    order = [x for x in order if x != crashed_strategy] + [crashed_strategy]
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
                            f"{prefix}: YouTube и Twitch работают на «{short_display_name(fn)}» "
                            f"(проверено {idx}/{total})."
                        )
                        return fn
                    suffix = f" ({err})" if err else ""
                    self.post_log(f"{prefix}: «{short_display_name(fn)}» не подошла{suffix}.")
                if self.cancel_event.is_set():
                    return None
                raise EngineError(
                    "Не удалось подобрать стратегию: YouTube, Twitch и билды Deadlock не открылись "
                    f"ни с одной из {total} стратегий.\nПроверьте интернет или попробуйте позже."
                )

            if recovery:
                self.submit(work, self._on_recovery_done, self._on_recovery_error)
            else:
                self.submit(work, self._on_auto_done, self._on_auto_error)

        def _apply_auto_choice(self, result: str) -> None:
            self.cfg["strategy"] = result
            self.cfg["last_good"] = result
            save_config(self.cfg)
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
            self._begin_start(kill_official=False)

        def _on_auto_error(self, exc: Exception) -> None:
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("ОШИБКА автоподбора: " + msg.replace("\n", " "))
            self.var_status.set("Ошибка")
            self.var_sub.set("Подбор не удался")
            self._set_dot("red")
            messagebox.showerror(APP_NAME, msg)

        def _can_auto_recover(self) -> bool:
            now = time.monotonic()
            self._recovery_times = [t for t in self._recovery_times if now - t < 600]
            return len(self._recovery_times) < 3

        def _on_recovery_done(self, result) -> None:
            self.busy = False
            self.task = None
            if result is None:
                self.crashed = True
                self.last_running = False
                self._refresh_idle()
                self.var_status.set("Обход остановился")
                self.var_sub.set("Автовосстановление отменено — нажмите «Подобрать и запустить»")
                self._set_dot("red")
                self._append_log("Автовосстановление отменено.")
                return
            self._apply_auto_choice(result)
            self._append_log("Автовосстановление: переключился на стратегию " + display_name(result))
            self._notify_tray(f"Обход восстановлен: {short_display_name(result)}")
            self._begin_start(kill_official=False)

        def _on_recovery_error(self, exc: Exception) -> None:
            self.crashed = True
            self.last_running = False
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("Автовосстановление не удалось: " + msg.replace("\n", " "))
            self.var_status.set("Обход остановился")
            self.var_sub.set("Не удалось переключиться — нажмите «Подобрать и запустить»")
            self._set_dot("red")
            self._notify_tray(
                "Не удалось восстановить обход. Откройте Zapret Lite и нажмите «Подобрать и запустить»."
            )

        # ---------------- периодический мониторинг процесса ----------------

        def _tick(self) -> None:
            if not self.busy and self.engine is not None:
                running = self.engine.is_running()
                if self.last_running and not running:
                    code = self.engine.exit_code()
                    tail = self.engine.unexpected_exit_details()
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
                        self._append_log("Автовосстановление: подбираю другую рабочую стратегию…")
                        self._notify_tray("Обход неожиданно остановился. Подбираю другую рабочую стратегию…")
                        self.crashed = False
                        self._refresh_idle()
                        self._start_auto_select(False, recovery=True)
                    else:
                        self.crashed = True
                        self._refresh_idle()
                        self._append_log(
                            "Автовосстановление: слишком частые остановки — нужно выбрать стратегию вручную."
                        )
                        self._notify_tray(
                            "Обход остановился. Откройте Zapret Lite и нажмите «Подобрать и запустить»."
                        )
                        try:
                            self.tk.bell()
                        except Exception:
                            pass
                elif running != self.last_running:
                    self._refresh_idle()
            self.tk.after(1000, self._tick)

        # ---------------- закрытие ----------------

        def on_close(self) -> None:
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
