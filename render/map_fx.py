"""Карта GTA 6 с анимацией для make_explainer.py (Тигран 2026-11-26: «карта - настоящая карта GTA 6, с motion-эффектами»).

Карта - официальная карта Леониды от Rockstar (assets/map/leonida.jpg, 5775x7900, rockstargames.com/VI/media,
«Leonida Map & Cover Art Poster»). Координаты "pin" / "route" - пиксели этой карты.

Три стиля (приёмы и тайминги - из разбора motion-дизайна для Shorts, Документы/План.md, раздел «Карта»):
- "drop"  - Satellite Drop: влёт с размытием движения, наклон-перспектива, приземление с тряской, метка падает
            с отскоком (easeOutBack), затемнение вокруг, расходящиеся кольца, подпись выпрыгивает; дальше лёгкий дрейф.
- "hud"   - Tactical HUD: глитч-вход (RGB-сдвиг), карта в бирюзе с сеткой и сканлайнами, луч радара вокруг цели,
            на проходе луча - метка, кольца и подпись печатается по буквам.
- "route" - Route Run: от известного места (обычно Vice City) рисуется светящаяся линия маршрута, камера летит за ней,
            в конце - метка, кольца и подпись.
render() отдаёт рамки метки/подписи по кадрам (для тестов) и моменты щелчков (pop.wav) от начала шота.
"""
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

Image.MAX_IMAGE_PIXELS = None
INNER = (200, 200, 5560, 7640)         # без белой рамки, сетки 1-9/A-M по краям постера
_cache: dict = {}
STYLE = "route"                        # выбор Тиграна 2026-11-26 (из drop / hud / route)
VICE_CITY = [3836, 4125]               # центр Vice City на карте - начало маршрута
PIN = 1.4                              # метка ~170 px: видна на телефоне (разбор ui-ux-pro-max 2026-11-26)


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


TILT_PAD = 1.25                         # кадр для наклона берём шире: верх «уходит вдаль» без пустых углов


def perspective(img: Image.Image, top_ratio: float, W: int) -> Image.Image:
    """Наклон «карта лежит на столе»: img шире кадра (W*TILT_PAD); верх кадра показывает полосу шире низа."""
    W2, H = img.size
    m, e = (W2 - W) / 2, W * (1 / top_ratio - 1) / 2
    src = [(m - e, 0), (m + W + e, 0), (m + W, H), (m, H)]
    dst = [(0, 0), (W, 0), (W, H), (0, H)]
    a = []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    coeffs = np.linalg.solve(np.array(a, float), np.array([c for q in src for c in q], float))
    return img.transform((W, H), Image.Transform.PERSPECTIVE, tuple(coeffs), Image.Resampling.BICUBIC)


def tilt_point(x: float, y: float, top_ratio: float, W: int, W2: int, H: int) -> tuple[float, float]:
    """Где точка (x, y) широкого кадра окажется после perspective()."""
    m, e = (W2 - W) / 2, W * (1 / top_ratio - 1) / 2
    k = e * (1 - y / H)
    return (x - (m - k)) * W / (W + 2 * k), y


def hblur(img: Image.Image, px: int) -> Image.Image:
    """Размытие движения по горизонтали (среднее сдвинутых копий)."""
    if px < 2:
        return img
    a = np.asarray(img, np.float32)
    acc = np.zeros_like(a)
    n = 6
    for i in range(n):
        acc += np.roll(a, int(px * (i / (n - 1) - 0.5)), axis=1)
    return Image.fromarray((acc / n).astype(np.uint8))


def spotlight(img: Image.Image, c, alpha: float, r=320, feather=160, color=(8, 16, 38)) -> Image.Image:
    if alpha <= 0.01:
        return img
    W, H = img.size
    yy, xx = np.ogrid[:H, :W]
    d = np.sqrt((xx - c[0]) ** 2 + (yy - c[1]) ** 2)
    m = np.clip((d - r) / feather, 0, 1)[..., None] * alpha
    a = np.asarray(img, np.float32)
    return Image.fromarray((a * (1 - m) + np.array(color, np.float32) * m).astype(np.uint8))


def draw_pin(ov: ImageDraw.ImageDraw, x, y, teal, navy, s=1.0, shadow=1.0):
    """Метка-капля, кончик в (x, y); высота ~120 px."""
    if shadow > 0:
        ov.ellipse((x - 34 * shadow, y - 9 * shadow, x + 34 * shadow, y + 9 * shadow), fill=(0, 0, 0, int(110 * shadow)))
    r = 38 * s
    cy = y - 82 * s
    w = r + 7 * s                                        # белый контур: метка читается на любом цвете карты
    ov.polygon([(x - w * 0.82, cy + w * 0.55), (x + w * 0.82, cy + w * 0.55), (x, y + 9 * s)], fill=(255, 255, 255, 255))
    ov.ellipse((x - w, cy - w, x + w, cy + w), fill=(255, 255, 255, 255))
    ov.polygon([(x - r * 0.82, cy + r * 0.55), (x + r * 0.82, cy + r * 0.55), (x, y)], fill=teal, outline=navy)
    ov.ellipse((x - r, cy - r, x + r, cy + r), fill=teal, outline=navy, width=max(2, int(6 * s)))
    ov.line([(x - r * 0.8, cy + r * 0.6), (x, y)], fill=navy, width=max(2, int(6 * s)))
    ov.line([(x + r * 0.8, cy + r * 0.6), (x, y)], fill=navy, width=max(2, int(6 * s)))
    ov.ellipse((x - r * 0.38, cy - r * 0.38, x + r * 0.38, cy + r * 0.38), fill=navy)


def rings(ov: ImageDraw.ImageDraw, x, y, t, teal_rgb, n=2, period=1.0, gap=0.33):
    for j in range(n):
        ph = ((t - j * gap) % period) / period
        if t - j * gap < 0:
            continue
        r = 30 + 180 * ease_out_cubic(ph)
        ov.ellipse((x - r, y - r * 0.55, x + r, y + r * 0.55), outline=(*teal_rgb, int(220 * (1 - ph))),
                   width=max(2, int(8 - 6 * ph)))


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
    style = s.get("style", STYLE)
    if style == "route" and not s.get("route"):         # маршрут по умолчанию - от центра Vice City
        if math.dist(VICE_CITY, s["pin"]) < 900:         # место в самом Vice City - маршрута нет, «спуск»
            style = "drop"
        else:
            s = {**s, "route": [VICE_CITY]}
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
    pops, boxes = [], []
    pin_cy = pin[1] - close_h * 0.01                       # метка у центра: рамка с кольцами под водяным знаком (2026-12-06,
                                                           # при 0.08 знак @VICEFINDER ложился на метку), надпись карты - выше субтитров

    route = s.get("route") or []
    if style == "route":
        pts = np.array(route + [pin], float)
        seg = np.hypot(*np.diff(pts, axis=0).T)
        cum = np.concatenate([[0], np.cumsum(seg)])

        def along(u):
            d = u * cum[-1]
            i = min(len(seg) - 1, int(np.searchsorted(cum, d, side="right") - 1))
            k = (d - cum[i]) / max(seg[i], 1e-6)
            return pts[i] + (pts[i + 1] - pts[i]) * k, i

    T_LAND = {"drop": 0.9, "hud": 1.0, "route": 1.9}[style]
    pops.append(round(T_LAND, 2))
    for k in range(n):
        t = k / fps
        # ---- камера ----
        if style == "route":
            start = pts[0]
            if t < 0.5:
                e = ease_out_expo(t / 0.5)
                c = (wide[0] + (start[0] - wide[0]) * e, wide[1] + (start[1] - wide[1]) * e)
                h = wide[2] + (2600 - wide[2]) * e
            else:
                u = ease_in_out_cubic(clamp01((t - 0.5) / 1.3))
                head, _ = along(u)
                c = (head[0], head[1])
                h = 2600 + (close_h - 2600) * u
            if t > 1.8:
                c, h = (pin[0], pin_cy), close_h * (1 - 0.03 * (t - 1.8) / max(0.1, length - 1.8))
        else:
            dur_in = 0.9 if style == "drop" else 1.0
            e = (ease_out_expo if style == "drop" else ease_in_out_cubic)(clamp01(t / dur_in))
            c = (wide[0] + (pin[0] - wide[0]) * e, wide[1] + (pin_cy - wide[1]) * e)
            h = wide[2] + (close_h - wide[2]) * e
            if t > dur_in:                                  # лёгкий дрейф: кадр никогда не стоит
                h *= 1 - 0.03 * (t - dur_in) / max(0.1, length - dur_in)
        VW = int(W * TILT_PAD) // 2 * 2 if style == "drop" else W
        if style == "drop" and t < 0.4:                     # размытие движения: среднее 3 подкадров
            subs = []
            for sub in (-1 / 3, 0, 1 / 3):
                tt = max(0.0, t + sub / fps)
                ee = ease_out_expo(clamp01(tt / 0.9))
                subs.append(np.asarray(view(path, wide[0] + (pin[0] - wide[0]) * ee,
                                            wide[1] + (pin_cy - wide[1]) * ee,
                                            wide[2] + (close_h - wide[2]) * ee, VW, H)[0], np.float32))
            fr = Image.fromarray((sum(subs) / 3).astype(np.uint8))
            win = view(path, *c, h, VW, H)[1]
        else:
            fr, win = view(path, *c, h, VW, H)
        # ---- стиль кадра ----
        if style == "drop":
            if t < 0.12:
                fr = hblur(fr, int(80 * math.sin(math.pi * t / 0.12)))
            tilt = 0.82 + 0.14 * ease_out_expo(clamp01(t / 0.9)) if t < 0.9 else 0.96
            fr = perspective(fr, tilt, W)
            if 0.9 <= t < 1.08:                             # приземление - тряска
                a = 14 * math.exp(-(t - 0.9) / 0.06)
                dx, dy = a * math.sin(2 * math.pi * 30 * t), a * math.cos(2 * math.pi * 27 * t)
                fr = fr.transform(fr.size, Image.Transform.AFFINE, (1, 0, dx, 0, 1, dy), Image.Resampling.BILINEAR)
        elif style == "hud":
            g = np.asarray(fr.convert("L"), np.float32)[..., None] / 255
            tint = np.array([10, 40, 60], np.float32) * (1 - g) + np.array(teal_rgb, np.float32) * g * 0.85
            a = tint
            a[::4, :, :] *= 0.82                            # сканлайны
            fr = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
            d = ImageDraw.Draw(fr)
            for gx in range(0, W, 120):
                d.line([(gx, 0), (gx, H)], fill=(40, 90, 110), width=1)
            for gy in range(0, H, 120):
                d.line([(0, gy), (W, gy)], fill=(40, 90, 110), width=1)
            if t < 0.1:                                     # глитч-вход
                a = np.asarray(fr).copy()
                sh = int(18 * (1 - t / 0.1)) + 4
                a[..., 0] = np.roll(a[..., 0], sh, axis=1)
                a[..., 2] = np.roll(a[..., 2], -sh, axis=1)
                for y0 in (int(H * 0.3), int(H * 0.62)):
                    a[y0:y0 + 90] = np.roll(a[y0:y0 + 90], 60, axis=1)
                fr = Image.fromarray(a)
        px, py = to_frame(pin, win, VW, H)
        if style == "drop":                                 # координаты метки на наклонённом кадре
            px, py = tilt_point(px, py, tilt, W, VW, H)
        if style == "drop":
            fr = spotlight(fr, (px, py), 0.55 * clamp01((t - 1.1) / 0.3))
        if style == "route":                                # прибыли - карта вокруг чуть темнее, взгляд на метку
            fr = spotlight(fr, (px, py - 60), 0.35 * clamp01((t - T_LAND) / 0.3), r=360, feather=220)
        ov_im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ov = ImageDraw.Draw(ov_im)
        box = None
        if style == "route":                                # линия маршрута со свечением
            u = ease_in_out_cubic(clamp01((t - 0.5) / 1.3)) if t >= 0.5 else 0
            if u > 0:
                head, i = along(u)
                line = [to_frame(p, win, W, H) for p in list(pts[:i + 1]) + [head]]
                glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))   # тёмная тень: линия видна и на бирюзовой воде
                ImageDraw.Draw(glow).line(line, fill=(8, 16, 38, 170), width=40, joint="curve")
                ov_im.alpha_composite(glow.filter(ImageFilter.GaussianBlur(8)))
                ov.line(line, fill=navy, width=24, joint="curve")
                ov.line(line, fill=(255, 255, 255, 255), width=16, joint="curve")
                ov.line(line, fill=teal, width=9, joint="curve")
                hx, hy = line[-1]
                ov.ellipse((hx - 20, hy - 20, hx + 20, hy + 20), fill=(255, 255, 255, 255), outline=navy, width=6)
        if style == "hud" and t >= 0.2:                     # луч радара
            ang = (t - 0.2) / 0.8 * 2 * math.pi - math.pi / 2
            R = 420
            for j in range(14):
                a2 = ang - j * 0.05
                ov.line([(px, py), (px + R * math.cos(a2), py + R * math.sin(a2))],
                        fill=(*teal_rgb, int(150 * (1 - j / 14))), width=6)
            ov.ellipse((px - R, py - R, px + R, py + R), outline=(*teal_rgb, 120), width=3)
            ov.ellipse((px - R / 2, py - R / 2, px + R / 2, py + R / 2), outline=(*teal_rgb, 80), width=2)
        tp = t - T_LAND
        if tp >= 0:
            if style == "drop":
                p = clamp01(tp / 0.35)
                drop = (1 - ease_out_back(p)) * 220
                rings(ov, px, py, tp - 0.35, teal_rgb) if tp > 0.35 else None
                draw_pin(ov, px, py - drop, teal, navy, PIN, shadow=p)
            else:
                rings(ov, px, py, tp, teal_rgb)
                sc = ease_out_back(clamp01(tp / 0.3))
                draw_pin(ov, px, py, teal, navy, max(0.05, sc * PIN), shadow=clamp01(tp / 0.3))
            box = [px - 190, py - 175 * PIN - 20, px + 190, py + 40]
        t_lab = T_LAND + (0.4 if style == "drop" else 0.15)
        if lab_text and t >= t_lab:
            tl = t - t_lab
            if style == "hud":
                typed = min(len(lab_text), int(tl / 0.035) + 1)
                li = label_img(lab_text, f_label, teal, navy, typed, cursor=int(t * 4) % 2 == 0)
                sc = 1.0
            else:
                li = label_img(lab_text, f_label, teal, navy)
                tt = clamp01(tl / 0.3)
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
    if lab_text:
        pops.append(round(T_LAND + (0.4 if style == "drop" else 0.15), 2))
    return boxes, [p for p in pops if p < length]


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
