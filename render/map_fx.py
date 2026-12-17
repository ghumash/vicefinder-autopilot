"""Карта GTA 6 с анимацией для make_explainer.py (Тигран 2026-11-26: «карта - настоящая карта GTA 6, с motion-эффектами»).

Карта - официальная карта Леониды от Rockstar (assets/map/leonida.jpg, 5775x7900, rockstargames.com/VI/media,
«Leonida Map & Cover Art Poster»). Координаты "pin" - пиксели этой карты.

Стиль одна «метка» (Тигран 2026-12-17: линия маршрута «слишком нарисованная, много теней, непрофессионально» - только
метка, как своя метка игрока на карте GTA 6): плавный зум от всей Леониды к месту, плоская бирюзовая метка с белой
обводкой опускается на место (сглаженные края - рисуется в 4 раза крупнее и уменьшается), под ней тонкое кольцо-пульс,
подпись - по желанию. Без линии, без затемнения вокруг, без тяжёлых теней. Старые стили (route, drop, hud) убраны.
render() отдаёт рамки метки/подписи по кадрам (для тестов) и моменты щелчков от начала шота.
"""
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

Image.MAX_IMAGE_PIXELS = None
INNER = (200, 200, 5560, 7640)         # без белой рамки, сетки 1-9/A-M по краям постера
_cache: dict = {}
PIN = 1.4                              # метка ~150 px: видна на телефоне (разбор ui-ux-pro-max 2026-11-26)
T_ZOOM = 0.95                          # зум к месту, с
T_LAND = 0.95                          # метка начинает опускаться
T_DONE = 1.4                           # метка села, подпись встала - дальше карту можно убирать


def ease_out_expo(t): return 1.0 if t >= 1 else 1 - 2 ** (-10 * t)
def ease_out_back(t, c1=1.70158): return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2
def ease_out_cubic(t): return 1 - (1 - t) ** 3
def ease_in_out_cubic(t): return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2
def clamp01(t): return max(0.0, min(1.0, t))


def _map(path: Path) -> tuple[Image.Image, Image.Image]:
    """Карта и её копия в 1/3 размера (для широких кадров - быстрее и без муара)."""
    if path not in _cache:
        im = Image.open(path).convert("RGB")
        _cache[path] = (im, im.reduce(3))
    return _cache[path]


def view(path: Path, cx: float, cy: float, h: float, W: int, H: int) -> tuple[Image.Image, tuple]:
    """Окно 9:16 высотой h (пикс. карты) с центром cx, cy -> кадр W x H; окно не выходит за INNER."""
    full, small = _map(path)
    w = h * W / H
    x0, y0, x1, y1 = INNER
    h = min(h, y1 - y0)
    w = min(w, x1 - x0)
    left = max(x0, min(x1 - w, cx - w / 2))
    top = max(y0, min(y1 - h, cy - h / 2))
    src, k = (small, 3) if h > 3 * H else (full, 1)
    box = (left / k, top / k, (left + w) / k, (top + h) / k)
    return src.resize((W, H), Image.Resampling.BICUBIC, box=box, reducing_gap=2.0), (left, top, w, h)


def to_frame(pt, win, W, H):
    left, top, w, h = win
    return (pt[0] - left) * W / w, (pt[1] - top) * H / h


SS = 4                                  # метка рисуется в 4 раза крупнее и уменьшается - ровные края
_pins: dict = {}


def pin_img(teal_rgb, s: float) -> tuple[Image.Image, tuple[int, int]]:
    """Метка-капля: бирюза, белая обводка, белая точка внутри. Возвращает RGBA и точку кончика (x, y) в ней."""
    key = (teal_rgb, round(s, 2))
    if key not in _pins:
        R, L, O = 38 * s * SS, 78 * s * SS, 7 * s * SS     # радиус головы, высота до кончика, обводка
        w, h = int(2 * (R + O) + 8), int(L + R + 2 * O + 8)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        cx, cy, tip = w / 2, R + O + 4, (w / 2, h - 4)

        def drop(r, tip_y):                                # голова + касательные к кончику
            dy = tip_y - cy
            a = math.asin(min(1.0, r / dy))                # точки касания - на угле a ниже горизонтали
            return [(cx, tip_y)] + [(cx + r * math.cos(t), cy - r * math.sin(t))
                                    for t in np.linspace(-a, math.pi + a, 96)]
        d.polygon(drop(R + O, tip[1]), fill=(255, 255, 255, 255))
        d.polygon(drop(R, tip[1] - O * 1.6), fill=(*teal_rgb, 255))
        d.ellipse((cx - R * 0.38, cy - R * 0.38, cx + R * 0.38, cy + R * 0.38), fill=(255, 255, 255, 255))
        small = im.resize((max(1, w // SS), max(1, h // SS)), Image.Resampling.LANCZOS)
        _pins[key] = (small, (small.width // 2, small.height - 1))
    return _pins[key]


def pulse(ov_im: Image.Image, x, y, t, teal_rgb, period=1.4):
    """Одно тонкое кольцо на земле под меткой: расходится и тает."""
    ph = (t % period) / period
    r = 18 + 120 * ease_out_cubic(ph)
    ring = Image.new("RGBA", ov_im.size, (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((x - r, y - r * 0.5, x + r, y + r * 0.5), outline=(*teal_rgb, int(200 * (1 - ph))),
                                 width=4)
    ov_im.alpha_composite(ring)


def label_img(text: str, font: ImageFont.FreeTypeFont, teal, navy, typed: int | None = None, cursor=False):
    shown = text if typed is None else text[:typed] + ("|" if cursor else "")
    tw = font.getlength(text) + (font.getlength("|") if typed is not None else 0)
    im = Image.new("RGBA", (int(tw + 64), 120), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((2, 2, im.width - 3, 117), 22, fill=navy, outline=teal, width=6)
    d.text((32, 14), shown, font=font, fill="white")
    return im


def render(s: dict, path: Path, length: float, out: Path, W: int, H: int, fps: int, font_file: Path,
           teal_hex: str, navy_hex: str, safe=(110, 970)) -> tuple[list, list]:
    teal_rgb = tuple(int(teal_hex[i:i + 2], 16) for i in (0, 2, 4))
    teal, navy = (*teal_rgb, 255), (11, 16, 38, 255)
    pin = s["pin"]
    close_h = s.get("close", 1500)
    wide = s.get("wide", [2900, 3950, 6600])               # вся Леонида
    f_label = ImageFont.truetype(str(font_file), 72)
    lab_text = s.get("label", "").upper()
    n = max(1, round(length * fps))
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(fps), "-i", "-", "-f", "lavfi", "-t", f"{length:.3f}", "-i",
                             "anullsrc=r=48000:cl=stereo", "-shortest", "-c:v", "libx264", "-preset", "fast",
                             "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2",
                             str(out)], stdin=subprocess.PIPE)
    boxes = []
    pin_cy = pin[1] - close_h * 0.01                       # метка у центра, под водяным знаком (2026-12-06)
    for k in range(n):
        t = k / fps
        e = ease_in_out_cubic(clamp01(t / T_ZOOM))         # ---- камера: плавный зум к месту, потом лёгкий дрейф
        c = (wide[0] + (pin[0] - wide[0]) * e, wide[1] + (pin_cy - wide[1]) * e)
        h = wide[2] + (close_h - wide[2]) * e
        if t > T_ZOOM:
            h *= 1 - 0.03 * (t - T_ZOOM) / max(0.1, length - T_ZOOM)
        fr, win = view(path, *c, h, W, H)
        px, py = to_frame(pin, win, W, H)
        ov_im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        box = None
        tp = t - T_LAND
        if tp >= 0:                                        # ---- метка опускается на место
            p = clamp01(tp / 0.3)
            if p >= 1:
                pulse(ov_im, px, py, tp - 0.3, teal_rgb)
            im, (ax, ay) = pin_img(teal_rgb, PIN * (0.7 + 0.3 * ease_out_back(p)))
            if p < 1:
                im = im.copy()
                im.putalpha(im.getchannel("A").point(lambda v: int(v * min(1.0, p * 2.5))))
            drop = (1 - ease_out_cubic(p)) * 70
            ov_im.alpha_composite(im, (int(px - ax), int(py - ay - drop)))
            box = [px - 190, py - 175 * PIN - 20, px + 190, py + 40]
        t_lab = T_LAND + 0.15
        if lab_text and t >= t_lab:
            tt = clamp01((t - t_lab) / 0.3)
            li = label_img(lab_text, f_label, teal, navy)
            sc = max(0.05, 1.08 * ease_out_back(tt) if tt < 0.8 else 1.08 - 0.08 * (tt - 0.8) / 0.2)
            if sc != 1.0:
                li = li.resize((max(1, int(li.width * sc)), max(1, int(li.height * sc))), Image.Resampling.BICUBIC)
            lx = max(safe[0] + 10, min(safe[1] - 10 - li.width, px - li.width / 2))
            ly = py - 175 * PIN - li.height                 # над меткой: под ней - надпись самой карты
            ov_im.alpha_composite(li, (int(lx), int(ly)))
            if box:
                box = [min(box[0], lx), min(box[1], ly), max(box[2], lx + li.width), max(box[3], ly + li.height)]
        fr = fr.convert("RGBA")
        fr.alpha_composite(ov_im)
        if box:
            boxes.append([round(t, 2), *[round(b) for b in box]])
        proc.stdin.write(fr.convert("RGB").tobytes())
    proc.stdin.close()
    if proc.wait():
        raise SystemExit("map_fx: ffmpeg")
    pops = [T_LAND + 0.2] + ([t_lab] if lab_text else [])
    return boxes, [round(p, 2) for p in pops if p < length]


def grid(out: Path, step: int = 250, path: Path = Path(__file__).parent / "assets/map/leonida.jpg"):
    """Вся карта с сеткой координат (для поиска места): python map_fx.py grid out.jpg"""
    im = _map(path)[1].copy()
    d = ImageDraw.Draw(im)
    f = ImageFont.load_default(28)
    for v in range(0, 7900, step):
        c = (255, 0, 80) if v % 1000 == 0 else (255, 255, 255)
        d.line([(v / 3, 0), (v / 3, im.height)], fill=c, width=1)
        d.line([(0, v / 3), (im.width, v / 3)], fill=c, width=1)
        if v % 1000 == 0:
            d.text((v / 3 + 4, 4), str(v), fill=c, font=f)
            d.text((4, v / 3 + 4), str(v), fill=c, font=f)
    im.save(out, quality=88)


def look(x: int, y: int, out: Path, r: int = 600, path: Path = Path(__file__).parent / "assets/map/leonida.jpg"):
    """Кусок карты вокруг (x, y) с крестом и сеткой 100 px - проверить метку: python map_fx.py look x y out.jpg"""
    im = _map(path)[0].crop((x - r, y - r, x + r, y + r)).copy()
    d = ImageDraw.Draw(im)
    f = ImageFont.load_default(22)
    for v in range(-r, r + 1, 100):
        d.line([(v + r, 0), (v + r, 2 * r)], fill=(255, 255, 255), width=1)
        d.line([(0, v + r), (2 * r, v + r)], fill=(255, 255, 255), width=1)
        d.text((v + r + 3, 3), str(x + v), fill=(255, 0, 80), font=f)
        d.text((3, v + r + 3), str(y + v), fill=(255, 0, 80), font=f)
    d.line([(r - 30, r), (r + 30, r)], fill=(255, 0, 80), width=4)
    d.line([(r, r - 30), (r, r + 30)], fill=(255, 0, 80), width=4)
    im.save(out, quality=90)


if __name__ == "__main__":
    import sys
    a = sys.argv[1:]
    grid(Path(a[1])) if a[0] == "grid" else look(int(a[1]), int(a[2]), Path(a[3]))
