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


# ---------------- размер "N букв на ширину карты" ----------------

def units_for_chars(n):
    """Ширина строки из n обычных букв в единицах шрифта."""
    n = max(1, int(n))
    return n * font.DEFAULT_WIDTH + (n - 1) * font.LETTER_GAP


def cap_px_for(rect, margin=0.08, chars_per_line=5):
    """Высота букв (px), при которой chars_per_line букв занимают всю ширину карты."""
    box_w = rect[2] * (1 - 2 * margin)
    return font.CAP_HEIGHT * box_w / units_for_chars(chars_per_line)


class LiveGrid:
    """
    Раскладка для живого чата: буквы рисуются по одной, сразу как набраны,
    поэтому длина фразы заранее неизвестна. Размер фиксированный:
    chars_per_line букв на ширину карты, строки сверху вниз, после
    последней строки - снова первая (старые линии к тому времени гаснут).
    """

    LINE_GAP = 2.8   # расстояние между строками в единицах шрифта

    def __init__(self, rect, margin=0.08, chars_per_line=5):
        left, top, w, h = rect
        self.box_l = left + w * margin
        box_w = w * (1 - 2 * margin)
        box_h = h * (1 - 2 * margin)
        self.width_units = units_for_chars(chars_per_line)
        self.scale = box_w / self.width_units
        cap = font.CAP_HEIGHT * self.scale
        self.line_h = (font.CAP_HEIGHT + self.LINE_GAP) * self.scale
        self.max_lines = max(1, int((box_h - cap) / self.line_h) + 1)
        block_h = cap + (self.max_lines - 1) * self.line_h
        self.top = top + (h - block_h) / 2
        self.x = 0.0
        self.line = 0

    @property
    def letter_px(self):
        return font.CAP_HEIGHT * self.scale

    def newline(self):
        self.x = 0.0
        self.line = (self.line + 1) % self.max_lines

    def add(self, ch):
        """Возвращает штрихи (в пикселях) для одного набранного символа."""
        ch = font.normalize(ch)
        if ch == "\n":
            self.newline()
            return []
        if ch == " ":
            if self.x > 0:
                # Длину следующего слова не знаем, поэтому если строка заполнена
                # больше чем наполовину, новое слово начинаем с новой строки.
                if self.x >= self.width_units * 0.5:
                    self.newline()
                else:
                    self.x += font.SPACE_WIDTH + font.LETTER_GAP
            return []
        if not font.supported(ch):
            return []
        cw = font.char_width(ch)
        if self.x > 0 and self.x + cw > self.width_units + 0.01:
            self.newline()
        y0 = self.top + self.line * self.line_h
        x0 = self.box_l + self.x * self.scale
        strokes = [[(x0 + px * self.scale, y0 + py * self.scale) for px, py in st]
                   for st in font.GLYPHS[ch]]
        self.x += cw + font.LETTER_GAP
        return strokes


# ---------------- несколько фраз на карте одновременно ----------------

def strokes_yrange(strokes):
    ys = [y for st in strokes for _, y in st]
    return (min(ys), max(ys)) if ys else None


class MapBoard:
    """
    Помнит, какие надписи сейчас видны на миникарте (линии в Dota гаснут сами
    примерно через fade_seconds), и подбирает место для новой фразы: свободную
    полосу выше или ниже видимых надписей, чтобы фразы не налезали друг на друга.
    """

    GAP_FRAC = 0.03          # зазор между надписями (доля высоты карты)
    MIN_SIZE_FRAC = 0.45     # меньше этого от обычного размера букв - лучше подождать

    def __init__(self):
        self.items = []      # {"text", "y0", "y1", "expires"}; expires=None - ещё рисуется

    @staticmethod
    def key(text):
        return " ".join(font.normalize(text).replace("|", " ").split())

    def prune(self, now):
        self.items = [i for i in self.items if i["expires"] is None or i["expires"] > now]

    def visible(self, text, now):
        self.prune(now)
        k = self.key(text)
        return any(self.key(i["text"]) == k for i in self.items)

    def busy_until(self, now):
        """Когда освободится хоть что-то (самая ранняя expires), или None."""
        self.prune(now)
        ex = [i["expires"] for i in self.items if i["expires"] is not None]
        return min(ex) if ex else None

    def free_bands(self, rect, margin, now):
        left, top, w, h = rect
        y_top, y_bot = top + h * margin, top + h * (1 - margin)
        gap = h * self.GAP_FRAC
        self.prune(now)
        taken = sorted((i["y0"] - gap, i["y1"] + gap) for i in self.items)
        bands, y = [], y_top
        for a, b in taken:
            if a > y:
                bands.append((y, min(a, y_bot)))
            y = max(y, b)
        if y < y_bot:
            bands.append((y, y_bot))
        return [(a, b) for a, b in bands if b - a > 1]

    def place(self, text, rect, margin, cap_px, now):
        """
        Возвращает (strokes, letter_px) для самой большой свободной полосы или
        None, если места мало (буквы вышли бы меньше MIN_SIZE_FRAC от обычных).
        """
        left, top, w, h = rect
        full, full_px = layout(text, rect, margin, cap_px, "center")
        if not full:
            return None
        self.prune(now)
        if not self.items:
            return full, full_px
        best = None
        for a, b in self.free_bands(rect, margin, now):
            sub = (left + w * margin, a, w * (1 - 2 * margin), b - a)
            st, px = layout(text, sub, 0.0, cap_px, "center")
            if st and (best is None or px > best[1]):
                best = (st, px)
        if best is None or best[1] < full_px * self.MIN_SIZE_FRAC:
            return None
        return best

    def add(self, text, strokes):
        r = strokes_yrange(strokes)
        if not r:
            return None
        item = {"text": text, "y0": r[0], "y1": r[1], "expires": None}
        self.items.append(item)
        return item

    def finish(self, item, now, fade_seconds):
        if item is not None:
            item["expires"] = now + fade_seconds

    def clear(self):
        self.items = []
