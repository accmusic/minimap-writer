# -*- coding: utf-8 -*-
"""Превращает штрихи в движения мыши."""

import math
import time

END_NUDGE_PX = 4           # Dota теряет последнюю точку, если курсор не сдвинуть ещё на пару пикселей

# Значения по умолчанию для скорости 7. Подобраны на живой Dota 2:
# она берёт точку линии примерно раз в тик и сглаживает, поэтому
# угол надо "подержать", а прямой отрезок можно вести быстро,
# но не быстрее, чем за пару тиков.
# Любое значение можно переопределить в config.json -> "tuning".
TUNING_KEYS = ("px_per_ms", "seg_min_ms", "vertex_ms", "pen_ms", "start_hold_ms", "end_hold_ms", "step_px")


def _nudge(st):
    """Точка на END_NUDGE_PX назад вдоль последнего отрезка (вперёд нельзя: линия вылезет)."""
    if len(st) < 2:
        x, y = st[-1]
        return x + END_NUDGE_PX, y
    (x1, y1), (x2, y2) = st[-2], st[-1]
    d = math.hypot(x2 - x1, y2 - y1) or 1.0
    k = min(END_NUDGE_PX, d * 0.5) / d
    return x2 - (x2 - x1) * k, y2 - (y2 - y1) * k


def timings(speed, tune=None):
    """speed 1..10 -> словарь таймингов (мс и px). tune переопределяет отдельные значения."""
    s = max(1, min(10, int(speed)))
    # Скорость 7 подобрана в демо Dota 2 (2560x1440, миникарта 347 px):
    # "ИДУ МИД" на всю карту 2.6 с вместо 4.0 с, буквы чистые. Если ещё
    # быстрее - Dota не замечает отрыв "пера" между буквами (pen_ms < 10)
    # и срезает углы. Поэтому на скоростях 8-10 ускоряются только прямые
    # отрезки, а паузы на углах и в концах штрихов остаются как у 7.
    t = {
        "step_px": 3.0,
        "px_per_ms": 0.3 + 0.3 * s,            # скорость на длинных прямых (7 -> 2.4 px/мс)
        "seg_min_ms": max(24, 68 - 6 * s),     # любой отрезок не быстрее этого (7 -> 26 мс)
        "vertex_ms": max(20, 34 - 2 * s),      # пауза на углу (7 -> 20 мс)
        "pen_ms": max(10, 24 - 2 * s),         # пауза между штрихами (7 -> 10 мс)
        "start_hold_ms": max(38, 52 - 2 * s),  # после нажатия кнопки (7 -> 38 мс)
        "end_hold_ms": max(42, 56 - 2 * s),    # в конце штриха, до и после "толчка" (7 -> 42 мс)
    }
    if tune:
        for k in TUNING_KEYS:
            if k in tune and tune[k] is not None:
                t[k] = float(tune[k])
    return t


def _segment_ms(t, length):
    return max(t["seg_min_ms"], length / max(t["px_per_ms"], 0.01))


def estimate_seconds(strokes, speed, tune=None):
    t = timings(speed, tune)
    total = 0.0
    for st in strokes:
        total += 2 * t["pen_ms"] + t["start_hold_ms"] + 2 * t["end_hold_ms"]
        for (x1, y1), (x2, y2) in zip(st, st[1:]):
            total += _segment_ms(t, math.hypot(x2 - x1, y2 - y1)) + t["vertex_ms"]
    return total / 1000.0


class Drawer:
    """
    backend - объект с методами move_to(x, y), mouse_left(down),
    key(down) и cursor_pos(). Так логику можно проверить без Windows.

    Можно рисовать всё сразу (draw) или "сеансом": begin(), stroke()... end() -
    так рисует живой чат, буква за буквой, не отпуская Ctrl.
    """

    def __init__(self, backend, speed=7, tune=None):
        self.b = backend
        self.t = timings(speed, tune)
        self.active = False
        self.start_pos = None
        self.pen_down = False

    def _sleep(self, ms):
        if ms > 0:
            time.sleep(ms / 1000.0)

    def begin(self):
        if self.active:
            return
        self.start_pos = self.b.cursor_pos()
        self.b.key(True)
        self.active = True
        self._sleep(self.t["pen_ms"])

    def stroke(self, st, should_abort=lambda: False):
        """Рисует один штрих. Возвращает False, если прервали."""
        t = self.t
        self.b.move_to(*st[0])
        self._sleep(t["pen_ms"])
        self.b.mouse_left(True)
        self.pen_down = True
        self._sleep(t["start_hold_ms"])
        ok = True
        for (x1, y1), (x2, y2) in zip(st, st[1:]):
            length = math.hypot(x2 - x1, y2 - y1)
            n = max(1, int(length / t["step_px"]))
            step = _segment_ms(t, length) / n
            for i in range(1, n + 1):
                k = i / n
                self.b.move_to(x1 + (x2 - x1) * k, y1 + (y2 - y1) * k)
                self._sleep(step)
            self._sleep(t["vertex_ms"])
            if should_abort():
                ok = False
                break
        self._sleep(t["end_hold_ms"])
        self.b.move_to(*_nudge(st))
        self._sleep(t["end_hold_ms"])
        self.b.mouse_left(False)
        self.pen_down = False
        self._sleep(t["pen_ms"])
        return ok

    def end(self, restore_cursor=True):
        if self.pen_down:
            self.b.mouse_left(False)
            self.pen_down = False
        if self.active:
            self.b.key(False)
            self.active = False
            if restore_cursor and self.start_pos:
                time.sleep(0.01)
                self.b.move_to(*self.start_pos)

    def draw(self, strokes, should_abort=lambda: False, restore_cursor=True):
        ok = True
        try:
            self.begin()
            for st in strokes:
                if should_abort() or not self.stroke(st, should_abort):
                    ok = False
                    break
        finally:
            self.end(restore_cursor)
        return ok


def thicken(strokes, thickness=1, gap_px=2.0):
    """
    Толще линии: Dota рисует линию фиксированной толщины, поэтому
    обводим каждый штрих ещё раз со сдвигом на gap_px. Время растёт в thickness раз.
    """
    thickness = max(1, int(thickness))
    if thickness == 1:
        return strokes
    out = []
    offsets = [(0, 0), (gap_px, gap_px * 0.6), (-gap_px * 0.6, gap_px)][:thickness]
    for st in strokes:
        for i, (dx, dy) in enumerate(offsets):
            pts = [(x + dx, y + dy) for x, y in st]
            out.append(pts if i % 2 == 0 else pts[::-1])
    return out
