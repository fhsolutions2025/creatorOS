#!/usr/bin/env python3
"""Hinglish documentary, shadow-theatre style. Deterministic: Pillow + numpy + scipy -> ffmpeg.
Render model (grammar borrowed from the Shadow Puppetry style idea): image = tonemap(lamp x hide transmission x cloth).
Usage: render_hg.py [scene ...] | --preview T | --still scene T out.png"""
import json, math, os, subprocess, sys
MIXED = os.environ.get("MIXED") == "1"; VERT = os.environ.get("VERT") == "1"; OUT = os.environ.get("OUT", "build_hg")
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from scipy.ndimage import gaussian_filter, binary_erosion

W, H, FPS, TAIL = 1280, 720, 30, 2.0
SX0, SY0, SX1, SY1 = 40, 22, 1240, 612            # the cloth screen
GROUND = 548
tl = json.load(open("timeline_hg.json")); sg = json.load(open("segments_hg.json"))
SEG = {s["id"]: s for s in tl["segments"]}
TEXT = {s["id"]: s["text"] for s in sg["segments"]}
META = {s["id"]: s for s in sg["scenes"]}
ORDER = ["title", "crash", "aftermath", "inquiries", "ashes", "outro"]
FIRST = {"crash": "seg03", "aftermath": "seg05", "inquiries": "seg07", "ashes": "seg09", "outro": "seg11"}
STARTS = [0.0] + [SEG[FIRST[k]]["start"] - 0.3 for k in ORDER[1:]]
TOTAL = tl["total"] + TAIL
SF = [round(s * FPS) for s in STARTS] + [round(TOTAL * FPS)]

FD = "/usr/share/fonts/truetype/freefont/"
def fnt(n, s): return ImageFont.truetype(FD + n, s)
F_CAP, F_CAPB = fnt("FreeSans.ttf", 34), fnt("FreeSansBold.ttf", 37)
F_H, F_HT, F_SUB = fnt("FreeSerifBold.ttf", 50), fnt("FreeSerifBold.ttf", 78), fnt("FreeSans.ttf", 27)
F_PL, F_PLS, F_Q, F_SM = fnt("FreeSerifBold.ttf", 34), fnt("FreeSansBold.ttf", 22), fnt("FreeSerifBold.ttf", 46), fnt("FreeSans.ttf", 15)

# dyes (transmission colours): light passes through, tinted
INK, BRN, RED, AMB, TEAL = (38, 22, 16), (128, 78, 36), (178, 46, 30), (226, 152, 52), (36, 118, 116)
GRN, PALE, BONE, HOLE, SKIN = (66, 108, 58), (244, 214, 158), (214, 172, 112), (255, 244, 208), (122, 62, 34)
GOLD, WHITE, CORAL = (240, 196, 96), (246, 238, 222), (236, 112, 96)
clamp = lambda x, a=0.0, b=1.0: max(a, min(b, x))
ease3 = lambda x: 1 - (1 - clamp(x)) ** 3
smooth = lambda x: (lambda u: u * u * (3 - 2 * u))(clamp(x))

# ---------- word times per cue token (fallback: proportional) ----------
TOK = {}
for s in sg["segments"]:
    toks = TEXT[s["id"]].split(); ws = SEG[s["id"]]["words"]
    if len(toks) == len(ws): TOK[s["id"]] = [(max(0.0, w["start"]), w["end"]) for w in ws]
    else:
        a, b = max(0.0, ws[0]["start"]), ws[-1]["end"]; ln = np.array([len(t) + 1 for t in toks], float); c = np.concatenate([[0], np.cumsum(ln)]) / ln.sum()
        TOK[s["id"]] = [(a + (b - a) * c[i], a + (b - a) * c[i + 1]) for i in range(len(toks))]
        print("align fallback", s["id"], len(toks), len(ws), file=sys.stderr)

# ---------- captions on the stage base ----------
def split_fit(toks, maxw=1080):
    wid = sum(F_CAP.getlength(t[0] + " ") for t in toks)
    if wid <= maxw or len(toks) < 2: return [toks]
    cm = [i for i, t in enumerate(toks[:-1]) if t[0].endswith(",")]; mid = len(toks) // 2
    k = min(cm, key=lambda i: abs(i + 1 - mid)) + 1 if cm else mid
    return split_fit(toks[:k], maxw) + split_fit(toks[k:], maxw)
EMPH = {"crash", "नहीं", "reject", "proof", "शक", "evidence", "थमा"}
CHUNKS = []
for s in sg["segments"]:
    toks = TEXT[s["id"]].split(); tk = [(toks[i], TOK[s["id"]][i][0], TOK[s["id"]][i][1]) for i in range(len(toks))]
    sent, cur = [], []
    for t in tk:
        cur.append(t)
        if t[0][-1] in "।.?!": sent.append(cur); cur = []
    if cur: sent.append(cur)
    for st in sent: CHUNKS += split_fit(st)
SHOW = [c[0][1] - 0.05 for c in CHUNKS]
HIDE = [min(c[-1][2] + 0.45, (SHOW[i + 1] - 0.02) if i + 1 < len(CHUNKS) else 1e9) for i, c in enumerate(CHUNKS)]
def strip(w): return w.strip("।,.?!")

def draw_caption(d, tg):
    for i, c in enumerate(CHUNKS):
        if SHOW[i] <= tg < HIDE[i]:
            fs = [F_CAPB if strip(t[0]) in EMPH else F_CAP for t in c]; ws = [fs[k].getlength(t[0]) for k, t in enumerate(c)]
            sp = F_CAP.getlength(" ") + 2; x = (W - (sum(ws) + sp * (len(c) - 1))) / 2
            for j, t in enumerate(c):
                nxt = c[j + 1][1] if j + 1 < len(c) else t[2] + 0.2; a = ease3((tg - t[1]) / 0.2)
                if a > 0:
                    cur = t[1] <= tg < nxt; emph = strip(t[0]) in EMPH; col = GOLD if cur else (CORAL if emph else WHITE)
                    y = 640 + 10 * (1 - a)
                    d.text((x + 1, y + 2), t[0], font=fs[j], fill=(0, 0, 0, int(200 * a))); d.text((x, y), t[0], font=fs[j], fill=col + (int(255 * a),))
                x += ws[j] + sp
            return

# ---------- drawing pen: transform, rotate, flip, jitter ----------
class Pen:
    def __init__(s, d, x, y, sc=1.0, fl=1, ang=0.0, jit=(0, 0)):
        s.d, s.x, s.y, s.sc, s.fl, s.c, s.s, s.j = d, x + jit[0], y + jit[1], sc, fl, math.cos(ang), math.sin(ang), (0, 0)
    def pt(s, p):
        px, py = s.c * p[0] - s.s * p[1], s.s * p[0] + s.c * p[1]
        return (s.x + s.fl * s.sc * px, s.y + s.sc * py)
    def poly(s, pts, fill): s.d.polygon([s.pt(p) for p in pts], fill=fill)
    def ell(s, c, rx, ry, fill):
        x, y = s.pt(c); s.d.ellipse((x - rx * s.sc, y - ry * s.sc, x + rx * s.sc, y + ry * s.sc), fill=fill)
    def line(s, a, b, w, fill): s.d.line([s.pt(a), s.pt(b)], fill=fill, width=max(1, int(w * s.sc)))
    def limb(s, pts, w, fill):
        for a, b in zip(pts[:-1], pts[1:]): s.line(a, b, w, fill)
        for p in pts: s.ell(p, w / 2, w / 2, fill)
    def rect(s, x0, y0, x1, y1, fill): s.poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], fill)
    def text(s, c, t, f, fill, anchor="mm"): s.d.text(s.pt(c), t, font=f, fill=fill, anchor=anchor)

def jit(t, seed, amp=1.0):
    return (amp * (1.3 * math.sin(t * 6.1 + seed * 3.1) + 0.8 * math.sin(t * 11.7 + seed)), amp * (0.9 * math.sin(t * 7.3 + seed * 2.2)))

def figure(d, x, y, sc=1.0, fl=1, coat=BRN, trou=INK, walk=None, arms=(0.25, 0.9, -0.2, 0.5), cap=True, bow=0.0, beard=False,
           turban=False, seed=0, t=0.0, rod=True, head_turn=0.0, hair=False, sit=False):
    """Profile jointed puppet, ~200 units tall, origin at the feet."""
    P = Pen(d, x, y, sc, fl, jit=jit(t, seed)); hip = (0, -92)
    def up(p):                                     # lean the upper body about the hip
        dx, dy = p[0] - hip[0], p[1] - hip[1]; c, s = math.cos(bow), math.sin(bow)
        return (hip[0] + c * dx - s * dy, hip[1] + s * dx + c * dy)
    ph = 0 if walk is None else walk
    if sit: P.poly([(-56, -2), (-34, -48), (30, -50), (62, -4)], trou); P.ell((0, -4), 56, 7, tuple(int(v * 0.8) for v in trou))
    for k, shade in (() if sit else ((1, 0.8), (0, 1.0))):
        a1 = (0.5 * math.sin(ph + k * math.pi)) if walk is not None else (0.06 if k else -0.05)
        a2 = a1 - (0.55 * max(0, math.sin(ph + k * math.pi + 1.1)) if walk is not None else 0.0)
        kn = (hip[0] + 46 * math.sin(a1), hip[1] + 46 * math.cos(a1)); ft = (kn[0] + 46 * math.sin(a2), kn[1] + 46 * math.cos(a2))
        col = tuple(int(v * shade) for v in trou); P.limb([hip, kn, ft], 15, col); P.poly([(ft[0] - 6, ft[1] - 4), (ft[0] + 20, ft[1] - 2), (ft[0] + 20, ft[1] + 5), (ft[0] - 6, ft[1] + 5)], INK)
    sh = up((2, -146))
    def arm(a1, a2, col):
        el = (sh[0] + 38 * math.sin(a1 + bow), sh[1] + 38 * math.cos(a1 + bow)); hd = (el[0] + 36 * math.sin(a2 + bow), el[1] + 36 * math.cos(a2 + bow))
        P.limb([sh, el, hd], 12, col); P.ell(hd, 6, 6, SKIN); return hd
    arm(arms[2], arms[3], tuple(int(v * 0.75) for v in coat))
    P.poly([up(p) for p in [(-15, -152), (14, -152), (23, -70), (-23, -70)]], coat)
    for k in range(4): P.ell(up((7, -140 + 17 * k)), 2.3, 2.3, HOLE)
    for k in range(6): P.ell(up((-18 + k * 7.5, -76)), 2.0, 2.0, HOLE)
    hdp = up((5 + 3 * head_turn, -171))
    P.poly([up((-3, -158)), up((9, -158)), up((8, -146)), up((-3, -146))], SKIN)
    P.ell(hdp, 13, 15, SKIN); fx = 1 if head_turn >= 0 else -1
    P.poly([(hdp[0] + 11, hdp[1] - 2), (hdp[0] + 22, hdp[1] + 4), (hdp[0] + 11, hdp[1] + 6)], SKIN)
    if cap:
        P.poly([(hdp[0] - 13, hdp[1] - 8), (hdp[0] + 15, hdp[1] - 8), (hdp[0] + 16, hdp[1] - 20), (hdp[0] - 11, hdp[1] - 19)], INK)
        P.poly([(hdp[0] + 14, hdp[1] - 9), (hdp[0] + 30, hdp[1] - 6), (hdp[0] + 14, hdp[1] - 4)], INK); P.ell((hdp[0] + 3, hdp[1] - 14), 2.2, 2.2, HOLE)
    if turban: P.ell((hdp[0] - 1, hdp[1] - 12), 17, 11, tuple(int(v * 0.9) for v in AMB)); P.ell((hdp[0] + 2, hdp[1] - 12), 3, 3, HOLE)
    if hair: P.ell((hdp[0] - 4, hdp[1] - 6), 14, 11, INK)
    if beard: P.poly([(hdp[0] + 4, hdp[1] + 4), (hdp[0] + 14, hdp[1] + 8), (hdp[0] + 8, hdp[1] + 34), (hdp[0] - 4, hdp[1] + 14)], (214, 200, 176))
    hd0 = arm(arms[0], arms[1], coat)
    if rod:
        hx, hy = P.pt(hd0); d.line((hx, hy, hx + 4, SY1), fill=(120, 92, 66), width=2)
    return hd0

def lying(d, x, y, sc=1.0, t=0.0):
    P = Pen(d, x, y, sc, 1, jit=jit(t, 9, 0.4))
    P.poly([(-20, 0), (120, -6), (150, 2), (150, 18), (-20, 18)], TEAL)
    for k in range(6): P.ell((-4 + k * 24, 8), 2.2, 2.2, HOLE)
    P.ell((-34, 2), 19, 15, PALE)
    for k in range(3): P.line((-48, -6 + k * 7), (-20, -4 + k * 7), 2, INK)
    P.poly([(-18, 0), (-10, 6), (-18, 9)], SKIN)

def plane(d, x, y, sc=1.0, ang=0.0, t=0.0, fl=1, prop=1.0, jt=0.6):
    P = Pen(d, x, y, sc, fl, ang, jit(t, 4, jt))
    P.poly([(-150, -6), (-135, -60), (-118, -60), (-92, -20)], INK)                                  # fin
    P.poly([(-146, 0), (-100, -4), (-100, 8), (-146, 10)], tuple(int(v * 0.8) for v in INK))          # tailplane
    P.poly([(150, 2), (126, -18), (92, -28), (40, -32), (-80, -22), (-150, -6), (-150, 5), (-80, 14), (40, 24), (110, 16)], INK)  # fuselage
    P.poly([(92, -26), (140, -6), (120, 10), (80, 8)], (60, 80, 80))                                  # glazed nose
    P.poly([(30, 12), (-48, 18), (-34, 24), (46, 20)], (52, 34, 26))                                   # wing seen edge-on
    P.ell((12, 20), 40, 11, (74, 48, 34)); P.ell((12, 20), 6, 6, HOLE)
    P.ell((-30, -6), 12, 12, RED)                                                                      # roundel
    for k in range(7): P.ell((70 - k * 18, -14), 4, 4.5, HOLE)
    P.ell((52, 20), 2.5, 24 * 0.9, (150, 120, 80)) if prop < 0.5 else None
    for k in range(3):
        a = t * 46 * prop + k * 2.094; P.line((54, 20), (54, 20 + 26 * math.sin(a)), 3, (30, 20, 14))
    P.ell((54, 20), 4, 4, HOLE)

def cloud(d, x, y, sc=1.0, col=(246, 224, 176)):
    P = Pen(d, x, y, sc)
    for dx, dy, r in ((0, 0, 26), (28, -10, 34), (60, 0, 28), (34, 12, 30), (-24, 10, 20), (84, 10, 18)): P.ell((dx, dy), r, r * 0.8, col)

def hills(d, off=0.0):
    P = Pen(d, 0, GROUND, 1)
    for base, hgt, col, par in ((-20, 150, (232, 196, 138), 0.3), (-10, 100, (214, 172, 112), 0.6)):
        o = -(off * par) % 1400
        for rep in (-1, 0, 1):
            pts = [(-60 + rep * 1400 + o, 0)] + [(-60 + rep * 1400 + o + i * 70, -(hgt * (0.55 + 0.45 * math.sin(i * 0.9 + base)) * (1 if i % 2 else 0.8))) for i in range(0, 22)] + [(1500 + rep * 1400 + o, 0)]
            P.poly(pts, col)

def ground(d, t=0):
    d.rectangle((SX0, GROUND, SX1, SY1), fill=(112, 70, 36))
    for k in range(60): d.ellipse((SX0 + 8 + k * 21, GROUND + 14 + 12 * (k % 3), SX0 + 14 + k * 21, GROUND + 20 + 12 * (k % 3)), fill=HOLE)
    d.line((SX0, GROUND, SX1, GROUND), fill=INK, width=4)

def sun(d, x, y, r, col=(250, 188, 84)):
    d.ellipse((x - r, y - r, x + r, y + r), fill=col)

def flame(d, x, y, sc, t, seed=0, n=5):
    P = Pen(d, x, y, sc)
    for k in range(n):
        h = (70 + 50 * ((k * 37 + seed) % 7) / 7) * (0.8 + 0.28 * math.sin(t * 9 + k * 1.7 + seed)); bx = (k - n / 2) * 20; sw = 9 * math.sin(t * 7 + k + seed)
        P.poly([(bx - 14, 0), (bx - 8, -h * 0.5), (bx + sw, -h), (bx + 8, -h * 0.5), (bx + 14, 0)], RED)
        P.poly([(bx - 9, 0), (bx - 4, -h * 0.4), (bx + sw * 0.7, -h * 0.72), (bx + 5, -h * 0.4), (bx + 9, 0)], AMB)
        P.poly([(bx - 4, 0), (bx + sw * 0.4, -h * 0.4), (bx + 4, 0)], HOLE)

def smoke(d, x, y, t, rise=240, n=9, sc=1.0, seed=0):
    for k in range(n):
        a = ((t * 0.38 + k / n) % 1.0); r = (14 + a * 40) * sc; px = x + 40 * math.sin(a * 3 + k + seed) * sc + a * 40; py = y - a * rise * sc
        c = tuple(int(v) for v in (70 + 120 * a, 52 + 100 * a, 40 + 80 * a)); d.ellipse((px - r, py - r, px + r, py + r), fill=c)

def table(d, x, y, w, t=0):
    P = Pen(d, x, y, 1)
    P.rect(-w / 2, -70, w / 2, -56, INK); P.rect(-w / 2 + 14, -56, w / 2 - 14, 0, (86, 48, 28))
    for k in range(int(w // 34)): P.ell((-w / 2 + 34 + k * 34, -30), 8, 8, HOLE); P.ell((-w / 2 + 34 + k * 34, -30), 3, 3, RED)
    P.rect(-w / 2, -72, w / 2, -68, AMB)

def plaque(d, x, y, text, w=130, a=1.0, sc=1.0, f=None, col=HOLE, fill=INK):
    if a <= 0: return
    hh = 52 * sc; P = Pen(d, x, y + (1 - a) * -40, sc)
    P.line((-w / 4, -60), (-w / 4, 0), 2, (92, 70, 52)); P.line((w / 4, -60), (w / 4, 0), 2, (92, 70, 52))
    P.poly([(-w / 2, 0), (w / 2, 0), (w / 2, 52), (w / 2 - 10, 62), (-w / 2 + 10, 62), (-w / 2, 52)], fill)
    P.d.rounded_rectangle([P.pt((-w / 2 + 7, 7)), P.pt((w / 2 - 7, 55))], 6, outline=AMB, width=2)
    P.text((0, 31), text, f or F_PL, col)

def qmark(d, x, y, a, sc=1.0, t=0.0, seed=0):
    if a <= 0: return
    s = sc * (0.6 + 0.4 * ease3(a)); P = Pen(d, x, y - 6 * math.sin(t * 3 + seed) , s)
    P.ell((0, 0), 30, 28, INK); P.poly([(-6, 24), (6, 24), (-14, 46)], INK); P.text((0, -2), "?", F_Q, HOLE)

def pagoda(d, x, y, sc=1.0, tiers=4, t=0.0, bell=None):
    P = Pen(d, x, y, sc)
    P.rect(-48, -40, 48, 0, (100, 60, 34))
    for k in range(tiers):
        w = 118 - k * 18; yy = -40 - k * 54
        P.rect(-w * 0.6, yy - 40, w * 0.6, yy, (130, 80, 40)); P.ell((0, yy - 20), 7, 11, HOLE)
        P.poly([(-w - 14, yy - 36), (-w * 0.55, yy - 52), (w * 0.55, yy - 52), (w + 14, yy - 36), (w * 0.72, yy - 28), (-w * 0.72, yy - 28)], INK)
        P.ell((-w - 10, yy - 38), 4, 4, HOLE); P.ell((w + 10, yy - 38), 4, 4, HOLE)
    top = -40 - tiers * 54; P.rect(-2, top - 80, 2, top - 40, INK)
    for k in range(4): P.ell((0, top - 50 - k * 12), 9 - k * 2, 3, INK)
    if bell is not None:
        sw = 0.35 * math.sin(bell * 9) * math.exp(-bell * 1.3) if bell >= 0 else 0
        B = Pen(d, x + 110 * sc, y - 130 * sc, sc, 1, sw); B.line((0, -30), (0, 0), 3, INK); B.poly([(-14, 30), (14, 30), (10, 4), (-10, 4)], AMB); B.ell((0, 30), 14, 4, INK)

def tree(d, x, y, sc=1.0, col=GRN, seed=0, t=0.0):
    P = Pen(d, x, y, sc); P.poly([(-12, 0), (12, 0), (7, -130), (-7, -130)], (96, 56, 30))
    for dx, dy, r in ((0, -170, 62), (-54, -140, 46), (54, -146, 48), (0, -214, 42)): P.ell((dx, dy), r, r * 0.8, col)
    for k in range(14): P.ell((-70 + (k * 37 % 140), -130 - (k * 53 % 100)), 3.5, 3.5, (200, 230, 150))

def urn(d, x, y, sc=1.0, glow=0.0):
    P = Pen(d, x, y, sc); P.poly([(-26, 0), (26, 0), (34, -40), (20, -64), (-20, -64), (-34, -40)], AMB)
    P.rect(-12, -80, 12, -64, INK); P.ell((0, -84), 14, 6, INK); P.ell((0, -34), 10, 10, RED)
    for k in range(5): P.ell((-20 + k * 10, -12), 2.2, 2.2, HOLE)

def radio(d, x, y, t):
    P = Pen(d, x, y, 1, jit=jit(t, 6, 0.5)); P.rect(-90, -120, 90, 0, INK); P.rect(-80, -110, 40, -10, (120, 74, 36))
    for k in range(5):
        for j in range(5): P.ell((-70 + j * 22, -96 + k * 18), 3, 3, HOLE)
    P.ell((64, -64), 18, 18, AMB); P.line((64, -64), (64 + 12 * math.cos(t * 1.7), -64 + 12 * math.sin(t * 1.7)), 3, INK); P.ell((64, -100), 7, 7, RED)
    P.line((-60, -120), (-100, -230), 4, INK); P.line((-60, -120), (-20, -230), 4, INK); P.ell((-100, -232), 5, 5, HOLE); P.ell((-20, -232), 5, 5, HOLE)

def waves(d, x, y, t, t0, col=AMB, n=4):
    for k in range(n):
        a = ((t - t0) * 0.55 + k / n) % 1.0
        if t < t0: break
        r = 30 + a * 200
        d.arc((x - r, y - r, x + r, y + r), -60, 60, fill=col, width=max(2, int(6 * (1 - a))))
        d.arc((x - r, y - r, x + r, y + r), 120, 240, fill=col, width=max(2, int(6 * (1 - a))))

def helix(d, x, y, t, a=1.0):
    if a <= 0: return
    for i in range(0, 150, 5):
        ph = i * 0.075 + t * 2.2; y1, y2 = 36 * math.sin(ph), 36 * math.sin(ph + math.pi)
        if i % 15 == 0: d.line((x + i, y + y1, x + i, y + y2), fill=(150, 120, 80), width=3)
        for yy, col, z in ((y1, TEAL, math.cos(ph)), (y2, RED, -math.cos(ph))):
            r = 7 + 2.5 * z; d.ellipse((x + i - r, y + yy - r, x + i + r, y + yy + r), fill=col)

def lamp_wall(d, x, y, t):
    pass

def scales(d, x, y, t, tilt):
    P = Pen(d, x, y, 1); P.poly([(-8, 0), (8, 0), (4, -240), (-4, -240)], INK); P.poly([(-70, 0), (70, 0), (50, -14), (-50, -14)], INK); P.ell((0, -244), 12, 12, AMB)
    L = 220; c, s = math.cos(tilt), math.sin(tilt); lx, ly = -L * c, -244 - L * s; rx, ry = L * c, -244 + L * s
    P.line((lx, ly), (rx, ry), 7, INK)
    for (px, py) in ((lx, ly), (rx, ry)):
        P.line((px, py), (px - 80, py + 140), 2, (92, 70, 52)); P.line((px, py), (px + 80, py + 140), 2, (92, 70, 52))
        P.poly([(px - 90, py + 140), (px + 90, py + 140), (px + 60, py + 168), (px - 60, py + 168)], INK); P.ell((px, py + 154), 6, 6, HOLE)
    return P.pt((lx, ly + 168)), P.pt((rx, ry + 168))

def folder(d, x, y, a, tint, sc=1.0):
    if a <= 0: return
    P = Pen(d, x, y + (1 - a) * -60, sc); P.rect(-60, -22, 60, 0, tint); P.poly([(-60, -22), (-30, -22), (-24, -30), (24, -30), (30, -22)], tint); P.rect(-50, -14, 50, -9, HOLE)
    P.rect(-60, -24, 60, -22, INK)

def stamp(d, x, y, text, a, t):
    if a <= 0: return
    s = 1 + 0.5 * (1 - ease3(a)); P = Pen(d, x, y, s, 1, 0)
    P.d.rectangle([P.pt((-120, -34)), P.pt((120, 34))], fill=(250, 226, 184), outline=RED, width=int(6 * s))
    P.text((0, 0), text, F_PL, RED)

def archive_img():
    im = Image.open("commons/images/000_National_Archives_of_India_Building_in_New_Delhi_0.jpg").convert("L")
    im = im.crop((0, 0, int(im.width * 0.8), im.height)).resize((330, 218), Image.LANCZOS)
    a = np.asarray(im, np.float32) / 255; a = np.clip((a - 0.1) * 1.25, 0, 1)
    out = np.stack([a * 1.0, a * 0.78, a * 0.5], -1) * 255
    return Image.fromarray(np.clip(out * 0.9 + 25, 0, 255).astype(np.uint8))
ARCH = None

# ======================= scenes =======================
def words_reveal(d, text, f, x, y, t, t0, col, fade=None, step=0.16, rise=26):
    fo = 1.0 if fade is None else 1 - clamp((t - fade[0]) / (fade[1] - fade[0])); xx = x
    for i, w in enumerate(text.split(" ")):
        tw = t0 + i * step; a = clamp((t - tw) / 0.4) * fo
        if a > 0:
            y2 = y + rise * (1 - ease3((t - tw) / 0.4)); d.text((xx + 2, y2 + 2), w, font=f, fill=(0, 0, 0, int(160 * a))); d.text((xx, y2), w, font=f, fill=col + (int(255 * a),))
        xx += f.getlength(w + " ")

def curtain(d, t, t1):
    """returns True while act B is showing. Red hide curtain sweeps in, then out."""
    pin, pout = clamp((t - t1) / 0.38), clamp((t - t1 - 0.38) / 0.38)
    if 0 < pin < 1 or (pin >= 1 and pout < 1):
        if pout <= 0: x0, x1 = SX0, SX0 + (SX1 - SX0) * smooth(pin)
        else: x0, x1 = SX0 + (SX1 - SX0) * smooth(pout), SX1
        d.rectangle((x0, SY0, x1, SY1), fill=(124, 26, 22))
        for k in range(int(x0 // 40), int(x1 // 40) + 1): d.rectangle((k * 40, SY0, k * 40 + 14, SY1), fill=(88, 16, 14))
        d.rectangle((x0, SY0, x1, SY0 + 10), fill=AMB)
    return t >= t1 + 0.38

def backdrop(d, t, sunpos=None, off=0.0, clouds=True):
    if sunpos: sun(d, *sunpos)
    if clouds:
        for k, (cx, cy, sc) in enumerate(((140, 150, 1.1), (520, 110, 0.9), (900, 170, 1.2), (1180, 120, 0.8))): cloud(d, ((cx - t * (6 + 3 * k)) % 1500) - 120, cy + 14 * math.sin(t * 0.3 + k), sc)
    hills(d, off + t * 4); ground(d, t)

def gear(d, x, y, t, sc=1.0):
    P = Pen(d, x, y, sc)
    for gx in (-10, 40): P.line((gx, 20), (gx - 4, 62), 5, INK); P.ell((gx - 4, 66), 13, 13, INK); P.ell((gx - 4, 66), 4, 4, HOLE)

def scene_title(d, t, tg, S, dur):
    backdrop(d, t, (1010, 215, 96), clouds=True)
    for k, x in enumerate((130, 235)):  # hangars
        P = Pen(d, x, GROUND, 1); P.rect(-46, -56, 46, 0, (150, 100, 56)); P.poly([(-52, -56), (0, -92), (52, -56)], INK); P.rect(-22, -44, 22, 0, INK)
    tree(d, 430, GROUND, 0.7)
    ws, we = 3.0, TOK["seg02"][-1][1] - S - 1.8
    tx = max(0.0, TOK["seg02"][-1][1] - S - 1.2); px = 900 + (0.0 if t < tx else 130 * (t - tx) ** 2); py = GROUND - 82 - (0 if t < tx + 0.9 else 14 * (t - tx - 0.9))
    gear(d, px, py, t); plane(d, px, py, 1.0, -0.03 * clamp(t - tx - 0.9), t, prop=0.15 + 0.85 * smooth((t - tx + 0.5) / 1.5))
    if t >= we + 0.5:
        P = Pen(d, px, py, 1); P.ell((72, -14), 5, 6, SKIN)
    if t < we + 0.5:
        p = clamp((t - ws) / (we - ws)); x = 150 + (745 - 150) * smooth(p) if t >= ws else 150
        walking = ws <= t < we
        figure(d, x, GROUND, 1.0, 1, walk=(x * 0.075) if walking else None, arms=(0.35 * math.sin(x * 0.075) if walking else 0.1, 0.6, -0.35 * math.sin(x * 0.075) if walking else -0.1, 0.3), t=t, seed=1)
    return 0.12 + 0.88 * smooth(t / 2.2)

def scene_crash(d, t, tg, S, dur):
    Z4 = TOK["seg04"][0][0] - S - 0.45; actB = (t >= Z4) if MIXED else (t >= Z4 + 0.38)
    tc = TOK["seg03"][7][0] - S; flash = 1.0; lamp = 1.0
    if not actB:
        backdrop(d, t, (330, 240, 90), off=t * 6)
        tf = tc - 1.1
        if t < tf: x, y, ang = 120 + (700 - 120) * (t / tf) * 0.82, 215 + 8 * math.sin(t * 1.4), 0.0
        elif t < tc: u = (t - tf) / (tc - tf); x, y, ang = 120 + 574 * 0.82 + 126 * u, 215 + (GROUND - 90 - 215) * u * u, 0.9 * u
        else: x, y, ang = 802, GROUND - 56, 0.42
        if t < tc:
            plane(d, x, y, 1.0, ang, t, prop=1.0)
            if t >= tf: smoke(d, x - 60, y - 10, t, 120, 8, 0.8, 1); flame(d, x + 10, y - 10, 0.6, t, 2)
        else:
            plane(d, x, y, 1.0, ang, t, prop=0.0, jt=0.2); u = t - tc
            flame(d, x + 40, GROUND - 4, 1.0 + 0.5 * clamp(u / 1.2), t, 3, 7); flame(d, x - 60, GROUND - 4, 0.8, t, 5, 5); smoke(d, x, GROUND - 60, t, 320, 11, 1.1)
            lamp *= 1 + 1.6 * math.exp(-u * 5)
        for ex in (170, 310): tree(d, ex, GROUND, 0.55, (140, 120, 60))
    else:
        d.rectangle((SX0, SY0, SX1, SY1), fill=(232, 204, 150)); d.rectangle((SX0, GROUND, SX1, SY1), fill=(120, 76, 40))
        for k in range(24): d.ellipse((SX0 + 14 + k * 52, GROUND + 22, SX0 + 22 + k * 52, GROUND + 30), fill=HOLE)
        P = Pen(d, 1010, 210, 1); P.rect(-70, -90, 70, 90, INK); P.rect(-60, -80, 60, 80, (252, 232, 190))
        P.line((0, -80), (0, 80), 4, INK); P.line((-60, 0), (60, 0), 4, INK)
        mt = TOK["seg04"][11][0] - S; mu = smooth((t - mt) / 6.0); sun(d, 1010 - 28 + 0 * mu, 238 - 100 * mu, 24, (236, 214, 150) if mu > 0.01 else (252, 232, 190)) if False else None
        P2 = Pen(d, 640, 150, 1); P2.ell((0, 0), 48, 48, INK); P2.ell((0, 0), 41, 41, (250, 236, 200))
        for k in range(12): a = k * math.pi / 6; P2.ell((34 * math.sin(a), -34 * math.cos(a)), 2.5, 2.5, INK)
        hm = (t - Z4) * 0.9; P2.line((0, 0), (30 * math.sin(hm * 6), -30 * math.cos(hm * 6)), 4, INK); P2.line((0, 0), (22 * math.sin(hm * 0.5), -22 * math.cos(hm * 0.5)), 5, INK)
        B = Pen(d, 120, GROUND, 1)
        for lx in (60, 430): B.rect(lx, -62, lx + 10, 0, INK)
        B.rect(40, -70, 460, -60, INK); B.rect(46, -60, 454, -40, RED); B.rect(36, -126, 50, -60, INK)
        for k in range(8): B.ell((70 + k * 48, -50), 3, 3, HOLE)
        lying(d, 190, GROUND - 78, 1.0, t)
        bw = smooth((t - (TOK["seg04"][13][0] - S)) / 1.2)
        figure(d, 800, GROUND, 1.0, -1, coat=(230, 214, 176), trou=(150, 120, 80), cap=False, bow=0.38 * bw, arms=(0.2, 0.7, -0.1, 0.2), t=t, seed=3)
        figure(d, 930, GROUND, 0.95, -1, coat=TEAL, cap=False, hair=True, arms=(0.1, 0.5, 0.0, 0.3), t=t, seed=5)
        lamp *= 1 - 0.55 * smooth((t - (TOK["seg04"][11][0] - S)) / 5.5)
    if not MIXED: curtain(d, t, Z4)
    return lamp

def scene_aftermath(d, t, tg, S, dur):
    t1 = TOK["seg06"][0][0] - S - 0.45; actB = t >= t1 + 0.38
    if not actB:
        d.rectangle((SX0, SY0, SX1, SY1), fill=(238, 210, 156)); sun(d, 1040, 200, 70, (248, 176, 80)); hills(d, t * 3); ground(d, t)
        pagoda(d, 1030, GROUND, 0.95, 3, t)
        radio(d, 290, GROUND, t); waves(d, 190, 318, t, TOK["seg05"][0][0] - S)
        tu = TOK["seg05"][8][0] - S; tb = smooth((t - tu) / 1.0)
        table(d, 700, GROUND, 190)
        if t >= tu: urn(d, 700, GROUND - 72 - 320 * (1 - ease3((t - tu) / 0.8)), 1.1)
        figure(d, 590, GROUND, 1.0, 1, coat=INK, trou=(70, 50, 36), bow=0.45 * tb, arms=(0.3, 0.8, -0.1, 0.4), t=t, seed=7)
        figure(d, 815, GROUND, 1.0, -1, coat=(96, 60, 40), bow=0.45 * tb, cap=False, turban=True, arms=(0.3, 0.8, -0.1, 0.4), t=t, seed=8)
    else:
        d.rectangle((SX0, SY0, SX1, SY1), fill=(236, 200, 140)); sun(d, 640, 330, 130, (246, 168, 70)); hills(d, t * 3); ground(d, t)
        tree(d, 110, GROUND, 0.8); tree(d, 1170, GROUND, 0.8)
        coats = [BRN, TEAL, RED, (96, 100, 50), INK, AMB, (80, 60, 110)]
        for i in range(7):
            x = 175 + i * 150; fl = 1 if (i % 2 == 0) else -1
            figure(d, x, GROUND + (i % 2) * 8, 0.92, fl, coat=coats[i], cap=(i % 3 == 0), turban=(i % 3 == 1), hair=(i % 3 == 2), arms=(0.2, 0.7, -0.2, 0.3), t=t, seed=10 + i, head_turn=math.sin(t * 2.4 + i) * 0.4)
            qmark(d, x + 10 * fl, GROUND - 235, (t - (TOK["seg06"][3][0] - S) - i * 0.17) / 0.4, 0.8, t, i)
    curtain(d, t, t1)
    return 1.0

def scene_inq(d, t, tg, S, dur):
    A = lambda sid, i: TOK[sid][i][0] - S
    d.rectangle((SX0, SY0, SX1, SY1), fill=(238, 212, 160)); d.rectangle((SX0, GROUND, SX1, SY1), fill=(110, 68, 36))
    for k in range(5): P = Pen(d, 160 + k * 240, GROUND - 60, 1); P.poly([(-40, 0), (-40, -170), (0, -230), (40, -170), (40, 0)], (210, 172, 118)); P.poly([(-26, 0), (-26, -160), (0, -206), (26, -160), (26, 0)], (250, 232, 190))
    judges = [(470, BRN, False), (640, INK, False), (810, (96, 100, 50), True)]
    for i, (x, c, tb) in enumerate(judges): figure(d, x, GROUND + 6, 1.05, 1 if i < 2 else -1, coat=c, cap=(i == 1), turban=tb, hair=(i == 0), arms=(0.3, 1.3, -0.2, 0.5), t=t, seed=20 + i, head_turn=0.0)
    table(d, 640, GROUND + 6, 640)
    for sid, i, x, txt in (("seg07", 0, 470, "1956"), ("seg07", 3, 640, "1970"), ("seg08", 0, 810, "2005")): plaque(d, x, 100, txt, 150, ease3((t - A(sid, i)) / 0.5))
    for x, sid, i in ((470, "seg07", 10), (640, "seg07", 10), (810, "seg08", 10)):
        a = ease3((t - A(sid, i)) / 0.5)
        if a > 0:
            plane(d, x, 238 - 40 * (1 - a), 0.24, 0.55, t, prop=0.0, jt=0.0)
    xa = ease3((t - A("seg08", 12)) / 0.3)
    if xa > 0: P = Pen(d, 810, 238, 1); P.line((-30, -30 * xa), (30 * xa, 30 * xa) if False else (30, 30), 8, RED); P.line((30, -30), (-30, 30), 8, RED)
    bk = ease3((t - A("seg08", 14)) / 0.5)
    if bk > 0:
        P = Pen(d, 540, GROUND - 76 - 40 * (1 - bk), 1); P.poly([(-70, 0), (0, -10), (0, 6), (-70, 14)], PALE); P.poly([(0, -10), (70, 0), (70, 14), (0, 6)], (232, 196, 140)); P.rect(-4, -10, 4, 6, INK)
        for k in range(4): P.line((-60, 2 + k * 3 - 2), (-10, -2 + k * 3), 1, BONE)
        P.text((0, -26), "Taiwan", F_SM, INK)
    tb = A("seg07", 15)
    if t > tb - 0.2:
        bx = 130 + 0 * t; sh = t > A("seg07", 18)
        figure(d, 80 + 140 * ease3((t - tb) / 1.0), GROUND, 1.0, (1 if int(t * 3.5) % 2 else -1) if sh else 1, coat=(236, 228, 210), trou=(180, 160, 130), cap=False, hair=True, arms=(0.2, 0.9, -0.1, 0.3), t=t, seed=30)
    tg2 = A("seg08", 23)
    if t > tg2 - 0.2:
        x = 1250 - 150 * ease3((t - tg2) / 0.9); figure(d, x, GROUND, 1.0, -1, coat=(60, 76, 120), cap=True, arms=(0.9 + 0.1 * math.sin(t * 5), 1.2, -0.2, 0.4), t=t, seed=31)
    stamp(d, 1010, 330, "REJECTED", (t - A("seg08", 25)) / 0.3, t)
    return 1.0

def scene_ashes(d, t, tg, S, dur):
    A = lambda sid, i: TOK[sid][i][0] - S
    t1 = A("seg10", 0) - 0.35; actB = t >= t1 + 0.38
    if not actB:
        d.rectangle((SX0, SY0, SX1, SY1), fill=(236, 206, 150)); sun(d, 640, 230, 90, (246, 176, 78)); hills(d, t * 3); ground(d, t)
        tree(d, 150, GROUND, 0.9); bt = t - A("seg09", 4)
        pagoda(d, 430, GROUND, 1.2, 4, t, bell=bt if bt >= 0 else -1)
        table(d, 860, GROUND, 230); urn(d, 860, GROUND - 72, 1.25)
        figure(d, 740, GROUND, 1.0, 1, coat=(236, 228, 210), trou=(180, 160, 130), cap=False, hair=True, bow=0.12, arms=(0.4, 1.2, -0.1, 0.4), t=t, seed=40)
        qmark(d, 860, GROUND - 230, (t - A("seg09", 11)) / 0.4, 1.0, t)
        helix(d, 1010, 250, t, ease3((t - A("seg09", 16)) / 0.5))
    else:
        d.rectangle((SX0, SY0, SX1, SY1), fill=(234, 198, 142)); sun(d, 980, 250, 80, (244, 168, 72)); hills(d, t * 3 + 40); ground(d, t)
        P = Pen(d, 270, GROUND, 1); P.rect(-90, -110, 90, 0, (150, 100, 56)); P.poly([(-120, -110), (0, -190), (120, -110)], (96, 66, 34)); P.rect(-24, -80, 24, 0, INK)
        for k in range(10): P.line((-100 + k * 20, -112), (-4 + k * 12 - 60, -176 + abs(k - 5) * 10), 1, BRN)
        tree(d, 1120, GROUND, 0.95)
        figure(d, 640, GROUND, 1.05, 1, coat=(232, 128, 42), trou=(190, 100, 40), beard=True, hair=True, sit=True, cap=False, arms=(0.35, 1.3, -0.2, 1.2), t=t, seed=41, rod=False)
        flame(d, 470, GROUND - 2, 0.4, t, 9, 3)
        for i in range(3): qmark(d, 540 + i * 70, GROUND - 270 - i * 22, (t - A("seg10", 6) - i * 0.25) / 0.4, 0.7, t, i)
        mx = 120 + 330 * smooth((t - A("seg10", 9)) / 3.0)
        sh = smooth((t - A("seg10", 16)) / 0.5)
        hd = figure(d, mx, GROUND, 1.0, 1, coat=(60, 76, 120), cap=True, arms=(1.6 + 0.5 * sh, 1.7 + 0.4 * sh, -0.1 - 1.9 * sh, 0.4 - 1.0 * sh), t=t, seed=42, walk=(mx * 0.075 if t < A("seg10", 13) else None))
        if sh < 0.5: d.ellipse((hd[0] + 4, hd[1] - 22, hd[0] + 40, hd[1] + 14), outline=AMB, width=5)
        stamp(d, 800, 290, "NO PROOF", (t - A("seg10", 16)) / 0.3, t)
    curtain(d, t, t1)
    return 1.0

def scene_outro(d, t, tg, S, dur):
    A = lambda sid, i: TOK[sid][i][0] - S
    t1 = A("seg12", 0) - 0.35; actB = t >= t1 + 0.38; lamp = 1.0
    if not actB:
        d.rectangle((SX0, SY0, SX1, SY1), fill=(238, 212, 160)); d.rectangle((SX0, GROUND, SX1, SY1), fill=(110, 68, 36))
        global ARCH
        if ARCH is None: ARCH = archive_img()
        sw = 6 * math.sin(t * 0.9); fx, fy = 330 + sw, 180
        d.line((fx - 120, SY0, fx - 150, fy - 22), fill=(92, 70, 52), width=2); d.line((fx + 120, SY0, fx + 150, fy - 22), fill=(92, 70, 52), width=2)
        d.rectangle((fx - 188, fy - 22, fx + 188, fy + 256), fill=INK); d.rectangle((fx - 176, fy - 10, fx + 176, fy + 244), fill=AMB); d.rectangle((fx - 170, fy - 4, fx + 170, fy + 238), fill=INK)
        d.bitmap((int(fx - 165), int(fy + 2)), Image.new("1", (1, 1)), fill=None) if False else None
        d._image.paste(ARCH, (int(fx - 165), int(fy + 10)))
        for i in range(8):
            fa = ease3((t - A("seg11", 8) - i * 0.33) / 0.5)
            folder(d, 700 + (i % 2) * 14 + (i // 4) * 0, GROUND - 24 * i, fa, [(176, 60, 40), (214, 160, 70), (60, 120, 110), (150, 100, 56)][i % 4], 1.0)
        table(d, 1060, GROUND, 120)
        sp = t > A("seg11", 15)
        figure(d, 1075, GROUND, 1.0, -1, coat=(60, 76, 120), cap=True, arms=((1.0 + 0.5 * math.sin(t * 6)) if sp else 0.2, 1.3, -0.1, 0.4), t=t, seed=50)
        ba = ease3((t - A("seg11", 23)) / 0.4)
        if ba > 0:
            P = Pen(d, 905, 260, 0.6 + 0.4 * ba); P.d.rounded_rectangle([P.pt((-130, -34)), P.pt((130, 34))], 18, fill=INK); P.poly([(80, 30), (110, 30), (130, 62)], INK); P.text((0, 0), "circumstantial", F_PL, HOLE)
    else:
        d.rectangle((SX0, SY0, SX1, SY1), fill=(236, 202, 146)); sun(d, 640, 300, 150, (246, 170, 74)); hills(d, t * 3 + 90); ground(d, t)
        tilt = 0.09 * math.sin(t * 0.8) + 0.035 * math.sin(t * 2.3 + 1)
        (lx, ly), (rx, ry) = scales(d, 640, GROUND, t, tilt)
        plaque(d, lx, ly - 66, "विश्वास", 150, sc=0.8); plaque(d, rx, ry - 66, "Evidence", 170, sc=0.8, f=F_PLS)
        pa = ease3((t - A("seg12", 10)) / 0.4)
        if pa > 0:
            P = Pen(d, rx + 40, ry - 90 - 60 * (1 - pa), 1); P.poly([(-10, -30), (10, -30), (0, 0)], RED); P.ell((0, -34), 12, 12, RED); P.ell((0, -34), 4, 4, HOLE); P.text((26, -34), "Taipei", F_SM, INK, "lm")
        wk = clamp((t - A("seg12", 14)) / (dur - A("seg12", 14) - 0.5))
        figure(d, 160 + 900 * wk, GROUND + 4, 0.8, 1, walk=wk * 140, coat=BRN, t=t, seed=51, rod=False, arms=(0.3 * math.sin(wk * 140), 0.6, -0.3 * math.sin(wk * 140), 0.3)) if wk < 1 else None
    curtain(d, t, t1)
    lamp *= 1 - smooth((t - (dur - 2.6)) / 2.4)
    return lamp

SCENES = dict(title=scene_title, crash=scene_crash, aftermath=scene_aftermath, inquiries=scene_inq, ashes=scene_ashes, outro=scene_outro)

# ======================= light, frame, composite =======================
rng0 = np.random.default_rng(77)
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
r = np.sqrt(((xx - 640) / 700) ** 2 + ((yy - 300) / 520) ** 2)
LAMP = (0.78 * np.exp(-(r / 0.95) ** 2) + 0.42 * np.exp(-(r / 0.26) ** 2) + 0.06).astype(np.float32)
fb = gaussian_filter(rng0.random((H, W)).astype(np.float32), 5); fb = (fb - fb.min()) / (fb.max() - fb.min())
CLOTH = (0.86 + 0.07 * fb + 0.035 * np.sin(xx * 1.9) * np.sin(yy * 1.9) + 0.02 * np.sin(xx * 0.31)).astype(np.float32)
WARM = np.array([1.0, 0.80, 0.52], np.float32)

def stage_frame():
    im = Image.new("RGBA", (W, H), (10, 6, 5, 255)); m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).rounded_rectangle((SX0, SY0, SX1, SY1), 26, fill=255); im.putalpha(Image.eval(m, lambda v: 255 - v))
    d = ImageDraw.Draw(im)
    for k in range(0, SX1 - SX0 + 60, 60):                                  # valance scallops
        d.pieslice((SX0 + k - 30, SY0 - 30, SX0 + k + 30, SY0 + 46), 0, 180, fill=(124, 26, 22, 255)); d.arc((SX0 + k - 30, SY0 - 30, SX0 + k + 30, SY0 + 46), 0, 180, fill=(232, 168, 60, 255), width=3)
    d.rectangle((0, 612, W, H), fill=(22, 13, 9, 255)); d.line((SX0 - 6, 614, SX1 + 6, 614), fill=(200, 140, 56, 255), width=3)
    d.rectangle((0, 0, W, 4), fill=(10, 6, 5, 255)); return im
FRAME = stage_frame()
SOFT = Image.new("L", (W, H), 0)

def light(hide, lamp, tg, t_flash=0.0):
    a = np.asarray(hide, np.float32) / 255
    lum = a.mean(2); small = np.asarray(Image.fromarray((lum * 255).astype(np.uint8)).resize((W // 4, H // 4), Image.BILINEAR), np.float32) / 255
    bloom = np.asarray(Image.fromarray((gaussian_filter(small, 3) * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR), np.float32) / 255
    fl = 1 + 0.035 * math.sin(tg * 7.1) + 0.025 * math.sin(tg * 13.7 + 1) + 0.02 * math.sin(tg * 3.3)
    lm = (LAMP * lamp * fl * CLOTH)[..., None] * WARM
    hdr = (a + 0.16 * bloom[..., None]) * lm
    return np.clip(255 * (1 - np.exp(-1.75 * hdr)), 0, 255).astype(np.uint8)

def frame(name, f):
    i = ORDER.index(name); S = STARTS[i]; t = (f - SF[i]) / FPS; tg = f / FPS; dur = (SF[i + 1] - SF[i]) / FPS
    if MIXED and name in DIRECT and (name != "crash" or t < TOK["seg04"][0][0] - S - 0.45):
        return frame_direct(name, f, t, tg, S, dur)
    hide = Image.new("RGB", (W, H), (255, 255, 255)); d = ImageDraw.Draw(hide)
    lamp = SCENES[name](d, t, tg, S, dur)
    hide = hide.filter(ImageFilter.GaussianBlur(0.9))
    base = light(hide, lamp, tg)
    if name == "crash":
        ts = t - (TOK["seg03"][7][0] - S)
        if 0 <= ts < 0.55:
            dx = int(round(9 * math.exp(-ts * 7) * math.sin(ts * 66))); dy = int(round(6 * math.exp(-ts * 7) * math.cos(ts * 59))); base = np.roll(base, (dy, dx), (0, 1))
    if MIXED and name == "crash":
        base = (base * clamp((t - (TOK["seg04"][0][0] - S - 0.45)) / 0.4)).astype(np.uint8)
    img = Image.alpha_composite(Image.fromarray(base).convert("RGBA"), FRAME)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0)); od = ImageDraw.Draw(ov); m = META[name]; fa = (5.4, 6.2) if name != "title" else (dur - 1.4, dur - 0.5)
    if name == "title":
        for k, (line, fnt_, y, c, t0) in enumerate(((m["heading"], F_HT, 58, WHITE, 0.5), (m["sub"], F_SUB, 158, GOLD, 2.0))):
            words_reveal(od, line, fnt_, (W - fnt_.getlength(line)) / 2, y, t, t0, c, fa, 0.2)
    else:
        w = max(F_H.getlength(m["heading"]), F_SUB.getlength(m["sub"])) + 44; a = clamp((t - 0.1) / 0.4) * (1 - clamp((t - fa[0]) / (fa[1] - fa[0])))
        if a > 0:
            lay = Image.new("RGBA", (int(w), 112), (0, 0, 0, 0)); ImageDraw.Draw(lay).rounded_rectangle((0, 0, int(w) - 1, 111), 12, fill=(24, 12, 8, int(215 * a)), outline=(232, 168, 60, int(255 * a)), width=2)
            ov.alpha_composite(lay, (62, 50))
        words_reveal(od, m["heading"], F_H, 84, 52, t, 0.2, WHITE, fa, 0.12, 18); words_reveal(od, m["sub"], F_SUB, 84, 112, t, 0.7, GOLD, fa, 0.1, 14)
    draw_caption(od, tg)
    if name == "outro" and t > TOK["seg12"][0][0] - S + 2: od.text((SX1 - 8, 706), "Photo: Pinakpani, CC BY-SA 4.0, via Wikimedia Commons · Sounds: Wikimedia Commons (CC0 / public domain)", font=F_SM, fill=(180, 150, 110, 255), anchor="rs")
    return Image.alpha_composite(img, ov).convert("RGB")

def render_scene(name):
    i = ORDER.index(name); os.makedirs(OUT, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", f"{OUT}/{name}.tmp.mp4"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(SF[i], SF[i + 1]): p.stdin.write(frame(name, f).tobytes())
    p.stdin.close(); rc = p.wait()
    if rc == 0: os.replace(f"{OUT}/{name}.tmp.mp4", f"{OUT}/{name}.mp4")
    print(name, "done" if rc == 0 else f"rc={rc}", SF[i + 1] - SF[i], "frames", flush=True)


# ======================= direct styles (mixed cut) =======================
MONO, MONOB = fnt("FreeMono.ttf", 17), fnt("FreeMonoBold.ttf", 19)
COLD, WARMC = np.array([120, 205, 235], np.float32), np.array([255, 172, 64], np.float32)
def _radar_static():
    im = Image.new("RGB", (W, H), (0, 0, 0)); d = ImageDraw.Draw(im)
    for k in range(0, W, 80): d.line((k, 0, k, 612), fill=(10, 28, 36))
    for k in range(0, 612, 80): d.line((0, k, W, k), fill=(10, 28, 36))
    for rr in range(120, 1200, 160): d.ellipse((640 - rr, 640 - rr, 640 + rr, 640 + rr), outline=(18, 52, 66))
    for k in range(7):
        pts = [(x, 520 + k * 15 + 24 * math.sin(x / 110 + k * 0.8) + 11 * math.sin(x / 37 + k)) for x in range(0, W + 20, 20)]; d.line(pts, fill=(70, 140, 160), width=1)
    return np.asarray(im, np.float32)
RSTAT = None
def crash_path(t, tc):
    tf = tc - 1.1
    if t < tf: return 120 + 574 * 0.82 * (t / tf) * (700 / 574) * 0 + (700 - 120) * (t / tf) * 0.82, 215 + 8 * math.sin(t * 1.4), 0.0
    if t < tc: u = (t - tf) / (tc - tf); return 120 + 574 * 0.82 + 126 * u, 215 + (GROUND - 90 - 215) * u * u, 0.9 * u
    return 802, GROUND - 56, 0.42
def plane_edge(x, y, ang, t, prop):
    tmp = Image.new("RGB", (W, H), (255, 255, 255)); plane(ImageDraw.Draw(tmp), x, y, 1.0, ang, t, prop=prop, jt=0.0)
    m = np.asarray(tmp.convert("L")) < 150; return m & ~binary_erosion(m, iterations=2)
def radar_crash(t, tg, S, dur):
    global RSTAT
    if RSTAT is None: RSTAT = _radar_static()
    P_ = 1.8; xs = np.arange(W, dtype=np.float32); tc = TOK["seg03"][7][0] - S
    ts = (t - xs / W * P_) % P_; I = 0.10 + 0.9 * np.exp(-ts / 0.9)
    cv = RSTAT * I[None, :, None]
    xf = (t % P_) / P_ * W; cv += np.exp(-((xs - xf) / 5.0) ** 2)[None, :, None] * COLD * 0.7
    cv[612:] = 0
    for k in range(5, 0, -1):                                   # cold echoes of earlier positions
        te = t - 0.3 * k
        if te > 0 and te < tc: x, y, a = crash_path(te, tc); cv += plane_edge(x, y, a, te, 1.0)[..., None] * COLD * (0.5 * (1 - k / 6))
    x, y, a = crash_path(t, tc); e = plane_edge(x, y, a, t, 1.0 if t < tc else 0.0)
    if t < tc:
        tsp = (t - x / W * P_) % P_; inten = 0.35 + 0.65 * math.exp(-tsp / 0.7)
        if t > tc - 1.1: inten = max(inten, 0.8 + 0.2 * math.sin(t * 25))
    else: inten = 0.8 + 0.2 * math.sin(t * 17)
    cv += e[..., None] * WARMC * inten
    if t >= tc:
        u = t - tc; yy_, xx_ = np.mgrid[0:612, 0:W].astype(np.float32); rr = np.sqrt((xx_ - 802) ** 2 + (yy_ - (GROUND - 30)) ** 2)
        for dl in (0.0, 0.35): uu = max(0, u - dl); cv[:612] += (np.exp(-((rr - uu * 380) / 4.0) ** 2) * math.exp(-uu * 1.5))[..., None] * WARMC * 0.9
        cv[:612] += np.exp(-(rr / 60.0) ** 2)[..., None] * WARMC * 0.5 * math.exp(-u * 3)
    im = Image.fromarray(np.clip(cv, 0, 255).astype(np.uint8)); d = ImageDraw.Draw(im)
    if VERT: return im
    d.text((1216, 44), "TAIHOKU · 18 AUG 1945", font=MONO, fill=(120, 205, 235), anchor="ra")
    st = "TRACK: IN FLIGHT" if t < tc - 1.1 else ("TRACK: DEGRADED" if t < tc else ("CONTACT LOST" if int(t * 3) % 2 == 0 or t - tc > 1.2 else ""))
    if st: d.text((1216, 70), st, font=MONOB, fill=(255, 172, 64) if t >= tc - 1.1 else (120, 205, 235), anchor="ra")
    return im

def _halftone(d, mask, ox, oy, cell, col, ang=0.785):
    h, w = mask.shape; m = gaussian_filter(mask, 1.5); ca, sa = math.cos(ang), math.sin(ang)
    for gy in range(-w, h + w, cell):
        for gx in range(-w, h + w, cell):
            x, y = gx * ca - gy * sa + w / 2, gx * sa + gy * ca + h / 2
            if 0 <= x < w and 0 <= y < h:
                v = m[int(y), int(x)] * (0.6 + 0.5 * (y / h))
                if v > 0.1: r = cell * 0.62 * min(1, v) ** 0.7; d.ellipse((ox + x - r, oy + y - r, ox + x + r, oy + y + r), fill=col)
PAPER = None
def _paper():
    r_ = np.random.default_rng(5); f1 = gaussian_filter(r_.random((H, W)).astype(np.float32), 40); f1 = (f1 - f1.min()) / (f1.max() - f1.min())
    f2 = r_.normal(0, 3, (H, W)).astype(np.float32); vig = 1 - 0.22 * (((xx - 640) / 640) ** 2 + ((yy - 360) / 360) ** 2) / 2
    base = np.array([238, 226, 196], np.float32) * (0.93 + 0.07 * f1)[..., None] * vig[..., None] + f2[..., None]
    base[:, 638:642] *= 0.93; return np.clip(base, 0, 255).astype(np.uint8)
_ST = {}
def stamp_sprite(text, col, a=-0.18):
    k = (text, col)
    if k not in _ST:
        im = Image.new("RGBA", (360, 120), (0, 0, 0, 0)); d = ImageDraw.Draw(im); d.rounded_rectangle((6, 6, 353, 113), 10, outline=col + (235,), width=7)
        d.text((180, 60), text, font=fnt("FreeSansBold.ttf", 52), fill=col + (235,), anchor="mm"); _ST[k] = im.rotate(math.degrees(-a), expand=True, resample=Image.BICUBIC)
    return _ST[k]
def put_stamp(img, text, col, cx, cy, p, sc=1.0):
    if p <= 0: return
    sp = stamp_sprite(text, col); s_ = sc * (1 + 0.55 * (1 - ease3(p))); sp = sp.resize((int(sp.width * s_), int(sp.height * s_)))
    if p < 1: sp.putalpha(sp.getchannel("A").point(lambda v: int(v * ease3(p * 1.5))))
    img.alpha_composite(sp, (int(cx - sp.width / 2), int(cy - sp.height / 2)))
def note(img, text, cx, cy, p, ang=0.06, fnt_=None):
    if p <= 0: return
    f_ = fnt_ or F_SM; w_ = int(f_.getlength(text)) + 30; lay = Image.new("RGBA", (w_, 44), (250, 228, 120, 255)); d = ImageDraw.Draw(lay); d.text((w_ / 2, 22), text, font=f_, fill=(40, 30, 20, 255), anchor="mm")
    lay = lay.rotate(math.degrees(ang), expand=True, resample=Image.BICUBIC); lay.putalpha(lay.getchannel("A").point(lambda v: int(v * ease3(p))))
    img.alpha_composite(lay, (int(cx - lay.width / 2), int(cy - lay.height / 2 - 30 * (1 - ease3(p)))))
def dossier(t, tg, S, dur):
    global PAPER
    if PAPER is None: PAPER = _paper()
    A = lambda sid, i: TOK[sid][i][0] - S
    im = Image.fromarray(PAPER).convert("RGBA"); d = ImageDraw.Draw(im)
    BL, RD, BK = (28, 42, 110), (200, 50, 40), (36, 28, 22)
    a_ = clamp(t / 0.5) if not VERT else 0
    if a_ > 0:
        hd = m_h = META["inquiries"]["heading"]; d.text((64 + 5, 36 + 4), hd, font=F_HT, fill=RD + (int(220 * a_),)); d.text((64, 36), hd, font=F_HT, fill=BK + (int(255 * a_),))
        d.rounded_rectangle((W - 330, 40, W - 40, 82), 4, outline=BK, width=2); d.text((W - 185, 61), "CASE FILE · NETAJI", font=MONOB, fill=BK, anchor="mm")
        d.text((66, 128), META["inquiries"]["sub"], font=MONOB, fill=(90, 70, 50))
    cards = [(215, "A", "1956", ("seg07", 0), BL), (640, "B", "1970", ("seg07", 3), BL), (1065, "C", "2005", ("seg08", 0), RD)]
    for cx, ex, yr, (sid, wi), col in cards:
        p = ease3((t - A(sid, wi)) / 0.5)
        if p <= 0: continue
        oy = -90 * (1 - p); x0, y0 = cx - 175, 190 + oy
        d.rectangle((x0 + 7, y0 + 8, x0 + 357, y0 + 358), fill=(190, 172, 140)); d.rectangle((x0, y0, x0 + 350, y0 + 350), fill=(250, 245, 228), outline=BK, width=2)
        d.rectangle((cx - 40, y0 - 12, cx + 40, y0 + 12), fill=(224, 208, 150))
        d.text((x0 + 18, y0 + 18), f"EXHIBIT {ex}", font=MONOB, fill=(90, 70, 50)); d.text((x0 + 4 + 340, y0 + 200 + 4), yr, font=F_HT, fill=RD + (170,), anchor="rm") if False else None
        d.text((x0 + 332 + 4, y0 + 56 + 3), yr, font=F_HT, fill=RD, anchor="ra"); d.text((x0 + 332, y0 + 56), yr, font=F_HT, fill=BK, anchor="ra")
        tmp = Image.new("RGB", (220, 300), (255, 255, 255)); figure(ImageDraw.Draw(tmp), 110, 292, 1.2, 1, coat=INK, rod=False, t=t, seed=ord(ex), cap=(ex == "B"), turban=(ex == "C"), hair=(ex == "A"), arms=(0.3, 1.2, -0.1, 0.4))
        mask = 1 - np.asarray(tmp.convert("L"), np.float32) / 255; _halftone(d, mask, x0 + 6, y0 + 54, 6, col)
    ps = ease3((t - A("seg07", 10)) / 0.25)
    put_stamp(im, "CRASH", BL, 270, 505, (t - A("seg07", 10)) / 0.25, 0.7); put_stamp(im, "CRASH", BL, 695, 505, (t - A("seg07", 10)) / 0.25, 0.7)
    put_stamp(im, "NO CRASH", RD, 1120, 505, (t - A("seg08", 12)) / 0.25, 0.7)
    note(im, "भाई: असहमत", 640, 175, (t - A("seg07", 15)) / 0.4, 0.07, F_PLS)
    note(im, "Taiwan: no record", 1100 if VERT else 1160, 215, (t - A("seg08", 14)) / 0.4, -0.08, F_PLS)
    pr = (t - A("seg08", 25)) / 0.2
    if pr > 0:
        sh = int(8 * math.exp(-(t - A("seg08", 25)) * 9) * math.sin(t * 80)) if pr < 3 else 0
        put_stamp(im, "REJECTED", BK, 1000 + sh, 400, pr, 1.25)
    if not VERT: ov = ImageDraw.Draw(im); ov.rectangle((0, 620, W, H), fill=(26, 20, 16, 255)); ov.line((0, 620, W, 620), fill=(200, 140, 56, 255), width=3)
    return im.convert("RGB")

DIRECT = dict(crash=radar_crash, inquiries=dossier)
def frame_direct(name, f, t, tg, S, dur):
    i = ORDER.index(name); img = DIRECT[name](t, tg, S, dur).convert("RGBA")
    if name == "crash":
        ImageDraw.Draw(img).rectangle((0, 620, W, H), fill=(6, 8, 10, 255)); ImageDraw.Draw(img).line((0, 620, W, 620), fill=(60, 120, 140, 255), width=2)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0)); od = ImageDraw.Draw(ov); m = META[name]
    if name == "crash":
        fa = (5.4, 6.2); words_reveal(od, m["heading"], F_H, 64, 40, t, 0.2, WHITE, fa, 0.12, 18); words_reveal(od, m["sub"], F_SUB, 64, 100, t, 0.7, GOLD, fa, 0.1, 14)
    draw_caption(od, tg)
    return Image.alpha_composite(img, ov).convert("RGB")

if __name__ == "__main__":
    a = sys.argv[1:]; os.makedirs("build_hg", exist_ok=True)
    if a and a[0] == "--still":
        n, T = a[1], float(a[2]); frame(n, SF[ORDER.index(n)] + int(T * FPS)).save(a[3]); print("saved", a[3])
    elif a and a[0] == "--preview":
        T = float(a[1]); sheet = Image.new("RGB", (1280, 1080))
        for k, n in enumerate(ORDER): sheet.paste(frame(n, SF[k] + int(T * FPS)).resize((640, 360)), ((k % 2) * 640, (k // 2) * 360))
        sheet.save(f"build_hg/sheet_{T}.png"); print("sheet")
    else:
        for n in (a or ORDER): render_scene(n)
