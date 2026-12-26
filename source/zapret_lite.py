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
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from pathlib import Path

APP_NAME = "Zapret Lite"
APP_VERSION = "1.3.0"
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

# Пользовательские исключения по умолчанию (можно менять в окне программы).
DEFAULT_EXCLUSIONS: list[str] = []
# В версиях 1.2.1 и ниже builds.braydendwyer.com добавлялся в исключения по умолчанию.
LEGACY_DEFAULT_EXCLUSIONS = ["builds.braydendwyer.com"]

_HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)


def normalize_exclusion(value: str) -> str | None:
    """Превращает ссылку или домен в имя хоста для list-exclude.

    Примеры: 'https://builds.braydendwyer.com/path?x=1' -> 'builds.braydendwyer.com',
    'builds.braydendwyer.com' -> 'builds.braydendwyer.com'.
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
        "exclusions": list(DEFAULT_EXCLUSIONS),
        "boost_domains": [],
        "strategy_status": {},
        "strategies_source": "auto",
        "strategies_dir": "",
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
    cfg["check_version"] = 2
    root = detect_zapret_root(cfg.get("root") or root_hint)
    if root is not None:
        cfg["root"] = str(root)
    cfg["discord_enabled"] = bool(cfg.get("discord_enabled", False))
    raw_excl = cfg.get("exclusions", [])
    if not isinstance(raw_excl, list):
        raw_excl = list(DEFAULT_EXCLUSIONS)
    if needs_migration and isinstance(raw_excl, list):
        # Старый дефолт: builds.braydendwyer.com исключался, из-за чего не
        # скачивался app.js Better Builds. Теперь домен всегда обрабатывается.
        raw_excl = [x for x in raw_excl if normalize_exclusion(str(x)) not in LEGACY_DEFAULT_EXCLUSIONS]
    clean_excl: list[str] = []
    for item in raw_excl:
        h = normalize_exclusion(str(item))
        if h and h not in clean_excl:
            clean_excl.append(h)
    cfg["exclusions"] = clean_excl

    raw_boost = cfg.get("boost_domains", [])
    if not isinstance(raw_boost, list):
        raw_boost = []
    clean_boost: list[str] = []
    for item in raw_boost:
        h = normalize_exclusion(str(item))
        if h and h not in clean_boost and h not in clean_excl:
            clean_boost.append(h)
    cfg["boost_domains"] = clean_boost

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
    if needs_migration:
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
    exclusions: list[str] | None = None,
    boost_domains: list[str] | None = None,
) -> dict[str, Path]:
    app_data_dirs()
    exclusions = list(exclusions or [])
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
    exclude_domains = _dedupe(SAFE_EXCLUDE_DOMAINS + [h for h in exclusions if h])
    files["exclude"].write_text("\n".join(exclude_domains) + "\n", encoding="utf-8")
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
    exclusions: list[str] | None = None,
    templates_dir: Path | None = None,
    boost_domains: list[str] | None = None,
) -> list[str]:
    files = write_runtime_lists(root, discord_enabled, exclusions, boost_domains)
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
        # Профили, которые не импортируют шаблон h (Youtube, GooglevideoWS,
        # Discord Media и т.п.), тоже должны уважать пользовательские исключения.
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
    """Разовая диагностика: интернет, YouTube, билды Deadlock и Discord (если включён)."""
    jobs = [
        ("base", "Базовый интернет (ya.ru)", "https://ya.ru"),
        ("yt_site", "YouTube: сайт", "https://www.youtube.com/generate_204"),
        ("yt_img", "YouTube: превью", "https://i.ytimg.com/generate_204"),
        ("yt_video", "YouTube: видеосервер (googlevideo)", "https://redirector.googlevideo.com/generate_204"),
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
        exclusions: list[str] | None = None,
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
                exclusions,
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
        exclusions = list(cfg.get("exclusions") or [])
        boost = list(cfg.get("boost_domains") or [])
        report(isinstance(cfg.get("boost_domains"), list), "config: boost_domains list")

        def check_set(label: str, tdir: Path, set_names: list[str], require_discord_on: bool) -> None:
            for mode in (False, True):
                bad = []
                for fn in set_names:
                    try:
                        args = build_runtime_args(fn, root, mode, exclusions, tdir, boost)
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
                        args = build_runtime_args(fn, root, True, exclusions, active_dir, boost)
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
            test_excl = _dedupe(exclusions + ["example-excluded.test"])
            test_boost = _dedupe(boost + ["example-boost.test"])
            write_runtime_lists(root, False, test_excl, test_boost)
            gen_off = (RUNTIME_DIR / "list-active-general.txt").read_text(encoding="utf-8").lower()
            report("discord.com" not in gen_off and "stable.dl2.discordapp.net" not in gen_off,
                   "discord off: no Discord domains in active list")
            report("example-boost.test" in gen_off,
                   "custom boost domain present in list-active-general.txt")
            excl_text = (RUNTIME_DIR / "list-exclude-active.txt").read_text(encoding="utf-8").lower()
            report("example-excluded.test" in excl_text,
                   "custom exclusion present in list-exclude-active.txt")
            write_runtime_lists(root, True, test_excl, test_boost)
            gen_on = (RUNTIME_DIR / "list-active-general.txt").read_text(encoding="utf-8").lower()
            report("discord.com" in gen_on and "stable.dl2.discordapp.net" in gen_on,
                   "discord on: Discord domains present")
            google = (RUNTIME_DIR / "list-active-google.txt").read_text(encoding="utf-8").lower()
            report("stable.dl2.discordapp.net" not in google and "youtube.com" in google,
                   "active google list has no Discord and has YouTube")
            report(all(d in gen_on for d in DEADLOCK_DOMAINS)
                   and "builds.braydendwyer.com" not in (cfg.get("exclusions") or []),
                   "deadlock domains boosted, legacy exclusion removed")
            args_alt = build_runtime_args("general (ALT11).bat", root, False, test_excl, active_dir, boost)
            report(any(a.endswith("list-exclude-active.txt") for a in args_alt),
                   "runtime args reference generated exclude list")
            # Нормализация ссылок/доменов для исключений и Boost.
            report(normalize_exclusion("https://builds.braydendwyer.com/some/path?x=1") == "builds.braydendwyer.com"
                   and normalize_exclusion("builds.braydendwyer.com") == "builds.braydendwyer.com",
                   "exclusion/boost URL normalization")
            # Оставляем исходный режим из конфига.
            write_runtime_lists(root, bool(cfg.get("discord_enabled", False)), exclusions, boost)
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
        args_alt = build_runtime_args("general (ALT11).bat", root, False, exclusions, active_dir, boost) if root else []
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

    app_data_dirs()
    cfg = load_config()

    class App:
        BG = "#f2f5f9"
        CARD = "#ffffff"
        TEXT = "#1c2738"
        MUTED = "#6d7a8c"
        GREEN = "#1f9d68"
        RED = "#d24b4b"
        GREY = "#98a2b3"
        BLUE = "#2b6fd6"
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

            self._build_ui()
            self._refresh_idle()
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

        # ---------------- построение интерфейса ----------------

        def _build_ui(self) -> None:
            self.tk.title(APP_NAME)
            self.tk.geometry("740x990")
            self.tk.minsize(700, 900)
            self.tk.configure(bg=self.BG)

            style = ttk.Style(self.tk)
            try:
                style.theme_use("vista")
            except Exception:
                pass
            style.configure("TFrame", background=self.BG)
            style.configure("Card.TFrame", background=self.CARD)
            style.configure("TLabel", background=self.BG, foreground=self.TEXT, font=("Segoe UI", 10))
            style.configure("Card.TLabel", background=self.CARD, foreground=self.TEXT, font=("Segoe UI", 10))
            style.configure("CardMuted.TLabel", background=self.CARD, foreground=self.MUTED, font=("Segoe UI", 9))
            style.configure("Title.TLabel", background=self.BG, foreground=self.TEXT, font=("Segoe UI Semibold", 18))
            style.configure("Sub.TLabel", background=self.BG, foreground=self.MUTED, font=("Segoe UI", 9))
            style.configure("Big.TButton", font=("Segoe UI Semibold", 11), padding=(16, 10))
            style.configure("Card.TCheckbutton", background=self.CARD, foreground=self.TEXT, font=("Segoe UI", 10))
            style.configure("TCombobox", padding=4)
            style.configure(
                "Treeview",
                background=self.CARD,
                fieldbackground=self.CARD,
                foreground=self.TEXT,
                rowheight=24,
                font=("Segoe UI", 9),
            )
            style.configure("Treeview.Heading", font=("Segoe UI Semibold", 9), padding=(4, 3))
            style.map(
                "Treeview",
                background=[("selected", "#dce9fb")],
                foreground=[("selected", self.TEXT)],
            )

            outer = ttk.Frame(self.tk, padding=(18, 14, 18, 12))
            outer.pack(fill="both", expand=True)

            # Заголовок
            head = ttk.Frame(outer)
            head.pack(fill="x", pady=(0, 10))
            ttk.Label(head, text=APP_NAME, style="Title.TLabel").pack(anchor="w")
            ttk.Label(
                head,
                text="YouTube • Instagram • Twitch работают всегда. Discord — по переключателю.",
                style="Sub.TLabel",
            ).pack(anchor="w", pady=(2, 0))

            def card(parent, pad=(14, 12)):
                wrap = tk.Frame(parent, bg=self.CARD, highlightthickness=1, highlightbackground="#e1e7ef")
                wrap.pack(fill="x", pady=(0, 10))
                inner = ttk.Frame(wrap, style="Card.TFrame", padding=pad)
                inner.pack(fill="x")
                return inner

            # Статус и главная кнопка
            c1 = card(outer)
            c1.columnconfigure(0, weight=1)
            status_row = ttk.Frame(c1, style="Card.TFrame")
            status_row.grid(row=0, column=0, sticky="w")
            self.dot = tk.Canvas(status_row, width=18, height=18, bg=self.CARD, highlightthickness=0)
            self.dot.pack(side="left", padx=(0, 8))
            self.dot_id = self.dot.create_oval(4, 4, 14, 14, fill=self.GREY, outline="")
            st_text = ttk.Frame(status_row, style="Card.TFrame")
            st_text.pack(side="left")
            self.var_status = tk.StringVar(value="Остановлено")
            self.var_sub = tk.StringVar(value="Нажмите «Запустить»")
            ttk.Label(st_text, textvariable=self.var_status, style="Card.TLabel", font=("Segoe UI Semibold", 12)).pack(anchor="w")
            ttk.Label(st_text, textvariable=self.var_sub, style="CardMuted.TLabel").pack(anchor="w")
            self.btn_main = ttk.Button(c1, text="Запустить", style="Big.TButton", width=16, command=self.on_main)
            self.btn_main.grid(row=0, column=1, sticky="e", padx=(12, 0))
            self.btn_diag = ttk.Button(c1, text="Диагностика", width=16, command=self.on_diagnostics)
            self.btn_diag.grid(row=1, column=1, sticky="e", padx=(12, 0), pady=(6, 0))

            # Discord
            c2 = card(outer)
            self.var_discord = tk.BooleanVar(value=bool(self.cfg.get("discord_enabled", False)))
            self.chk_discord = ttk.Checkbutton(
                c2,
                text="Обрабатывать Discord через zapret",
                variable=self.var_discord,
                style="Card.TCheckbutton",
                command=self.on_discord_toggle,
            )
            self.chk_discord.pack(anchor="w")
            ttk.Label(
                c2,
                text="Выключено — Discord идёт через GearUP и не затрагивается zapret.\n"
                     "Включено — Discord работает через zapret (GearUP для Discord можно не включать).",
                style="CardMuted.TLabel",
                justify="left",
            ).pack(anchor="w", pady=(5, 0))

            # Стратегия
            c3 = card(outer)
            c3.columnconfigure(0, weight=1)
            ttk.Label(c3, text="Стратегия", style="Card.TLabel", font=("Segoe UI Semibold", 10)).grid(
                row=0, column=0, sticky="w", pady=(0, 6)
            )
            tree_frame = tk.Frame(c3, bg=self.CARD)
            tree_frame.grid(row=1, column=0, sticky="ew")
            tree_frame.columnconfigure(0, weight=1)
            self.tree_strategies = ttk.Treeview(
                tree_frame,
                columns=("name", "status", "tested"),
                show="headings",
                height=5,
                selectmode="browse",
            )
            self.tree_strategies.heading("name", text="Стратегия", anchor="w")
            self.tree_strategies.heading("status", text="Статус проверки", anchor="w")
            self.tree_strategies.heading("tested", text="Проверена", anchor="center")
            self.tree_strategies.column("name", width=260, minwidth=180, anchor="w", stretch=True)
            self.tree_strategies.column("status", width=215, minwidth=170, anchor="w", stretch=False)
            self.tree_strategies.column("tested", width=85, minwidth=70, anchor="center", stretch=False)
            self.tree_strategies.tag_configure("ok", foreground=self.GREEN)
            self.tree_strategies.tag_configure("fail", foreground=self.RED)
            self.tree_strategies.tag_configure("unknown", foreground=self.MUTED)
            self.tree_strategies.tag_configure("running", background="#e3f4ea", foreground="#136b47")
            tree_sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree_strategies.yview)
            self.tree_strategies.configure(yscrollcommand=tree_sb.set)
            self.tree_strategies.grid(row=0, column=0, sticky="ew")
            tree_sb.grid(row=0, column=1, sticky="ns")
            for fn in self.names:
                self.tree_strategies.insert("", "end", iid=fn, values=(display_name(fn), "", ""))
            self.tree_strategies.bind("<<TreeviewSelect>>", self.on_strategy_selected)

            btn_row = ttk.Frame(c3, style="Card.TFrame")
            btn_row.grid(row=2, column=0, sticky="w", pady=(8, 0))
            self.btn_check_all = ttk.Button(btn_row, text="Проверить все", width=15, command=self.on_check_all)
            self.btn_check_all.pack(side="left")
            self.btn_check_sel = ttk.Button(btn_row, text="Проверить выбранную", width=20, command=self.on_check_selected)
            self.btn_check_sel.pack(side="left", padx=(8, 0))
            self.btn_auto = ttk.Button(btn_row, text="Подобрать и запустить", width=23, command=self.on_auto)
            self.btn_auto.pack(side="left", padx=(8, 0))
            src_row = ttk.Frame(c3, style="Card.TFrame")
            src_row.grid(row=3, column=0, sticky="ew", pady=(8, 0))
            src_row.columnconfigure(0, weight=1)
            self.var_tpl = tk.StringVar(value="")
            self.lbl_tpl = ttk.Label(
                src_row,
                textvariable=self.var_tpl,
                style="CardMuted.TLabel",
                justify="left",
                wraplength=360,
            )
            self.lbl_tpl.grid(row=0, column=0, sticky="w", padx=(0, 8))
            src_btns = ttk.Frame(src_row, style="Card.TFrame")
            src_btns.grid(row=0, column=1, sticky="e")
            self.btn_tpl_browse = ttk.Button(
                src_btns, text="Выбрать папку…", width=15, command=self.on_choose_folder
            )
            self.btn_tpl_browse.pack(side="left")
            self.btn_tpl_auto = ttk.Button(
                src_btns, text="Найти", width=8, command=self.on_auto_find_folder
            )
            self.btn_tpl_auto.pack(side="left", padx=(6, 0))
            self.btn_tpl_embedded = ttk.Button(
                src_btns, text="Встроенные", width=12, command=self.on_use_embedded
            )
            self.btn_tpl_embedded.pack(side="left", padx=(6, 0))
            self._refresh_source_label()
            ttk.Label(
                c3,
                text="✓ работает / ✗ не работает / — не проверялась (проверка по YouTube).\n"
                     "«Проверить все» отмечает все стратегии (1–2 мин). «Подобрать и запустить» ищет первую рабочую и запускает её.",
                style="CardMuted.TLabel",
                justify="left",
            ).grid(row=4, column=0, sticky="w", pady=(6, 0))

            # Исключения (zapret не трогает) и Boost (zapret обрабатывает)
            c4 = card(outer)
            c4.columnconfigure(0, weight=1, uniform="domcol")
            c4.columnconfigure(1, weight=1, uniform="domcol")

            def domain_column(col, title, add_cmd, del_cmd, hint):
                f = ttk.Frame(c4, style="Card.TFrame")
                f.grid(row=0, column=col, sticky="nsew", padx=(0, 8) if col == 0 else (8, 0))
                f.columnconfigure(0, weight=1)
                ttk.Label(
                    f, text=title, style="Card.TLabel", font=("Segoe UI Semibold", 10)
                ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
                var = tk.StringVar()
                ent = ttk.Entry(f, textvariable=var)
                ent.grid(row=1, column=0, sticky="ew", padx=(0, 6))
                ent.bind("<Return>", lambda _e, cmd=add_cmd: cmd())
                btn_add = ttk.Button(f, text="Добавить", width=9, command=add_cmd)
                btn_add.grid(row=1, column=1, sticky="e")
                row = tk.Frame(f, bg=self.CARD)
                row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
                row.columnconfigure(0, weight=1)
                lst = tk.Listbox(
                    row,
                    height=3,
                    selectmode=tk.BROWSE,
                    exportselection=False,
                    bg="#f8fafc",
                    fg=self.TEXT,
                    selectbackground="#cfe0f8",
                    selectforeground=self.TEXT,
                    relief="flat",
                    highlightthickness=1,
                    highlightbackground="#d9e1ec",
                    highlightcolor="#9bb8df",
                    font=("Consolas", 10),
                    activestyle="none",
                )
                lst.grid(row=0, column=0, sticky="ew", padx=(0, 6))
                btn_del = ttk.Button(row, text="Удалить\nвыбранное", width=12, command=del_cmd)
                btn_del.grid(row=0, column=1, sticky="n")
                ttk.Label(
                    f, text=hint, style="CardMuted.TLabel", justify="left", wraplength=295
                ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
                return var, ent, btn_add, lst, btn_del

            (
                self.var_excl,
                self.ent_excl,
                self.btn_add_excl,
                self.lst_excl,
                self.btn_del_excl,
            ) = domain_column(
                0,
                "Исключения — не трогать",
                self.on_add_exclusion,
                self.on_remove_exclusion,
                "Ссылка или домен — этот сайт пойдёт мимо zapret.",
            )
            (
                self.var_boost,
                self.ent_boost,
                self.btn_add_boost,
                self.lst_boost,
                self.btn_del_boost,
            ) = domain_column(
                1,
                "Boost — обрабатывать zapret",
                self.on_add_boost,
                self.on_remove_boost,
                "Ссылка или домен — сайт пойдёт через zapret. Домены Deadlock уже включены.",
            )
            self._refresh_exclusions_list()
            self._refresh_boost_list()

            # Журнал
            log_wrap = tk.Frame(outer, bg=self.CARD, highlightthickness=1, highlightbackground="#e1e7ef")
            log_wrap.pack(fill="both", expand=True)
            ttk.Label(log_wrap, text="Журнал", style="Card.TLabel", font=("Segoe UI Semibold", 10)).pack(
                anchor="w", padx=14, pady=(10, 4)
            )
            text_frame = tk.Frame(log_wrap, bg=self.CARD)
            text_frame.pack(fill="both", expand=True, padx=12, pady=(0, 10))
            self.txt_log = tk.Text(
                text_frame,
                height=3,
                wrap="word",
                bg="#f8fafc",
                fg=self.TEXT,
                relief="flat",
                font=("Consolas", 9),
                padx=8,
                pady=6,
                state="disabled",
                highlightthickness=0,
            )
            sb = ttk.Scrollbar(text_frame, orient="vertical", command=self.txt_log.yview)
            self.txt_log.configure(yscrollcommand=sb.set)
            self.txt_log.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")

            ttk.Label(
                outer,
                text=f"{APP_NAME} {APP_VERSION} · zapret 2.0.0 / winws2",
                style="Sub.TLabel",
            ).pack(anchor="center", pady=(6, 0))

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
                for fn in self.names:
                    self.tree_strategies.insert("", "end", iid=fn, values=(display_name(fn), "", ""))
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
                self.BLUE,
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

        def _set_dot(self, color: str) -> None:
            self.dot.itemconfigure(self.dot_id, fill=color)

        def _set_controls(self, enabled: bool) -> None:
            state_btn = "normal" if enabled else "disabled"
            self.btn_main.configure(state=state_btn)
            self.btn_diag.configure(state=state_btn)
            self.chk_discord.configure(state=state_btn)
            self.btn_check_all.configure(state=state_btn)
            self.btn_check_sel.configure(state=state_btn)
            self.btn_tpl_browse.configure(state=state_btn)
            self.btn_tpl_auto.configure(state=state_btn)
            self.btn_tpl_embedded.configure(state=state_btn)
            self.ent_excl.configure(state=state_btn)
            self.btn_add_excl.configure(state=state_btn)
            self.btn_del_excl.configure(state=state_btn)
            self.lst_excl.configure(state=state_btn)
            self.ent_boost.configure(state=state_btn)
            self.btn_add_boost.configure(state=state_btn)
            self.btn_del_boost.configure(state=state_btn)
            self.lst_boost.configure(state=state_btn)
            if self.task in self.TEST_TASKS:
                self.btn_auto.configure(state="normal", text="Отмена")
            else:
                self.btn_auto.configure(state=state_btn, text="Подобрать и запустить")

        def _refresh_idle(self) -> None:
            if self.busy:
                return
            self.task = None
            self._set_controls(True)
            running = bool(self.engine and self.engine.is_running())
            self.last_running = running
            if running:
                self.crashed = False
                self._set_dot(self.GREEN)
                self.var_status.set("Работает")
                st = self.cfg.get("strategy", "")
                disc = "вкл" if self.var_discord.get() else "выкл (GearUP)"
                self.var_sub.set(f"{display_name(st)} · Discord: {disc}")
                self.btn_main.configure(text="Остановить")
            elif self.crashed:
                self._set_dot(self.RED)
                self.var_status.set("Обход остановился")
                self.var_sub.set("winws2 завершился неожиданно — нажмите «Перезапустить»")
                self.btn_main.configure(text="Перезапустить")
            else:
                self._set_dot(self.GREY)
                self.var_status.set("Остановлено")
                self.var_sub.set("Нажмите «Запустить»")
                self.btn_main.configure(text="Запустить")
            self._refresh_strategy_tree()

        def _set_busy(self, task: str, status: str, sub: str = "", color: str | None = None) -> None:
            self.busy = True
            self.task = task
            self.var_status.set(status)
            self.var_sub.set(sub)
            if color:
                self._set_dot(color)
            self._set_controls(False)
            if task in self.TEST_TASKS:
                self.btn_auto.configure(state="normal", text="Отмена")
            self.tk.update_idletasks()

        def _clear_busy(self) -> None:
            self.busy = False
            self.task = None
            self._refresh_idle()

        def _handle_error(self, exc: Exception) -> None:
            if isinstance(exc, UserCancelled):
                self._clear_busy()
                return
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("ОШИБКА: " + msg.replace("\n", " "))
            messagebox.showerror(APP_NAME, msg)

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
                    self._set_busy("close_official", "Закрываю Zapret Manager…", "", self.BLUE)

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
            self._set_busy("start", "Запуск…", display_name(strategy), self.BLUE)

            def work():
                if kill_official:
                    stop_official_manager()
                assert self.engine is not None
                self.engine.start(
                    strategy,
                    bool(self.cfg["discord_enabled"]),
                    list(self.cfg.get("exclusions") or []),
                    list(self.cfg.get("boost_domains") or []),
                )
                return True

            self.submit(work, self._on_started, self._on_worker_error)

        def _on_started(self, _result) -> None:
            self.crashed = False
            self._clear_busy()

        def _begin_stop(self) -> None:
            self._set_busy("stop", "Останавливаю…", display_name(self.cfg.get("strategy", "")), self.BLUE)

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
            self._set_dot(self.RED)
            messagebox.showerror(APP_NAME, msg)

        # ---------------- диагностика ----------------

        def on_diagnostics(self) -> None:
            if self.busy:
                return
            discord = bool(self.var_discord.get())
            running = bool(self.engine is not None and self.engine.is_running())
            self.cancel_event.clear()
            self._set_busy("diagnostics", "Диагностика…", "Проверяю сайты и сервисы", self.BLUE)
            self._append_log(
                "Диагностика: проверяю сервисы"
                + ("…" if running else " (обход выключен — проверка напрямую)…")
            )

            def work():
                return diagnose_network(discord, 6.0)

            self.submit(work, self._on_diagnostics_done, self._on_worker_error)

        def _on_diagnostics_done(self, result) -> None:
            items = list(result or [])
            self._clear_busy()
            failed = [it for it in items if not it.get("ok")]
            if failed:
                header = f"Диагностика: найдены проблемы ({len(failed)})."
            else:
                header = "Диагностика: всё работает."
            self._append_log(header)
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
                note += "\nDiscord выключен в zapret (проверка Discord не выполнялась)."
            text = header + "\n\n" + "\n".join(lines_out) + "\n\n" + note
            if failed:
                messagebox.showwarning(APP_NAME, text, parent=self.tk)
            else:
                messagebox.showinfo(APP_NAME, text, parent=self.tk)

        # ---------------- переключатели ----------------

        def on_discord_toggle(self) -> None:
            if self.busy:
                return
            enabled = bool(self.var_discord.get())
            self.cfg["discord_enabled"] = enabled
            save_config(self.cfg)
            self._append_log("Discord через zapret: " + ("ВКЛЮЧЁН" if enabled else "ВЫКЛЮЧЕН (GearUP)"))
            if self.engine is not None and self.engine.is_running():
                self._begin_restart()
            else:
                self._refresh_idle()

        # ---------------- стратегии: выбор, проверка, статусы ----------------

        def on_strategy_selected(self, _event=None) -> None:
            if self.busy or self._updating_tree:
                return
            sel = self.tree_strategies.selection()
            if not sel:
                return
            filename = sel[0]
            if filename not in self.names or filename == self.cfg.get("strategy"):
                return
            self.cfg["strategy"] = filename
            save_config(self.cfg)
            self._append_log("Выбрана стратегия: " + display_name(filename))
            if self.engine is not None and self.engine.is_running():
                self._begin_restart()
            else:
                self._refresh_idle()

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
                for fn in self.names:
                    txt, tested, tag = self._strategy_status_text(fn)
                    if self.tree_strategies.exists(fn):
                        self.tree_strategies.item(fn, values=(display_name(fn), txt, tested), tags=(tag,))
                cur = self.cfg.get("strategy")
                if cur in self.names:
                    sel = self.tree_strategies.selection()
                    if not sel or sel[0] != cur:
                        self.tree_strategies.selection_set(cur)
                    self.tree_strategies.see(cur)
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

        def _test_one_strategy(self, fn: str, discord: bool, exclusions: list[str], boost: list[str]):
            """Возвращает (ok, ms, error). ok=None — проверка отменена."""
            assert self.engine is not None
            try:
                self.engine.start(fn, discord, exclusions, boost)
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
            return ok, ms, None if ok else "YouTube недоступен"

        def _apply_test_result(self, fn: str, ok: bool, ms: int | None) -> None:
            self._record_strategy_status(fn, ok, ms)

        def _cancel_test_task(self) -> None:
            if self.task in self.TEST_TASKS and self.busy:
                self.cancel_event.set()
                self.btn_auto.configure(text="Отмена…", state="disabled")
                self._append_log("Отмена проверки…")

        def _begin_restart(self) -> None:
            self.cancel_event.clear()
            self._set_busy("restart", "Перезапуск…", display_name(self.cfg.get("strategy", "")), self.BLUE)
            strategy = self.cfg.get("strategy", "")
            discord = bool(self.cfg.get("discord_enabled", False))
            exclusions = list(self.cfg.get("exclusions") or [])
            boost = list(self.cfg.get("boost_domains") or [])

            def work():
                assert self.engine is not None
                self.engine.stop()
                self.engine.start(strategy, discord, exclusions, boost)
                return True

            self.submit(work, self._on_started, self._on_worker_error)

        # ---------------- пользовательские исключения и Boost ----------------

        def _refresh_exclusions_list(self) -> None:
            self.lst_excl.delete(0, "end")
            for host in self.cfg.get("exclusions") or []:
                self.lst_excl.insert("end", host)

        def _refresh_boost_list(self) -> None:
            self.lst_boost.delete(0, "end")
            for host in self.cfg.get("boost_domains") or []:
                self.lst_boost.insert("end", host)

        def _domain_restart_or_idle(self) -> None:
            if self.engine is not None and self.engine.is_running():
                self._begin_restart()
            else:
                self._refresh_idle()

        def on_add_exclusion(self) -> None:
            if self.busy:
                return
            raw = self.var_excl.get()
            host = normalize_exclusion(raw)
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
            exclusions = list(self.cfg.get("exclusions") or [])
            boost = list(self.cfg.get("boost_domains") or [])
            if host in exclusions:
                self._append_log(f"Уже в исключениях: {host}")
                self.var_excl.set("")
                return
            exclusions.append(host)
            moved = host in boost
            if moved:
                boost = [x for x in boost if x != host]
                self.cfg["boost_domains"] = boost
            self.cfg["exclusions"] = exclusions
            save_config(self.cfg)
            self.var_excl.set("")
            self._refresh_exclusions_list()
            self._refresh_boost_list()
            self._append_log(f"Добавлено в исключения: {host} (zapret не обрабатывает этот сайт)")
            if moved:
                self._append_log(f"Убрано из Boost: {host}")
            self._domain_restart_or_idle()

        def on_remove_exclusion(self) -> None:
            if self.busy:
                return
            sel = self.lst_excl.curselection()
            if not sel:
                return
            idx = int(sel[0])
            exclusions = list(self.cfg.get("exclusions") or [])
            if idx < 0 or idx >= len(exclusions):
                return
            removed = exclusions.pop(idx)
            self.cfg["exclusions"] = exclusions
            save_config(self.cfg)
            self._refresh_exclusions_list()
            self._append_log(f"Удалено из исключений: {removed}")
            self._domain_restart_or_idle()

        def on_add_boost(self) -> None:
            if self.busy:
                return
            raw = self.var_boost.get()
            host = normalize_exclusion(raw)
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
            exclusions = list(self.cfg.get("exclusions") or [])
            if host in boost:
                self._append_log(f"Уже в Boost: {host}")
                self.var_boost.set("")
                return
            if host in DEADLOCK_DOMAINS:
                self._append_log(f"Уже обрабатывается автоматически (домен Deadlock): {host}")
                self.var_boost.set("")
                return
            boost.append(host)
            moved = host in exclusions
            if moved:
                exclusions = [x for x in exclusions if x != host]
                self.cfg["exclusions"] = exclusions
            self.cfg["boost_domains"] = boost
            save_config(self.cfg)
            self.var_boost.set("")
            self._refresh_boost_list()
            self._refresh_exclusions_list()
            self._append_log(f"Добавлено в Boost: {host} (zapret обрабатывает этот сайт)")
            if moved:
                self._append_log(f"Убрано из исключений: {host}")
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
            exclusions = list(self.cfg.get("exclusions") or [])
            boost = list(self.cfg.get("boost_domains") or [])
            prev_strategy = self.cfg.get("strategy", "")
            was_running = bool(self.engine.is_running())
            total = len(names_to_test)
            self.cancel_event.clear()
            self._set_busy(task, status_text, "Проверяю доступность интернета", self.BLUE)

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
                    self.post_call(
                        lambda i=idx, name=fn, t=total: self.var_sub.set(
                            f"Проверка {i}/{t}: {display_name(name)}"
                        )
                    )
                    ok, ms, err = self._test_one_strategy(fn, discord, exclusions, boost)
                    if ok is None:
                        break
                    tested_count += 1
                    if ok:
                        ok_count += 1
                    self.post_call(lambda name=fn, res=ok, t=ms: self._apply_test_result(name, res, t))
                    if ok:
                        suffix = f" ({ms / 1000:.1f} с)" if ms is not None else ""
                        self.post_log(f"Проверка: «{display_name(fn)}» — работает{suffix}")
                    else:
                        suffix = f" ({err})" if err else ""
                        self.post_log(f"Проверка: «{display_name(fn)}» — не работает{suffix}")
                cancelled = self.cancel_event.is_set()
                if not cancelled and was_running and prev_strategy and self.engine is not None:
                    # Возвращаем обход в рабочее состояние, если он был запущен до проверки.
                    try:
                        self.engine.start(prev_strategy, discord, exclusions, boost)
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
            kill_official = self._consume_kill_flag()
            self.cfg["discord_enabled"] = bool(self.var_discord.get())
            save_config(self.cfg)
            discord = bool(self.cfg["discord_enabled"])
            exclusions = list(self.cfg.get("exclusions") or [])
            boost = list(self.cfg.get("boost_domains") or [])
            self.cancel_event.clear()
            self._set_busy("auto", "Подбор стратегии…", "Проверяю доступность интернета", self.BLUE)

            def work():
                self._stop_for_tests(kill_official)
                if self.cancel_event.is_set():
                    return None
                self.post_log("Автоподбор: проверяю базовый интернет…")
                if not base_internet_ok(4.0):
                    raise EngineError(
                        "Базовый интернет недоступен (ya.ru не отвечает).\n"
                        "Проверьте подключение к сети и повторите."
                    )
                order = candidate_order(self.cfg, self.names)
                total = len(order)
                for idx, fn in enumerate(order, 1):
                    if self.cancel_event.is_set():
                        return None
                    self.post_call(
                        lambda i=idx, name=fn, t=total: self.var_sub.set(
                            f"Проверка {i}/{t}: {display_name(name)}"
                        )
                    )
                    ok, ms, err = self._test_one_strategy(fn, discord, exclusions, boost)
                    if ok is None:
                        return None
                    self.post_call(lambda name=fn, res=ok, t=ms: self._apply_test_result(name, res, t))
                    if ok:
                        self.post_log(
                            f"Автоподбор: YouTube работает на «{display_name(fn)}» (проверено {idx}/{total})."
                        )
                        return fn
                    suffix = f" ({err})" if err else ""
                    self.post_log(f"Автоподбор: «{display_name(fn)}» не подошла{suffix}.")
                if self.cancel_event.is_set():
                    return None
                raise EngineError(
                    "Не удалось подобрать стратегию: YouTube не открылся ни с одной из "
                    f"{total} стратегий.\nПроверьте интернет или попробуйте позже."
                )

            self.submit(work, self._on_auto_done, self._on_auto_error)

        def _on_auto_done(self, result) -> None:
            self.busy = False
            self.task = None
            if result is None:
                self._refresh_idle()
                self.var_sub.set("Подбор отменён")
                self._append_log("Автоподбор отменён.")
                return
            self.cfg["strategy"] = result
            self.cfg["last_good"] = result
            save_config(self.cfg)
            self._append_log("Автоподбор выбрал стратегию: " + display_name(result))
            self._refresh_strategy_tree()
            # Запускаем найденную стратегию (официальный менеджер уже закрыт).
            self._begin_start(kill_official=False)

        def _on_auto_error(self, exc: Exception) -> None:
            self._clear_busy()
            msg = str(exc) or exc.__class__.__name__
            self._append_log("ОШИБКА автоподбора: " + msg.replace("\n", " "))
            self.var_status.set("Ошибка")
            self.var_sub.set("Подбор не удался")
            self._set_dot(self.RED)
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
                    self._refresh_idle()
                    try:
                        self.tk.bell()
                    except Exception:
                        pass
                elif running != self.last_running:
                    self._refresh_idle()
            self.tk.after(1000, self._tick)

        # ---------------- закрытие ----------------

        def on_close(self) -> None:
            if self.busy:
                if not getattr(self, "_close_wait_logged", False):
                    self._close_wait_logged = True
                    self._append_log("Дожидаюсь завершения операции…")
                if self.task in self.TEST_TASKS:
                    self.cancel_event.set()
                self.tk.after(150, self.on_close)
                return
            if self.engine is not None and self.engine.is_running():
                if not messagebox.askyesno(APP_NAME, "Остановить обход и закрыть Zapret Lite?", parent=self.tk):
                    return
                self._append_log("Завершение работы: останавливаю winws2…")
                try:
                    self.engine.stop()
                except Exception:
                    pass
            save_config(self.cfg)
            self.tk.destroy()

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
