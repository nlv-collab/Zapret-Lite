# -*- coding: utf-8 -*-
"""Zapret Lite — современный минималистичный интерфейс в стиле Windows 11 (CustomTkinter).

Демонстрационная версия интерфейса с тестовыми данными:
  * безрамочное окно со скруглёнными углами, перетаскивание за шапку;
  * вкладки «Обход», «Домены», «Журнал»;
  * карточка статуса, карточка Discord, список стратегий с фильтром и бейджами;
  * всплывающие подсказки, контекстное меню папки стратегий, трей;
  * рабочая смена светлой и тёмной темы.

Запуск:
    pip install customtkinter pillow pystray
    python zapret_lite_ctk.py

Данные (стратегии, статусы, журнал) — тестовые; winws2 не запускается.
"""

from __future__ import annotations

import ctypes
import queue
import re
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import tkinter as tk
from tkinter import filedialog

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


APP_TITLE = "Zapret Lite"
APP_VERSION = "1.6.0"
WINWS_NAME = "winws2"
GITHUB_URL = "https://github.com/nlv-collab/Zapret-Lite"

WINDOW_W = 620
WINDOW_H = 760
CARD_RADIUS = 12

FONT_UI = "Segoe UI"

INFO_TEXT = (
    "Что обрабатывает Zapret Lite:\n"
    "• YouTube, Twitch, Instagram и билды Deadlock — всегда\n"
    "• Discord — по переключателю\n"
    "• Boost-домены — на вкладке «Домены»\n\n"
    "В этой версии — демонстрационный интерфейс с тестовыми данными."
)

BUILTIN_DEADLOCK = (
    "builds.braydendwyer.com",
    "relay.blackmore.academy",
    "relay-data.blackmore.academy",
    "builds.blackmore.academy",
)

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
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__(fg_color=THEMES["dark"]["bg"])
        self.title(APP_TITLE)
        self.geometry(f"{WINDOW_W}x{WINDOW_H}")
        self.minsize(WINDOW_W, WINDOW_H)
        self.maxsize(WINDOW_W, WINDOW_H)
        self.overrideredirect(True)
        self._center_window()

        self.theme = "dark"
        self.pal = THEMES[self.theme]
        self._font_refs: list[ctk.CTkFont] = []
        self._fonts = self._make_fonts()
        self._load_demo_data()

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
        self._hidden_in_tray = False
        self.tray_icon = None
        self._tray_queue: queue.Queue[str] = queue.Queue()
        self.auto_after: str | None = None
        self.auto_busy = False

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        self.bind("<Escape>", lambda _e: self._close_popup(), add="+")
        self.bind_all("<Button-1>", self._global_click, add="+")
        self.after(80, self._apply_window_shape)
        self.after(150, self._poll_tray_queue)

    # ------------------------------------------------------------------ данные

    def _load_demo_data(self) -> None:
        self.strategies: list[Strategy] = [Strategy(s.name, s.ok, s.ms, s.tested) for s in TEST_STRATEGIES]
        self.selected_id = "FAKE TLS AUTO ALT"
        self.running = False
        self.discord_on = False
        self.only_working = False
        self.active_tab = "Обход"
        self.boost_domains: list[str] = ["example.com"]
        self.logs: list[str] = [
            "[03:14:02] Zapret Lite запущен (демо-режим, тестовые данные).",
            "[03:14:03] Проверка стратегий: 11 из 24 работают.",
            "[03:14:03] Выбрана стратегия: FAKE TLS AUTO ALT.",
            "[03:14:04] Discord не обрабатывается Zapret — трафик идёт через GearUP.",
        ]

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
            "tray": icon_button("⇩", self.hide_to_tray, "Свернуть в трей"),
            "minimize": icon_button("—", self.minimize_window, "Свернуть"),
            "close": icon_button("✕", self.quit_app, "Закрыть", danger=True),
        }
        self.header_buttons["minimize"].configure(font=self._fonts["small"])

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
        page.grid_rowconfigure(2, weight=1)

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

        # 3. Блок стратегий
        scard = ctk.CTkFrame(page, corner_radius=CARD_RADIUS, fg_color=p["card"], border_width=0)
        scard.grid(row=2, column=0, sticky="nsew")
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
        rows = [s for s in self.strategies if (not self.only_working or s.ok)]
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

        if s.ok:
            badge_text = f"{(s.ms or 0) / 1000:.1f} с"
            badge_fg, badge_color = p["green_bg"], p["green"]
            tip_text = f"Проверена: {s.tested} · {(s.ms or 0) / 1000:.1f} с"
        else:
            badge_text = "Ошибка"
            badge_fg, badge_color = p["red_bg"], p["red"]
            tip_text = f"Проверена: {s.tested} · не работает"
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
        if self.auto_busy or sid == self.selected_id:
            return
        self.hide_tooltip()
        self.selected_id = sid
        self._refresh_strategies()
        self._refresh_status_ui()

    def _launch_strategy(self, sid: str) -> None:
        if self.auto_busy:
            return
        self.hide_tooltip()
        if any(s.sid == sid for s in self.strategies):
            was_running = self.running
            self.selected_id = sid
            self.running = True
            name = self.strategy().name
            if was_running:
                self._log(f"Переключение на стратегию: {name} (демо).")
            else:
                self._log(f"Запуск обхода: {name} (демо).")
            self._refresh_strategies()
            self._refresh_status_ui()

    def _on_main_click(self) -> None:
        if self.auto_busy:
            return
        self.hide_tooltip()
        if self.running:
            self.running = False
            self._log("Обход остановлен (демо).")
        else:
            self.running = True
            self._log(f"Обход запущен: {self.strategy().name} (демо).")
        self._refresh_status_ui()

    def _on_auto_click(self) -> None:
        if self.auto_busy:
            return
        self.hide_tooltip()
        self.auto_busy = True
        self._log("Автоподбор: ищу рабочую стратегию…")
        self._refresh_status_ui()
        self.auto_after = self.after(1100, self._finish_auto)

    def _finish_auto(self) -> None:
        self.auto_after = None
        if not self.winfo_exists():
            return
        self.auto_busy = False
        working = [s for s in self.strategies if s.ok]
        if working:
            best = min(working, key=lambda s: (s.ms if s.ms is not None else 999999))
            self.selected_id = best.sid
            self.running = True
            self._log(f"Автоподбор выбрал: {best.name} ({(best.ms or 0) / 1000:.1f} с).")
        else:
            self._log("Автоподбор: рабочих стратегий нет.")
        self._refresh_strategies()
        self._refresh_status_ui()

    def _refresh_status_ui(self) -> None:
        if not hasattr(self, "main_btn") or not self.main_btn.winfo_exists():
            return
        p = self.pal
        self.strategy_label.configure(text=self.strategy().name)
        if self.auto_busy:
            self.dot_label.configure(text_color=p["accent"])
            self.status_label.configure(text="Подбор…", text_color=p["text"])
            self.main_btn.configure(
                state="disabled", text="▶ Запустить", fg_color=p["accent"],
                hover_color=p["accent_hover"], text_color=p["accent_text"],
                text_color_disabled=p["faint"],
            )
            self.auto_btn.configure(text="Подбор…", state="disabled", text_color_disabled=p["faint"])
        elif self.running:
            self.dot_label.configure(text_color=p["green"])
            self.status_label.configure(text="Работает", text_color=p["text"])
            self.main_btn.configure(
                state="normal", text="■ Остановить", fg_color=p["red_btn"],
                hover_color=p["red_btn_hover"], text_color="#FFFFFF",
            )
            self.auto_btn.configure(text="⚡ Автоподбор", state="normal")
        else:
            self.dot_label.configure(text_color=p["grey"])
            self.status_label.configure(text="Остановлено", text_color=p["text"])
            self.main_btn.configure(
                state="normal", text="▶ Запустить", fg_color=p["accent"],
                hover_color=p["accent_hover"], text_color=p["accent_text"],
            )
            self.auto_btn.configure(text="⚡ Автоподбор", state="normal")

    def _on_discord_switch(self) -> None:
        value = bool(self.discord_switch.get())
        if value == self.discord_on:
            self._refresh_discord_ui()
            return
        self.discord_on = value
        self._log(
            "Discord: трафик обрабатывается Zapret (демо)."
            if value
            else "Discord: трафик идёт через GearUP, Zapret его не трогает (демо)."
        )
        self._refresh_discord_ui()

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

    def _on_filter_switch(self) -> None:
        self.only_working = bool(self.filter_switch.get())
        self._log(
            "Фильтр: показаны только рабочие стратегии."
            if self.only_working
            else "Фильтр: показаны все стратегии."
        )
        if self.only_working and not self.strategy().ok:
            working = [s for s in self.strategies if s.ok]
            if working:
                self.selected_id = working[0].sid
                self._refresh_status_ui()
        self._refresh_strategies()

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
        if action == "choose":
            try:
                chosen = filedialog.askdirectory(parent=self, title="Выберите папку стратегий zapret")
            except Exception:
                chosen = ""
            if chosen:
                self._log(f"Выбрана папка стратегий: {chosen} (демо: список не пересканируется).")
            else:
                self._log("Выбор папки отменён.")
        elif action == "find":
            self._log("Автопоиск: найдена папка zapret-discord-youtube-2.0.0 (демо).")
        elif action == "embedded":
            self._log("Выбраны встроенные стратегии (24 шт., демо).")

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
        raw = self.boost_entry.get()
        host = normalize_domain(raw)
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
        self.boost_entry.delete(0, "end")
        self._log(f"Добавлено в Boost: {host} (демо).")
        self._refresh_boost_rows()

    def _reset_entry_border(self) -> None:
        try:
            if self.boost_entry.winfo_exists():
                self.boost_entry.configure(border_color=self.pal["entry_bg"])
        except Exception:
            pass

    def _remove_boost(self, host: str) -> None:
        if host in self.boost_domains:
            self.boost_domains.remove(host)
            self._log(f"Удалено из Boost: {host}")
            self._refresh_boost_rows()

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
        line = f"[{datetime.now():%H:%M:%S}] {msg}"
        self.logs.append(line)
        if len(self.logs) > 500:
            self.logs = self.logs[-500:]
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
        self.theme = "light" if self.theme == "dark" else "dark"
        self.pal = THEMES[self.theme]
        ctk.set_appearance_mode(self.theme)
        self.hide_tooltip()
        self._close_popup()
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
        self.overrideredirect(False)
        self.iconify()
        self.bind("<Map>", self._on_map_restore, add="+")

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
        candidates = [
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

    def hide_to_tray(self) -> None:
        self.hide_tooltip()
        self._close_popup()
        if not TRAY_AVAILABLE:
            self.minimize_window()
            self._log("Трей недоступен (pystray/Pillow) — окно свёрнуто в панель задач.")
            return
        if self.tray_icon is None:
            try:
                menu = pystray.Menu(
                    pystray.MenuItem("Открыть Zapret Lite", lambda _icon, _item: self._tray_queue.put("show"), default=True),
                    pystray.MenuItem("Выход", lambda _icon, _item: self._tray_queue.put("quit")),
                )
                self.tray_icon = pystray.Icon("ZapretLiteCTK", self._tray_image(), APP_TITLE, menu)
                threading.Thread(
                    target=self._run_tray, daemon=True, name="ZapretLiteCTKTray"
                ).start()
            except Exception as exc:  # noqa: BLE001
                self.tray_icon = None
                self.minimize_window()
                self._log(f"Трей недоступен: {exc}")
                return
        self._hidden_in_tray = True
        self.withdraw()
        self._log("Окно свёрнуто в трей (демо).")
        try:
            self.tray_icon.notify(
                "Zapret Lite свёрнут в трей. Двойной клик по значку — открыть окно.", APP_TITLE
            )
        except Exception:
            pass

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
                elif cmd == "quit":
                    self.quit_app()
                    return
        except queue.Empty:
            pass
        if not self._quitting:
            try:
                self.after(150, self._poll_tray_queue)
            except Exception:
                pass

    def _restore_from_tray(self) -> None:
        self._hidden_in_tray = False
        try:
            self.deiconify()
            self.state("normal")
            self.lift()
            self.focus_force()
            self._apply_window_shape()
        except Exception:
            pass

    def quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self.hide_tooltip()
        self._close_popup()
        if self.auto_after is not None:
            try:
                self.after_cancel(self.auto_after)
            except Exception:
                pass
            self.auto_after = None
        icon = self.tray_icon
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
    app = ZapretApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
