"""陪伴模式的圖：山脈、賽後報告、唱片和圖示。只用 cairo 的基本畫法，不碰 GTK，所以測試和預覽能把它畫成網頁。
設計稿是一半大小（1368 × 912），這裡全部是實際的像素。"""
import math
import re

GROUND, GOLD, WHITE = "#101418", "#f2b84b", "#ffffff"
GAP, PEAK = 30, 176              # 遊戲頁：兩條線的距離、山的高度
TAU = 2 * math.pi


def rgb(color):
    return tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))


def mix(a, b, k):
    return "#" + "".join(f"{round((p + (q - p) * k) * 255):02x}" for p, q in zip(rgb(a), rgb(b)))


# ---- 山脈 ----

def curve(cr, points):
    """通過每一點的平滑曲線。"""
    for i in range(len(points) - 1):
        (ax, ay), (bx, by) = points[i], points[i + 1]
        px, py = points[i - 1] if i else points[0]
        nx, ny = points[i + 2] if i + 2 < len(points) else points[i + 1]
        cr.curve_to(ax + (bx - px) / 6, ay + (by - py) / 6, bx - (nx - ax) / 6, by - (ny - ay) / 6, bx, by)


def heights(row, width, base, amp):
    """一條線上的點。row 是每半秒一個高度，可以只有前面一段。"""
    return [(i / 120 * width, base - v * amp) for i, v in enumerate(row)]


def line_color(k, hot):
    """後面的線比較暗；偏熱的那幾分鐘是金色。k：0 在最後面，1 在最前面。"""
    color = mix("#2c3742", "#a9b7c4", k)
    return mix(color, GOLD, .35 + .6 * k) if hot else color


def ridge(cr, width, top, gap, amp, rows, hot, now=None, thick=3.2):
    """rows 由後往前。now：最前面那條是現在這一分鐘，畫到第幾格，用白色。"""
    cr.set_line_join(1)
    last = len(rows) - 1
    for r, row in enumerate(rows):
        base = top + r * gap
        live = now is not None and r == last
        points = heights(row[:now + 1] if live else row, width, base, amp)
        if not live:
            points.append((width + 8, points[-1][1]))
        if not points:
            continue
        # 先用底色蓋住後面的線，才看得出前後
        cr.move_to(points[0][0], base + gap * 2)
        cr.line_to(*points[0])
        curve(cr, points)
        cr.line_to(points[-1][0], base + gap * 2)
        cr.close_path()
        cr.set_source_rgb(*rgb(GROUND))
        cr.fill()
        cr.move_to(*points[0])
        curve(cr, points)
        cr.set_source_rgb(*rgb(WHITE if live else line_color(r / max(1, last), hot[r])))
        cr.set_line_width(7 if live else thick)
        cr.stroke()
        if live:
            cr.arc(*points[-1], 13, 0, TAU)
            cr.fill()


def climb(lines, tall):
    """遊戲頁的位置：(山脈最上面那條線的高度, FPS 的字級, 數字區離底部多遠)。線越多，數字越往上推。"""
    floor, stage = (1156, 2192) if tall else (1264, 1280)
    peak = floor - (lines - 1) * GAP - PEAK - 8          # 最上面那條線再留一座山的高度
    # 數字區的高度：FPS 的文字框是字級的 .872 倍，下面的四項用量連同間隔是 218
    size = round(max(300, min(800 if tall else 760, (peak - 28 - 218) / .872)))
    return floor - (lines - 1) * GAP, size, int(min(stage - 218 - size * .872, stage - peak + 40))


def report_shape(rows, width, height):
    """賽後報告的線距、山高和最上面那條線的位置。線少的時候拉開一點，但不會比遊戲中更鬆。"""
    tall = height > 1200
    amp = 168 if tall else 144
    gap = min(GAP, (height - 16 - amp * 1.25) / max(1, rows - 1))
    return gap, amp, height - 16 - (rows - 1) * gap


def report(cr, width, height, rows, hot, marks):
    """marks：[(第幾條線, 第幾格, 顏色)]，在那個位置畫圈。回傳每個圈的座標。"""
    gap, amp, top = report_shape(len(rows), width, height)
    ridge(cr, width, top, gap, amp, rows, hot, thick=max(2, min(3.2, gap * .5)))
    places = report_marks(rows, width, height, marks)
    for (x, y), (_, _, color) in zip(places, marks):
        cr.set_source_rgb(*rgb(color))
        cr.set_line_width(6)
        cr.arc(x, y, 30, 0, TAU)
        cr.stroke()
        cr.arc(x, y, 10, 0, TAU)
        cr.fill()


def report_marks(rows, width, height, marks):
    gap, amp, top = report_shape(len(rows), width, height)
    return [(i / 120 * width, top + r * gap - rows[r][i] * amp) for r, i, _ in marks]


# ---- 唱片：在 1320 × 1280 的格子裡畫，圓心 (600, 640)，唱臂的軸在 (1240, 168) ----
DISC, CENTER, RADIUS, PIVOT, ARM = (1320, 1280), (600, 640), 598, (1240, 168), 800
OUTER, INNER, LABEL = 568, 300, 264       # 唱針走的範圍、中間封面的半徑


def needle(part):
    return OUTER - (OUTER - INNER) * min(1, max(0, part))


def arm_angle(part):
    """唱針離圓心多遠，唱臂就轉到哪個角度（弧度，0 是朝下）。"""
    r, d = needle(part), math.hypot(CENTER[0] - PIVOT[0], CENTER[1] - PIVOT[1])
    return math.atan2(CENTER[1] - PIVOT[1], CENTER[0] - PIVOT[0]) - math.acos((d * d + ARM * ARM - r * r) / (2 * d * ARM)) - math.pi / 2


def ring(cr, r, width, color, alpha=1):
    cr.set_source_rgba(*rgb(color), alpha)
    cr.set_line_width(width)
    cr.arc(*CENTER, r, 0, TAU)
    cr.stroke()


def dial(cr, size, part):
    """倒計時的圓環：剩下的部分從最上面順時針畫。"""
    thick, mid = 20, size / 2
    cr.set_line_width(thick)
    cr.set_line_cap(1)
    for color, share in (("#2a323b", 1), ("#4d8df5", part)):
        if share > 0:
            cr.set_source_rgb(*rgb(color))
            cr.arc(mid, mid, mid - thick / 2, -TAU / 4, -TAU / 4 + TAU * share)
            cr.stroke()


def disc(cr, part, tone):
    """唱片本身：溝槽、反光，和已經播過、染上封面顏色的部分。"""
    cr.set_source_rgb(*rgb("#090b0e"))
    cr.arc(*CENTER, RADIUS, 0, TAU)
    cr.fill()
    ring(cr, RADIUS, 4, "#36414d")
    at = needle(part)
    if 580 - at > 1:
        ring(cr, (580 + at) / 2, 580 - at, tone, .2)
    for i in range(21):
        ring(cr, 580 - i * 14, 4.8 if i % 5 == 2 else 2, "#2a333d")
    # 反光：兩片對稱的扇形，由淡到濃再到淡
    for side in (0, math.pi):
        for i in range(12):
            a = math.radians(-62 + i * 46 / 12) + side
            cr.set_source_rgba(.91, .925, .94, .13 * (1 - abs(i - 5.5) / 6))
            cr.move_to(CENTER[0] + 276 * math.cos(a), CENTER[1] + 276 * math.sin(a))
            cr.arc(*CENTER, 592, a, a + math.radians(46 / 12))
            cr.arc_negative(*CENTER, 276, a + math.radians(46 / 12), a)
            cr.close_path()
            cr.fill()


def arm(cr, part):
    cr.save()
    cr.translate(*PIVOT)
    cr.rotate(arm_angle(part))
    cr.set_line_cap(1)
    cr.set_source_rgb(*rgb("#c3ccd6"))
    cr.set_line_width(18)
    cr.move_to(0, 0)
    cr.line_to(0, 680)
    cr.stroke()
    for x, y, w, h, color in ((-34, -116, 68, 80, "#56636f"), (-26, 668, 52, 132, "#e8ecf0")):
        cr.set_source_rgb(*rgb(color))
        rounded(cr, x, y, w, h, 14)
        cr.fill()
    cr.restore()
    for r, color in ((54, "#303a45"), (22, "#9aa7b4")):
        cr.set_source_rgb(*rgb(color))
        cr.arc(*PIVOT, r, 0, TAU)
        cr.fill()


def rounded(cr, x, y, w, h, r):
    cr.move_to(x + r, y)
    for cx, cy, a in ((x + w - r, y + r, -1), (x + w - r, y + h - r, 0), (x + r, y + h - r, 1), (x + r, y + r, 2)):
        cr.arc(cx, cy, r, a * math.pi / 2, (a + 1) * math.pi / 2)
    cr.close_path()


def no_cover(cr, size, tone):
    """沒有封面時的圓標：日出，和 logo 同一個意思。"""
    half = size / 2
    cr.save()
    cr.arc(half, half, half, 0, TAU)
    cr.clip()
    cr.set_source_rgb(*rgb(mix(tone, "#101418", .25)))
    cr.rectangle(0, 0, size, size)
    cr.fill()
    cr.set_source_rgb(*rgb(mix(tone, "#ffffff", .6)))
    cr.arc(size * .64, size * .4, size * .17, 0, TAU)
    cr.fill()
    for top, color in ((.62, mix(tone, "#101418", .55)), (.78, mix(tone, "#101418", .75))):
        cr.move_to(0, size * top)
        cr.curve_to(size * .3, size * (top - .14), size * .55, size * (top + .14), size, size * (top - .04))
        cr.line_to(size, size)
        cr.line_to(0, size)
        cr.close_path()
        cr.set_source_rgb(*rgb(color))
        cr.fill()
    cr.restore()


def hole(cr, size):
    cr.set_source_rgb(*rgb(GROUND))
    cr.arc(size / 2, size / 2, size * .04, 0, TAU)
    cr.fill()


# ---- 圖示：24 × 24 的線條，寫法和網頁的 SVG 一樣 ----

def parts(path):
    """把 SVG 路徑拆成 (指令, 數字清單)。圓弧的兩個旗標可能和後面的數字黏在一起。"""
    for op, text in re.findall(r"([a-zA-Z])([^a-zA-Z]*)", path):
        count = {"m": 2, "l": 2, "h": 1, "v": 1, "c": 6, "s": 4, "a": 7, "z": 0}[op.lower()]
        if op.lower() == "a":
            number = r"\s*,?\s*(-?\d*\.?\d+)"
            found = [float(v) for m in re.findall(number * 3 + r"\s*,?\s*([01])\s*,?\s*([01])" + number * 2, text) for v in m]
        else:
            found = [float(v) for v in re.findall(r"-?\d*\.?\d+", text)]
        if not count:
            yield op, []
        for i in range(0, len(found) if count else 0, count or 1):
            yield ({"M": "L", "m": "l"}.get(op, op) if i else op), found[i:i + count]


def glyph(cr, path):
    x = y = sx = sy = 0
    last = None             # 上一條曲線的第二個控制點
    for op, n in parts(path):
        o, rel = op.lower(), op.islower()
        ox, oy = (x, y) if rel else (0, 0)
        if o == "z":
            cr.close_path()
            x, y, last = sx, sy, None
            continue
        if o in "mlhv":
            x, y = (ox + n[0], oy + n[1]) if o in "ml" else (ox + n[0], y) if o == "h" else (x, oy + n[0])
            (cr.move_to if o == "m" else cr.line_to)(x, y)
            if o == "m":
                sx, sy = x, y
            last = None
        elif o in "cs":
            p = [v + (ox, oy)[i % 2] for i, v in enumerate(n)]
            if o == "s":
                p = [2 * x - last[0], 2 * y - last[1], *p] if last else [x, y, *p]
            cr.curve_to(*p)
            last, (x, y) = (p[2], p[3]), p[4:]
        else:
            r, _, _, large, sweep, ex, ey = n
            ex, ey = ox + ex, oy + ey
            half = math.hypot(ex - x, ey - y) / 2
            r = max(r, half)
            h = math.sqrt(max(0, r * r - half * half)) * (1 if large != sweep else -1) / (half or 1) / 2
            cx, cy = (x + ex) / 2 - (ey - y) * h, (y + ey) / 2 + (ex - x) * h
            (cr.arc if sweep else cr.arc_negative)(cx, cy, r, math.atan2(y - cy, x - cx), math.atan2(ey - cy, ex - cx))
            x, y, last = ex, ey, None


ICONS = {
    "todo": "M4 6.5l1.5 1.5L8 5M4 13l1.5 1.5L8 11.5M4 19.5L5.5 21 8 18M12 6.5h8M12 13h8M12 19.5h8",
    "timer": "M12 21a8 8 0 100-16 8 8 0 000 16zM12 9v4l2.5 2M9.5 2h5",
    "days": "M5 5h14a1 1 0 011 1v13a1 1 0 01-1 1H5a1 1 0 01-1-1V6a1 1 0 011-1zM4 10h16M8.5 3v4M15.5 3v4M9.5 15l2 2 3.5-3.5",
    "note": "M5 4h14a1 1 0 011 1v9l-6 6H5a1 1 0 01-1-1V5a1 1 0 011-1zM20 14h-5a1 1 0 00-1 1v5M8 9h8M8 13h3",
    "control": "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5",
    "time": "M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l3 2",
    "plus": "M12 5v14M5 12h14", "close": "M6 6l12 12M18 6L6 18", "up": "M5 15l7-7 7 7", "down": "M5 9l7 7 7-7",
    "trash": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
    "ring": "M12 21a9 9 0 100-18 9 9 0 000 18z", "tick": "M7.5 12.3l3 3 6-6.3",
    "mic": "M12 3a3 3 0 013 3v5a3 3 0 01-6 0V6a3 3 0 013-3zM6 11a6 6 0 0012 0M12 17v4", "mute": "M12 3a3 3 0 013 3v5a3 3 0 01-6 0V6a3 3 0 013-3zM6 11a6 6 0 0012 0M12 17v4M4 3l16 18",
    "shot": "M4 8V5a1 1 0 011-1h3M16 4h3a1 1 0 011 1v3M20 16v3a1 1 0 01-1 1h-3M8 20H5a1 1 0 01-1-1v-3M9 12h6M12 9v6",
    "grow": "M14 10l6-6M15 4h5v5M10 14l-6 6M9 20H4v-5", "shrink": "M20 4l-6 6M14 5v5h5M4 20l6-6M10 19v-5H5",
    "back10": "M12 5a8 8 0 11-7.6 5.5M15 2.2L12 5l3 2.8", "skip10": "M12 5a8 8 0 107.6 5.5M9 2.2L12 5 9 7.8",
    "screen": "M4 5h16a1 1 0 011 1v10a1 1 0 01-1 1H4a1 1 0 01-1-1V6a1 1 0 011-1zM9 21h6M12 17v4",
    "web": "M12 3a9 9 0 100 18 9 9 0 000-18zM3 12h18M12 3c3 3 3.6 6 3.6 9s-.6 6-3.6 9c-3-3-3.6-6-3.6-9S9 6 12 3z",
    "files": "M3 7a2 2 0 012-2h4l2 2.5h8a2 2 0 012 2V17a2 2 0 01-2 2H5a2 2 0 01-2-2z",
    "terminal": "M5 4h14a2 2 0 012 2v12a2 2 0 01-2 2H5a2 2 0 01-2-2V6a2 2 0 012-2zM7 9l3 3-3 3M13 15h4",
}
# 填滿的圖示
SOLID = {"previous": "M19 5v14L8 12zM5 5h2.5v14H5z", "next": "M5 5v14l11-7zM16.5 5H19v14h-2.5z", "play": "M8 5v14l11-7z", "pause": "M6 5h4v14H6zM14 5h4v14h-4z",
         "apps": "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"}


def icon(cr, name, size, thick=1.8):
    """用目前的顏色畫。"""
    cr.save()
    cr.scale(size / 24, size / 24)
    cr.set_line_cap(1)
    cr.set_line_join(1)
    cr.set_line_width(thick)
    glyph(cr, SOLID.get(name) or ICONS[name])
    cr.fill() if name in SOLID else cr.stroke()
    cr.restore()
