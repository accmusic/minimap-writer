# -*- coding: utf-8 -*-
"""
Minimap Writer - пишет слова на миникарте Dota 2 рисованием мышью.

Запуск: python main.py  (или двойной клик по start.bat)
"""

import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import drawer
import font
import layout
import updater

if sys.platform != "win32":
    print("Программа работает только в Windows.")
    sys.exit(1)

import ctypes  # noqa: E402
import winput  # noqa: E402

# В версии .exe настройки лежат рядом с exe, чтобы обновление их не стирало
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")

DEFAULT_PRESETS = [
    {"text": "GG WP", "hotkey": ""},
    {"text": "Спасибо", "hotkey": ""},
    {"text": "Вард плз", "hotkey": ""},
    {"text": "Смок", "hotkey": ""},
    {"text": "Рошан", "hotkey": ""},
    {"text": "Назад!", "hotkey": ""},
    {"text": "Пуш", "hotkey": ""},
    {"text": "Сорри", "hotkey": ""},
]

DEFAULT_CONFIG = {
    "minimap": None,          # [left, top, width, height] в пикселях экрана
    "wheel_key": "7",         # клавиша колеса фраз
    "draw_key": "ctrl",       # в Dota рисование: Ctrl + ЛКМ
    "speed": 7,
    "chars_per_line": 5,      # размер: сколько букв помещается на ширину карты
    "chat_key": "8",          # клавиша чата
    "chat_mode": "live",      # live - рисовать сразу при наборе, enter - по Enter
    "thickness": 1,           # 1 - обычная линия, 2-3 - обвести ещё раз (медленнее)
    "fade_seconds": 7.0,      # через сколько линия на миникарте гаснет сама (замерено в Dota)
    "tuning": {},             # тонкая настройка скорости (см. drawer.py)
    "margin": 0.08,
    "valign": "center",
    "move_method": "sendinput",
    "restore_cursor": True,
    "calib_key": "F8",
    "presets": DEFAULT_PRESETS,
}

WHEEL_MAX = 8
PENDING_MAX = 3          # сколько фраз можно "заказать" наперёд
WHEEL_DEADZONE = 28      # ближе к центру - ничего не выбрано
TAP_TIME = 0.25          # короче - режим "нажал и отпустил"
ARROWS8 = ["↑", "↗", "→", "↘", "↓", "↙", "←", "↖"]
CHAT_MODE_RU = {"live": "Рисовать сразу при наборе", "enter": "Рисовать по Enter (подгон под размер)"}
VALIGN_RU = {"center": "По центру", "top": "Сверху", "bottom": "Снизу"}
DRAW_KEY_RU = {"ctrl": "Ctrl (по умолчанию)", "alt": "Alt", "shift": "Shift", "none": "Без клавиши"}
MOVE_RU = {"sendinput": "SendInput (обычно)", "setcursorpos": "SetCursorPos (если первый не рисует)"}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            messagebox.showwarning("Настройки", "Не удалось прочитать config.json:\n%s\nИспользую стандартные." % e)
    return cfg


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


def guess_minimap():
    """Примерное положение миникарты (левый нижний угол). Лучше откалибровать."""
    w, h = winput.screen_size()
    size = int(h * 0.245)
    pad = int(h * 0.006)
    return [pad, h - size - pad, size, size]


class WinBackend:
    def __init__(self, cfg):
        self.method = cfg.get("move_method", "sendinput")
        self.draw_key = winput.DRAW_KEYS.get(cfg.get("draw_key", "ctrl"))

    def move_to(self, x, y):
        winput.move_to(x, y, self.method)

    def mouse_left(self, down):
        winput.mouse_left(down)

    def key(self, down):
        winput.key(self.draw_key, down)

    def cursor_pos(self):
        return winput.cursor_pos()


# ---------------------------------------------------------------- колесо
class WheelOverlay:
    """
    Колесо фраз поверх игры: тёмная ручка-джойстик в центре и фразы вокруг,
    белым жирным текстом с тенью. Выбранная фраза подсвечивается,
    а шарик в центре смещается в её сторону.
    Окно никогда не прячется по-настоящему (чтобы не отбирать фокус у Dota):
    оно просто становится невидимым и уезжает за край экрана.
    """

    KEY_COLOR = "#010203"
    W, H = 1100, 380
    RX, RY = 175, 135          # эллипс, по которому стоят фразы
    FONT = ("Segoe UI", 15, "bold")
    TEXT = "#f4f4f4"
    TEXT_SEL = "#ffc83d"

    def __init__(self, root):
        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.attributes("-transparentcolor", self.KEY_COLOR)
        self.top.attributes("-alpha", 0.0)
        self.top.geometry("%dx%d+-4000+-4000" % (self.W, self.H))
        self.canvas = tk.Canvas(self.top, width=self.W, height=self.H,
                                bg=self.KEY_COLOR, highlightthickness=0)
        self.canvas.pack()
        self.labels = []
        self.n = 0
        self.top.update_idletasks()
        self.hwnd = ctypes.windll.user32.GetAncestor(self.top.winfo_id(), 2)
        GWL_EXSTYLE = -20
        style = ctypes.windll.user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        style |= 0x80000 | 0x20 | 0x08000000 | 0x80 | 0x8  # layered, click-through, no-activate, toolwindow, topmost
        ctypes.windll.user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style)
        self.visible = False

    @staticmethod
    def _poly(cx, cy, r, n, rot=0.0):
        pts = []
        for i in range(n):
            a = math.radians(rot + i * 360.0 / n)
            pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
        return pts

    def _knob(self, cx, cy):
        c = self.canvas
        # внешняя восьмиугольная "шайба" с гранями
        c.create_polygon(self._poly(cx, cy, 70, 8, 22.5), fill="#23272e", outline="#0c0d10", width=3)
        c.create_polygon(self._poly(cx, cy, 62, 8, 22.5), fill="#343a43", outline="#4d5561", width=1)
        # кольцо
        c.create_oval(cx - 50, cy - 50, cx + 50, cy + 50, fill="#1a1d22", outline="#8e97a3", width=3)
        c.create_oval(cx - 42, cy - 42, cx + 42, cy + 42, fill="#2a2f37", outline="#14161a", width=2)
        # указатель направления (появляется при выборе)
        self.pointer = c.create_polygon(0, 0, 0, 0, 0, 0, fill=self.TEXT_SEL, outline="", state="hidden")
        # шарик-джойстик
        self.ball_shadow = c.create_oval(0, 0, 0, 0, fill="#0d0f12", outline="")
        self.ball = c.create_oval(0, 0, 0, 0, fill="#6f7884", outline="#c9d0d8", width=2)
        self.ball_glint = c.create_oval(0, 0, 0, 0, fill="#dfe5ec", outline="")
        self._place_ball(0, 0)

    def _place_ball(self, ox, oy):
        c, cx, cy, r = self.canvas, self.W / 2, self.H / 2, 17
        x, y = cx + ox, cy + oy
        c.coords(self.ball_shadow, x - r + 2, y - r + 4, x + r + 2, y + r + 4)
        c.coords(self.ball, x - r, y - r, x + r, y + r)
        c.coords(self.ball_glint, x - 9, y - 11, x - 1, y - 5)

    def build(self, presets):
        c = self.canvas
        c.delete("all")
        self.labels = []
        self.n = len(presets)
        cx, cy = self.W / 2, self.H / 2
        self._knob(cx, cy)
        for i, p in enumerate(presets):
            a = math.radians(i * 360.0 / self.n)      # 0 = вверх, по часовой
            sx, sy = math.sin(a), -math.cos(a)
            x = cx + self.RX * sx
            y = cy + self.RY * sy
            if sx > 0.3:
                anchor = "w"
                x -= 40 * abs(sy)
            elif sx < -0.3:
                anchor = "e"
                x += 40 * abs(sy)
            else:
                anchor = "center"
            text = p["text"].replace("|", " ")
            if len(text) > 24:
                text = text[:23] + "…"
            shadows = [c.create_text(x + dx, y + dy, text=text, font=self.FONT, fill="#000000", anchor=anchor)
                       for dx, dy in ((2, 2), (1, 2), (2, 1), (-1, 1), (1, -1))]
            main = c.create_text(x, y, text=text, font=self.FONT, fill=self.TEXT, anchor=anchor)
            self.labels.append((main, shadows))

    def show(self, cx, cy):
        x, y = int(cx - self.W / 2), int(cy - self.H / 2)
        # Позицию задаём через Tk (иначе Tk возвращает окно обратно за край экрана),
        # а поверх всех окон без активации делаем через SetWindowPos:
        # SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
        self.top.geometry("+%d+%d" % (x, y))
        self.top.update_idletasks()
        ctypes.windll.user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x2 | 0x1 | 0x10 | 0x40)
        self.top.attributes("-alpha", 1.0)
        self.visible = True

    def hide(self):
        self.top.attributes("-alpha", 0.0)
        self.top.geometry("+-4000+-4000")
        self.visible = False

    def highlight(self, idx):
        c = self.canvas
        for i, (main, _) in enumerate(self.labels):
            c.itemconfigure(main, fill=self.TEXT_SEL if i == idx else self.TEXT)
        if idx is None or not self.n:
            self._place_ball(0, 0)
            c.itemconfigure(self.pointer, state="hidden")
            return
        a = math.radians(idx * 360.0 / self.n)
        sx, sy = math.sin(a), -math.cos(a)
        self._place_ball(sx * 16, sy * 16)
        cx, cy = self.W / 2, self.H / 2
        tip = (cx + sx * 66, cy + sy * 66)
        px, py = -sy, sx
        b1 = (cx + sx * 53 + px * 9, cy + sy * 53 + py * 9)
        b2 = (cx + sx * 53 - px * 9, cy + sy * 53 - py * 9)
        c.coords(self.pointer, *tip, *b1, *b2)
        c.itemconfigure(self.pointer, state="normal")
        c.tag_raise(self.pointer)


class ChatOverlay:
    """Строка чата поверх игры. Не забирает фокус: текст ловит перехват клавиатуры."""

    W, H = 700, 74

    def __init__(self, root):
        self.root = root
        self.top = tk.Toplevel(root)
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.attributes("-alpha", 0.0)
        self.top.configure(bg="#11151a")
        self.top.geometry("%dx%d+-4000+-4000" % (self.W, self.H))
        frame = tk.Frame(self.top, bg="#11151a", highlightthickness=2, highlightbackground="#e0a42a")
        frame.pack(fill="both", expand=True)
        self.lbl = tk.Label(frame, text="", bg="#11151a", fg="#ffffff", anchor="w",
                            font=("Segoe UI", 16, "bold"), padx=12)
        self.lbl.pack(fill="x", pady=(6, 0))
        self.hint = tk.Label(frame, text="", bg="#11151a", fg="#9aa3ad", anchor="w",
                             font=("Segoe UI", 9), padx=12)
        self.hint.pack(fill="x")
        self.top.update_idletasks()
        self.hwnd = ctypes.windll.user32.GetAncestor(self.top.winfo_id(), 2)
        style = ctypes.windll.user32.GetWindowLongW(self.hwnd, -20)
        style |= 0x80000 | 0x20 | 0x08000000 | 0x80 | 0x8
        ctypes.windll.user32.SetWindowLongW(self.hwnd, -20, style)
        self.base_hint = ""

    def show(self, live):
        sw, sh = winput.screen_size()
        x, y = int(sw / 2 - self.W / 2), int(sh * 0.68)
        self.base_hint = ("Буквы рисуются сразу. " if live else "Нарисую после Enter. ") + \
            "Enter — готово · Esc — отмена · клавиши сейчас не идут в игру"
        self.hint.configure(text=self.base_hint, fg="#9aa3ad")
        self.top.geometry("+%d+%d" % (x, y))
        self.top.update_idletasks()
        ctypes.windll.user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x2 | 0x1 | 0x10 | 0x40)
        self.top.attributes("-alpha", 0.92)

    def set_text(self, text):
        self.lbl.configure(text="Миникарта:  " + text + "▌")

    def flash(self, msg):
        self.hint.configure(text=msg, fg="#ffc83d")
        self.root.after(900, lambda: self.hint.configure(text=self.base_hint, fg="#9aa3ad"))

    def hide(self):
        self.top.attributes("-alpha", 0.0)
        self.top.geometry("+-4000+-4000")


# ---------------------------------------------------------------- диалог фразы
class PresetDialog(tk.Toplevel):
    def __init__(self, master, title, text="", hotkey="", preset_index=None):
        super().__init__(master)
        self.preset_index = preset_index
        self.title(title)
        self.resizable(False, False)
        self.result = None
        self.transient(master)
        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Фраза (символ | — перенос на новую строку):").pack(anchor="w")
        self.e_text = ttk.Entry(frm, width=42, font=("Segoe UI", 11))
        self.e_text.insert(0, text)
        self.e_text.pack(fill="x", pady=(2, 10))
        ttk.Label(frm, text="Своя горячая клавиша (необязательно, рисует сразу):").pack(anchor="w")
        krow = ttk.Frame(frm)
        krow.pack(fill="x", pady=(2, 10))
        self.e_key = ttk.Combobox(krow, values=[""] + winput.HOTKEY_EXAMPLES, width=20)
        self.e_key.set(hotkey)
        self.e_key.pack(side="left")
        self.b_capture = ttk.Button(krow, text="Назначить…", command=self.capture)
        self.b_capture.pack(side="left", padx=6)
        ttk.Button(krow, text="Убрать", command=lambda: self.e_key.set("")).pack(side="left")
        btns = ttk.Frame(frm)
        btns.pack(fill="x")
        ttk.Button(btns, text="Сохранить", command=self.ok).pack(side="right")
        ttk.Button(btns, text="Отмена", command=self.destroy).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.e_text.focus_set()
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass

    def capture(self):
        self.master.capture_key(lambda k: k is not None and self.winfo_exists() and self.e_key.set(k),
                                button=self.b_capture)

    def ok(self):
        text = self.e_text.get().strip()
        key = self.e_key.get().strip()
        if not text:
            messagebox.showwarning("Фраза", "Впиши фразу.", parent=self)
            return
        bad = layout.unsupported_chars(text)
        if bad:
            if not messagebox.askyesno("Фраза", "Эти символы не нарисуются и будут пропущены: %s\nСохранить так?"
                                       % " ".join(bad), parent=self):
                return
        if key and not winput.parse_hotkey(key):
            messagebox.showwarning("Клавиша", "Не понимаю клавишу «%s».\nПримеры: Num1, F6, Mouse4, Ctrl+Shift+1" % key,
                                   parent=self)
            return
        if key:
            clash = self.master.key_owner(key, skip_preset=self.preset_index)
            if clash:
                messagebox.showwarning("Клавиша", "«%s» уже занята: %s" % (key, clash), parent=self)
                return
        self.result = {"text": text, "hotkey": key}
        self.destroy()


# ---------------------------------------------------------------- приложение
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Minimap Writer %s — текст на миникарте Dota 2" % updater.VERSION)
        self.minsize(760, 560)
        self.cfg = load_config()
        if not self.cfg.get("minimap"):
            self.cfg["minimap"] = guess_minimap()
            self.minimap_guessed = True
        else:
            self.minimap_guessed = False

        self.events = queue.Queue()
        self.drawing = False
        self.board = layout.MapBoard()   # какие надписи сейчас видны на карте
        self.pending = []          # очередь фраз (text, delay), максимум PENDING_MAX
        self.cur_item = None       # надпись, которая рисуется сейчас
        self._retry_id = None
        self.wheel_after_draw = False
        self.wheel = None          # состояние открытого колеса
        self.calib_step = 0
        self.calib_p1 = None
        self.capturing = False
        self.chat = None

        self._build_ui()
        self.overlay = WheelOverlay(self)
        self.chat_overlay = ChatOverlay(self)
        self.chat_kb = winput.ChatKeyboard(lambda kind, val: self.events.put(("chatkey", kind, val)))
        self.poller = winput.HotkeyPoller(lambda tag, ev, vks: self.events.put(("key", tag, ev, vks)))
        self.refresh_all()
        self.after(8, self._pump)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        if updater.is_frozen() and self.cfg.get("auto_update_check", True):
            self.after(1500, self.check_updates)

    # ---------- интерфейс ----------
    def _build_ui(self):
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)

        # Миникарта
        top = ttk.LabelFrame(root, text="1. Миникарта", padding=8)
        top.pack(fill="x")
        self.lbl_map = ttk.Label(top, text="")
        self.lbl_map.pack(side="left")
        ttk.Button(top, text="Проверить: обвести рамку", command=self.test_frame).pack(side="right")
        ttk.Button(top, text="Калибровка", command=self.start_calibration).pack(side="right", padx=6)

        mid = ttk.Frame(root)
        mid.pack(fill="both", expand=True, pady=8)

        # Заготовки
        left = ttk.LabelFrame(mid, text="2. Мои фразы (первые 8 — в колесе)", padding=8)
        left.pack(side="left", fill="both", expand=True)
        cols = ("wheel", "text", "key")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", height=10, selectmode="browse")
        self.tree.heading("wheel", text="Колесо")
        self.tree.heading("text", text="Фраза")
        self.tree.heading("key", text="Своя клавиша")
        self.tree.column("wheel", width=60, anchor="center", stretch=False)
        self.tree.column("text", width=230)
        self.tree.column("key", width=100, anchor="center", stretch=False)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.update_preview())
        self.tree.bind("<Double-1>", lambda e: self.edit_preset())
        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=(6, 0))
        ttk.Button(btns, text="Добавить", command=self.add_preset).pack(side="left")
        ttk.Button(btns, text="Изменить", command=self.edit_preset).pack(side="left", padx=4)
        ttk.Button(btns, text="Удалить", command=self.delete_preset).pack(side="left")
        ttk.Button(btns, text="▲", width=3, command=lambda: self.move_preset(-1)).pack(side="left", padx=(10, 0))
        ttk.Button(btns, text="▼", width=3, command=lambda: self.move_preset(1)).pack(side="left", padx=2)
        ttk.Button(btns, text="Нарисовать (через 3 с)", command=self.draw_selected_delayed).pack(side="right")

        quick = ttk.Frame(left)
        quick.pack(fill="x", pady=(8, 0))
        ttk.Label(quick, text="Быстрый текст:").pack(side="left")
        self.e_quick = ttk.Entry(quick)
        self.e_quick.pack(side="left", fill="x", expand=True, padx=4)
        self.e_quick.bind("<KeyRelease>", lambda e: self.update_preview(use_quick=True))
        ttk.Button(quick, text="В список", command=self.quick_to_list).pack(side="left")
        ttk.Button(quick, text="Нарисовать (3 с)", command=self.draw_quick_delayed).pack(side="left", padx=(4, 0))

        # Предпросмотр
        right = ttk.LabelFrame(mid, text="Как будет на миникарте", padding=8)
        right.pack(side="left", fill="y", padx=(8, 0))
        self.canvas = tk.Canvas(right, width=240, height=240, bg="#0d1a12", highlightthickness=1,
                                highlightbackground="#444")
        self.canvas.pack()
        self.lbl_prev = ttk.Label(right, text="", justify="left", wraplength=240)
        self.lbl_prev.pack(anchor="w", pady=(6, 0))

        # Настройки
        st = ttk.LabelFrame(root, text="3. Настройки", padding=8)
        st.pack(fill="x")
        ttk.Label(st, text="Клавиша колеса:").grid(row=0, column=0, sticky="w")
        wrow = ttk.Frame(st)
        wrow.grid(row=0, column=1, sticky="w", padx=(4, 16))
        self.cb_wheel = ttk.Combobox(wrow, values=winput.HOTKEY_EXAMPLES, width=12)
        self.cb_wheel.pack(side="left")
        self.b_wheel = ttk.Button(wrow, text="Назначить…", command=lambda: self.capture_setting("wheel_key", self.b_wheel))
        self.b_wheel.pack(side="left", padx=(4, 0))
        self.cb_wheel.bind("<<ComboboxSelected>>", lambda e: self.apply_settings())
        self.cb_wheel.bind("<FocusOut>", lambda e: self.apply_settings())
        self.cb_wheel.bind("<Return>", lambda e: self.apply_settings())

        ttk.Label(st, text="Рисование в Dota:").grid(row=0, column=2, sticky="w")
        self.cb_draw = ttk.Combobox(st, values=list(DRAW_KEY_RU.values()), state="readonly", width=18)
        self.cb_draw.grid(row=0, column=3, sticky="w", padx=(4, 16))
        self.cb_draw.bind("<<ComboboxSelected>>", lambda e: self.apply_settings())

        ttk.Label(st, text="Скорость:").grid(row=0, column=4, sticky="w")
        self.sc_speed = tk.Scale(st, from_=1, to=10, orient="horizontal", length=120, showvalue=True,
                                 command=lambda v: self.apply_settings())
        self.sc_speed.grid(row=0, column=5, sticky="w")

        ttk.Label(st, text="Размер: букв на ширину карты:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.sp_size = ttk.Spinbox(st, from_=3, to=14, width=6, command=self.apply_settings)
        self.sp_size.grid(row=1, column=1, sticky="w", padx=(4, 16), pady=(6, 0))
        self.sp_size.bind("<FocusOut>", lambda e: self.apply_settings())
        self.sp_size.bind("<Return>", lambda e: self.apply_settings())

        ttk.Label(st, text="Где писать:").grid(row=1, column=2, sticky="w", pady=(6, 0))
        ttk.Label(st, text="Толщина:").grid(row=2, column=2, sticky="w", pady=(6, 0))
        self.cb_thick = ttk.Combobox(st, values=["1 (быстро)", "2 (в 2 раза дольше)", "3 (в 3 раза дольше)"],
                                     state="readonly", width=18)
        self.cb_thick.grid(row=2, column=3, sticky="w", padx=(4, 16), pady=(6, 0))
        self.cb_thick.bind("<<ComboboxSelected>>", lambda e: self.apply_settings())
        self.cb_valign = ttk.Combobox(st, values=list(VALIGN_RU.values()), state="readonly", width=18)
        self.cb_valign.grid(row=1, column=3, sticky="w", padx=(4, 16), pady=(6, 0))
        self.cb_valign.bind("<<ComboboxSelected>>", lambda e: self.apply_settings())

        ttk.Label(st, text="Мышь:").grid(row=1, column=4, sticky="w", pady=(6, 0))
        self.cb_move = ttk.Combobox(st, values=list(MOVE_RU.values()), state="readonly", width=30)
        self.cb_move.grid(row=1, column=5, sticky="w", pady=(6, 0))
        self.cb_move.bind("<<ComboboxSelected>>", lambda e: self.apply_settings())

        ttk.Label(st, text="Клавиша чата:").grid(row=3, column=0, sticky="w", pady=(6, 0))
        hrow = ttk.Frame(st)
        hrow.grid(row=3, column=1, sticky="w", padx=(4, 16), pady=(6, 0))
        self.lbl_chat = ttk.Label(hrow, text="", width=12)
        self.lbl_chat.pack(side="left")
        self.b_chat = ttk.Button(hrow, text="Назначить…", command=lambda: self.capture_setting("chat_key", self.b_chat))
        self.b_chat.pack(side="left", padx=(4, 0))
        ttk.Label(st, text="Чат:").grid(row=3, column=2, sticky="w", pady=(6, 0))
        self.cb_chat_mode = ttk.Combobox(st, values=list(CHAT_MODE_RU.values()), state="readonly", width=34)
        self.cb_chat_mode.grid(row=3, column=3, columnspan=3, sticky="w", padx=(4, 0), pady=(6, 0))
        self.cb_chat_mode.bind("<<ComboboxSelected>>", lambda e: self.apply_settings())

        ttk.Label(st, text="Клавиша калибровки:").grid(row=2, column=0, sticky="w", pady=(6, 0))
        crow = ttk.Frame(st)
        crow.grid(row=2, column=1, sticky="w", padx=(4, 16), pady=(6, 0))
        self.lbl_calib = ttk.Label(crow, text="", width=12)
        self.lbl_calib.pack(side="left")
        self.b_calib = ttk.Button(crow, text="Назначить…", command=lambda: self.capture_setting("calib_key", self.b_calib))
        self.b_calib.pack(side="left", padx=(4, 0))

        self.status = tk.StringVar()
        bar = ttk.Label(root, textvariable=self.status, foreground="#1a5fb4", font=("Segoe UI", 10, "bold"))
        bar.pack(fill="x", pady=(8, 0))

        upd = ttk.Frame(root)
        upd.pack(fill="x", pady=(4, 0))
        self.lbl_ver = ttk.Label(upd, text="Версия %s" % updater.VERSION, foreground="#666")
        self.lbl_ver.pack(side="left")
        self.b_update = ttk.Button(upd, text="Проверить обновления", command=lambda: self.check_updates(manual=True))
        self.b_update.pack(side="right")
        self.update_info = None

    def refresh_all(self):
        c = self.cfg
        self._loading = True
        self.cb_wheel.set(c["wheel_key"])
        self.lbl_calib.configure(text=c["calib_key"])
        self.lbl_chat.configure(text=c["chat_key"])
        self.cb_chat_mode.set(CHAT_MODE_RU.get(c["chat_mode"], CHAT_MODE_RU["live"]))
        self.cb_draw.set(DRAW_KEY_RU.get(c["draw_key"], DRAW_KEY_RU["ctrl"]))
        self.sc_speed.set(c["speed"])
        self.sp_size.set(c["chars_per_line"])
        self.cb_thick.current(max(0, min(2, int(c.get("thickness", 1)) - 1)))
        self.cb_valign.set(VALIGN_RU.get(c["valign"], VALIGN_RU["center"]))
        self.cb_move.set(MOVE_RU.get(c["move_method"], MOVE_RU["sendinput"]))
        self._loading = False
        self.refresh_presets()
        self.refresh_map_label()
        self.rebind()
        self.set_idle_status()

    def set_idle_status(self):
        if self.minimap_guessed:
            self.status.set("Миникарта стоит «на глаз». Нажми «Калибровка», чтобы буквы точно попали на карту.")
        else:
            self.status.set("Готово. В игре зажми «%s», наведи на фразу, отпусти. Esc — остановить."
                            % self.cfg["wheel_key"])

    def refresh_map_label(self):
        l, t, w, h = self.cfg["minimap"]
        extra = "  (примерно, не откалибровано)" if self.minimap_guessed else ""
        self.lbl_map.configure(text="Левый верхний угол: %d, %d   Размер: %d×%d%s" % (l, t, w, h, extra))

    def refresh_presets(self, select=None):
        self.tree.delete(*self.tree.get_children())
        presets = self.cfg["presets"]
        n = min(len(presets), WHEEL_MAX)
        for i, p in enumerate(presets):
            if i < n:
                wheel = ARROWS8[i] if n == 8 else "%d" % (i + 1)
            else:
                wheel = "—"
            self.tree.insert("", "end", iid=str(i), values=(wheel, p["text"], p.get("hotkey", "")))
        if presets:
            sel = select if select is not None else 0
            sel = max(0, min(sel, len(presets) - 1))
            self.tree.selection_set(str(sel))
            self.tree.see(str(sel))
        self.overlay_needs_build = True
        self.update_preview()

    def rebind(self):
        b = [(self.cfg["wheel_key"], "wheel"), (self.cfg["chat_key"], "chat"), ("Esc", "esc")]
        for i, p in enumerate(self.cfg["presets"]):
            if p.get("hotkey"):
                b.append((p["hotkey"], ("preset", i)))
        if self.calib_step:
            b.append((self.cfg["calib_key"], "calib"))
        # во время калибровки клавиша калибровки главнее
        if self.calib_step:
            b = [x for x in b if x[1] == "calib" or x[0] != self.cfg["calib_key"]]
        bad = self.poller.set_bindings(b) if hasattr(self, "poller") else []
        if bad:
            self.status.set("Не понял клавиши: %s" % ", ".join(bad))

    def apply_settings(self):
        if getattr(self, "_loading", True):
            return
        c = self.cfg
        wk = self.cb_wheel.get().strip()
        if wk and winput.parse_hotkey(wk) and not self.key_owner(wk, skip_setting="wheel_key"):
            c["wheel_key"] = wk
        else:
            self.cb_wheel.set(c["wheel_key"])
        self.lbl_calib.configure(text=c["calib_key"])
        inv = {v: k for k, v in DRAW_KEY_RU.items()}
        c["draw_key"] = inv.get(self.cb_draw.get(), "ctrl")
        c["speed"] = int(self.sc_speed.get())
        c["thickness"] = self.cb_thick.current() + 1 if self.cb_thick.current() >= 0 else 1
        try:
            c["chars_per_line"] = max(3, min(14, int(float(self.sp_size.get()))))
        except ValueError:
            self.sp_size.set(c["chars_per_line"])
        inv = {v: k for k, v in CHAT_MODE_RU.items()}
        c["chat_mode"] = inv.get(self.cb_chat_mode.get(), "live")
        inv = {v: k for k, v in VALIGN_RU.items()}
        c["valign"] = inv.get(self.cb_valign.get(), "center")
        inv = {v: k for k, v in MOVE_RU.items()}
        c["move_method"] = inv.get(self.cb_move.get(), "sendinput")
        save_config(c)
        self.rebind()
        self.update_preview()
        if not self.drawing and not self.calib_step:
            self.set_idle_status()

    # ---------- обновления ----------
    def check_updates(self, manual=False):
        if self.update_info:
            self.install_update()
            return
        self.b_update.configure(state="disabled", text="Проверяю…")

        def work():
            try:
                info = updater.check_latest()
                self.events.put(("update_checked", info, None, manual))
            except Exception as e:
                self.events.put(("update_checked", None, e, manual))

        threading.Thread(target=work, daemon=True).start()

    def _on_update_checked(self, info, err, manual):
        self.b_update.configure(state="normal")
        if info:
            self.update_info = info
            self.b_update.configure(text="Обновить до %s" % info[0])
            self.lbl_ver.configure(text="Версия %s · есть новая: %s" % (updater.VERSION, info[0]),
                                   foreground="#c05000")
            if manual:
                self.install_update()
            return
        self.b_update.configure(text="Проверить обновления")
        if manual:
            if err:
                messagebox.showwarning("Обновления", "Не удалось проверить обновления:\n%s" % err)
            else:
                messagebox.showinfo("Обновления", "У тебя последняя версия (%s)." % updater.VERSION)

    def install_update(self):
        ver, url, notes = self.update_info
        if not updater.is_frozen():
            messagebox.showinfo("Обновления", "Есть версия %s. Скачай её здесь:\n%s" % (ver, updater.RELEASES_PAGE))
            return
        text = "Установить версию %s?\nПрограмма скачает её, перезапустится, настройки и фразы сохранятся." % ver
        if notes.strip():
            text += "\n\nЧто нового:\n" + notes.strip()[:600]
        if not messagebox.askyesno("Обновление", text):
            return
        self.b_update.configure(state="disabled", text="Скачиваю…")

        def progress(done, total):
            if total:
                self.events.put(("status", "Скачиваю обновление… %d%%" % (done * 100 // total)))

        def work():
            try:
                updater.download_and_restart(url, progress)
                self.events.put(("update_ready",))
            except Exception as e:
                self.events.put(("update_failed", e))

        threading.Thread(target=work, daemon=True).start()

    # ---------- переназначение клавиш ----------
    def key_owner(self, key, skip_setting=None, skip_preset=None):
        """Кто уже использует эту клавишу (строка) или None."""
        p = winput.parse_hotkey(key)
        if not p:
            return None
        norm = (sorted(p[0]), p[1])

        def same(other):
            q = winput.parse_hotkey(other or "")
            return bool(q) and (sorted(q[0]), q[1]) == norm

        if skip_setting != "wheel_key" and same(self.cfg["wheel_key"]):
            return "колесо фраз"
        if skip_setting != "chat_key" and same(self.cfg["chat_key"]):
            return "чат"
        if skip_setting != "calib_key" and same(self.cfg["calib_key"]):
            return "калибровка"
        for i, pr in enumerate(self.cfg["presets"]):
            if i != skip_preset and same(pr.get("hotkey")):
                return "фраза «%s»" % pr["text"]
        if norm == ([], 0x1B):
            return "Esc (остановка)"
        return None

    def capture_key(self, on_done, button=None):
        """Ждёт нажатия клавиши в фоне, потом вызывает on_done(название или None)."""
        if self.capturing or self.drawing:
            return
        self.capturing = True
        old = button.cget("text") if button else None
        if button:
            button.configure(text="Нажми клавишу…")
        self.status.set("Нажми клавишу или кнопку мыши (можно с Ctrl/Alt/Shift). Esc — отмена.")

        def work():
            key = winput.capture_hotkey()
            self.events.put(("captured", key, on_done, button, old))

        threading.Thread(target=work, daemon=True).start()

    def capture_setting(self, name, button):
        def done(key):
            if not key:
                return
            clash = self.key_owner(key, skip_setting=name)
            if clash:
                messagebox.showwarning("Клавиша", "«%s» уже занята: %s" % (key, clash), parent=self)
                return
            self.cfg[name] = key
            save_config(self.cfg)
            self._loading = True
            self.cb_wheel.set(self.cfg["wheel_key"])
            self.lbl_calib.configure(text=self.cfg["calib_key"])
            self.lbl_chat.configure(text=self.cfg["chat_key"])
            self._loading = False
            self.rebind()
            self.status.set("Назначено: %s" % key)
        self.capture_key(done, button)

    # ---------- заготовки ----------
    def selected_index(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def add_preset(self, text=""):
        d = PresetDialog(self, "Новая фраза", text=text)
        self.wait_window(d)
        if d.result:
            self.cfg["presets"].append(d.result)
            save_config(self.cfg)
            self.refresh_presets(select=len(self.cfg["presets"]) - 1)
            self.rebind()

    def edit_preset(self):
        i = self.selected_index()
        if i is None:
            return
        p = self.cfg["presets"][i]
        d = PresetDialog(self, "Изменить фразу", text=p["text"], hotkey=p.get("hotkey", ""), preset_index=i)
        self.wait_window(d)
        if d.result:
            self.cfg["presets"][i] = d.result
            save_config(self.cfg)
            self.refresh_presets(select=i)
            self.rebind()

    def delete_preset(self):
        i = self.selected_index()
        if i is None:
            return
        del self.cfg["presets"][i]
        save_config(self.cfg)
        self.refresh_presets(select=i)
        self.rebind()

    def move_preset(self, d):
        i = self.selected_index()
        ps = self.cfg["presets"]
        if i is None or not (0 <= i + d < len(ps)):
            return
        ps[i], ps[i + d] = ps[i + d], ps[i]
        save_config(self.cfg)
        self.refresh_presets(select=i + d)
        self.rebind()

    def quick_to_list(self):
        t = self.e_quick.get().strip()
        if t:
            self.add_preset(text=t)

    # ---------- предпросмотр ----------
    def update_preview(self, use_quick=False):
        text = ""
        if use_quick:
            text = self.e_quick.get()
        if not text.strip():
            i = self.selected_index()
            if i is not None and i < len(self.cfg["presets"]):
                text = self.cfg["presets"][i]["text"]
        c = self.canvas
        c.delete("all")
        l, t, w, h = self.cfg["minimap"]
        k = 230.0 / max(w, h)
        pw, ph = w * k, h * k
        ox, oy = (240 - pw) / 2, (240 - ph) / 2
        c.create_rectangle(ox, oy, ox + pw, oy + ph, outline="#3c5a44")
        strokes, letter_px = layout.layout(text, (l, t, w, h), self.cfg["margin"],
                                           self.letter_cap(), self.cfg["valign"])
        for st in strokes:
            pts = []
            for x, y in st:
                pts += [ox + (x - l) * k, oy + (y - t) * k]
            if len(pts) >= 4:
                c.create_line(*pts, fill="#ffd400", width=2)
        if strokes:
            secs = drawer.estimate_seconds(strokes, self.cfg["speed"], self.cfg.get("tuning"))
            msg = "Высота букв: %d px · штрихов: %d · ~%.1f с" % (letter_px, len(strokes), secs)
            if letter_px < 12:
                msg += "\nМелковато — сократи фразу или раздели «|»."
            msg += "\nВ чате буквы будут по %d px." % layout.cap_px_for(self.cfg["minimap"], self.cfg["margin"],
                                                                       self.cfg["chars_per_line"])
            bad = layout.unsupported_chars(text)
            if bad:
                msg += "\nПропущу символы: " + " ".join(bad)
            self.lbl_prev.configure(text=msg)
        else:
            self.lbl_prev.configure(text="")

    # ---------- события клавиш ----------
    def _pump(self):
        try:
            while True:
                ev = self.events.get_nowait()
                self._handle(ev)
        except queue.Empty:
            pass
        if self.wheel:
            self._track_wheel()
        self.after(8, self._pump)

    def _handle(self, ev):
        kind = ev[0]
        if kind == "status":
            self.status.set(ev[1])
            return
        if kind == "done":
            self.drawing = False
            self.status.set(ev[1])
            self._draw_finished(ev[2] if len(ev) > 2 else True)
            return
        if kind == "update_checked":
            self._on_update_checked(ev[1], ev[2], ev[3])
            return
        if kind == "update_ready":
            self.status.set("Перезапускаю с новой версией…")
            self.after(300, self.on_close)
            return
        if kind == "update_failed":
            self.b_update.configure(state="normal", text="Обновить до %s" % self.update_info[0])
            messagebox.showerror("Обновление", "Не получилось обновиться:\n%s" % ev[1])
            self.set_idle_status()
            return
        if kind == "captured":
            _, key, on_done, button, old = ev
            self.capturing = False
            try:
                if button and button.winfo_exists():
                    button.configure(text=old)
            except tk.TclError:
                pass
            self.set_idle_status()
            if key is None:
                self.status.set("Назначение отменено.")
            on_done(key)
            return
        if self.capturing:
            return
        if kind == "chatkey":
            self.chat_key_event(ev[1], ev[2])
            return
        if kind == "chat_done":
            self.chat_finished()
            return
        _, tag, action, vks = ev
        if self.chat:
            return
        if tag == "chat" and action == "down":
            if not self.drawing and not self.wheel and not self.calib_step:
                self.open_chat()
            return
        if tag == "calib" and action == "down":
            self.calib_point()
        elif tag == "esc" and action == "down":
            if self.pending or self._retry_id:
                self.clear_pending("Очередь фраз очищена.")
            self.wheel_after_draw = False
            if self.wheel:
                self.close_wheel()
            if self.calib_step:
                self.calib_step = 0
                self.rebind()
                self.status.set("Калибровка отменена.")
        elif tag == "wheel":
            self.wheel_key(action)
        elif isinstance(tag, tuple) and tag[0] == "preset" and action == "down":
            if not self.wheel and not self.calib_step:
                self.draw_preset(tag[1])

    # ---------- размер ----------
    def letter_cap(self):
        return layout.cap_px_for(self.cfg["minimap"], self.cfg["margin"], self.cfg["chars_per_line"])

    # ---------- чат ----------
    def open_chat(self):
        live = self.cfg.get("chat_mode", "live") == "live"
        self.drawing = True
        self.chat = {
            "live": live, "text": "", "items": [], "open": True, "abort": False,
            "grid": layout.LiveGrid(self.cfg["minimap"], self.cfg["margin"], self.cfg["chars_per_line"]),
            "queue": queue.Queue(),
        }
        self.chat_kb.start()
        self.chat_overlay.show(live)
        self.chat_overlay.set_text("")
        self.status.set("Чат открыт: пиши, Enter — готово, Esc — отмена.")
        if live:
            cfg = dict(self.cfg)
            threading.Thread(target=self._chat_worker, args=(self.chat, cfg), daemon=True).start()

    def chat_key_event(self, kind, value):
        ch = self.chat
        if not ch or not ch["open"]:
            return
        if kind == "char":
            for c in value:
                ch["text"] += c
                if ch["live"]:
                    g = ch["grid"]
                    before = (g.x, g.line)
                    item = {"ch": c, "strokes": drawer.thicken(g.add(c), self.cfg.get("thickness", 1)), "before": before, "state": "queued"}
                    ch["items"].append(item)
                    ch["queue"].put(item)
        elif kind == "back":
            if not ch["text"]:
                return
            if ch["live"]:
                live_items = [i for i in ch["items"] if i["state"] != "cancelled"]
                if live_items and live_items[-1]["state"] == "queued":
                    it = live_items[-1]
                    it["state"] = "cancelled"
                    ch["grid"].x, ch["grid"].line = it["before"]
                    ch["text"] = ch["text"][:-1]
                else:
                    self.chat_overlay.flash("уже нарисовано")
                    return
            else:
                ch["text"] = ch["text"][:-1]
        elif kind == "enter":
            self.close_chat(send=True)
            return
        elif kind == "esc":
            self.close_chat(send=False)
            return
        self.chat_overlay.set_text(ch["text"])

    def close_chat(self, send):
        ch = self.chat
        ch["open"] = False
        self.chat_kb.stop()
        self.chat_overlay.hide()
        if not send:
            ch["abort"] = True
            for it in ch["items"]:
                if it["state"] == "queued":
                    it["state"] = "cancelled"
        if ch["live"]:
            ch["queue"].put(None)   # воркер дорисует очередь и завершится
            if not send:
                self.status.set("Чат отменён.")
            return
        # режим "по Enter": рисуем всю фразу целиком, подогнав размер
        self.chat = None
        self.drawing = False
        if send and ch["text"].strip():
            self.draw_text(ch["text"].strip())
        else:
            self.set_idle_status()
            if self.pending:
                self._try_next()

    def chat_finished(self):
        ch = self.chat
        self.chat = None
        self.drawing = False
        if ch and ch.get("live") and ch.get("text", "").strip() and not ch.get("abort"):
            # живой чат пишет на всю карту: пока не погаснет, новые фразы ждут
            l, t, w, h = self.cfg["minimap"]
            self.board.items.append({"text": ch["text"], "y0": t, "y1": t + h,
                                     "expires": time.time() + float(self.cfg.get("fade_seconds", 7.0))})
        self.set_idle_status()
        if self.pending:
            self._try_next()

    def _chat_worker(self, ch, cfg):
        d = drawer.Drawer(WinBackend(cfg), cfg["speed"], cfg.get("tuning"))
        restore = cfg.get("restore_cursor", True)
        try:
            while True:
                try:
                    item = ch["queue"].get(timeout=0.3)
                except queue.Empty:
                    if d.active:
                        d.end(restore)          # пауза в наборе - отпускаем Ctrl и мышь
                    continue
                if item is None:
                    break
                if item["state"] == "cancelled" or ch["abort"]:
                    continue
                item["state"] = "drawing"
                if item["strokes"]:
                    if not d.active:
                        winput.wait_keys_released([0x11, 0x12], timeout=1.0)
                        d.begin()
                    for st in item["strokes"]:
                        if ch["abort"] or not d.stroke(st, lambda: ch["abort"]):
                            break
                item["state"] = "done"
        except Exception as e:
            self.events.put(("status", "Ошибка при рисовании: %s" % e))
        finally:
            d.end(restore)
            self.events.put(("chat_done",))

    # ---------- колесо ----------
    def wheel_presets(self):
        return self.cfg["presets"][:WHEEL_MAX]

    def wheel_key(self, action):
        if self.calib_step:
            return
        if self.drawing:
            # Пока рисуем, курсор занят миникартой - колесо откроем сразу после
            if action == "down" and self.wheel is None and not self.chat:
                self.wheel_after_draw = True
                self.status.set("Колесо откроется, как только закончу рисовать…")
            return
        if action == "down":
            if self.wheel is None:
                self.open_wheel()
            elif self.wheel["mode"] == "tap":
                self.select_wheel()
        elif action == "up" and self.wheel and self.wheel["mode"] == "hold":
            if time.time() - self.wheel["t0"] < TAP_TIME:
                self.wheel["mode"] = "tap"   # быстро нажал-отпустил: колесо ждёт второго нажатия
            else:
                self.select_wheel()

    def open_wheel(self):
        if not self.wheel_presets():
            self.status.set("Список фраз пуст — добавь хотя бы одну.")
            return
        if getattr(self, "overlay_needs_build", True):
            self.overlay.build(self.wheel_presets())
            self.overlay_needs_build = False
        cx, cy = winput.cursor_pos()
        self.wheel = {"cx": cx, "cy": cy, "t0": time.time(), "mode": "hold", "sel": None}
        self.overlay.highlight(None)
        self.overlay.show(cx, cy)

    def _track_wheel(self):
        x, y = winput.cursor_pos()
        dx, dy = x - self.wheel["cx"], self.wheel["cy"] - y
        sel = None
        if math.hypot(dx, dy) >= WHEEL_DEADZONE:
            n = len(self.wheel_presets())
            ang = math.degrees(math.atan2(dy, dx))       # 90 = вверх
            step = 360.0 / n
            sel = int(round(((90 - ang) % 360) / step)) % n
        if sel != self.wheel["sel"]:
            self.wheel["sel"] = sel
            self.overlay.highlight(sel)

    def select_wheel(self):
        self._track_wheel()
        sel = self.wheel["sel"]
        self.close_wheel()
        if sel is not None:
            self.draw_preset(sel)

    def close_wheel(self):
        self.overlay.hide()
        self.wheel = None

    # ---------- рисование ----------
    def draw_preset(self, idx, delay=0.0):
        if 0 <= idx < len(self.cfg["presets"]):
            self.draw_text(self.cfg["presets"][idx]["text"], delay)

    def draw_selected_delayed(self):
        i = self.selected_index()
        if i is not None:
            self.draw_preset(i, delay=3.0)

    def draw_quick_delayed(self):
        t = self.e_quick.get().strip()
        if t:
            self.draw_text(t, 3.0)

    def draw_text(self, text, delay=0.0, strokes=None):
        if strokes is not None:
            # готовые штрихи (рамка) - рисуем как есть, если свободно
            if self.drawing:
                return
            self._start_draw(strokes, text, delay, None)
            return
        self.request_text(text, delay)

    # Несколько фраз подряд: вторая фраза пишется выше/ниже видимой первой,
    # а если её выбрали, пока первая ещё рисуется, - сразу после неё.
    def request_text(self, text, delay=0.0):
        text = text.strip()
        if not text:
            return
        label = text.replace("|", " ")
        now = time.time()
        if self.board.visible(text, now):
            self.status.set("«%s» уже на карте." % label)
            return
        k = layout.MapBoard.key(text)
        if any(layout.MapBoard.key(t) == k for t, _ in self.pending):
            return
        if len(self.pending) >= PENDING_MAX:
            self.status.set("Очередь полная (%d), «%s» пропущено." % (PENDING_MAX, label))
            return
        self.pending.append((text, delay))
        if self.drawing:
            self.status.set("Рисую… дальше: %s" % self._pending_labels())
        else:
            self._try_next()

    def _pending_labels(self):
        return ", ".join("«%s»" % t.replace("|", " ") for t, _ in self.pending)

    def clear_pending(self, msg=None):
        self.pending = []
        if self._retry_id:
            self.after_cancel(self._retry_id)
            self._retry_id = None
        if msg:
            self.status.set(msg)

    def _try_next(self):
        self._retry_id = None
        if self.drawing or self.chat or not self.pending:
            return
        text, delay = self.pending[0]
        now = time.time()
        placed = self.board.place(text, self.cfg["minimap"], self.cfg["margin"], self.letter_cap(), now)
        if placed is None:
            until = self.board.busy_until(now)
            wait = max(0.2, until - now) if until else 0.5
            self.status.set("Жду, пока исчезнет прошлая надпись… (%.0f с) очередь: %s"
                            % (math.ceil(wait), self._pending_labels()))
            self._retry_id = self.after(int(wait * 1000) + 50, self._try_next)
            return
        self.pending.pop(0)
        strokes = drawer.thicken(placed[0], self.cfg.get("thickness", 1))
        item = self.board.add(text, placed[0])
        self._start_draw(strokes, text.replace("|", " "), delay, item)

    def _start_draw(self, strokes, label, delay, item):
        if not strokes:
            return
        self.drawing = True
        self.cur_item = item
        cfg = dict(self.cfg)
        threading.Thread(target=self._draw_worker, args=(strokes, cfg, delay, label), daemon=True).start()

    def _draw_finished(self, ok):
        item, self.cur_item = self.cur_item, None
        if item is not None:
            if ok:
                self.board.finish(item, time.time(), float(self.cfg.get("fade_seconds", 7.0)))
            else:
                self.board.items = [i for i in self.board.items if i is not item]
        if not ok:
            self.clear_pending()
        if self.wheel_after_draw:
            self.wheel_after_draw = False
            p = winput.parse_hotkey(self.cfg.get("wheel_key", ""))
            if p and self.wheel is None and not self.pending:
                self.open_wheel()
                if self.wheel and not winput.is_pressed(p[1]):
                    self.wheel["mode"] = "tap"   # уже отпустил - колесо ждёт второго нажатия
                return
        if self.pending:
            self._try_next()

    def _draw_worker(self, strokes, cfg, delay, label):
        try:
            if delay:
                end = time.time() + delay
                while time.time() < end:
                    self.events.put(("status", "Переключись в игру! Рисую через %d…" % math.ceil(end - time.time())))
                    time.sleep(0.2)
                    if winput.is_pressed(winput.VK_ESCAPE):
                        self.events.put(("done", "Отменено.", False))
                        return
            # Пока зажаты Ctrl/Alt/Shift пользователя — ждём, иначе игра поймёт рисование иначе
            winput.wait_keys_released([0x10, 0x11, 0x12, 0x01], timeout=1.5)
            self.events.put(("status", "Рисую «%s»… (Esc — стоп)" % label))
            ok = drawer.Drawer(WinBackend(cfg), cfg["speed"], cfg.get("tuning")).draw(
                strokes,
                should_abort=lambda: winput.is_pressed(winput.VK_ESCAPE),
                restore_cursor=cfg.get("restore_cursor", True))
            self.events.put(("done", ("Нарисовано: «%s»" % label) if ok else "Остановлено (Esc).", ok))
        except Exception as e:
            self.events.put(("done", "Ошибка при рисовании: %s" % e, False))

    def test_frame(self):
        l, t, w, h = self.cfg["minimap"]
        m = 0.04
        x1, y1, x2, y2 = l + w * m, t + h * m, l + w * (1 - m), t + h * (1 - m)
        strokes = [[(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]]
        self.draw_text("рамка", 3.0, strokes=strokes)

    # ---------- калибровка ----------
    def start_calibration(self):
        if self.drawing:
            return
        self.calib_step = 1
        self.rebind()
        self.status.set("Калибровка: зайди в игру (можно демо-героя), наведи курсор на ЛЕВЫЙ ВЕРХНИЙ "
                        "угол миникарты и нажми %s." % self.cfg["calib_key"])

    def calib_point(self):
        p = winput.cursor_pos()
        if self.calib_step == 1:
            self.calib_p1 = p
            self.calib_step = 2
            self.status.set("Теперь наведи на ПРАВЫЙ НИЖНИЙ угол миникарты и нажми %s." % self.cfg["calib_key"])
        elif self.calib_step == 2:
            (x1, y1), (x2, y2) = self.calib_p1, p
            self.calib_step = 0
            self.rebind()
            l, t = min(x1, x2), min(y1, y2)
            w, h = abs(x2 - x1), abs(y2 - y1)
            if w < 40 or h < 40:
                self.status.set("Слишком маленькая область (%d×%d). Попробуй ещё раз." % (w, h))
                return
            self.cfg["minimap"] = [l, t, w, h]
            self.minimap_guessed = False
            save_config(self.cfg)
            self.refresh_map_label()
            self.update_preview()
            self.status.set("Миникарта сохранена: %d×%d. Можно нажать «Проверить: обвести рамку»." % (w, h))

    def on_close(self):
        try:
            self.apply_settings()
        except Exception:
            pass
        self.poller.stop()
        winput.precise_timer(False)
        self.destroy()


def main():
    winput.set_dpi_aware()
    winput.precise_timer(True)
    updater.cleanup_leftovers()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
