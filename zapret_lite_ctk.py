# -*- coding: utf-8 -*-
"""Zapret Lite 1.7.6 - современный минималистичный интерфейс в стиле Windows 11 (CustomTkinter).

Рабочая версия: интерфейс связан с реальным движком zapret 2.0.0 (winws2).
  * безрамочное окно со скруглёнными углами, перетаскивание за шапку;
  * вкладки «Обход», «Домены», «Журнал»;
  * карточка статуса, карточка Discord, список стратегий с фильтром и бейджами;
  * запуск/остановка winws2, автоподбор, переключение двойным кликом, Boost;
  * выбор папки стратегий, трей, автовосстановление при падении winws2;
  * фоновая проверка потока Twitch/YouTube и переподбор стратегии при сбое.

Запуск из исходников (рядом должна лежать папка source/zapret_lite.py):
    pip install customtkinter pillow pystray
    python zapret_lite_ctk.py
"""
from __future__ import annotations

import ctypes
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

try:  # Трей необязателен: без pystray/Pillow интерфейс продолжает работать.
    import pystray
    from PIL import Image, ImageDraw

    TRAY_AVAILABLE = True
except Exception:  # noqa: BLE001
    pystray = None  # type: ignore[assignment]
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    TRAY_AVAILABLE = False


def _load_backend():
    """Подключает рабочий backend Zapret Lite (source/zapret_lite.py)."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates += [base / "source", base]
    else:
        here = Path(__file__).resolve().parent
        candidates += [here / "source", here]
    for folder in candidates:
        if (folder / "zapret_lite.py").is_file():
            sp = str(folder)
            if sp not in sys.path:
                sys.path.insert(0, sp)
            break
    import zapret_lite as backend  # noqa: PLC0415
    return backend


core = _load_backend()


APP_TITLE = "Zapret Lite"
APP_VERSION = "1.7.6"
WINWS_NAME = "winws2"
GITHUB_URL = "https://github.com/nlv-collab/Zapret-Lite"

WINDOW_W = 620
WINDOW_H = 760
CARD_RADIUS = 12

# Фоновая проверка потока: пока обход работает, раз в минуту проверяем YouTube и
# настоящий видеопоток Twitch. Два сбоя подряд — переподбор другой стратегии.
STREAM_WATCH_FIRST_DELAY = 20.0
STREAM_WATCH_INTERVAL = 60.0
STREAM_WATCH_RETRY = 30.0
STREAM_WATCH_FAILS_LIMIT = 3
STREAM_RECOVERY_CANDIDATES = 6
STREAM_WATCH_COOLDOWN = 180.0

FONT_UI = "Segoe UI"

INFO_TEXT = (
    "Что обрабатывает Zapret Lite:\n"
    "• YouTube, Twitch, Instagram и билды Deadlock — всегда\n"
    "• Discord — по переключателю\n"
    "• Boost-домены — на вкладке «Домены»\n\n"
    "Версия 1.7.0: интерфейс управляет настоящим winws2."
)

BUILTIN_DEADLOCK = tuple(core.DEADLOCK_DOMAINS)

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0F1115",
        "card": "#181B22",
        "row": "#20242E",
        "row_hover": "#272C38",
        "selected": "#23324D",
        "selected_hover": "#2B3C5B",
        "text": "#F3F5F9",
        "muted": "#8E98AC",
        "faint": "#606B7F",
        "accent": "#4C8DFF",
        "accent_hover": "#3B7AEA",
        "accent_text": "#FFFFFF",
        "accent_soft": "#1E3356",
        "green": "#34D27B",
        "green_bg": "#153826",
        "red": "#FF7474",
        "red_bg": "#3B1D22",
        "red_btn": "#E5484D",
        "red_btn_hover": "#C93C41",
        "grey": "#6B7689",
        "hover": "#232833",
        "danger_hover": "#3A1D22",
        "danger_fg": "#FF8080",
        "seg_bg": "#1A1E27",
        "switch_off": "#3A4252",
        "switch_outline": "#64748B",
        "button2": "#242A35",
        "button2_hover": "#2E3543",
        "scroll": "#3A4354",
        "scroll_hover": "#4C5870",
        "tip_bg": "#EEF2F8",
        "tip_text": "#111827",
        "entry_bg": "#14171E",
    },
    "light": {
        "bg": "#EEF2F7",
        "card": "#FFFFFF",
        "row": "#F1F4F9",
        "row_hover": "#E7EDF6",
        "selected": "#DCE8FF",
        "selected_hover": "#CFE0FF",
        "text": "#111827",
        "muted": "#667085",
        "faint": "#98A2B3",
        "accent": "#2563EB",
        "accent_hover": "#1D4ED8",
        "accent_text": "#FFFFFF",
        "accent_soft": "#E3ECFF",
        "green": "#15803D",
        "green_bg": "#DCFCE7",
        "red": "#B91C1C",
        "red_bg": "#FEE2E2",
        "red_btn": "#DC2626",
        "red_btn_hover": "#B91C1C",
        "grey": "#98A2B3",
        "hover": "#E4EAF3",
        "danger_hover": "#FEE2E2",
        "danger_fg": "#DC2626",
        "seg_bg": "#E4E9F2",
        "switch_off": "#B8C2D0",
        "switch_outline": "#7C8BA1",
        "button2": "#EEF2F7",
        "button2_hover": "#E0E7F1",
        "scroll": "#CBD5E1",
        "scroll_hover": "#94A3B8",
        "tip_bg": "#111827",
        "tip_text": "#F9FAFB",
        "entry_bg": "#F1F4F9",
    },
}


@dataclass
class Strategy:
    """Строка списка стратегий (демо-данные)."""

    name: str
    ok: bool
    ms: int | None
    tested: str
    sid: str = ""
    ping_ms: int | None = None

    def __post_init__(self) -> None:
        if not self.sid:
            self.sid = self.name


# 24 стратегии: 11 рабочих и 13 с ошибкой — как в тестовом примере из ТЗ.
TEST_STRATEGIES: list[Strategy] = [
    Strategy("FAKE TLS AUTO ALT", True, 600, "03:14"),
    Strategy("FAKE TLS AUTO", True, 800, "03:14"),
    Strategy("SIMPLE FAKE", True, 600, "03:14"),
    Strategy("FAKE TLS AUTO ALT3", True, 900, "03:14"),
    Strategy("FAKE TLS AUTO ALT4", True, 700, "03:14"),
    Strategy("ALT5", True, 700, "03:14"),
    Strategy("ALT7", True, 800, "03:14"),
    Strategy("ALT9", True, 900, "03:14"),
    Strategy("ALT12", True, 1000, "03:14"),
    Strategy("ALT13", True, 1100, "03:14"),
    Strategy("ALT14", True, 900, "03:14"),
    Strategy("ALT3", False, None, "03:14"),
    Strategy("ALT4", False, None, "03:14"),
    Strategy("ALT10", False, None, "03:14"),
    Strategy("ALT11", False, None, "03:14"),
    Strategy("ALT2", False, None, "03:14"),
    Strategy("ALT6", False, None, "03:14"),
    Strategy("ALT8", False, None, "03:14"),
    Strategy("EXP", False, None, "03:14"),
    Strategy("SIMPLE FAKE ALT", False, None, "03:14"),
    Strategy("SIMPLE FAKE ALT2", False, None, "03:14"),
    Strategy("FAKE TLS AUTO ALT2", False, None, "03:14"),
    Strategy("general", False, None, "03:14"),
    Strategy("ALT", False, None, "03:14"),
]

HOST_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)


def normalize_domain(raw: str) -> str | None:
    """Принимает ссылку или домен, возвращает нормализованный домен или None."""
    value = (raw or "").strip().strip("\"'<>")
    if not value:
        return None
    if "://" not in value:
        value = "http://" + value
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").strip().rstrip(".").lower()
    except Exception:
        return None
    if not host:
        return None
    try:
        host = host.encode("idna").decode("ascii").lower()
    except Exception:
        return None
    return host if HOST_RE.match(host) else None


def tcp_ping(
    host: str = "www.youtube.com",
    port: int = 443,
    timeout: float = 1.8,
    attempts: int = 3,
) -> int | None:
    """TCP-пинг: лучшее время установки TCP-соединения до host:port, в миллисекундах."""
    try:
        ip = socket.gethostbyname(host)
    except OSError:
        ip = host
    results: list[float] = []
    for _ in range(max(1, attempts)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        t0 = time.perf_counter()
        try:
            sock.connect((ip, port))
            results.append((time.perf_counter() - t0) * 1000.0)
        except OSError:
            pass
        finally:
            try:
                sock.close()
            except OSError:
                pass
    if not results:
        return None
    return max(1, int(round(min(results))))


def probe_stream(timeout: float = 4.5, include_deadlock: bool = False) -> bool:
    """Проверка потока YouTube/Twitch с одной повторной попыткой при медленном сбое.

    Если проверка упала быстро — стратегия действительно не работает.
    Если запрос «висел» (таймаут) — это часто кратковременный сбой сети или
    медленный edge-сервер Twitch, поэтому даём второй шанс через секунду.
    """
    t0 = time.monotonic()
    try:
        if core.youtube_ok(timeout, include_deadlock=include_deadlock):
            return True
    except Exception:  # noqa: BLE001
        pass
    if time.monotonic() - t0 < 2.5:
        return False
    time.sleep(1.0)
    try:
        return bool(core.youtube_ok(timeout, include_deadlock=include_deadlock))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- автозапуск

AUTOSTART_TASK = "Zapret Lite"


def _autostart_target() -> tuple[Path, list[str]]:
    """Путь к программе и аргументы для запуска при входе в Windows."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve(), ["--autostart"]
    exe = Path(sys.executable).resolve()
    pyw = exe.with_name("pythonw.exe")
    if pyw.is_file():
        exe = pyw
    return exe, [str(Path(__file__).resolve()), "--autostart"]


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
            ok = res.returncode == 0 and autostart_enabled()
        else:
            res = _schtasks("/Delete", "/TN", AUTOSTART_TASK, "/F")
            ok = not autostart_enabled()
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
    if ok:
        return True, ""
    detail = _decode_console(res.stderr or res.stdout).strip()
    return False, detail or f"код {res.returncode}"


class Tooltip:
    """Лёгкая всплывающая подсказка для любого CTk-виджета."""

    def __init__(self, app: "ZapretApp", widget: tk.Misc, text, delay: int = 350) -> None:
        self.app = app
        self.widget = widget
        self.text = text
        self.delay = delay
        self._after: str | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _cancel(self) -> None:
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except Exception:
                pass
            self._after = None

    def _schedule(self, _event=None) -> None:
        self._cancel()
        try:
            self._after = self.widget.after(self.delay, self._show)
        except Exception:
            self._after = None

    def _show(self) -> None:
        self._after = None
        try:
            if not self.widget.winfo_exists() or not self.widget.winfo_ismapped():
                return
            text = self.text() if callable(self.text) else str(self.text)
        except Exception:
            return
        if text:
            self.app.show_tooltip(self.widget, text)

    def _hide(self, _event=None) -> None:
        self._cancel()
        self.app.hide_tooltip()



def _mix(c1: str, c2: str, t: float) -> str:
    """Линейно смешивает два HEX-цвета (t от 0 до 1)."""
    t = max(0.0, min(1.0, t))
    a = tuple(int(c1[i:i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(c2[i:i + 2], 16) for i in (1, 3, 5))
    r, g, bl = (round(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return f"#{r:02X}{g:02X}{bl:02X}"


class ToggleSwitch(tk.Canvas):
    """Свитч в стиле Windows 11: трек-пилюля, белый ползунок с обводкой, плавная анимация."""

    def __init__(self, master, app, width=46, height=26, value=False, command=None):
        self._app = app
        self._sw = int(width)
        self._sh = int(height)
        self._value = bool(value)
        self._command = command
        self._t = 1.0 if self._value else 0.0
        self._anim_job = None
        self._anim_from = self._t
        self._anim_to = self._t
        self._anim_start = 0.0
        super().__init__(
            master,
            width=self._sw,
            height=self._sh,
            bg=app.pal["card"],
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.bind("<Button-1>", self._on_click)
        self.bind("<Destroy>", self._on_destroy)
        self._draw()

    # --- API, совместимый с CTkSwitch (get/select/deselect) ---
    def get(self) -> bool:
        return self._value

    def set(self, value: bool, animate: bool = False) -> None:
        value = bool(value)
        target = 1.0 if value else 0.0
        self._value = value
        if animate and self.winfo_exists():
            self._animate_to(target)
        else:
            self._cancel_anim()
            self._t = target
            self._draw()

    def select(self, animate: bool = False) -> None:
        self.set(True, animate)

    def deselect(self, animate: bool = False) -> None:
        self.set(False, animate)

    def toggle(self) -> None:
        self._on_click()

    # --- анимация ---
    def _cancel_anim(self) -> None:
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None

    def _animate_to(self, target: float) -> None:
        self._cancel_anim()
        self._anim_from = self._t
        self._anim_to = target
        self._anim_start = time.monotonic()
        self._anim_job = self.after(12, self._anim_tick)

    def _anim_tick(self) -> None:
        self._anim_job = None
        if not self.winfo_exists():
            return
        k = min(1.0, (time.monotonic() - self._anim_start) / 0.16)
        ease = 1.0 - (1.0 - k) ** 3
        self._t = self._anim_from + (self._anim_to - self._anim_from) * ease
        self._draw()
        if k < 1.0:
            self._anim_job = self.after(12, self._anim_tick)

    def _on_destroy(self, _event=None) -> None:
        self._cancel_anim()

    def _on_click(self, _event=None) -> None:
        self._value = not self._value
        self._animate_to(1.0 if self._value else 0.0)
        if callable(self._command):
            self._command()

    # --- отрисовка ---
    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        p = self._app.pal
        w, h = self._sw, self._sh
        self.delete("all")
        color = _mix(p["switch_off"], p["accent"], self._t)
        r = h / 2
        # трек: две полуокружности + прямоугольник между ними
        self.create_oval(0, 0, h, h, fill=color, outline="", tags="track")
        self.create_oval(w - h, 0, w, h, fill=color, outline="", tags="track")
        self.create_rectangle(r, 0, w - r, h, fill=color, outline="", tags="track")
        # ползунок с тонкой обводкой, чтобы он читался на белой карточке
        d = h - 4
        x = 2 + self._t * (w - h)
        self.create_oval(
            x, 2, x + d, 2 + d,
            fill="#FFFFFF", outline=p.get("switch_outline", p["muted"]), width=1.2,
            tags="knob",
        )


class ZapretApp(ctk.CTk):
    """Демонстрационное окно Zapret Lite в стиле Windows 11."""

    def __init__(self) -> None:
        self.cfg = core.load_config()
        theme = self.cfg.get("theme", "dark")
        if theme not in THEMES:
            theme = "dark"
        ctk.set_appearance_mode(theme)
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=THEMES[theme]["bg"])
        self.title(APP_TITLE)
        self.geometry(f"{WINDOW_W}x{WINDOW_H}")
        self.minsize(WINDOW_W, WINDOW_H)
        self.maxsize(WINDOW_W, WINDOW_H)
        self.overrideredirect(True)
        self._center_window()

        self.theme = theme
        self.pal = THEMES[self.theme]
        self._font_refs: list[ctk.CTkFont] = []
        self._fonts = self._make_fonts()

        self._tip_window: ctk.CTkToplevel | None = None
        self._tip_holder: ctk.CTkFrame | None = None
        self._tip_label: ctk.CTkLabel | None = None
        self._tooltip_owner: tk.Misc | None = None
        self._popup: ctk.CTkToplevel | None = None
        self._popup_buttons: list[ctk.CTkButton] = []
        self._drag_dx = 0
        self._drag_dy = 0
        self._minimized = False
        self._quitting = False
        self._pending_quit = False
        self._hidden_in_tray = False
        self._autostart_mode = "--autostart" in sys.argv
        self.autostart_on = False
        self.tray_icon = None
        self._tray_hint_shown = False
        self._tray_queue: queue.Queue[str] = queue.Queue()
        self._events: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._recovery_times: list[float] = []
        self._last_running = False
        self.auto_after: str | None = None
        self.auto_busy = False
        self.busy = False
        self.busy_name: str | None = None
        self.busy_status = ""
        self.busy_sub = ""
        self.crashed = False
        self._auto_recovery = False
        self._tick_job = None
        self._stream_failures = 0
        self._stream_probe_inflight = False
        self._stream_next_check = 0.0
        self._stream_epoch = 0
        self._stream_start_delay = STREAM_WATCH_FIRST_DELAY

        self._load_state()
        self._build_ui()
        self._init_tray()
        if self._autostart_mode and TRAY_AVAILABLE and self.tray_icon is not None:
            self._hidden_in_tray = True
            self.withdraw()
            self._log("Автозапуск: окно скрыто в трей.")
            self.after(900, self._autostart_run)
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.bind("<Escape>", lambda _e: self._close_popup(), add="+")
        self.bind_all("<Button-1>", self._global_click, add="+")
        self.after(80, self._apply_window_shape)
        self.after(150, self._poll_tray_queue)
        self.after(500, self._tick)
        self.after(400, self._startup_checks)
    # ------------------------------------------------------------------ данные

    def _load_state(self) -> None:
        """Загружает реальные настройки, стратегии и статусы из backend."""
        try:
            if autostart_enabled() and not autostart_is_current():
                set_autostart(True)
        except Exception:
            pass
        self.autostart_on = autostart_enabled()
        root = self.cfg.get("root") or ""
        self.root_path: Path | None = Path(root) if root and core.is_zapret_root(Path(root)) else None
        tdir = self.cfg.get("strategies_dir") or ""
        self.templates_dir: Path | None = Path(tdir) if tdir and core.is_strategies_dir(Path(tdir)) else None
        self.names = self._strategy_names_for(self.templates_dir, self.root_path)
        if not self.names:
            self.templates_dir = None
            self.names = self._strategy_names_for(None, self.root_path)
        self.cfg["strategies_dir"] = str(self.templates_dir) if self.templates_dir else ""
        self.strategies: list[Strategy] = self._build_strategy_list(self.names, self.cfg.get("strategy_status") or {})
        if self.cfg.get("strategy") not in self.names:
            self.cfg["strategy"] = self.names[0]
        if self.cfg.get("last_good") not in self.names:
            self.cfg["last_good"] = self.cfg["strategy"]
        self.selected_id = self.cfg["strategy"]
        self.running = False
        self.discord_on = bool(self.cfg.get("discord_enabled", False))
        self.only_working = False
        self.active_tab = "Обход"
        self.boost_domains: list[str] = list(self.cfg.get("boost_domains") or [])
        self.logs: list[str] = []
        self._last_running = False
        self.crashed = False
        self.busy = False
        self.busy_name = None
        self.auto_busy = False
        self._make_engine()
        self._log(f"Zapret Lite {APP_VERSION} запущен.")
        self._log(f"Папка стратегий: {self.templates_dir or 'встроенные'} ({len(self.names)} шт.).")
        if self.root_path is not None:
            self._log(f"Папка zapret: {self.root_path}")
        else:
            self._log("Папка zapret не найдена — выберите её кнопкой с папкой или нажмите «Автоподбор» после выбора.")
    def _make_fonts(self) -> dict[str, ctk.CTkFont]:
        specs = {
            "title": (18, "bold"),
            "info": (17, "bold"),
            "icon": (17, "normal"),
            "folder": (15, "normal"),
            "status": (20, "bold"),
            "dot": (15, "normal"),
            "h2": (14, "bold"),
            "body": (13, "normal"),
            "body_bold": (13, "bold"),
            "small": (12, "normal"),
            "small_bold": (12, "bold"),
            "tiny": (11, "normal"),
            "badge": (12, "bold"),
            "row": (13, "normal"),
            "row_bold": (13, "bold"),
            "button": (13, "bold"),
            "mono": (12, "normal"),
        }
        fonts: dict[str, ctk.CTkFont] = {}
        for key, (size, weight) in specs.items():
            family = "Consolas" if key == "mono" else FONT_UI
            f = ctk.CTkFont(family=family, size=size, weight=weight)
            self._font_refs.append(f)
            fonts[key] = f
        return fonts

    def strategy(self, sid: str | None = None) -> Strategy:
        sid = sid or self.selected_id
        for s in self.strategies:
            if s.sid == sid:
                return s
        return self.strategies[0]

    # -------------------------------------------------------------- окно и DWM

    def _center_window(self) -> None:
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(0, (sw - WINDOW_W) // 2)
        y = max(0, (sh - WINDOW_H) // 3)
        self.geometry(f"{WINDOW_W}x{WINDOW_H}+{x}+{y}")

    def _hwnd(self) -> int:
        if sys.platform != "win32":
            return 0
        try:
            child = self.winfo_id()
            parent = ctypes.windll.user32.GetParent(child)
            return int(parent or child)
        except Exception:
            return 0

    def _apply_window_shape(self) -> None:
        """Скруглённые углы и тёмная системная рамка (Windows 11); на других ОС — no-op."""
        if sys.platform != "win32":
            return
        try:
            hwnd = self._hwnd()
            if not hwnd:
                return
            try:
                pref = ctypes.c_int(2)  # DWMWCP_ROUND
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref)
                )
                dark = ctypes.c_int(1 if self.theme == "dark" else 0)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark)
                )
            except Exception:
                pass
            # Регион со скруглёнными углами — работает и без DWM-скругления.
            class _RECT(ctypes.Structure):
                _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                            ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

            rect = _RECT()
            if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                w = max(1, rect.right - rect.left)
                h = max(1, rect.bottom - rect.top)
                try:
                    dpi = ctypes.windll.user32.GetDpiForWindow(hwnd) or 96
                except Exception:
                    dpi = 96
                r = int(round(16 * dpi / 96.0))
                rgn = ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, r * 2, r * 2)
                if rgn:
                    ctypes.windll.user32.SetWindowRgn(hwnd, rgn, True)
        except Exception:
            pass

    # ------------------------------------------------------------------- drag

    def _bind_drag(self, widget: tk.Misc) -> None:
        widget.bind("<ButtonPress-1>", self._drag_start, add="+")
        widget.bind("<B1-Motion>", self._drag_move, add="+")

    def _drag_start(self, event) -> None:
        self._close_popup()
        self._drag_dx = event.x_root - self.winfo_x()
        self._drag_dy = event.y_root - self.winfo_y()

    def _drag_move(self, event) -> None:
        x = event.x_root - self._drag_dx
        y = event.y_root - self._drag_dy
        self.geometry(f"+{x}+{y}")

    # --------------------------------------------------------------- tooltips

    def _ensure_tip_window(self) -> None:
        if self._tip_window is not None and self._tip_window.winfo_exists():
            return
        tip = ctk.CTkToplevel(self)
        tip.withdraw()
        tip.overrideredirect(True)
        try:
            tip.attributes("-topmost", True)
            tip.attributes("-alpha", 0.98)
        except Exception:
            pass
        self._tip_window = tip
        self._tip_holder = None
        self._tip_label = None

    def show_tooltip(self, widget: tk.Misc, text: str) -> None:
        self._ensure_tip_window()
        assert self._tip_window is not None
        p = self.pal
        if self._tip_holder is None or not self._tip_holder.winfo_exists():
            self._tip_holder = ctk.CTkFrame(
                self._tip_window, corner_radius=8, fg_color=p["tip_bg"], border_width=0
            )
            self._tip_holder.pack()
            self._tip_label = ctk.CTkLabel(
                self._tip_holder,
                text="",
                fg_color="transparent",
                text_color=p["tip_text"],
                font=self._fonts["small"],
                justify="left",
                anchor="w",
                wraplength=300,
            )
            self._tip_label.pack(padx=10, pady=7)
        self._tip_window.configure(fg_color=p["tip_bg"])
        self._tip_holder.configure(fg_color=p["tip_bg"])
        assert self._tip_label is not None
        self._tip_label.configure(text=text, text_color=p["tip_text"])
        self._tip_window.update_idletasks()
        width = max(self._tip_holder.winfo_reqwidth(), self._tip_label.winfo_reqwidth())
        height = max(self._tip_holder.winfo_reqheight(), self._tip_label.winfo_reqheight())
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = widget.winfo_rootx() + widget.winfo_width() // 2 - width // 2
        x = max(8, min(x, sw - width - 8))
        y = widget.winfo_rooty() + widget.winfo_height() + 8
        if y + height > sh - 8:
            y = max(8, widget.winfo_rooty() - height - 8)
        self._tooltip_owner = widget
        self._tip_window.geometry(f"+{x}+{y}")
        self._tip_window.deiconify()
        self._tip_window.lift()

    def hide_tooltip(self) -> None:
        self._tooltip_owner = None
        if self._tip_window is not None:
            try:
                if self._tip_window.winfo_exists():
                    self._tip_window.withdraw()
            except Exception:
                pass

    # ---------------------------------------------------------------- сборка UI

    def _build_ui(self) -> None:
        self.hide_tooltip()
        self._close_popup()
        tip = self._tip_window
        for child in list(self.winfo_children()):
            if tip is not None and child is tip:
                continue
            try:
                child.destroy()
            except Exception:
                pass
        p = self.pal
        self.configure(fg_color=p["bg"])
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._build_header()
        self._build_tabs()

        self.content = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        self.content.grid(row=2, column=0, sticky="nsew", padx=16, pady=(2, 0))
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self.pages: dict[str, ctk.CTkFrame] = {
            "Обход": self._build_main_page(),
            "Домены": self._build_domains_page(),
            "Журнал": self._build_log_page(),
        }
        for name, page in self.pages.items():
            page.grid(row=0, column=0, sticky="nsew")
            if name != self.active_tab:
                page.grid_remove()

        self._build_footer()
        self._refresh_status_ui()
        self._refresh_discord_ui()
        self._refresh_tabs()

    def _build_header(self) -> None:
        p = self.pal
        header = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0, height=46)
        header.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 0))
        header.grid_columnconfigure(0, weight=1)
        self.header = header

        left = ctk.CTkFrame(header, fg_color="transparent", corner_radius=0)
        left.grid(row=0, column=0, sticky="w")
        self.title_label = ctk.CTkLabel(
            left, text=APP_TITLE, font=self._fonts["title"], text_color=p["text"], height=32
        )
        self.title_label.pack(side="left")
        self.title_label.configure(cursor="fleur")
        self._bind_drag(self.title_label)

        self.info_btn = ctk.CTkLabel(
            left, text="ⓘ", font=self._fonts["info"], text_color=p["muted"],
            width=28, height=28, cursor="hand2",
        )
        self.info_btn.pack(side="left", padx=(4, 0))
        self.info_btn.bind("<Enter>", lambda _e: self.info_btn.configure(text_color=p["accent"]), add="+")
        self.info_btn.bind("<Leave>", lambda _e: self.info_btn.configure(text_color=p["muted"]), add="+")
        Tooltip(self, self.info_btn, INFO_TEXT)

        self._bind_drag(left)
        self._bind_drag(header)

        right = ctk.CTkFrame(header, fg_color="transparent", corner_radius=0)
        right.grid(row=0, column=1, sticky="e")
        self._bind_drag(right)

        def icon_button(text: str, command, tooltip: str, danger: bool = False) -> ctk.CTkButton:
            btn = ctk.CTkButton(
                right,
                text=text,
                width=32,
                height=32,
                corner_radius=9,
                border_width=0,
                fg_color="transparent",
                hover_color=p["danger_hover"] if danger else p["hover"],
                text_color=p["danger_fg"] if danger else p["muted"],
                font=self._fonts["icon"],
                command=command,
            )
            btn.pack(side="left", padx=(2, 0))
            Tooltip(self, btn, tooltip)
            return btn

        theme_text = "☀" if self.theme == "dark" else "☾"
        theme_tip = "Светлая тема" if self.theme == "dark" else "Тёмная тема"
        self.header_buttons: dict[str, ctk.CTkButton] = {
            "theme": icon_button(theme_text, self.toggle_theme, theme_tip),
            "minimize": icon_button("-", self.hide_to_tray, "Скрыть в трей"),
            "close": icon_button("✕", self.quit_app, "Закрыть", danger=True),
        }

    def _build_tabs(self) -> None:
        p = self.pal
        row = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0)
        row.grid(row=1, column=0, sticky="ew", padx=16, pady=(10, 10))
        self.tabs_row = row
        self.tab_var = tk.StringVar(master=self, value=self.active_tab)
        self.tabs_frame = ctk.CTkFrame(row, fg_color=p["seg_bg"], corner_radius=11, border_width=0)
        self.tabs_frame.pack(side="left", padx=0, pady=0)
        self.tab_buttons: dict[str, ctk.CTkButton] = {}
        for name in ("Обход", "Домены", "Журнал"):
            btn = ctk.CTkButton(
                self.tabs_frame,
                text=name,
                width=92,
                height=32,
                corner_radius=9,
                border_width=0,
                fg_color="transparent",
                hover_color=p["seg_bg"],
                text_color=p["muted"],
                font=self._fonts["small_bold"],
                command=lambda n=name: self._on_tab(n),
            )
            btn.pack(side="left", padx=3, pady=3)
            self.tab_buttons[name] = btn

    def _refresh_tabs(self) -> None:
        p = self.pal
        for name, btn in self.tab_buttons.items():
            active = name == self.active_tab
            btn.configure(
                fg_color=p["accent"] if active else "transparent",
                hover_color=p["accent_hover"] if active else p["row_hover"],
                text_color=p["accent_text"] if active else p["muted"],
            )
        try:
            self.tab_var.set(self.active_tab)
        except Exception:
            pass

    def _on_tab(self, name: str) -> None:
        if name not in self.pages or name == self.active_tab:
            self._refresh_tabs()
            return
        self._close_popup()
        self.active_tab = name
        for nm, page in self.pages.items():
            if nm == name:
                page.grid()
            else:
                page.grid_remove()
        self._refresh_tabs()
        if name == "Журнал":
            self._refresh_log_text()

    # -------------------------------------------------------------- страница «Обход»

    def _build_main_page(self) -> ctk.CTkFrame:
        p = self.pal
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        # 1. Карточка статуса
        status_card = ctk.CTkFrame(page, corner_radius=CARD_RADIUS, fg_color=p["card"], border_width=0)
        status_card.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        status_card.grid_columnconfigure(0, weight=1)
        self.status_card = status_card

        left = ctk.CTkFrame(status_card, fg_color="transparent", corner_radius=0)
        left.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=(12, 12))
        status_line = ctk.CTkFrame(left, fg_color="transparent", corner_radius=0)
        status_line.pack(anchor="w")
        self.dot_label = ctk.CTkLabel(
            status_line, text="●", font=self._fonts["dot"], text_color=p["grey"], width=20
        )
        self.dot_label.pack(side="left")
        self.status_label = ctk.CTkLabel(
            status_line, text="Остановлено", font=self._fonts["status"], text_color=p["text"], height=30
        )
        self.status_label.pack(side="left", padx=(6, 0))
        self.strategy_label = ctk.CTkLabel(
            left, text=self.strategy().name, font=self._fonts["body"], text_color=p["muted"], anchor="w"
        )
        self.strategy_label.pack(anchor="w", padx=(26, 0), pady=(2, 0))

        right = ctk.CTkFrame(status_card, fg_color="transparent", corner_radius=0)
        right.grid(row=0, column=1, sticky="e", padx=(8, 16), pady=(12, 12))
        self.main_btn = ctk.CTkButton(
            right,
            text="▶ Запустить",
            width=160,
            height=38,
            corner_radius=10,
            border_width=0,
            fg_color=p["accent"],
            hover_color=p["accent_hover"],
            text_color=p["accent_text"],
            font=self._fonts["button"],
            command=self._on_main_click,
        )
        self.main_btn.pack(anchor="e")
        self.auto_btn = ctk.CTkButton(
            right,
            text="⚡ Автоподбор",
            width=160,
            height=30,
            corner_radius=9,
            border_width=0,
            fg_color="transparent",
            hover_color=p["hover"],
            text_color=p["muted"],
            font=self._fonts["small_bold"],
            command=self._on_auto_click,
        )
        self.auto_btn.pack(anchor="e", pady=(6, 0))

        # 2. Карточка Discord
        dcard = ctk.CTkFrame(page, corner_radius=CARD_RADIUS, fg_color=p["card"], border_width=0)
        dcard.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        dcard.grid_columnconfigure(0, weight=1)
        self.discord_card = dcard
        dleft = ctk.CTkFrame(dcard, fg_color="transparent", corner_radius=0)
        dleft.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=(12, 12))
        self.discord_title = ctk.CTkLabel(
            dleft, text="Обрабатывать трафик Discord", font=self._fonts["h2"],
            text_color=p["text"], anchor="w",
        )
        self.discord_title.pack(anchor="w")
        self.discord_sub = ctk.CTkLabel(
            dleft, text="", font=self._fonts["small"], text_color=p["muted"], anchor="w"
        )
        self.discord_sub.pack(anchor="w", pady=(2, 0))
        self.discord_switch = ToggleSwitch(
            dcard, self, width=46, height=26, value=self.discord_on,
            command=self._on_discord_switch,
        )
        self.discord_switch.grid(row=0, column=1, sticky="e", padx=(8, 16), pady=(12, 12))

        # 3. Карточка автозапуска
        acard = ctk.CTkFrame(page, corner_radius=CARD_RADIUS, fg_color=p["card"], border_width=0)
        acard.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        acard.grid_columnconfigure(0, weight=1)
        self.autostart_card = acard
        aleft = ctk.CTkFrame(acard, fg_color="transparent", corner_radius=0)
        aleft.grid(row=0, column=0, sticky="w", padx=(16, 8), pady=(8, 8))
        ctk.CTkLabel(
            aleft, text="Автозапуск с Windows", font=self._fonts["body_bold"],
            text_color=p["text"], anchor="w",
        ).pack(anchor="w")
        ctk.CTkLabel(
            aleft, text="При входе в систему — сразу в трее и с автоподбором",
            font=self._fonts["tiny"], text_color=p["muted"], anchor="w",
        ).pack(anchor="w", pady=(1, 0))
        self.autostart_switch = ToggleSwitch(
            acard, self, width=38, height=22, value=bool(getattr(self, "autostart_on", False)),
            command=self._on_autostart_switch,
        )
        self.autostart_switch.grid(row=0, column=1, sticky="e", padx=(8, 16), pady=(8, 8))
        Tooltip(self, self.autostart_switch, "Запускать Zapret Lite при входе в Windows (в трее, с автоподбором)")

        # 4. Блок стратегий
        scard = ctk.CTkFrame(page, corner_radius=CARD_RADIUS, fg_color=p["card"], border_width=0)
        scard.grid(row=3, column=0, sticky="nsew")
        scard.grid_columnconfigure(0, weight=1)
        scard.grid_rowconfigure(1, weight=1)
        self.strategies_card = scard

        shead = ctk.CTkFrame(scard, fg_color="transparent", corner_radius=0)
        shead.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 8))
        shead.grid_columnconfigure(0, weight=1)
        self.strat_title = ctk.CTkLabel(
            shead, text="", font=self._fonts["h2"], text_color=p["text"], anchor="w"
        )
        self.strat_title.grid(row=0, column=0, sticky="w")

        tools = ctk.CTkFrame(shead, fg_color="transparent", corner_radius=0)
        tools.grid(row=0, column=1, sticky="e")
        self.filter_label = ctk.CTkLabel(
            tools, text="Только рабочие", font=self._fonts["small"], text_color=p["muted"]
        )
        self.filter_label.pack(side="left", padx=(0, 6))
        self.filter_switch = ToggleSwitch(
            tools, self, width=38, height=22, value=self.only_working,
            command=self._on_filter_switch,
        )
        self.filter_switch.pack(side="left")
        self.folder_btn = ctk.CTkButton(
            tools,
            text="📁",
            width=34,
            height=32,
            corner_radius=9,
            border_width=0,
            fg_color=p["button2"],
            hover_color=p["button2_hover"],
            text_color=p["text"],
            font=self._fonts["folder"],
            command=self._open_folder_menu,
        )
        self.folder_btn.pack(side="left", padx=(8, 0))
        Tooltip(self, self.folder_btn, "Папка стратегий: выбрать, найти или встроенные")

        self.strat_scroll = ctk.CTkScrollableFrame(
            scard,
            fg_color=p["card"],
            corner_radius=0,
            border_width=0,
            scrollbar_fg_color=p["card"],
            scrollbar_button_color=p["scroll"],
            scrollbar_button_hover_color=p["scroll_hover"],
        )
        self.strat_scroll.grid(row=1, column=0, sticky="nsew", padx=(10, 6), pady=(0, 10))
        self.strat_scroll.grid_columnconfigure(0, weight=1)
        self.row_widgets: dict[str, ctk.CTkFrame] = {}
        self._refresh_strategies()
        return page

    def _refresh_strategies(self) -> None:
        if not hasattr(self, "strat_scroll") or not self.strat_scroll.winfo_exists():
            return
        p = self.pal
        for child in list(self.strat_scroll.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass
        self.row_widgets = {}
        working_count = sum(1 for s in self.strategies if s.ok)
        self.strat_title.configure(text=f"Стратегии ({working_count} рабочих)")
        ordered = sorted(
            self.strategies,
            key=lambda s: (0 if s.sid == self.selected_id else 1, 0 if s.ok else 1),
        )
        rows = [s for s in ordered if (not self.only_working or s.ok)]
        if not rows:
            ctk.CTkLabel(
                self.strat_scroll,
                text="Пока нет проверенных рабочих стратегий — нажмите «⚡ Автоподбор».",
                font=self._fonts["small"], text_color=p["muted"], anchor="w",
            ).pack(anchor="w", padx=10, pady=12)
        for s in rows:
            self._make_strategy_row(s)
    def _make_strategy_row(self, s: Strategy) -> None:
        p = self.pal
        selected = s.sid == self.selected_id
        bg = p["selected"] if selected else p["row"]
        fg = p["text"]
        row = ctk.CTkFrame(self.strat_scroll, corner_radius=8, fg_color=bg, border_width=0, height=38)
        row.pack(fill="x", padx=(3, 2), pady=3)
        row.grid_columnconfigure(1, weight=1)
        self.row_widgets[s.sid] = row

        marker = ctk.CTkLabel(
            row,
            text="▸" if selected else " ",
            width=16,
            font=self._fonts["small_bold"],
            text_color=p["accent"] if selected else p["muted"],
        )
        marker.grid(row=0, column=0, sticky="w", padx=(10, 2), pady=5)
        name = ctk.CTkLabel(
            row,
            text=s.name,
            font=self._fonts["row_bold"] if selected else self._fonts["row"],
            text_color=fg,
            anchor="w",
            height=28,
        )
        name.grid(row=0, column=1, sticky="w", padx=(0, 8), pady=3)

        running_here = bool(self.running and self.cfg.get("strategy") == s.sid)
        if running_here:
            name.configure(text=f"{s.name}  ·  запущена")
        if s.ok:
            if s.ping_ms is not None:
                badge_text = f"{s.ping_ms} мс"
                tip_text = (
                    f"Проверена: {s.tested or '—'} · TCP-пинг: {s.ping_ms} мс "
                    f"· проверка: {(s.ms or 0) / 1000:.1f} с"
                )
            else:
                badge_text = f"{(s.ms or 0) / 1000:.1f} с"
                tip_text = (
                    f"Проверена: {s.tested or '—'} · {(s.ms or 0) / 1000:.1f} с "
                    "(пинг появится после нового автоподбора)"
                )
            badge_fg, badge_color = p["green_bg"], p["green"]
        elif s.tested:
            badge_text = "Ошибка"
            badge_fg, badge_color = p["red_bg"], p["red"]
            tip_text = f"Проверена: {s.tested} · не работает"
        else:
            badge_text = "—"
            badge_fg, badge_color = p["button2"], p["muted"]
            tip_text = "Ещё не проверялась · нажмите «⚡ Автоподбор»"
        try:
            bw = max(54, int(self._fonts["badge"].measure(badge_text)) + 24)
        except Exception:
            bw = 66
        badge = ctk.CTkLabel(
            row,
            text=badge_text,
            width=bw,
            height=24,
            corner_radius=12,
            fg_color=badge_fg,
            text_color=badge_color,
            font=self._fonts["badge"],
        )
        badge.grid(row=0, column=2, sticky="e", padx=(0, 10), pady=6)
        Tooltip(self, badge, tip_text)

        for w in (row, marker, name, badge):
            try:
                w.configure(cursor="hand2")
            except Exception:
                pass
            w.bind("<Button-1>", lambda _e, sid=s.sid: self._select_strategy(sid), add="+")
            w.bind("<Double-Button-1>", lambda _e, sid=s.sid: self._launch_strategy(sid), add="+")
    def _select_strategy(self, sid: str) -> None:
        if self.busy or sid == self.selected_id:
            return
        if not any(s.sid == sid for s in self.strategies):
            return
        self.hide_tooltip()
        self.selected_id = sid
        if not self.running:
            self.cfg["strategy"] = sid
            self._save_cfg()
            self._log(f"Выбрана стратегия: {self.strategy().name}.")
        self._refresh_strategies()
        self._refresh_status_ui()
    def _launch_strategy(self, sid: str) -> None:
        if self.busy:
            return
        if not any(s.sid == sid for s in self.strategies):
            return
        self.hide_tooltip()
        if self.engine is None or self.root_path is None:
            msg = "Папка zapret не найдена. Выберите её кнопкой с папкой (📁)."
            self._log(msg)
            self._show_warning(msg)
            return
        self.selected_id = sid
        self.cfg["strategy"] = sid
        self._save_cfg()
        if self.running:
            self._log(f"Переключение на стратегию: {self.strategy().name}.")
            self._refresh_strategies()
            self._refresh_status_ui()
            self._begin_restart(sid)
        else:
            self._refresh_strategies()
            self._refresh_status_ui()
            self._begin_start()
    def _on_main_click(self) -> None:
        """Главная кнопка: «⚡ Автоподбор» (проверить и выбрать) / «■ Остановить» / «Отмена»."""
        if self.busy:
            if self.busy_name == "auto":
                self._on_auto_click()  # отмена автоподбора
            return
        self.hide_tooltip()
        if self._engine_running():
            self._begin_stop()
        else:
            self._on_auto_click()
    def _on_auto_click(self) -> None:
        self.hide_tooltip()
        if self.busy:
            if self.busy_name == "auto":
                if not self._cancel.is_set():
                    self._cancel.set()
                    self._log("Отмена автовосстановления…" if self._auto_recovery else "Отмена автоподбора…")
                    self._refresh_status_ui()
            return
        if self.engine is None or self.root_path is None:
            msg = "Папка zapret не найдена. Выберите её кнопкой с папкой (📁)."
            self._log(msg)
            self._show_warning(msg)
            return
        if not self._official_prompt():
            return
        self.cfg["discord_enabled"] = self.discord_on
        self._save_cfg()
        self._start_auto_select(recovery=False)
    def _finish_auto(self) -> None:
        # Демо-таймер из версии 1.6.0 больше не используется.
        self.auto_after = None
    def _refresh_status_ui(self) -> None:
        if not hasattr(self, "main_btn") or not self.main_btn.winfo_exists():
            return
        p = self.pal
        if hasattr(self, "engine"):
            self.running = self._engine_running()
        try:
            self.strategy_label.configure(text=self._display_strategy_name())
        except Exception:
            pass
        if hasattr(self, "discord_switch"):
            try:
                if bool(self.discord_switch.get()) != bool(self.discord_on):
                    self.discord_switch.set(self.discord_on, animate=False)
            except Exception:
                pass
        if hasattr(self, "folder_btn"):
            try:
                self.folder_btn.configure(
                    state="disabled" if self.busy else "normal",
                    fg_color=p["button2"], hover_color=p["button2_hover"], text_color=p["text"],
                )
            except Exception:
                pass

        def show_auto_button(visible: bool) -> None:
            try:
                if visible:
                    self.auto_btn.pack(anchor="e", pady=(6, 0))
                else:
                    self.auto_btn.pack_forget()
            except Exception:
                pass

        if self.busy and self.busy_name == "auto":
            self.dot_label.configure(text_color=p["accent"])
            self.status_label.configure(text=self.busy_status or "Подбор стратегии…", text_color=p["text"])
            cancelling = self._cancel.is_set()
            self.main_btn.configure(
                text="Отмена…" if cancelling else "Отмена",
                state="disabled" if cancelling else "normal",
                fg_color=p["accent"], hover_color=p["accent_hover"],
                text_color=p["accent_text"], text_color_disabled=p["faint"],
            )
            show_auto_button(False)
        elif self.busy:
            self.dot_label.configure(text_color=p["accent"])
            self.status_label.configure(text=self.busy_status or "Подождите…", text_color=p["text"])
            if self.running:
                self.main_btn.configure(
                    state="disabled", text="■ Остановить", fg_color=p["red_btn"],
                    hover_color=p["red_btn_hover"], text_color="#FFFFFF",
                    text_color_disabled=p["faint"],
                )
            else:
                self.main_btn.configure(
                    state="disabled", text="⚡ Автоподбор", fg_color=p["accent"],
                    hover_color=p["accent_hover"], text_color=p["accent_text"],
                    text_color_disabled=p["faint"],
                )
            show_auto_button(False)
        elif self.crashed and not self.running:
            self.dot_label.configure(text_color=p["red"])
            self.status_label.configure(text="Обход остановился", text_color=p["text"])
            self.main_btn.configure(
                state="normal", text="⚡ Автоподбор", fg_color=p["accent"],
                hover_color=p["accent_hover"], text_color=p["accent_text"],
            )
            show_auto_button(False)
        elif self.running:
            self.dot_label.configure(text_color=p["green"])
            self.status_label.configure(text="Работает", text_color=p["text"])
            self.main_btn.configure(
                state="normal", text="■ Остановить", fg_color=p["red_btn"],
                hover_color=p["red_btn_hover"], text_color="#FFFFFF",
            )
            self.auto_btn.configure(
                text="⚡ Автоподбор", state="normal", fg_color="transparent",
                hover_color=p["hover"], text_color=p["muted"],
            )
            show_auto_button(True)
        else:
            self.dot_label.configure(text_color=p["grey"])
            self.status_label.configure(text="Остановлено", text_color=p["text"])
            self.main_btn.configure(
                state="normal", text="⚡ Автоподбор", fg_color=p["accent"],
                hover_color=p["accent_hover"], text_color=p["accent_text"],
            )
            show_auto_button(False)
    def _on_discord_switch(self) -> None:
        if self.busy:
            self._refresh_status_ui()
            return
        value = bool(self.discord_switch.get())
        if value == self.discord_on:
            self._refresh_discord_ui()
            return
        self.hide_tooltip()
        self.discord_on = value
        self.cfg["discord_enabled"] = value
        self._save_cfg()
        self._log(
            "Discord: трафик обрабатывается Zapret."
            if value
            else "Discord: трафик идёт через GearUP, Zapret его не трогает."
        )
        self._refresh_discord_ui()
        self._refresh_status_ui()
        if self.running and self.engine is not None:
            self._begin_restart(self.cfg.get("strategy") or self.selected_id)
    def _refresh_discord_ui(self) -> None:
        if not hasattr(self, "discord_sub") or not self.discord_sub.winfo_exists():
            return
        p = self.pal
        if self.discord_on:
            self.discord_sub.configure(
                text="Включено — Discord обрабатывается Zapret", text_color=p["muted"]
            )
        else:
            self.discord_sub.configure(
                text="Сейчас трафик идёт в обход Zapret (через GearUP)", text_color=p["muted"]
            )
    def _on_autostart_switch(self) -> None:
        want = bool(self.autostart_switch.get())
        _ok, err = set_autostart(want)
        self.autostart_on = autostart_enabled()
        if self.autostart_on != want:
            self.autostart_on = not want
            try:
                self.autostart_switch.set(self.autostart_on, animate=False)
            except Exception:
                pass
            action = "включить" if want else "выключить"
            msg = f"Не удалось {action} автозапуск: {err or 'неизвестная ошибка'}"
            self._log(msg + ".")
            self._show_warning(msg + ".")
            return
        if want:
            self._log(
                "Автозапуск с Windows включён: при входе в систему Zapret Lite "
                "запустится в трее и выполнит автоподбор."
            )
        else:
            self._log("Автозапуск с Windows выключен.")

    def _on_filter_switch(self) -> None:
        self.only_working = bool(self.filter_switch.get())
        self._refresh_strategies()
        if self.only_working and not self.strategy().ok:
            working = [s for s in self.strategies if s.ok]
            if working:
                self._log("Фильтр: показаны только рабочие стратегии.")
            else:
                self._log("Фильтр: рабочих стратегий пока нет — нажмите «⚡ Автоподбор».")
    # ------------------------------------------------------------ меню папки

    def _open_folder_menu(self) -> None:
        self.hide_tooltip()
        self._close_popup()
        p = self.pal
        popup = ctk.CTkToplevel(self)
        popup.withdraw()
        popup.overrideredirect(True)
        try:
            popup.attributes("-topmost", True)
        except Exception:
            pass
        popup.configure(fg_color=p["bg"])
        menu = ctk.CTkFrame(popup, corner_radius=10, fg_color=p["card"], border_width=1, border_color=p["button2_hover"])
        menu.pack(padx=1, pady=1)
        self._popup_buttons = []
        items = (
            ("Выбрать папку…", "choose"),
            ("Найти", "find"),
            ("Встроенные", "embedded"),
        )
        for label, action in items:
            btn = ctk.CTkButton(
                menu,
                text=label,
                width=178,
                height=32,
                corner_radius=8,
                border_width=0,
                anchor="w",
                fg_color="transparent",
                hover_color=p["row_hover"],
                text_color=p["text"],
                font=self._fonts["body"],
                command=lambda a=action: self._folder_action(a),
            )
            btn.pack(padx=5, pady=(4 if not self._popup_buttons else 1, 0))
            self._popup_buttons.append(btn)
        popup.update_idletasks()
        mw = menu.winfo_reqwidth()
        mh = menu.winfo_reqheight()
        x = self.folder_btn.winfo_rootx() + self.folder_btn.winfo_width() - mw
        y = self.folder_btn.winfo_rooty() + self.folder_btn.winfo_height() + 6
        x = max(8, x)
        y = min(y, self.winfo_screenheight() - mh - 8)
        popup.geometry(f"+{x}+{y}")
        popup.deiconify()
        popup.lift()
        self._popup = popup

    def _close_popup(self) -> None:
        if self._popup is not None:
            try:
                if self._popup.winfo_exists():
                    self._popup.destroy()
            except Exception:
                pass
        self._popup = None
        self._popup_buttons = []

    def _global_click(self, event) -> None:
        if self._popup is None:
            return
        try:
            w = event.widget
            if isinstance(w, tk.Misc) and str(w).startswith(str(self._popup)):
                return
            if w is self.folder_btn:
                return
        except Exception:
            pass
        self._close_popup()

    def _folder_action(self, action: str) -> None:
        self._close_popup()
        if self.busy:
            return
        if action == "choose":
            self._choose_folder()
        elif action == "find":
            self._find_folder()
        elif action == "embedded":
            self._use_embedded()
    # ------------------------------------------------------------- вкладка «Домены»

    def _build_domains_page(self) -> ctk.CTkFrame:
        p = self.pal
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)
        card = ctk.CTkFrame(page, corner_radius=CARD_RADIUS, fg_color=p["card"], border_width=0)
        card.grid(row=0, column=0, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(3, weight=1)

        ctk.CTkLabel(
            card, text="Boost — обрабатывать через zapret", font=self._fonts["h2"],
            text_color=p["text"], anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(
            card,
            text="Ссылка или домен — сайт пойдёт через zapret. YouTube, Twitch, Instagram и билды "
                 "Deadlock уже включены всегда. Изменения применяются сразу.",
            font=self._fonts["small"], text_color=p["muted"], justify="left", anchor="w", wraplength=540,
        ).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 8))

        entry_row = ctk.CTkFrame(card, fg_color="transparent", corner_radius=0)
        entry_row.grid(row=2, column=0, sticky="ew", padx=16, pady=(2, 8))
        entry_row.grid_columnconfigure(0, weight=1)
        self.boost_entry = ctk.CTkEntry(
            entry_row,
            height=38,
            corner_radius=10,
            border_width=1,
            fg_color=p["entry_bg"],
            border_color=p["entry_bg"],
            text_color=p["text"],
            placeholder_text="example.com или https://example.com/",
            placeholder_text_color=p["faint"],
            font=self._fonts["body"],
        )
        self.boost_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.boost_entry.bind("<Return>", lambda _e: self._on_add_boost())
        self.boost_add_btn = ctk.CTkButton(
            entry_row, text="Добавить", width=100, height=38, corner_radius=10, border_width=0,
            fg_color=p["accent"], hover_color=p["accent_hover"], text_color=p["accent_text"],
            font=self._fonts["button"], command=self._on_add_boost,
        )
        self.boost_add_btn.grid(row=0, column=1, sticky="e")

        self.boost_scroll = ctk.CTkScrollableFrame(
            card, fg_color=p["card"], corner_radius=0, border_width=0,
            scrollbar_fg_color=p["card"], scrollbar_button_color=p["scroll"],
            scrollbar_button_hover_color=p["scroll_hover"],
        )
        self.boost_scroll.grid(row=3, column=0, sticky="nsew", padx=(10, 6), pady=(2, 4))
        self.boost_scroll.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            card,
            text="Встроено: " + " · ".join(BUILTIN_DEADLOCK),
            font=self._fonts["tiny"], text_color=p["faint"], justify="left", anchor="w", wraplength=540,
        ).grid(row=4, column=0, sticky="w", padx=16, pady=(4, 12))
        self._refresh_boost_rows()
        return page

    def _refresh_boost_rows(self) -> None:
        if not hasattr(self, "boost_scroll") or not self.boost_scroll.winfo_exists():
            return
        p = self.pal
        for child in list(self.boost_scroll.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass
        if not self.boost_domains:
            ctk.CTkLabel(
                self.boost_scroll, text="Пока пусто — добавьте домен или ссылку выше.",
                font=self._fonts["small"], text_color=p["muted"], anchor="w",
            ).pack(anchor="w", padx=10, pady=10)
            return
        for host in self.boost_domains:
            row = ctk.CTkFrame(self.boost_scroll, corner_radius=8, fg_color=p["row"], border_width=0, height=38)
            row.pack(fill="x", padx=(3, 2), pady=3)
            row.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(
                row, text=host, font=self._fonts["row"], text_color=p["text"], anchor="w", height=28
            ).grid(row=0, column=0, sticky="w", padx=(12, 8), pady=3)
            ctk.CTkButton(
                row, text="✕", width=28, height=28, corner_radius=8, border_width=0,
                fg_color="transparent", hover_color=p["danger_hover"], text_color=p["danger_fg"],
                font=self._fonts["small_bold"], command=lambda h=host: self._remove_boost(h),
            ).grid(row=0, column=1, sticky="e", padx=(0, 8), pady=3)

    def _on_add_boost(self) -> None:
        if self.busy:
            return
        raw = self.boost_entry.get()
        host = core.normalize_domain(raw)
        if not host:
            self._log("Boost: не удалось распознать адрес. Пример: example.com")
            try:
                self.boost_entry.configure(border_color=self.pal["red"])
                self.after(1200, self._reset_entry_border)
            except Exception:
                pass
            return
        if host in BUILTIN_DEADLOCK:
            self._log(f"Домен уже обрабатывается автоматически: {host}")
            self.boost_entry.delete(0, "end")
            return
        if host in self.boost_domains:
            self._log(f"Уже в списке Boost: {host}")
            self.boost_entry.delete(0, "end")
            return
        self.boost_domains.append(host)
        self.cfg["boost_domains"] = list(self.boost_domains)
        self._save_cfg()
        self.boost_entry.delete(0, "end")
        self._log(f"Добавлено в Boost: {host}.")
        self._refresh_boost_rows()
        if self.running and self.engine is not None:
            self._begin_restart(self.cfg.get("strategy") or self.selected_id)
    def _reset_entry_border(self) -> None:
        try:
            if self.boost_entry.winfo_exists():
                self.boost_entry.configure(border_color=self.pal["entry_bg"])
        except Exception:
            pass

    def _remove_boost(self, host: str) -> None:
        if self.busy:
            return
        if host in self.boost_domains:
            self.boost_domains.remove(host)
            self.cfg["boost_domains"] = list(self.boost_domains)
            self._save_cfg()
            self._log(f"Удалено из Boost: {host}.")
            self._refresh_boost_rows()
            if self.running and self.engine is not None:
                self._begin_restart(self.cfg.get("strategy") or self.selected_id)
    # --------------------------------------------------------------- вкладка «Журнал»

    def _build_log_page(self) -> ctk.CTkFrame:
        p = self.pal
        page = ctk.CTkFrame(self.content, fg_color="transparent", corner_radius=0)
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)
        card = ctk.CTkFrame(page, corner_radius=CARD_RADIUS, fg_color=p["card"], border_width=0)
        card.grid(row=0, column=0, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(card, fg_color="transparent", corner_radius=0)
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 8))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            head, text="Журнал", font=self._fonts["h2"], text_color=p["text"], anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.copy_btn = ctk.CTkButton(
            head, text="Копировать", width=104, height=30, corner_radius=9, border_width=0,
            fg_color=p["button2"], hover_color=p["button2_hover"], text_color=p["text"],
            font=self._fonts["small_bold"], command=self._on_copy_log,
        )
        self.copy_btn.grid(row=0, column=1, sticky="e")

        self.log_text = ctk.CTkTextbox(
            card,
            corner_radius=10,
            border_width=0,
            fg_color=p["row"],
            text_color=p["text"],
            scrollbar_button_color=p["scroll"],
            scrollbar_button_hover_color=p["scroll_hover"],
            font=self._fonts["mono"],
            wrap="none",
            activate_scrollbars=True,
        )
        self.log_text.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self._refresh_log_text()
        return page

    def _refresh_log_text(self) -> None:
        if not hasattr(self, "log_text") or not self.log_text.winfo_exists():
            return
        try:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.insert("1.0", "\n".join(self.logs) + ("\n" if self.logs else ""))
            self.log_text.configure(state="disabled")
            self.log_text.see("end")
        except Exception:
            pass

    def _on_copy_log(self) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append("\n".join(self.logs) + "\n")
        except Exception:
            pass
        try:
            self.copy_btn.configure(text="Скопировано")
            self.after(1200, self._reset_copy_btn)
        except Exception:
            pass

    def _reset_copy_btn(self) -> None:
        try:
            if self.copy_btn.winfo_exists():
                self.copy_btn.configure(text="Копировать")
        except Exception:
            pass

    def _log(self, msg: str) -> None:
        stamp = f"{datetime.now():%H:%M:%S}"
        line = f"[{stamp}] {msg}"
        self.logs.append(line)
        if len(self.logs) > 500:
            self.logs = self.logs[-500:]
        try:
            log_dir = Path(core.LOG_DIR)
            log_dir.mkdir(parents=True, exist_ok=True)
            with open(log_dir / f"app-{datetime.now():%Y-%m-%d}.log", "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass
        if hasattr(self, "log_text") and self.log_text.winfo_exists():
            try:
                self.log_text.configure(state="normal")
                self.log_text.insert("end", line + "\n")
                self.log_text.see("end")
                self.log_text.configure(state="disabled")
            except Exception:
                pass
    # -------------------------------------------------------------------- футер

    def _build_footer(self) -> None:
        p = self.pal
        footer = ctk.CTkFrame(self, fg_color="transparent", corner_radius=0, height=30)
        footer.grid(row=3, column=0, sticky="ew", padx=18, pady=(4, 10))
        footer.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            footer, text=f"v{APP_VERSION} • {WINWS_NAME}", font=self._fonts["tiny"],
            text_color=p["faint"], anchor="w",
        ).grid(row=0, column=0, sticky="w")
        self.github_label = ctk.CTkLabel(
            footer, text="GitHub", font=self._fonts["tiny"], text_color=p["muted"], cursor="hand2"
        )
        self.github_label.grid(row=0, column=1, sticky="e")
        self.github_label.bind("<Button-1>", lambda _e: webbrowser.open(GITHUB_URL))
        self.github_label.bind(
            "<Enter>", lambda _e: self.github_label.configure(text_color=p["accent"]), add="+"
        )
        self.github_label.bind(
            "<Leave>", lambda _e: self.github_label.configure(text_color=p["muted"]), add="+"
        )
        Tooltip(self, self.github_label, "Открыть репозиторий Zapret Lite на GitHub")

    # ------------------------------------------------------------- тема и окно

    def toggle_theme(self) -> None:
        self.hide_tooltip()
        self._close_popup()
        self.theme = "light" if self.theme == "dark" else "dark"
        self.pal = THEMES[self.theme]
        ctk.set_appearance_mode(self.theme)
        self.cfg["theme"] = self.theme
        self._save_cfg()
        self._build_ui()
        self._log("Тема: " + ("тёмная" if self.theme == "dark" else "светлая"))
        self.after(30, self._apply_window_shape)
    def minimize_window(self) -> None:
        """Сворачивает окно в панель задач; при восстановлении возвращает безрамочный вид."""
        self.hide_tooltip()
        self._close_popup()
        if self._minimized:
            return
        self._minimized = True
        try:
            self.overrideredirect(False)
            self.update_idletasks()
            self.iconify()
        except Exception:
            self._minimized = False
            return
        self.after(250, self._watch_minimize_state)

    def _watch_minimize_state(self) -> None:
        """Ждёт восстановления окна из панели задач и только потом возвращает безрамочный вид."""
        if not self._minimized:
            return
        try:
            state = self.state()
        except Exception:
            state = "normal"
        if state == "iconic":
            self.after(150, self._watch_minimize_state)
            return
        if state == "withdrawn":
            # Окно убрано (например, в трей) — не трогаем его.
            self.after(150, self._watch_minimize_state)
            return
        self._minimized = False
        self.after(20, self._restore_frameless)
    def _on_map_restore(self, event=None) -> None:
        if event is not None and getattr(event, "widget", None) is not self:
            return
        if not self._minimized:
            return
        self._minimized = False
        try:
            self.unbind("<Map>")
        except Exception:
            pass
        self.after(10, self._restore_frameless)

    def _restore_frameless(self) -> None:
        try:
            self.overrideredirect(True)
            self.deiconify()
            self.lift()
            self._apply_window_shape()
        except Exception:
            pass
    # ---------------------------------------------------------------- трей

    def _tray_image(self):
        if not TRAY_AVAILABLE:
            return None
        candidates = []
        if getattr(sys, "frozen", False):
            candidates.append(Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "app.ico")
        candidates += [
            Path(__file__).resolve().parent / "source" / "app.ico",
            Path(__file__).resolve().parent / "app.ico",
        ]
        for path in candidates:
            if path.is_file():
                try:
                    return Image.open(path).convert("RGBA")
                except Exception:
                    pass
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(76, 141, 255, 255))
        draw.polygon([(24, 18), (24, 46), (46, 32)], fill=(255, 255, 255, 255))
        return img
    def _init_tray(self) -> None:
        """Создаёт значок в трее (как в Zapret Lite 1.6.0), не скрывая окно."""
        if not TRAY_AVAILABLE or self.tray_icon is not None:
            return
        try:
            menu = pystray.Menu(
                pystray.MenuItem(
                    "Открыть Zapret Lite",
                    lambda _icon, _item: self._tray_queue.put("show"),
                    default=True,
                ),
                pystray.MenuItem(
                    lambda _item: "Остановить обход" if self._engine_running() else "Подобрать и запустить",
                    lambda _icon, _item: self._tray_queue.put("toggle"),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Выход", lambda _icon, _item: self._tray_queue.put("quit")),
            )
            self.tray_icon = pystray.Icon("ZapretLiteCTK", self._tray_image(), APP_TITLE, menu)
            threading.Thread(
                target=self._run_tray, daemon=True, name="ZapretLiteCTKTray"
            ).start()
        except Exception as exc:  # noqa: BLE001
            self.tray_icon = None
            self._log(f"Трей недоступен: {exc}")
    def hide_to_tray(self) -> None:
        self.hide_tooltip()
        self._close_popup()
        if not TRAY_AVAILABLE:
            self.minimize_window()
            self._log("Трей недоступен (pystray/Pillow) — окно свёрнуто в панель задач.")
            return
        self._init_tray()
        if self.tray_icon is None:
            self.minimize_window()
            return
        self._hidden_in_tray = True
        self.withdraw()
        self._log("Окно свёрнуто в трей.")
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._notify("Zapret Lite работает в трее. Двойной клик по значку — открыть окно.")
    def _run_tray(self) -> None:
        try:
            if self.tray_icon is not None:
                self.tray_icon.run()
        except Exception:
            pass

    def _poll_tray_queue(self) -> None:
        try:
            while True:
                cmd = self._tray_queue.get_nowait()
                if cmd == "show":
                    self._restore_from_tray()
                elif cmd == "toggle":
                    # Управляем обходом из трея, не открывая окно.
                    self._tray_toggle_bypass()
                elif cmd == "quit":
                    self.quit_app(force=True)
                    return
        except queue.Empty:
            pass
        try:
            while True:
                callback = self._events.get_nowait()
                try:
                    callback()
                except Exception:
                    pass
        except queue.Empty:
            pass
        if self._pending_quit and not self.busy:
            self._pending_quit = False
            self._quit_now()
            return
        if not self._quitting:
            try:
                self.after(100, self._poll_tray_queue)
            except Exception:
                pass
    def _restore_from_tray(self) -> None:
        self._hidden_in_tray = False
        self._minimized = False
        try:
            self.overrideredirect(True)
            self.deiconify()
            self.state("normal")
            self.lift()
            self.focus_force()
            self._apply_window_shape()
            self._refresh_status_ui()
        except Exception:
            pass
    def quit_app(self, force: bool = False) -> None:
        if self._quitting:
            return
        if self.busy:
            self._pending_quit = True
            if self.busy_name in ("auto", "stream"):
                self._cancel.set()
            self._log("Дожидаюсь завершения операции…")
            return
        if (
            not force
            and hasattr(self, "engine")
            and self.engine is not None
            and self.engine.is_running()
        ):
            try:
                ok = messagebox.askyesno(
                    APP_TITLE, "Остановить обход и закрыть Zapret Lite?", parent=self
                )
            except Exception:
                ok = True
            if not ok:
                return
        self._quit_now()

    # ------------------------------------------------------ реальный движок

    def _strategy_names_for(self, tdir: Path | None, root: Path | None) -> list[str]:
        try:
            names = list(core._valid_strategy_names(tdir, root))
        except Exception:
            names = []
        if not names and tdir is None:
            try:
                names = list(core.template_filenames())
            except Exception:
                names = []
        return names

    def _build_strategy_list(self, names: list[str], status: dict) -> list[Strategy]:
        result: list[Strategy] = []
        for fn in names:
            rec = status.get(fn) if isinstance(status, dict) else None
            ping = None
            if isinstance(rec, dict):
                ok = bool(rec.get("ok"))
                ms = rec.get("ms")
                tested = str(rec.get("tested") or "")
                raw_ping = rec.get("ping_ms")
                if raw_ping is not None:
                    try:
                        ping = int(raw_ping)
                    except (TypeError, ValueError):
                        ping = None
            else:
                ok, ms, tested = False, None, ""
            result.append(Strategy(core.short_display_name(fn), ok, ms, tested, sid=fn, ping_ms=ping))
        return result

    def _make_engine(self) -> None:
        if self.root_path is not None:
            self.engine = core.WinwsEngine(
                self.root_path, log_cb=self._engine_log, templates_dir=self.templates_dir
            )
        else:
            self.engine = None

    def _engine_log(self, message: str) -> None:
        try:
            self._events.put(lambda m=message: self._log(f"winws2: {m}"))
        except Exception:
            pass

    def _engine_running(self) -> bool:
        try:
            return bool(getattr(self, "engine", None) is not None and self.engine.is_running())
        except Exception:
            return False

    def _display_strategy_name(self) -> str:
        if self.running or self.crashed:
            fn = self.cfg.get("strategy")
            if fn:
                return core.short_display_name(fn)
        try:
            return self.strategy().name
        except Exception:
            return "Стратегия не выбрана"

    def _save_cfg(self) -> None:
        try:
            core.save_config(self.cfg)
        except Exception as exc:  # noqa: BLE001
            self._log(f"Не удалось сохранить настройки: {exc}")

    def _show_warning(self, text: str) -> None:
        try:
            messagebox.showwarning(APP_TITLE, text, parent=self)
        except Exception:
            pass

    def _show_error(self, title: str, text: str) -> None:
        try:
            messagebox.showerror(title, text, parent=self)
        except Exception:
            pass

    def _notify(self, text: str, title: str = APP_TITLE) -> None:
        icon = getattr(self, "tray_icon", None)
        if icon is not None:
            try:
                icon.notify(text, title)
            except Exception:
                pass

    def _set_busy(self, name: str, status: str, sub: str) -> None:
        self.busy = True
        self.busy_name = name
        self.busy_status = status
        self.busy_sub = sub
        self.auto_busy = name == "auto"
        self._refresh_status_ui()

    def _clear_busy(self) -> None:
        self.busy = False
        self.busy_name = None
        self.busy_status = ""
        self.busy_sub = ""
        self.auto_busy = False
        self._last_running = self._engine_running()

    def _run_bg(self, work, on_ok, on_err) -> None:
        def runner() -> None:
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001
                self._events.put(lambda exc=exc: on_err(exc))
            else:
                self._events.put(lambda result=result: on_ok(result))

        threading.Thread(target=runner, daemon=True, name="ZapretLiteWorker").start()

    def _official_prompt(self) -> bool:
        try:
            running = bool(core.official_manager_running())
        except Exception:
            running = False
        if not running:
            return True
        if self._autostart_mode:
            try:
                core.stop_official_manager()
                self._log("Официальный Zapret Manager закрыт (автозапуск).")
                return True
            except Exception as exc:  # noqa: BLE001
                self._log(f"Не удалось закрыть официальный Zapret Manager: {exc}")
                return False
        try:
            ok = messagebox.askyesno(
                APP_TITLE,
                "Обнаружен официальный Zapret Manager.\n\n"
                "Закрыть его, чтобы два менеджера не конфликтовали?",
                parent=self,
            )
        except Exception:
            ok = False
        if not ok:
            self._log("Запуск отменён: работает официальный Zapret Manager.")
            return False
        try:
            core.stop_official_manager()
            self._log("Официальный Zapret Manager закрыт.")
        except Exception as exc:  # noqa: BLE001
            self._log(f"Не удалось закрыть официальный Zapret Manager: {exc}")
            return False
        return True

    def _autostart_run(self) -> None:
        if self._quitting:
            return
        if self.busy:
            self.after(500, self._autostart_run)
            return
        if self._engine_running():
            self._refresh_status_ui()
            return
        self._log("Автозапуск: запускаю автоподбор…")
        self._on_auto_click()

    def _startup_checks(self) -> None:
        if self._quitting:
            return
        try:
            if core.official_manager_running():
                if self._autostart_mode:
                    self._log("Официальный Zapret Manager запущен — закрываю для автозапуска.")
                    try:
                        core.stop_official_manager()
                    except Exception:
                        pass
                else:
                    self._log("Обнаружен официальный Zapret Manager — он может конфликтовать с Zapret Lite.")
                    self._official_prompt()
        except Exception:
            pass
        self._last_running = self._engine_running()
        self.running = self._last_running
        self._refresh_strategies()
        self._refresh_status_ui()

    def _after_task(self) -> bool:
        """Если пользователь закрыл окно во время операции — завершаем работу."""
        if self._pending_quit:
            self._pending_quit = False
            self._quit_now()
            return True
        return False

    def _begin_start(self, prompt: bool = True, kill_official: bool = False) -> None:
        if self.busy:
            return
        if self.engine is None or self.root_path is None:
            msg = "Папка zapret не найдена. Выберите её кнопкой с папкой (📁)."
            self._log(msg)
            self._show_warning(msg)
            return
        if prompt and not kill_official and not self._official_prompt():
            return
        sid = self.selected_id
        if sid not in self.names:
            sid = self.names[0]
            self.selected_id = sid
        self.cfg["strategy"] = sid
        self.cfg["discord_enabled"] = self.discord_on
        self._save_cfg()
        discord = bool(self.discord_on)
        boost = list(self.boost_domains)
        engine = self.engine
        name = core.short_display_name(sid)
        self._set_busy("start", "Запуск…", name)

        def work():
            engine.start(sid, discord, boost)
            return True

        self._run_bg(
            work,
            lambda _r, sid=sid, name=name: self._start_done(sid, name),
            lambda exc: self._task_error(exc, "Не удалось запустить обход"),
        )

    def _start_done(self, sid: str, name: str) -> None:
        self._clear_busy()
        if self._after_task():
            return
        self.crashed = False
        self.running = self._engine_running()
        if not self.running:
            self._task_error(core.EngineError("winws2 завершился сразу после запуска"), "Не удалось запустить обход")
            return
        self._log(f"Обход запущен: {name} · Discord: {'вкл' if self.discord_on else 'выкл'}.")
        if self._hidden_in_tray:
            self._notify(f"Обход запущен: {name}")
        delay = getattr(self, "_stream_start_delay", STREAM_WATCH_FIRST_DELAY)
        self._stream_start_delay = STREAM_WATCH_FIRST_DELAY
        self._reset_stream_watch(delay=delay)
        self._refresh_strategies()
        self._refresh_status_ui()

    def _begin_stop(self) -> None:
        if self.busy or self.engine is None:
            return
        self._log("Остановка обхода…")
        self._set_busy("stop", "Остановка…", core.short_display_name(self.cfg.get("strategy") or self.selected_id))
        engine = self.engine

        def work():
            engine.stop()
            return True

        self._run_bg(work, lambda _r: self._stop_done(), lambda exc: self._task_error(exc, "Не удалось остановить обход"))

    def _stop_done(self) -> None:
        self._clear_busy()
        if self._after_task():
            return
        self.running = False
        self.crashed = False
        self._last_running = False
        self._reset_stream_watch()
        self._log("Обход остановлен.")
        self._refresh_strategies()
        self._refresh_status_ui()

    def _begin_restart(self, sid: str | None = None) -> None:
        if self.busy or self.engine is None:
            return
        sid = sid or self.cfg.get("strategy") or self.selected_id
        if sid not in self.names:
            return
        self.cfg["strategy"] = sid
        self.cfg["discord_enabled"] = self.discord_on
        self._save_cfg()
        self.selected_id = sid
        discord = bool(self.discord_on)
        boost = list(self.boost_domains)
        engine = self.engine
        name = core.short_display_name(sid)
        self._set_busy("restart", "Переключение…", name)

        def work():
            engine.stop()
            engine.start(sid, discord, boost)
            return True

        self._run_bg(
            work,
            lambda _r, sid=sid, name=name: self._restart_done(sid, name),
            lambda exc: self._task_error(exc, "Не удалось переключить стратегию"),
        )

    def _restart_done(self, sid: str, name: str) -> None:
        self._clear_busy()
        if self._after_task():
            return
        self.crashed = False
        self.running = self._engine_running()
        if not self.running:
            self._task_error(core.EngineError("winws2 завершился сразу после запуска"), "Не удалось переключить стратегию")
            return
        self._log(f"Стратегия переключена: {name} · Discord: {'вкл' if self.discord_on else 'выкл'}.")
        self._reset_stream_watch(delay=STREAM_WATCH_FIRST_DELAY)
        self._refresh_strategies()
        self._refresh_status_ui()

    def _task_error(self, exc: Exception, title: str) -> None:
        self._clear_busy()
        if self._after_task():
            return
        self.running = self._engine_running()
        self.crashed = False
        self._log(f"{title}: {exc}")
        self._refresh_status_ui()
        self._show_error(title, str(exc))
        self._notify(f"{title}. Откройте Zapret Lite.")

    # ---------------------------------------------------- автоподбор стратегий

    def _update_auto_progress(self, prefix: str, index: int, total: int, fn: str) -> None:
        if self._quitting:
            return
        self.busy_sub = f"Проверено {index} из {total}: проверяю {core.short_display_name(fn)}"
        self._log(f"{prefix}: проверяю {core.short_display_name(fn)} ({index + 1}/{total})…")
        self._refresh_status_ui()

    def _on_strategy_tested(self, prefix: str, fn: str, rec: dict) -> None:
        if self._quitting:
            return
        self.cfg.setdefault("strategy_status", {})[fn] = rec
        self._save_cfg()
        for s in self.strategies:
            if s.sid == fn:
                s.ok = bool(rec.get("ok"))
                s.ms = rec.get("ms")
                s.tested = str(rec.get("tested") or "")
                ping = rec.get("ping_ms")
                s.ping_ms = int(ping) if ping is not None else None
                break
        short = core.short_display_name(fn)
        if rec.get("ok"):
            ping = rec.get("ping_ms")
            detail = f"{(rec.get('ms') or 0) / 1000:.1f} с" + (f", пинг {ping} мс" if ping is not None else "")
            self._log(f"{prefix}: {short} — работает ({detail}).")
        else:
            self._log(f"{prefix}: {short} — не работает.")
        self._refresh_strategies()

    def _start_auto_select(self, recovery: bool = False) -> None:
        if self.busy or self.engine is None:
            return
        self._cancel = threading.Event()
        self._auto_recovery = recovery
        order = core.candidate_order(self.cfg, self.names)
        crashed_strategy = self.cfg.get("strategy") if recovery else None
        if recovery and crashed_strategy in order:
            order = [x for x in order if x != crashed_strategy] + [crashed_strategy]
        prefix = "Автовосстановление" if recovery else "Автоподбор"
        self.cfg["discord_enabled"] = self.discord_on
        self._save_cfg()
        self._set_busy(
            "auto",
            "Автовосстановление…" if recovery else "Подбор стратегии…",
            "Обход остановился — подбираю другую стратегию" if recovery else "Проверяю стратегии по очереди",
        )
        self._log(f"{prefix}: ищу рабочую стратегию…")
        engine = self.engine
        discord = bool(self.discord_on)
        boost = list(self.boost_domains)
        cancel = self._cancel
        total = len(order)

        def work():
            engine.stop()
            if cancel.is_set():
                return None
            if not core.base_internet_ok(4.0):
                raise core.EngineError("Нет доступа в интернет (ya.ru не отвечает).")
            # Если сам сайт билдов Deadlock сейчас недоступен (обслуживание/сбой),
            # не считаем это ошибкой стратегии: выбираем по YouTube и Twitch,
            # иначе при недоступном сайте билдов автоподбор не смог бы запустить обход.
            try:
                deadlock_available = bool(core.http_ok("https://builds.braydendwyer.com/", timeout=4.0))
            except Exception:  # noqa: BLE001
                deadlock_available = False
            if not deadlock_available:
                self._events.put(lambda: self._log("Автоподбор: сайт билдов Deadlock сейчас недоступен — выбираю стратегию по YouTube и Twitch."))
            for i, fn in enumerate(order):
                if cancel.is_set():
                    return None
                self._events.put(lambda i=i, fn=fn: self._update_auto_progress(prefix, i, total, fn))
                ok = False
                ms = None
                ping_ms = None
                try:
                    engine.start(fn, discord, boost)
                    time.sleep(1.4)
                    if not engine.is_running():
                        raise core.EngineError("winws2 завершился сразу после запуска")
                    if cancel.is_set():
                        return None
                    t0 = time.perf_counter()
                    ok = probe_stream(4.0, deadlock_available)
                    if cancel.is_set():
                        return None
                    ms = int((time.perf_counter() - t0) * 1000) if ok else None
                    if ok:
                        ping_ms = tcp_ping()
                except Exception:  # noqa: BLE001
                    ok, ms, ping_ms = False, None, None
                finally:
                    try:
                        engine.stop()
                    except Exception:
                        pass
                rec = {"ok": bool(ok), "tested": time.strftime("%H:%M"), "ms": ms, "ping_ms": ping_ms}
                self._events.put(lambda fn=fn, rec=rec: self._on_strategy_tested(prefix, fn, rec))
                if cancel.is_set():
                    return None
                if ok:
                    return fn
            return None

        self._run_bg(
            work,
            lambda result: self._on_auto_done(result, recovery),
            lambda exc: self._on_auto_error(exc, recovery),
        )

    def _on_auto_done(self, result: str | None, recovery: bool) -> None:
        self._clear_busy()
        if self._after_task():
            return
        cancelled = self._cancel.is_set()
        if cancelled:
            self.crashed = bool(recovery)
            self.running = False
            self._last_running = False
            self._log("Автовосстановление отменено." if recovery else "Автоподбор отменён.")
            if recovery:
                self._notify("Автовосстановление отменено. Откройте Zapret Lite и нажмите «⚡ Автоподбор».")
            self._refresh_status_ui()
            return
        if not result:
            if recovery:
                self.crashed = True
                self.running = False
                self._last_running = False
                self._log("Автовосстановление не удалось: рабочая стратегия не найдена.")
                self._notify("Не удалось восстановить обход. Откройте Zapret Lite и нажмите «⚡ Автоподбор».")
                self._refresh_status_ui()
            else:
                self.crashed = False
                self.running = False
                self._last_running = False
                self._log("Автоподбор: рабочая стратегия не найдена.")
                self._refresh_status_ui()
                if self._hidden_in_tray:
                    self._notify(
                        "Автоподбор: рабочая стратегия не найдена. "
                        "Откройте Zapret Lite и нажмите «⚡ Автоподбор»."
                    )
                else:
                    self._show_warning(
                        "Не удалось найти рабочую стратегию.\n"
                        "Проверьте интернет и попробуйте ещё раз."
                    )
            return
        self.cfg["strategy"] = result
        self.cfg["last_good"] = result
        self._save_cfg()
        self.selected_id = result
        self.crashed = False
        if self.only_working:
            self.only_working = False
            if hasattr(self, "filter_switch"):
                try:
                    self.filter_switch.deselect(animate=False)
                except Exception:
                    pass
        short = core.short_display_name(result)
        if recovery:
            self._log(f"Автовосстановление: переключился на стратегию {short}.")
            self._notify(f"Обход восстановлен: {short}")
        else:
            self._log(f"Автоподбор выбрал стратегию: {short}.")
        self._refresh_strategies()
        self._refresh_status_ui()
        self._begin_start(prompt=False, kill_official=True)

    def _on_auto_error(self, exc: Exception, recovery: bool) -> None:
        self._clear_busy()
        if self._after_task():
            return
        self.running = False
        self._last_running = False
        if recovery:
            self.crashed = True
            self._log(f"Автовосстановление не удалось: {exc}")
            self._notify("Не удалось восстановить обход. Откройте Zapret Lite и нажмите «⚡ Автоподбор».")
            self._refresh_status_ui()
        else:
            self.crashed = False
            self._log(f"Автоподбор не удался: {exc}")
            self._refresh_status_ui()
            if self._hidden_in_tray:
                self._notify(f"Автоподбор не удался: {exc}")
            else:
                self._show_error("Автоподбор не удался", str(exc))

    # ------------------------------------- фоновая проверка потока Twitch/YouTube

    def _reset_stream_watch(self, delay: float = 0.0) -> None:
        self._stream_epoch = int(getattr(self, "_stream_epoch", 0)) + 1
        self._stream_failures = 0
        self._stream_probe_inflight = False
        self._stream_next_check = time.monotonic() + max(0.0, delay)

    def _maybe_stream_watch(self) -> None:
        if self._quitting or self.busy or self.crashed or not self.running:
            return
        if not self._engine_running() or self._stream_probe_inflight:
            return
        if time.monotonic() < self._stream_next_check:
            return
        strategy = self.cfg.get("strategy")
        if not strategy:
            return
        epoch = self._stream_epoch
        self._stream_probe_inflight = True
        self._stream_next_check = time.monotonic() + STREAM_WATCH_INTERVAL

        def probe() -> None:
            try:
                # Только поток (YouTube + Twitch), без сайта билдов Deadlock:
                # его временный таймаут не должен перезапускать обход.
                # Таймаут с запасом и одна повторная попытка при медленном
                # сбое: HLS-плейлист Twitch иногда отвечает 4–6 секунд.
                ok = probe_stream(4.5, False)
            except Exception:  # noqa: BLE001
                ok = False
            if self._quitting:
                return
            try:
                self._events.put(lambda: self._on_stream_probe_done(ok, epoch, strategy))
            except Exception:  # noqa: BLE001
                pass

        threading.Thread(target=probe, daemon=True, name="ZapretLiteStreamWatch").start()

    def _on_stream_probe_done(self, ok: bool, epoch: int, strategy: str) -> None:
        if self._quitting or epoch != self._stream_epoch:
            return
        self._stream_probe_inflight = False
        if self.busy or self.crashed or not self.running or not self._engine_running():
            return
        if self.cfg.get("strategy") != strategy:
            return
        if ok:
            if self._stream_failures:
                self._log("Проверка потока: Twitch и YouTube снова работают.")
            self._stream_failures = 0
            self._stream_next_check = time.monotonic() + STREAM_WATCH_INTERVAL
            return
        self._stream_failures += 1
        short = core.short_display_name(strategy)
        if self._stream_failures < STREAM_WATCH_FAILS_LIMIT:
            self._log(
                f"Проверка потока: {short} не открывает Twitch/YouTube "
                f"({self._stream_failures}/{STREAM_WATCH_FAILS_LIMIT}), "
                f"перепроверю через {STREAM_WATCH_RETRY:.0f} с."
            )
            self._stream_next_check = time.monotonic() + STREAM_WATCH_RETRY
            return
        self._stream_failures = 0
        self._log(f"Проверка потока: {short} не открывает Twitch/YouTube — подбираю другую стратегию…")
        self._start_stream_recovery()

    def _update_stream_progress(self, index: int, total: int, fn: str) -> None:
        if self._quitting:
            return
        self.busy_sub = f"Проверяю {core.short_display_name(fn)} ({index + 1}/{total})"
        self._refresh_status_ui()

    def _start_stream_recovery(self) -> None:
        if self.busy or self.engine is None or not self._engine_running():
            return
        prev = self.cfg.get("strategy")
        if prev not in self.names:
            return
        order = core.candidate_order(self.cfg, self.names)
        order = [x for x in order if x != prev][:STREAM_RECOVERY_CANDIDATES]
        self._cancel = threading.Event()
        cancel = self._cancel
        engine = self.engine
        discord = bool(self.discord_on)
        boost = list(self.boost_domains)
        total = len(order) + 1
        self._set_busy("stream", "Переподбор…", "Twitch не грузится — проверяю другие стратегии")
        if self._hidden_in_tray:
            self._notify("Twitch перестал грузиться. Подбираю другую стратегию…")
        prefix = "Проверка потока"

        def work():
            try:
                base_ok = bool(core.base_internet_ok(4.0))
            except Exception:  # noqa: BLE001
                base_ok = False
            # Сначала ещё раз проверяем текущую стратегию, не останавливая
            # winws2: если сбой был кратковременным, остаёмся на ней и не рвём
            # открытые вкладки Twitch/YouTube.
            if base_ok and not cancel.is_set():
                try:
                    if probe_stream(4.5, False):
                        return prev
                except Exception:  # noqa: BLE001
                    pass
            if cancel.is_set():
                return None
            try:
                engine.stop()
            except Exception:  # noqa: BLE001
                pass
            if cancel.is_set():
                return None
            if not base_ok:
                return None
            for i, fn in enumerate(order):
                if cancel.is_set():
                    return None
                self._events.put(lambda i=i, fn=fn: self._update_stream_progress(i, total, fn))
                ok = False
                ms = None
                ping_ms = None
                try:
                    engine.start(fn, discord, boost)
                    time.sleep(1.4)
                    if not engine.is_running():
                        raise core.EngineError("winws2 завершился сразу после запуска")
                    if cancel.is_set():
                        return None
                    t0 = time.perf_counter()
                    ok = probe_stream(4.5, False)
                    if cancel.is_set():
                        return None
                    ms = int((time.perf_counter() - t0) * 1000) if ok else None
                    if ok:
                        ping_ms = tcp_ping()
                except Exception:  # noqa: BLE001
                    ok, ms, ping_ms = False, None, None
                finally:
                    try:
                        engine.stop()
                    except Exception:  # noqa: BLE001
                        pass
                rec = {"ok": bool(ok), "tested": time.strftime("%H:%M"), "ms": ms, "ping_ms": ping_ms}
                self._events.put(lambda fn=fn, rec=rec: self._on_strategy_tested(prefix, fn, rec))
                if cancel.is_set():
                    return None
                if ok:
                    return fn
            return None

        self._run_bg(
            work,
            lambda result, prev=prev: self._on_stream_recovery_done(result, prev),
            self._on_stream_recovery_error,
        )

    def _on_stream_recovery_done(self, result: str | None, prev: str) -> None:
        self._clear_busy()
        if self._after_task():
            return
        if self._cancel.is_set():
            self.running = False
            self._last_running = False
            self._log("Переподбор отменён.")
            self._refresh_status_ui()
            return
        self._stream_failures = 0
        self._stream_next_check = time.monotonic() + STREAM_WATCH_COOLDOWN
        prev_short = core.short_display_name(prev)
        fallback = result is None
        if fallback:
            result = prev
            note = f"Проверка потока: лучшей стратегии не нашлось — возвращаю {prev_short}."
        elif result == prev:
            note = f"Проверка потока: {prev_short} снова работает — оставляю её."
        else:
            note = f"Проверка потока: переключился на стратегию {core.short_display_name(result)}."
        self._stream_start_delay = STREAM_WATCH_COOLDOWN if fallback else STREAM_WATCH_FIRST_DELAY
        self.cfg["strategy"] = result
        self.cfg["last_good"] = result
        self._save_cfg()
        self.selected_id = result
        self.crashed = False
        self._log(note)
        self._refresh_strategies()
        self._refresh_status_ui()
        if result == prev and not fallback and self._engine_running():
            # Текущая стратегия прошла повторную проверку — winws2 не
            # перезапускали, просто продолжаем работу.
            return
        if self._hidden_in_tray and result != prev:
            self._notify(f"Twitch снова работает: {core.short_display_name(result)}")
        self._begin_start(prompt=False, kill_official=True)

    def _on_stream_recovery_error(self, exc: Exception) -> None:
        self._clear_busy()
        if self._after_task():
            return
        self._stream_failures = 0
        self.running = False
        self._last_running = False
        self._log(
            f"Проверка потока: не удалось переподобрать стратегию — {exc}. "
            "Нажмите «⚡ Автоподбор»."
        )
        if self._hidden_in_tray:
            self._notify(
                "Twitch перестал грузиться, переподобрать не удалось. "
                "Откройте Zapret Lite и нажмите «⚡ Автоподбор»."
            )
        self._refresh_status_ui()

    # ---------------------------------------------- падение winws2 и восстановление

    def _can_auto_recover(self) -> bool:
        now = time.monotonic()
        self._recovery_times = [t for t in self._recovery_times if now - t < 600]
        return len(self._recovery_times) < 3

    def _tick(self) -> None:
        try:
            if self._quitting:
                return
            engine = getattr(self, "engine", None)
            if engine is not None:
                now = self._engine_running()
                if self.busy:
                    self._last_running = now
                else:
                    if self._last_running and not now and not self.crashed:
                        self._last_running = False
                        self.running = False
                        code = None
                        tail = ""
                        try:
                            code = engine.exit_code()
                            tail = engine.unexpected_exit_details()
                        except Exception:
                            pass
                        suffix = f" (код {code})" if code is not None else ""
                        self._log(f"winws2 неожиданно завершился{suffix} — обход остановлен.")
                        last_line = next((ln.strip() for ln in reversed(tail.splitlines()) if ln.strip()), "")
                        if last_line:
                            self._log("winws2: " + last_line[:300])
                        self.crashed = True
                        self._refresh_status_ui()
                        try:
                            self.tk.bell()
                        except Exception:
                            pass
                        if self._can_auto_recover():
                            self._recovery_times.append(time.monotonic())
                            self._log("Автовосстановление: подбираю другую рабочую стратегию…")
                            self._notify("Обход неожиданно остановился. Подбираю другую рабочую стратегию…")
                            self._start_auto_select(recovery=True)
                        else:
                            self._log("Автовосстановление: слишком частые остановки — нужно выбрать стратегию вручную.")
                            self._notify("Обход остановился. Откройте Zapret Lite и нажмите «⚡ Автоподбор».")
                    elif now != self._last_running:
                        self._last_running = now
                        self.running = now
                        if not self.crashed or now:
                            self._refresh_status_ui()
                if not self._quitting and not self.busy:
                    self._maybe_stream_watch()
            if not self._quitting:
                self._tick_job = self.after(500, self._tick)
        except Exception:
            if not self._quitting:
                try:
                    self._tick_job = self.after(1000, self._tick)
                except Exception:
                    pass

    # ------------------------------------------------------ папка стратегий

    def _choose_folder(self) -> None:
        try:
            chosen = filedialog.askdirectory(parent=self, title="Выберите папку стратегий zapret")
        except Exception:
            chosen = ""
        if not chosen:
            self._log("Выбор папки отменён.")
            return
        p = Path(chosen)
        is_root = core.is_zapret_root(p)
        is_dir = core.is_strategies_dir(p)
        if not is_root and not is_dir:
            msg = "В выбранной папке нет стратегий general*.bat и winws2.exe (bin\\winws2.exe)."
            self._log(msg)
            self._show_warning(msg)
            return
        root = p if is_root else None
        tdir = p if is_dir else (p if (root is not None and core.is_strategies_dir(root)) else None)
        self._apply_source(root, tdir, "folder", f"Выбрана папка стратегий: {tdir or root}")

    def _find_folder(self) -> None:
        self._log("Автопоиск папки zapret…")
        try:
            roots = list(core.auto_scan_zapret_roots())
        except Exception as exc:  # noqa: BLE001
            roots = []
            self._log(f"Автопоиск: ошибка — {exc}")
        if not roots:
            self._log("Автопоиск: папка zapret не найдена.")
            self._notify("Автопоиск не нашёл папку zapret. Выберите её вручную.")
            return
        p = Path(roots[0])
        root = p if core.is_zapret_root(p) else None
        tdir = p if core.is_strategies_dir(p) else None
        self._apply_source(root, tdir, "auto", f"Автопоиск: найдена папка {p.name}")

    def _use_embedded(self) -> None:
        self._apply_source(None, None, "embedded", "Выбраны встроенные стратегии")

    def _apply_source(self, root: Path | None, tdir: Path | None, source: str, status_text: str) -> None:
        if self.busy:
            return
        was_running = self._engine_running()
        if was_running and self.engine is not None:
            try:
                self.engine.stop()
            except Exception:
                pass
        if root is not None and core.is_zapret_root(root):
            new_root: Path | None = root
        elif self.root_path is not None and core.is_zapret_root(self.root_path):
            new_root = self.root_path
        else:
            try:
                new_root = core.detect_zapret_root()
            except Exception:
                new_root = None
        new_tdir = tdir if (tdir is not None and core.is_strategies_dir(tdir)) else None
        names = self._strategy_names_for(new_tdir, new_root)
        if not names:
            new_tdir = None
            names = self._strategy_names_for(None, new_root)
        if not names:
            self._log("Не удалось загрузить ни одной стратегии.")
            return
        self.root_path = new_root
        self.templates_dir = new_tdir
        self.names = names
        self.cfg["root"] = str(new_root) if new_root is not None else ""
        self.cfg["strategies_source"] = source
        self.cfg["strategies_dir"] = str(new_tdir) if new_tdir is not None else ""
        self.cfg["strategy_status"] = {}
        default = "general (FAKE TLS AUTO ALT).bat"
        self.cfg["strategy"] = default if default in names else names[0]
        self.cfg["last_good"] = self.cfg["strategy"]
        self._save_cfg()
        self.strategies = self._build_strategy_list(names, {})
        self.selected_id = self.cfg["strategy"]
        self.only_working = False
        if hasattr(self, "filter_switch"):
            try:
                self.filter_switch.deselect(animate=False)
            except Exception:
                pass
        self._make_engine()
        self._reset_stream_watch(delay=STREAM_WATCH_FIRST_DELAY)
        self.crashed = False
        self.running = False
        self._last_running = False
        where = f"{new_tdir or 'встроенные'} ({len(names)} шт.)"
        if new_root is None:
            self._log(f"{status_text}. Папка zapret не найдена — выберите её вместе со стратегиями.")
        else:
            self._log(f"{status_text}: {where}. Zapret: {new_root}")
        self._refresh_strategies()
        self._refresh_status_ui()
        if was_running:
            self._begin_start(prompt=False, kill_official=True)

    # ------------------------------------------------------------------ трей

    def _tray_toggle_bypass(self) -> None:
        if self.busy:
            return
        if self._engine_running():
            self._begin_stop()
        else:
            self._on_auto_click()
    def _quit_now(self) -> None:
        """Останавливает обход, сохраняет настройки, убирает трей и закрывает окно."""
        if self._quitting:
            return
        self._quitting = True
        self._pending_quit = False
        try:
            self.hide_tooltip()
        except Exception:
            pass
        try:
            self._close_popup()
        except Exception:
            pass
        try:
            if getattr(self, "engine", None) is not None:
                self.engine.stop()
        except Exception:
            pass
        self.running = False
        self._last_running = False
        self.cfg["discord_enabled"] = bool(getattr(self, "discord_on", False))
        self.cfg["boost_domains"] = list(getattr(self, "boost_domains", []) or [])
        if hasattr(self, "cfg"):
            try:
                core.save_config(self.cfg)
            except Exception:
                pass
        icon = getattr(self, "tray_icon", None)
        self.tray_icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        try:
            self.destroy()
        except Exception:
            pass



def main() -> int:
    if "--selftest" in sys.argv:
        core.APP_VERSION = APP_VERSION
        return int(core.run_selftest() or 0)
    mutex = core.acquire_single_instance()
    if mutex is None:
        try:
            core.show_info_box("Zapret Lite уже запущен.\nЗакройте уже открытое окно и попробуйте снова.")
        except Exception:
            pass
        return 0
    app = ZapretApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())