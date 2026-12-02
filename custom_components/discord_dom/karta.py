"""Karta powitalna (PNG): awatar w okręgu, „WITAJ”, nick, numer członka. W grudniu–6 stycznia wersja świąteczna (śnieg, lampki)."""
from __future__ import annotations

from datetime import date
import io
import math
from pathlib import Path
import random

FONTY = Path(__file__).parent / "fonty"


def swieta(d: date | None = None) -> bool:
    d = d or date.today()
    return d.month == 12 or (d.month == 1 and d.day <= 6)


def rysuj(awatar: bytes | None, nick: str, serwer: str, numer: int, swiateczna: bool | None = None,
          naglowek: str | None = None, pigulka: str | None = None, boost: bool = False) -> bytes:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    sw = swieta() if swiateczna is None else swiateczna
    W, H = 1100, 400
    S = 2  # rysujemy w 2× i zmniejszamy – gładkie krawędzie
    img = Image.new("RGB", (W * S, H * S))
    px = ImageDraw.Draw(img)
    g1, g2 = ((12, 38, 32), (88, 14, 26)) if sw else ((18, 16, 48), (70, 22, 110))
    if boost:
        g1, g2 = (40, 12, 70), (150, 30, 120)
    for y in range(H * S):  # ukośny gradient (pionowe pasy wystarczą przy rozmyciu)
        t = y / (H * S)
        px.line([(0, y), (W * S, y)], fill=tuple(int(g1[i] + (g2[i] - g1[i]) * t) for i in range(3)))
    # poświata
    blask = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(blask)
    kol_blask = (255, 120, 230, 90) if boost else (255, 200, 90, 70) if sw else (110, 140, 255, 70)
    bd.ellipse([-150 * S, -150 * S, 520 * S, 520 * S], fill=kol_blask)
    bd.ellipse([800 * S, 180 * S, 1300 * S, 700 * S], fill=(255, 60, 120, 45) if not sw else (220, 40, 60, 55))
    blask = blask.filter(ImageFilter.GaussianBlur(90 * S))
    img = Image.alpha_composite(img.convert("RGBA"), blask)
    d = ImageDraw.Draw(img)
    rnd = random.Random(nick)
    if sw:  # śnieg
        for _ in range(140):
            x, y, r = rnd.randint(0, W * S), rnd.randint(0, H * S), rnd.choice([2, 3, 3, 4, 5, 6]) * S // 2 + 1
            d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rnd.randint(110, 230)))
        kolory = [(255, 70, 70), (255, 210, 60), (70, 220, 120), (80, 170, 255), (255, 120, 220)]
        for i in range(24):  # girlanda lampek u góry
            x = int((i + .5) * W * S / 24)
            y = int((22 + 14 * math.sin(i / 24 * math.pi * 2 * 2)) * S)
            k = kolory[i % len(kolory)]
            gl = Image.new("RGBA", img.size, (0, 0, 0, 0))
            ImageDraw.Draw(gl).ellipse([x - 16 * S, y - 16 * S, x + 16 * S, y + 16 * S], fill=k + (90,))
            img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(8 * S)))
            d = ImageDraw.Draw(img)
            d.ellipse([x - 7 * S, y - 7 * S, x + 7 * S, y + 7 * S], fill=k + (255,))
        d.line([(0, 18 * S)] + [(int((i + .5) * W * S / 24), int((22 + 14 * math.sin(i / 24 * math.pi * 4)) * S) - 8 * S) for i in range(24)] + [(W * S, 18 * S)],
               fill=(30, 50, 35, 255), width=3 * S)
    else:
        for _ in range(60):
            x, y = rnd.randint(0, W * S), rnd.randint(0, H * S)
            d.ellipse([x - S, y - S, x + S, y + S], fill=(255, 255, 255, rnd.randint(60, 180)))
    # szklana karta
    karta = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(karta).rounded_rectangle([40 * S, 60 * S, (W - 40) * S, (H - 30) * S], radius=36 * S, fill=(0, 0, 0, 95), outline=(255, 255, 255, 50), width=2 * S)
    img = Image.alpha_composite(img, karta)
    d = ImageDraw.Draw(img)
    # awatar
    R = 115 * S
    cx, cy = 200 * S, 215 * S
    if awatar:
        try:
            av = Image.open(io.BytesIO(awatar)).convert("RGBA").resize((2 * R, 2 * R))
        except Exception:  # noqa: BLE001
            av = None
    else:
        av = None
    obr = (255, 115, 250) if boost else (255, 215, 90) if sw else (140, 160, 255)
    gl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).ellipse([cx - R - 18 * S, cy - R - 18 * S, cx + R + 18 * S, cy + R + 18 * S], fill=obr + (140,))
    img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(14 * S)))
    d = ImageDraw.Draw(img)
    d.ellipse([cx - R - 7 * S, cy - R - 7 * S, cx + R + 7 * S, cy + R + 7 * S], fill=obr + (255,))
    if av is None:
        av = Image.new("RGBA", (2 * R, 2 * R), (88, 101, 242, 255))
        ImageDraw.Draw(av).text((R, R), (nick[:1] or "?").upper(), font=ImageFont.truetype(str(FONTY / "OpenSans-ExtraBold.ttf"), 120 * S), anchor="mm", fill="white")
    maska = Image.new("L", (2 * R, 2 * R), 0)
    ImageDraw.Draw(maska).ellipse([0, 0, 2 * R, 2 * R], fill=255)
    img.paste(av, (cx - R, cy - R), maska)
    if sw:  # czapka mikołaja na awatarze
        cz = [(cx - 95 * S, cy - 88 * S), (cx + 40 * S, cy - 175 * S), (cx + 110 * S, cy - 70 * S)]
        d.polygon(cz, fill=(210, 30, 45, 255))
        d.rounded_rectangle([cx - 110 * S, cy - 100 * S, cx + 125 * S, cy - 62 * S], radius=19 * S, fill=(250, 250, 250, 255))
        d.ellipse([cx + 22 * S, cy - 198 * S, cx + 62 * S, cy - 158 * S], fill=(250, 250, 250, 255))
    # tekst
    f_b = lambda r: ImageFont.truetype(str(FONTY / "OpenSans-ExtraBold.ttf"), r * S)
    f_s = lambda r: ImageFont.truetype(str(FONTY / "OpenSans-SemiBold.ttf"), r * S)
    x0 = 370 * S
    akcent = (255, 140, 250, 255) if boost else (255, 215, 90, 255) if sw else (160, 180, 255, 255)
    d.text((x0, 98 * S), naglowek or ("WESOŁYCH ŚWIĄT · WITAJ" if sw else "WITAJ NA SERWERZE"), font=f_s(28), fill=akcent)
    rozm = 74
    while rozm > 34 and d.textlength(nick, font=f_b(rozm)) > (W - 80) * S - x0:
        rozm -= 4
    tekst_nick = nick
    while d.textlength(tekst_nick, font=f_b(rozm)) > (W - 80) * S - x0 and len(tekst_nick) > 3:
        tekst_nick = tekst_nick[:-2] + "…"
    yn = int((140 + (74 - rozm) * 0.75) * S)
    d.text((x0 + 3 * S, yn + 3 * S), tekst_nick, font=f_b(rozm), fill=(0, 0, 0, 120))
    d.text((x0, yn), tekst_nick, font=f_b(rozm), fill=(255, 255, 255, 255))
    srv = serwer.replace("🎄", "").strip()
    d.text((x0, 252 * S), srv[:40], font=f_s(32), fill=(235, 235, 245, 230))
    pigu = pigulka or f"#{numer} osoba na serwerze"
    tw = d.textlength(pigu, font=f_s(24))
    d.rounded_rectangle([x0, 305 * S, x0 + tw + 40 * S, 345 * S], radius=20 * S, fill=akcent[:3] + (40,), outline=akcent[:3] + (160,), width=2 * S)
    d.text((x0 + 20 * S, 325 * S), pigu, font=f_s(24), fill=(255, 255, 255, 255), anchor="lm")
    wyj = io.BytesIO()
    img.convert("RGB").resize((W, H), Image.LANCZOS).save(wyj, "PNG", optimize=True)
    return wyj.getvalue()


def baner(ikona: bytes | None, tytul: str, podtytul: str, serwer: str, swiateczna: bool | None = None) -> bytes:
    """Baner nad regulaminem/weryfikacją: ikona serwera w okręgu, duży tytuł, podtytuł."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    sw = swieta() if swiateczna is None else swiateczna
    W, H, S = 1100, 300, 2
    img = Image.new("RGB", (W * S, H * S))
    px = ImageDraw.Draw(img)
    g1, g2 = ((10, 44, 30), (96, 16, 30)) if sw else ((16, 18, 52), (64, 24, 112))
    for x in range(W * S):
        t = x / (W * S)
        px.line([(x, 0), (x, H * S)], fill=tuple(int(g1[i] + (g2[i] - g1[i]) * t) for i in range(3)))
    blask = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(blask)
    bd.ellipse([-100 * S, -200 * S, 450 * S, 420 * S], fill=(255, 205, 90, 80) if sw else (110, 140, 255, 80))
    bd.ellipse([780 * S, 60 * S, 1250 * S, 520 * S], fill=(230, 50, 70, 60) if sw else (255, 70, 160, 50))
    img = Image.alpha_composite(img.convert("RGBA"), blask.filter(ImageFilter.GaussianBlur(80 * S)))
    d = ImageDraw.Draw(img)
    rnd = random.Random(tytul)
    for _ in range(110 if sw else 50):
        x, y = rnd.randint(0, W * S), rnd.randint(0, H * S)
        r = (rnd.choice([2, 3, 4, 5]) if sw else 1) * S // 2 + 1
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rnd.randint(90, 220)))
    if sw:
        kolory = [(255, 70, 70), (255, 210, 60), (70, 220, 120), (80, 170, 255), (255, 120, 220)]
        pkt = [(int((i + .5) * W * S / 22), int((16 + 12 * math.sin(i / 22 * math.pi * 4)) * S)) for i in range(22)]
        d.line([(0, 12 * S)] + [(x, y - 7 * S) for x, y in pkt] + [(W * S, 12 * S)], fill=(30, 50, 35, 255), width=3 * S)
        gl = Image.new("RGBA", img.size, (0, 0, 0, 0))
        gd = ImageDraw.Draw(gl)
        for i, (x, y) in enumerate(pkt):
            gd.ellipse([x - 15 * S, y - 15 * S, x + 15 * S, y + 15 * S], fill=kolory[i % 5] + (100,))
        img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(7 * S)))
        d = ImageDraw.Draw(img)
        for i, (x, y) in enumerate(pkt):
            d.ellipse([x - 6 * S, y - 6 * S, x + 6 * S, y + 6 * S], fill=kolory[i % 5] + (255,))
    R, cx, cy = 92 * S, 170 * S, 160 * S
    obr = (255, 215, 90) if sw else (140, 160, 255)
    gl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(gl).ellipse([cx - R - 16 * S, cy - R - 16 * S, cx + R + 16 * S, cy + R + 16 * S], fill=obr + (130,))
    img = Image.alpha_composite(img, gl.filter(ImageFilter.GaussianBlur(12 * S)))
    d = ImageDraw.Draw(img)
    d.ellipse([cx - R - 6 * S, cy - R - 6 * S, cx + R + 6 * S, cy + R + 6 * S], fill=obr + (255,))
    av = None
    if ikona:
        try:
            av = Image.open(io.BytesIO(ikona)).convert("RGBA").resize((2 * R, 2 * R))
        except Exception:  # noqa: BLE001
            av = None
    if av is None:
        av = Image.new("RGBA", (2 * R, 2 * R), (88, 101, 242, 255))
        ImageDraw.Draw(av).text((R, R), (serwer.strip("🎄 ")[:1] or "W").upper(), font=ImageFont.truetype(str(FONTY / "OpenSans-ExtraBold.ttf"), 100 * S), anchor="mm", fill="white")
    maska = Image.new("L", (2 * R, 2 * R), 0)
    ImageDraw.Draw(maska).ellipse([0, 0, 2 * R, 2 * R], fill=255)
    img.paste(av, (cx - R, cy - R), maska)
    fb = ImageFont.truetype(str(FONTY / "OpenSans-ExtraBold.ttf"), 86 * S)
    fs = ImageFont.truetype(str(FONTY / "OpenSans-SemiBold.ttf"), 30 * S)
    fm = ImageFont.truetype(str(FONTY / "OpenSans-SemiBold.ttf"), 24 * S)
    x0 = 310 * S
    akcent = (255, 215, 90, 255) if sw else (170, 185, 255, 255)
    d.text((x0, 58 * S), serwer.replace("🎄", "").strip().upper()[:40], font=fm, fill=akcent)
    d.text((x0 + 4 * S, 86 * S + 4 * S), tytul, font=fb, fill=(0, 0, 0, 120))
    d.text((x0, 86 * S), tytul, font=fb, fill=(255, 255, 255, 255))
    d.text((x0 + 2 * S, 210 * S), podtytul, font=fs, fill=(235, 235, 245, 235))
    wyj = io.BytesIO()
    img.convert("RGB").resize((W, H), Image.LANCZOS).save(wyj, "PNG", optimize=True)
    return wyj.getvalue()
