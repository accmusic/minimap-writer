# -*- coding: utf-8 -*-
"""Превращает штрихи в движения мыши."""

import math
import time

STROKE_START_HOLD = 0.04   # пауза после нажатия кнопки
STROKE_END_HOLD = 0.07     # пауза в конце штриха
END_NUDGE_PX = 4           # Dota теряет последнюю точку, если курсор не сдвинуть ещё на пару пикселей


def _nudge(st):
    """Точка на END_NUDGE_PX назад вдоль последнего отрезка (вперёд нельзя: линия вылезет)."""
    if len(st) < 2:
        x, y = st[-1]
        return x + END_NUDGE_PX, y
    (x1, y1), (x2, y2) = st[-2], st[-1]
    d = math.hypot(x2 - x1, y2 - y1) or 1.0
    k = min(END_NUDGE_PX, d * 0.5) / d
    return x2 - (x2 - x1) * k, y2 - (y2 - y1) * k


def timings(speed):
    """speed 1..10 -> (шаг в пикселях, пауза на шаг в сек, пауза на углах, пауза между штрихами)."""
    speed = max(1, min(10, int(speed)))
    # Подобрано на живой Dota 2: она берёт точку линии примерно раз в тик
    # и сглаживает, поэтому быстрые штрихи превращаются в зигзаги.
    step_px = 3.0
    px_per_ms = 0.06 + 0.06 * speed      # 7 -> 0.48 пикселя в мс
    step_delay = step_px / px_per_ms / 1000.0
    vertex_pause = max(20, 45 - 2.5 * speed) / 1000.0
    pen_pause = max(15, 40 - 2.5 * speed) / 1000.0
    return step_px, step_delay, vertex_pause, pen_pause


def estimate_seconds(strokes, speed):
    step_px, step_delay, vertex_pause, pen_pause = timings(speed)
    total = 0.0
    for st in strokes:
        total += 2 * pen_pause + STROKE_START_HOLD + 2 * STROKE_END_HOLD
        for (x1, y1), (x2, y2) in zip(st, st[1:]):
            n = max(1, int(math.hypot(x2 - x1, y2 - y1) / step_px))
            total += n * step_delay + vertex_pause
    return total


class Drawer:
    """
    backend - объект с методами move_to(x, y), mouse_left(down),
    key(down) и cursor_pos(). Так логику можно проверить без Windows.
    """

    def __init__(self, backend):
        self.b = backend

    def draw(self, strokes, speed, should_abort=lambda: False, restore_cursor=True):
        step_px, step_delay, vertex_pause, pen_pause = timings(speed)
        start_pos = self.b.cursor_pos()
        pen_down = False
        aborted = False
        try:
            self.b.key(True)
            time.sleep(pen_pause)
            for st in strokes:
                if should_abort():
                    aborted = True
                    break
                self.b.move_to(*st[0])
                time.sleep(pen_pause)
                self.b.mouse_left(True)
                pen_down = True
                time.sleep(STROKE_START_HOLD)
                for (x1, y1), (x2, y2) in zip(st, st[1:]):
                    n = max(1, int(math.hypot(x2 - x1, y2 - y1) / step_px))
                    for i in range(1, n + 1):
                        t = i / n
                        self.b.move_to(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
                        time.sleep(step_delay)
                    time.sleep(vertex_pause)
                    if should_abort():
                        aborted = True
                        break
                time.sleep(STROKE_END_HOLD)
                self.b.move_to(*_nudge(st))
                time.sleep(STROKE_END_HOLD)
                self.b.mouse_left(False)
                pen_down = False
                time.sleep(pen_pause)
                if aborted:
                    break
        finally:
            if pen_down:
                self.b.mouse_left(False)
            self.b.key(False)
            if restore_cursor:
                time.sleep(0.01)
                self.b.move_to(*start_pos)
        return not aborted
