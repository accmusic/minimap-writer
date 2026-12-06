# -*- coding: utf-8 -*-
"""Раскладка текста по миникарте: перенос строк и масштаб."""

import font

# Верх/низ строки с учётом точек над Ё/Й и хвостиков Д/Ц/Щ
TOP_EXTRA = 1.5
BOTTOM_EXTRA = 1.0


def _wrap_words(words, n_lines):
    """Делит слова на n_lines строк примерно одинаковой ширины."""
    total = font.line_width(" ".join(words))
    target = total / n_lines
    lines, cur = [], []
    for w in words:
        trial = " ".join(cur + [w])
        if cur and font.line_width(trial) > target * 1.15 and len(lines) < n_lines - 1:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(" ".join(cur))
    return lines


def _block_size(lines):
    w = max(font.line_width(l) for l in lines)
    h = font.LINE_HEIGHT * (len(lines) - 1) + font.CAP_HEIGHT + TOP_EXTRA + BOTTOM_EXTRA
    return w, h


def choose_lines(text, box_w, box_h, max_scale=1e9):
    """
    Возвращает список строк. "|" или перевод строки - принудительный перенос.
    Если принудительных переносов нет, подбирает перенос по словам так,
    чтобы буквы получились как можно крупнее.
    """
    text = font.normalize(text).replace("\n", "|")
    if "|" in text:
        return [l.strip() for l in text.split("|") if l.strip()]
    words = text.split()
    if not words:
        return []
    best, best_scale = [" ".join(words)], -1.0
    for n in range(1, min(len(words), 4) + 1):
        lines = _wrap_words(words, n)
        w, h = _block_size(lines)
        if w <= 0:
            continue
        scale = min(box_w / w, box_h / h, max_scale)
        if scale > best_scale * 1.05:  # перенос только если реально крупнее
            best, best_scale = lines, scale
    return best


def layout(text, rect, margin=0.08, max_letter_px=40.0, valign="center"):
    """
    rect = (left, top, width, height) миникарты в пикселях экрана.
    Возвращает (strokes, letter_px): штрихи в пикселях и высоту букв.
    """
    left, top, width, height = rect
    box_w = width * (1 - 2 * margin)
    box_h = height * (1 - 2 * margin)
    lines = choose_lines(text, box_w, box_h, max_letter_px / font.CAP_HEIGHT)
    lines = [l for l in lines if font.line_width(l) > 0]
    if not lines:
        return [], 0.0
    w, h = _block_size(lines)
    scale = min(box_w / w, box_h / h, max_letter_px / font.CAP_HEIGHT)

    block_h = h * scale
    if valign == "top":
        y_start = top + height * margin
    elif valign == "bottom":
        y_start = top + height * (1 - margin) - block_h
    else:
        y_start = top + (height - block_h) / 2
    y_start += TOP_EXTRA * scale

    strokes = []
    for i, line in enumerate(lines):
        lw = font.line_width(line) * scale
        x_start = left + (width - lw) / 2
        y_line = y_start + i * font.LINE_HEIGHT * scale
        for st in font.line_strokes(line):
            strokes.append([(x_start + x * scale, y_line + y * scale) for x, y in st])
    return strokes, font.CAP_HEIGHT * scale


def unsupported_chars(text):
    t = font.normalize(text).replace("\n", "").replace("|", "")
    return sorted({c for c in t if not font.supported(c)})
