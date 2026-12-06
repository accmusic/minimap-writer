# -*- coding: utf-8 -*-
"""
Проверка без окна программы:
  python test_draw.py "GG WP" LEFT TOP WIDTH HEIGHT [скорость] [ctrl|alt|none] [sendinput|setcursorpos]
      [--chars 5] [--live] [--tune '{"px_per_ms": 1.5, "seg_min_ms": 40}']
  --chars: сколько букв на ширину карты (размер), --live: раскладка как в живом чате,
  --tune: переопределить тайминги (см. drawer.timings).
Переключает на окно Dota 2 и рисует текст на миникарте.
Текст "РАМКА" обводит рамку по краю миникарты.
"""
import ctypes
import sys
import time

import drawer
import layout
import winput


def focus_dota():
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, "Dota 2")
    if hwnd:
        user32.ShowWindow(hwnd, 9)
        # трюк, чтобы Windows разрешила сменить активное окно
        winput.key((0xA4, 0x38), True)
        winput.key((0xA4, 0x38), False)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.5)
    return hwnd


def main():
    import json
    winput.set_dpi_aware()
    winput.precise_timer(True)
    args = sys.argv[1:]
    chars, live, tune = 5, False, None
    if "--chars" in args:
        i = args.index("--chars"); chars = int(args[i + 1]); del args[i:i + 2]
    if "--live" in args:
        args.remove("--live"); live = True
    if "--tune" in args:
        i = args.index("--tune"); tune = json.loads(args[i + 1]); del args[i:i + 2]
    sys.argv = [sys.argv[0]] + args
    text = sys.argv[1]
    rect = tuple(int(v) for v in sys.argv[2:6])
    speed = int(sys.argv[6]) if len(sys.argv) > 6 else 7
    dkey = sys.argv[7] if len(sys.argv) > 7 else "ctrl"
    method = sys.argv[8] if len(sys.argv) > 8 else "sendinput"
    if text.upper() == "РАМКА":
        l, t, w, h = rect
        m = 0.04
        strokes = [[(l + w * m, t + h * m), (l + w * (1 - m), t + h * m),
                    (l + w * (1 - m), t + h * (1 - m)), (l + w * m, t + h * (1 - m)), (l + w * m, t + h * m)]]
    elif live:
        g = layout.LiveGrid(rect, 0.08, chars)
        strokes = [st for ch in text for st in g.add(ch)]
        print("live letter px:", round(g.letter_px, 1), "strokes:", len(strokes))
    else:
        strokes, px = layout.layout(text, rect, 0.08, layout.cap_px_for(rect, 0.08, chars), "center")
        print("letter px:", round(px, 1), "strokes:", len(strokes))
    print("dota hwnd:", focus_dota(), "screen:", winput.screen_size())

    class B:
        def move_to(self, x, y): winput.move_to(x, y, method)
        def mouse_left(self, d): winput.mouse_left(d)
        def key(self, d): winput.key(winput.DRAW_KEYS[dkey], d)
        def cursor_pos(self): return winput.cursor_pos()

    t0 = time.time()
    print("estimate: %.2fs" % drawer.estimate_seconds(strokes, speed, tune))
    ok = drawer.Drawer(B(), speed, tune).draw(strokes, lambda: winput.is_pressed(winput.VK_ESCAPE))
    print("done ok=%s in %.2fs" % (ok, time.time() - t0))


if __name__ == "__main__":
    main()
