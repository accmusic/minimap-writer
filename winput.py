# -*- coding: utf-8 -*-
"""
Эмуляция мыши/клавиатуры и глобальные горячие клавиши для Windows.
Только стандартная библиотека (ctypes), ничего ставить не нужно.
"""

import ctypes
import os
import ctypes.wintypes as wt
import threading
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x4000

VK_ESCAPE = 0x1B


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wt.UINT


def set_dpi_aware():
    """Чтобы координаты были в настоящих пикселях даже при масштабе 125%/150%."""
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def precise_timer(enable=True):
    """Точность time.sleep() ~1 мс вместо ~15 мс."""
    try:
        winmm = ctypes.WinDLL("winmm")
        (winmm.timeBeginPeriod if enable else winmm.timeEndPeriod)(1)
    except Exception:
        pass


def _send(inp):
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def cursor_pos():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def move_to(x, y, method="sendinput"):
    x, y = int(round(x)), int(round(y))
    if method == "setcursorpos":
        user32.SetCursorPos(x, y)
        return
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi.dx = int(round((x - vx) * 65535 / max(vw - 1, 1)))
    inp.mi.dy = int(round((y - vy) * 65535 / max(vh - 1, 1)))
    inp.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    _send(inp)


def mouse_left(down):
    inp = INPUT(type=INPUT_MOUSE)
    inp.mi.dwFlags = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
    _send(inp)


# Клавиша-модификатор для рисования: (VK, scan-код)
DRAW_KEYS = {
    "ctrl": (0xA2, 0x1D),
    "alt": (0xA4, 0x38),
    "shift": (0xA0, 0x2A),
    "none": None,
}


# Модификаторы, которые сейчас зажала сама программа (Ctrl при рисовании):
# горячие клавиши не должны считать их «лишними», иначе 7 во время
# рисования выглядит как Ctrl+7 и не срабатывает.
HELD_BY_US = set()
_GENERIC = {0xA0: 0x10, 0xA1: 0x10, 0xA2: 0x11, 0xA3: 0x11, 0xA4: 0x12, 0xA5: 0x12}


def key(vk_scan, down):
    if not vk_scan:
        return
    vk, scan = vk_scan
    for v in (vk, _GENERIC.get(vk)):
        if v:
            (HELD_BY_US.add if down else HELD_BY_US.discard)(v)
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki.wVk = vk
    inp.ki.wScan = scan
    inp.ki.dwFlags = KEYEVENTF_SCANCODE | (0 if down else KEYEVENTF_KEYUP)
    _send(inp)


def is_pressed(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def wait_keys_released(vks, timeout=2.0):
    """Ждём, пока пользователь отпустит клавиши горячей комбинации."""
    end = time.time() + timeout
    while time.time() < end:
        if not any(is_pressed(v) for v in vks):
            return
        time.sleep(0.01)


# ---------------- горячие клавиши ----------------
# Клавиши опрашиваются ~100 раз в секунду через GetAsyncKeyState.
# Так работают и обычные клавиши, и боковые кнопки мыши, и мы знаем,
# когда клавишу ОТПУСТИЛИ (нужно для колеса фраз).

_VK_NAMES = {}
for i in range(1, 25):
    _VK_NAMES["F%d" % i] = 0x6F + i
for i in range(10):
    _VK_NAMES[str(i)] = 0x30 + i
    _VK_NAMES["NUM%d" % i] = 0x60 + i
for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    _VK_NAMES[c] = ord(c)
_VK_NAMES.update({
    "NUM*": 0x6A, "NUM+": 0x6B, "NUM-": 0x6D, "NUM.": 0x6E, "NUM/": 0x6F,
    "INSERT": 0x2D, "DELETE": 0x2E, "HOME": 0x24, "END": 0x23,
    "PAGEUP": 0x21, "PAGEDOWN": 0x22, "PAUSE": 0x13, "SCROLLLOCK": 0x91,
    "CAPSLOCK": 0x14, "TAB": 0x09, "SPACE": 0x20, "ESC": 0x1B,
    "`": 0xC0, "Ё": 0xC0, "TILDE": 0xC0,
    "MOUSE3": 0x04, "MOUSE4": 0x05, "MOUSE5": 0x06,
})
_MODS = {"CTRL": 0x11, "CONTROL": 0x11, "ALT": 0x12, "SHIFT": 0x10}

HOTKEY_EXAMPLES = (
    ["`", "Mouse4", "Mouse5", "Mouse3", "CapsLock"]
    + ["Num%d" % i for i in range(10)]
    + ["F%d" % i for i in range(5, 13)]
    + ["Ctrl+Shift+%d" % i for i in range(1, 10)]
)


def parse_hotkey(text):
    """'Ctrl+Shift+1' -> (список VK модификаторов, VK клавиши) или None."""
    if not text or not text.strip():
        return None
    t = text.replace(" ", "").upper()
    plus_key = t.endswith("NUM+")
    if plus_key:
        t = t[:-4].rstrip("+")
    parts = [p for p in t.split("+") if p]
    mods, vk = [], None
    if plus_key:
        vk = _VK_NAMES["NUM+"]
    for p in parts:
        if p in _MODS:
            mods.append(_MODS[p])
        elif p in _VK_NAMES and vk is None:
            vk = _VK_NAMES[p]
        else:
            return None
    if vk is None:
        return None
    return mods, vk


class HotkeyPoller:
    """
    Следит за клавишами в фоне. callback(tag, "down"|"up", vks)
    вызывается из фонового потока.
    """

    def __init__(self, callback, interval=0.008):
        self.callback = callback
        self.interval = interval
        self._bindings = []
        self._lock = threading.Lock()
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def set_bindings(self, bindings):
        """bindings: список (строка_клавиши, tag). Возвращает нераспознанные строки."""
        parsed, bad = [], []
        for text, tag in bindings:
            p = parse_hotkey(text)
            if p:
                # [моды, vk, tag, нажата_ли]
                parsed.append([p[0], p[1], tag, is_pressed(p[1])])
            elif text and text.strip():
                bad.append(text)
        # Сначала проверяем комбинации с бОльшим числом модификаторов
        parsed.sort(key=lambda b: -len(b[0]))
        with self._lock:
            self._bindings = parsed
        return bad

    def stop(self):
        self._stop = True

    def _run(self):
        while not self._stop:
            with self._lock:
                bindings = list(self._bindings)
            fired_vks = set()
            for b in bindings:
                mods, vk, tag, was_down = b[:4]
                down = is_pressed(vk)
                if down and not was_down:
                    b[3] = True
                    if vk in fired_vks:
                        continue
                    if all(is_pressed(m) for m in mods):
                        # без модификаторов срабатываем, только если
                        # не зажато ничего лишнего (Ctrl+1 != 1)
                        extra = [m for m in (0x11, 0x12, 0x10)
                                 if m not in mods and m not in HELD_BY_US and is_pressed(m)]
                        if not mods and extra:
                            continue
                        fired_vks.add(vk)
                        b.append(True)  # пометка "это нажатие наше"
                        self.callback(tag, "down", mods + [vk])
                elif not down and was_down:
                    b[3] = False
                    if len(b) > 4:
                        del b[4:]
                        self.callback(tag, "up", mods + [vk])
            time.sleep(self.interval)


# ---------------- запись клавиши "нажми, чтобы назначить" ----------------

def _display_names():
    names = {}
    for i in range(1, 25):
        names[0x6F + i] = "F%d" % i
    for i in range(10):
        names[0x30 + i] = str(i)
        names[0x60 + i] = "Num%d" % i
    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        names[ord(c)] = c
    names.update({
        0x6A: "Num*", 0x6B: "Num+", 0x6D: "Num-", 0x6E: "Num.", 0x6F: "Num/",
        0x2D: "Insert", 0x2E: "Delete", 0x24: "Home", 0x23: "End",
        0x21: "PageUp", 0x22: "PageDown", 0x13: "Pause", 0x91: "ScrollLock",
        0x14: "CapsLock", 0x09: "Tab", 0x20: "Space", 0xC0: "`",
        0x04: "Mouse3", 0x05: "Mouse4", 0x06: "Mouse5",
    })
    return names


KEY_DISPLAY = _display_names()


def capture_hotkey(timeout=10.0, should_cancel=lambda: False):
    """
    Ждёт, пока пользователь нажмёт клавишу (можно с Ctrl/Alt/Shift),
    и возвращает её название, например 'Ctrl+F5' или 'Mouse4'.
    Esc или таймаут -> None.
    """
    # сначала дождаться, пока всё отпущено (например, кнопка мыши после клика)
    wait_keys_released(list(KEY_DISPLAY) + [0x01, 0x02, VK_ESCAPE], timeout=1.5)
    end = time.time() + timeout
    while time.time() < end and not should_cancel():
        if is_pressed(VK_ESCAPE):
            wait_keys_released([VK_ESCAPE])
            return None
        for vk, name in KEY_DISPLAY.items():
            if is_pressed(vk):
                mods = [m for m, v in (("Ctrl", 0x11), ("Alt", 0x12), ("Shift", 0x10)) if is_pressed(v)]
                wait_keys_released([vk], timeout=3)
                return "+".join(mods + [name])
        time.sleep(0.01)
    return None


# ---------------- перехват клавиатуры для чата ----------------
# Пока открыт чат, нажатия НЕ доходят до игры (иначе буквы Q/W/E... кастовали бы
# способности), а превращаются в текст с учётом раскладки (рус/англ).
# Модификаторы (Shift/Ctrl/Alt/Win, CapsLock) пропускаются, чтобы работали
# заглавные и переключение раскладки. Наши собственные нажатия (Ctrl при
# рисовании) помечены как injected и тоже пропускаются.

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
LLKHF_INJECTED = 0x10
LRESULT = ctypes.c_ssize_t
_PASS_VKS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x14, 0x90}


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD)
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = (ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = (ctypes.c_void_p,)
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowThreadProcessId.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
user32.GetKeyboardLayout.restype = ctypes.c_void_p
user32.ToUnicodeEx.argtypes = (wt.UINT, wt.UINT, ctypes.c_char_p, ctypes.c_wchar_p, ctypes.c_int,
                               wt.UINT, ctypes.c_void_p)
kernel32.GetModuleHandleW.restype = ctypes.c_void_p


def _vk_to_text(vk, scan, shift=None):
    state = (ctypes.c_ubyte * 256)()
    if is_pressed(0x10) if shift is None else shift:
        state[0x10] = 0x80
    if user32.GetKeyState(0x14) & 1:
        state[0x14] = 0x01
    fg = user32.GetForegroundWindow()
    tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    hkl = user32.GetKeyboardLayout(tid)
    buf = ctypes.create_unicode_buffer(8)
    n = user32.ToUnicodeEx(vk, scan, ctypes.cast(state, ctypes.c_char_p), buf, 8, 0x4, hkl)
    if n > 0:
        return buf.value[:n]
    return ""


class ChatKeyboard:
    """callback(kind, value): kind = "char" | "enter" | "esc" | "back". Вызывается из потока хука."""

    # Для отладки/автотестов: MW_CHAT_ACCEPT_INJECTED=1 - принимать и
    # программные нажатия (SendInput). По умолчанию выключено.
    ACCEPT_INJECTED = os.environ.get("MW_CHAT_ACCEPT_INJECTED") == "1"

    def __init__(self, callback):
        self.callback = callback
        self._thread = None
        self._tid = None
        self._mods = set()                  # ФИЗИЧЕСКИ зажатые модификаторы
        self._swallowed = set()             # клавиши, чьё нажатие мы проглотили
        self._proc = HOOKPROC(self._hook)   # ссылку держим, иначе сборщик мусора её удалит

    def _phys(self, *vks):
        return any(v in self._mods for v in vks)

    def _hook(self, code, wparam, lparam):
        if code == 0:
            kb = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            injected = kb.flags & LLKHF_INJECTED
            vk = kb.vkCode
            down = wparam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            if vk in _PASS_VKS:
                # Свои модификаторы считаем сами: пока программа рисует, она сама
                # держит Ctrl (injected), и GetAsyncKeyState показал бы "Ctrl зажат" -
                # тогда набранные буквы улетели бы в игру как Ctrl+буква.
                if not injected:
                    (self._mods.add if down else self._mods.discard)(vk)
            elif not injected or self.ACCEPT_INJECTED:
                # Ctrl/Alt + клавиша (например Alt+Shift, Ctrl+V) не трогаем
                if self._phys(0x11, 0xA2, 0xA3, 0x12, 0xA4, 0xA5):
                    return user32.CallNextHookEx(None, code, wparam, lparam)
                if not down:
                    # Отпускание проглатываем только для тех клавиш, чьё нажатие
                    # проглотили сами. Иначе (например, клавиша чата, нажатая ещё
                    # до открытия) игра так и не узнала бы, что клавишу отпустили.
                    if vk in self._swallowed:
                        self._swallowed.discard(vk)
                        return 1
                    return user32.CallNextHookEx(None, code, wparam, lparam)
                self._swallowed.add(vk)
                if down:
                    try:
                        if vk == 0x0D:
                            self.callback("enter", None)
                        elif vk == 0x1B:
                            self.callback("esc", None)
                        elif vk == 0x08:
                            self.callback("back", None)
                        else:
                            txt = _vk_to_text(vk, kb.scanCode, self._phys(0x10, 0xA0, 0xA1))
                            if txt and txt.isprintable():
                                self.callback("char", txt)
                    except Exception:
                        pass
                return 1   # проглатываем: игра это нажатие не увидит
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._mods = {v for v in (0x10, 0xA0, 0xA1) if is_pressed(v)}
        self._swallowed = set()
        ready = threading.Event()

        def run():
            self._tid = kernel32.GetCurrentThreadId()
            hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
            ready.set()
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
            if hook:
                user32.UnhookWindowsHookEx(hook)

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        ready.wait(1)

    def stop(self):
        if self._thread and self._thread.is_alive() and self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(1)
        self._thread = None
        self._tid = None
