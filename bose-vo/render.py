#!/usr/bin/env python3
"""Deterministic scene renderer (Pillow + numpy + scipy.ndimage -> ffmpeg). Usage: render.py [scene_id ...] | --preview T
Everything is a pure function of the frame number, timeline.json and segments.json."""
import json, math, os, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter
import glob

W, H, FPS, TAIL = 1280, 720, 30, 2.0
tl = json.load(open("timeline.json")); sg = json.load(open("segments.json"))
SEG = {s["id"]: s for s in tl["segments"]}
TEXT = {s["id"]: s["text"] for s in sg["segments"]}
META = {s["id"]: s for s in sg["scenes"]}
ORDER = ["title", "crash", "aftermath", "inquiries", "ashes", "outro"]
FIRST = {"crash": "seg03", "aftermath": "seg05", "inquiries": "seg07", "ashes": "seg09", "outro": "seg11"}
STARTS = [0.0] + [SEG[FIRST[k]]["start"] - 0.3 for k in ORDER[1:]]
TOTAL = tl["total"] + TAIL
SF = [round(s * FPS) for s in STARTS] + [round(TOTAL * FPS)]

GOLD, TEAL, CORAL, WHITE = (232, 184, 74), (84, 200, 190), (240, 112, 98), (244, 240, 232)
THEME = {  # top, bottom, accent, fog tint
    "title": ((9, 11, 24), (30, 22, 42), GOLD, (90, 70, 110)),
    "disaster": ((26, 10, 10), (64, 24, 14), CORAL, (120, 60, 40)),
    "industrial": ((9, 18, 30), (22, 42, 58), TEAL, (50, 90, 110)),
    "medieval": ((18, 14, 28), (46, 30, 46), GOLD, (90, 60, 90)),
    "ancient": ((22, 15, 10), (62, 40, 20), GOLD, (110, 80, 40)),
    "outro": ((9, 12, 24), (16, 32, 48), TEAL, (60, 90, 120)),
}
GEL = "/usr/share/fonts/truetype/google-fonts/ofl/gelasio/Gelasio[wght].ttf"
DMS = "/usr/share/fonts/truetype/google-fonts/ofl/dmsans/DMSans[opsz,wght].ttf"
def font(path, size, axes=None):
    f = ImageFont.truetype(path, size)
    try:
        if axes: f.set_variation_by_axes(axes)
    except Exception: pass
    return f
F_H = font(GEL, 54, [600]); F_HT = font(GEL, 88, [600]); F_SUB = font(DMS, 28, [14, 400]); F_CAP = font(DMS, 31, [14, 500])
F_YEAR = font(GEL, 64, [600]); F_NAME = font(DMS, 25, [14, 600]); F_BODY = font(DMS, 26, [14, 400]); F_FOOT = font(DMS, 15, [14, 400])
F_CAP_B = font(DMS, 34, [14, 700]); EMPH = {'dead.', 'not,', 'ended.'}
F_STAT = font(GEL, 72, [600]); F_LAB = font(DMS, 17, [14, 600]); F_MAP = font(DMS, 15, [14, 500]); F_BIGMARK = font(GEL, 20, [600])

clamp = lambda x, a=0.0, b=1.0: max(a, min(b, x))
ease3 = lambda x: 1 - (1 - clamp(x)) ** 3
def wstart(seg, i): return SEG[seg]["words"][i]["start"]
def L(seg, i, scene): return wstart(seg, i) - STARTS[ORDER.index(scene)]   # scene-local time of a word

# ---------------- captions (real word timings) ----------------
def split_fit(toks, maxw=1060):
    wid = sum(F_CAP.getlength(t[0] + " ") for t in toks)
    if wid <= maxw or len(toks) < 2: return [toks]
    cm = [i for i, t in enumerate(toks[:-1]) if t[0].endswith(",")]
    mid = len(toks) // 2
    k = min(cm, key=lambda i: abs(i + 1 - mid)) + 1 if cm else mid
    return split_fit(toks[:k], maxw) + split_fit(toks[k:], maxw)
CHUNKS = []
for s in sg["segments"]:
    toks = s["text"].split(); words = SEG[s["id"]]["words"]; assert len(toks) == len(words), s["id"]
    tk = [(toks[i], max(0.0, words[i]["start"]), words[i]["end"]) for i in range(len(toks))]
    sent, cur = [], []
    for t in tk:
        cur.append(t)
        if t[0][-1] in ".?!": sent.append(cur); cur = []
    if cur: sent.append(cur)
    for st in sent: CHUNKS += split_fit(st)
SHOW = [c[0][1] - 0.05 for c in CHUNKS]
HIDE = [min(c[-1][2] + 0.45, (SHOW[i + 1] - 0.02) if i + 1 < len(CHUNKS) else 1e9) for i, c in enumerate(CHUNKS)]

def blend_rect(ov, box, fill, radius=14, outline=None):
    x0, y0, x1, y1 = [int(v) for v in box]
    if x1 <= x0 or y1 <= y0 or fill[3] <= 0: return
    layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius, fill=fill, outline=outline)
    ov.alpha_composite(layer, (x0, y0))

def draw_caption(ov, d, tg):
    for i, c in enumerate(CHUNKS):
        if SHOW[i] <= tg < HIDE[i]:
            fs = [F_CAP_B if t[0] in EMPH else F_CAP for t in c]
            ws = [fs[k].getlength(t[0]) for k, t in enumerate(c)]; sp = F_CAP.getlength(" ")
            tw = sum(ws) + sp * (len(c) - 1); x = (W - tw) / 2
            blend_rect(ov, (x - 26, 630, x + tw + 26, 690), (6, 8, 14, 165), 18)
            for j, t in enumerate(c):
                nxt = c[j + 1][1] if j + 1 < len(c) else t[2] + 0.2
                a = ease3((tg - t[1]) / 0.2)
                if a > 0:
                    cur = t[1] <= tg < nxt; emph = t[0] in EMPH
                    col = GOLD if cur else (CORAL if emph else WHITE)
                    d.text((x, 644 + 12 * (1 - a) - (2 if emph else 0)), t[0], font=fs[j], fill=col + (int(255 * a),))
                x += ws[j] + sp
            return

def letters(d, text, f, x, y, t, t0, col, fade=(5.4, 6.2), rise=34, tag=None):
    fo = 1.0 if fade is None else 1 - clamp((t - fade[0]) / (fade[1] - fade[0]))
    for i, ch in enumerate(text):
        a = clamp((t - (t0 + i * 0.045)) / 0.45) * fo
        if a > 0 and ch != " ":
            d.text((x + f.getlength(text[:i]), y + rise * (1 - ease3((t - (t0 + i * 0.045)) / 0.45))), ch, font=f, fill=col + (int(255 * a),))

def stat(d, t, spec):
    t0 = spec["t0"];
    if t < t0: return
    v = spec["value"] * ease3((t - t0) / 1.6); fo = 1 - clamp((t - (t0 + 5.5)) / 0.6)
    txt = f"{spec.get('prefix','')}{v:.{spec.get('decimals',0)}f}{spec.get('suffix','')}"
    a = int(255 * clamp((t - t0) / 0.3) * fo)
    d.text((1220 - F_STAT.getlength(txt), 40), txt, font=F_STAT, fill=GOLD + (a,))
    lab = spec["label"].upper(); x = 1220 - sum(F_LAB.getlength(c) + 2.2 for c in lab)
    for c in lab: d.text((x, 40 + 72 + 34), c, font=F_LAB, fill=WHITE + (int(a * 0.8),)); x += F_LAB.getlength(c) + 2.2

# ---------------- diagrams ----------------
F_YEAR_S = font(GEL, 44, [600])
def card(ov, d, t, t0, box, year, name, verdict, col, slide=44, compact=False):
    p = ease3((t - t0) / 0.6)
    if p <= 0: return
    x0, y0, x1, y1 = box; y0 += slide * (1 - p); y1 += slide * (1 - p); al = int(255 * p)
    blend_rect(ov, (x0, y0, x1, y1), (14, 18, 30, int(225 * p)), 16, outline=col + (int(200 * p),))
    d.rectangle((x0 + 22, y0 + 22, x0 + 30, y1 - 22), fill=col + (al,))
    fy, ny, by, st = (F_YEAR_S, 62, 100, 30) if compact else (F_YEAR, 100, 146, 34)
    d.text((x0 + 46, y0 + 12), year, font=fy, fill=col + (al,))
    d.text((x0 + 46, y0 + ny), name, font=F_NAME, fill=WHITE + (al,))
    for k, line in enumerate(verdict):
        txt, ta = (line if isinstance(line, tuple) else (line, t0))
        la = ease3((t - ta) / 0.5) * p
        if la > 0: d.text((x0 + 46, y0 + by + st * k), txt, font=F_BODY, fill=WHITE + (int(215 * la),))

def mapper(rect, ext):
    x0, y0, x1, y1 = rect; lo0, lo1, la0, la1 = ext
    s = min((x1 - x0) / (lo1 - lo0), (y1 - y0) / (la1 - la0)); cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return (lambda lon, lat: (cx + (lon - (lo0 + lo1) / 2) * s, cy - (lat - (la0 + la1) / 2) * s)), s

def graticule(d, pr, ext, alpha=34):
    lo0, lo1, la0, la1 = ext
    for lon in range(int(math.ceil(lo0 / 10) * 10), int(lo1) + 1, 10):
        a, b = pr(lon, la0), pr(lon, la1); d.line((a, b), fill=WHITE + (alpha,), width=1); d.text((a[0] + 3, a[1] - 18), f"{lon}°E", font=F_MAP, fill=WHITE + (110,))
    for lat in range(int(math.ceil(la0 / 10) * 10), int(la1) + 1, 10):
        a, b = pr(lo0, lat), pr(lo1, lat); d.line((a, b), fill=WHITE + (alpha,), width=1); d.text((a[0] + 3, a[1] - 18), f"{lat}°N", font=F_MAP, fill=WHITE + (110,))

def marker(d, pt, label, t, t0, col, pulse=True, dx=14, dy=-30):
    a = clamp((t - t0) / 0.3)
    if a <= 0: return
    x, y = pt; d.ellipse((x - 7, y - 7, x + 7, y + 7), fill=col + (int(255 * a),))
    d.text((x + dx, y + dy), label, font=F_NAME, fill=WHITE + (int(255 * a),))
    if pulse:
        ph = ((t - t0) % 1.4) / 1.4; r = 9 + 34 * ph
        d.ellipse((x - r, y - r, x + r, y + r), outline=col + (int(200 * (1 - ph) * a),), width=3)

def route(d, pts, p, col, width=4):
    segl = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]; tot = sum(segl); run = p * tot
    for i, l in enumerate(segl):
        if run <= 0: break
        f = min(1, run / l); a, b = pts[i], pts[i + 1]
        d.line((a, (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)), fill=col + (230,), width=width); run -= l

def footer(d, text, t, t0=0.8):
    d.text((84, 584), text, font=F_FOOT, fill=WHITE + (int(150 * clamp((t - t0) / 0.6)),))

def panel(ov): blend_rect(ov, (60, 186, 1220, 612), (6, 8, 16, 150), 20, outline=(255, 255, 255, 28))

SCENE_FOOT = {
    "crash": "Sources: Wikipedia, The Wire, Newslaundry. Stylised graticule: marker positions approximate, no coastlines drawn.",
    "aftermath": "Sources: Newslaundry, Wikipedia, SCMP. Stylised graticule: positions approximate, no coastlines drawn.",
    "inquiries": "Sources: Lok Sabha reply, Scroll, MHA reply, ThePrint. Year of Mukherjee report as given by Testbook; sources differ on its wording.",
    "ashes": "Sources: SCMP, ThePrint, Lok Mat Times, Deccan Herald. The Sahai report was covered differently in 2017 and 2019; the 2019 findings are shown.",
    "outro": "Sources: National Archives of India, Dawn, Scroll, The Wire. The 'circumstantial evidence' remark is a 2016 ministerial statement.",
}


def ki21(d, cx, cy, ang, sc=1.0, col=(244, 240, 232), a=255):
    """Top-down twin-engine bomber silhouette (stylised, Ki-21-like), nose along +x, rotated by ang."""
    P = {"fus": [(34, 0), (24, -3.2), (-26, -2.6), (-38, -1.2), (-38, 1.2), (-26, 2.6), (24, 3.2)],
         "wingL": [(8, -3), (-2, -37), (-8, -37), (-12, -3)], "wingR": [(8, 3), (-2, 37), (-8, 37), (-12, 3)],
         "tail": [(-28, -1.5), (-36, -13), (-40, -13), (-38, -1.5)], "tailR": [(-28, 1.5), (-36, 13), (-40, 13), (-38, 1.5)],
         "engL": [(14, -13), (14, -9.5), (-6, -9.5), (-6, -13)], "engR": [(14, 13), (14, 9.5), (-6, 9.5), (-6, 13)]}
    ca, sa = math.cos(ang), math.sin(ang)
    for k, pts in P.items():
        q = [(cx + sc * (x * ca - y * sa), cy + sc * (x * sa + y * ca)) for x, y in pts]
        d.polygon(q, fill=col + (a,))

def lerp2(a, b, p): return (a[0] + (b[0] - a[0]) * p, a[1] + (b[1] - a[1]) * p)

def embers(d, pt, t, t0, seed=7, n=26):
    if t < t0: return
    rng = np.random.default_rng(seed); u = t - t0
    for k in range(n):
        ang = rng.uniform(-math.pi, 0); sp = rng.uniform(25, 90); life = rng.uniform(0.9, 1.8)
        if u > life: continue
        x = pt[0] + math.cos(ang) * sp * u; y = pt[1] + math.sin(ang) * sp * u + 18 * u * u
        a = int(220 * (1 - u / life)); r = 2 + (k % 2)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 170 + k % 60, 80, a))

def shock(d, pt, t, t0):
    for k in range(2):
        u = (t - t0 - 0.18 * k) / 0.9
        if 0 < u < 1:
            r = 10 + 90 * ease3(u); d.ellipse((pt[0] - r, pt[1] - r, pt[0] + r, pt[1] + r), outline=CORAL + (int(230 * (1 - u)),), width=3)

def dashed(d, a, b, col, p=1.0, dash=10, gap=8):
    L = math.dist(a, b) * p; u = 0
    while u < L:
        e = min(L, u + dash); d.line((lerp2(a, b, u / math.dist(a, b)), lerp2(a, b, e / math.dist(a, b))), fill=col, width=3); u += dash + gap

ARCH = None
def archive_still():
    global ARCH
    if ARCH is None:
        fs = sorted(glob.glob("commons/images/000_*"))
        im = Image.open(fs[0]).convert("RGB"); w, h = im.size; cw = int(w * 0.8); ch = int(cw * 9 / 16)
        ARCH = im.crop((0, 0, cw, min(ch, h)))
    return ARCH

def draw_archive(a, t, dur):
    """Dimmed, duotone Ken Burns of the National Archives gate behind the outro; returns nothing, edits uint8 frame in place."""
    im = archive_still(); w, h = im.size; z = 1.0 + 0.06 * (t / dur); cw, ch = w / z, h / z
    box = (0, 0, cw, ch); fr = im.resize((W, H), Image.BILINEAR, box=box)
    g = np.asarray(fr.convert("L"), np.float32)[..., None] / 255.0
    tone = g * np.array([120, 205, 200], np.float32) * 0.9 + (1 - g) * np.array([8, 16, 26], np.float32)
    al = 0.30 * ease3(t / 1.0) * (1 - clamp((t - (dur - 1.0)) / 1.0))
    a[..., :3] = np.clip(a[..., :3].astype(np.float32) * (1 - al) + tone * al, 0, 255).astype(np.uint8)

def diagram(name, ov, d, t):
    if name == "title": return
    panel(ov)
    if name == "outro": d.text((84, 562), "Photo: Pinakpani, CC BY-SA 4.0, via Wikimedia Commons.  Sounds: Wikimedia Commons (CC0 / public domain).", font=F_FOOT, fill=WHITE + (120,))
    if t > 0.8: footer(d, SCENE_FOOT[name], t)
    if name == "crash":
        ext = (100, 130, 8, 42); r = (80, 200, 640, 570); pr, s = mapper(r, ext); graticule(d, pr, ext)
        pts = [pr(108.2, 16.05), pr(121.5, 25.0), pr(121.6, 38.9)]
        tc = L("seg03", 7, "crash"); t0 = 0.2
        pf = clamp((t - t0) / (tc - t0)); pf = pf * pf * (3 - 2 * pf)           # smoothstep along the Tourane-Taihoku leg
        marker(d, pts[0], "Tourane (Da Nang)", t, 0.0, TEAL, False, -30, 16)
        if pf > 0:
            head = lerp2(pts[0], pts[1], pf); d.line((pts[0], head), fill=GOLD + (120,), width=2)
            ang = math.atan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0])
            for k in range(1, 22):                                                # contrail: fading puffs behind the aircraft
                q = lerp2(head, pts[0], min(1, k * 0.012 / max(pf, 1e-3) * 0.0 + k * 0.016))
                if math.dist(q, head) > 4: d.ellipse((q[0] - 2, q[1] - 2, q[0] + 2, q[1] + 2), fill=WHITE + (int(110 * (1 - k / 22)),))
            if t < tc: ki21(d, head[0], head[1], ang, 0.55 + 0.1 * math.sin(t * 3), WHITE, 255)   # the plane only appears while it flies
        if t >= tc:
            dashed(d, pts[1], pts[2], WHITE + (110,), ease3((t - tc - 0.6) / 1.4))
            marker(d, pts[2], "Dairen (planned)", t, tc + 0.6, TEAL, False, -190, -34)
            embers(d, pts[1], t, tc); shock(d, pts[1], t, tc)
        marker(d, pts[1], "Taihoku", t, tc, CORAL, True, 16, -8)
        td = L("seg04", 16, "crash")
        card(ov, d, t, 0.6, (690, 206, 1196, 356), "18 Aug 1945", "Flight toward Manchuria", ["Via Taihoku; start point disputed"], TEAL, compact=True)
        card(ov, d, t, tc, (690, 372, 1196, 552), "Crash", "Taihoku, Japanese-held Taiwan", ["That afternoon", ("Most accounts: dead by night", td)], CORAL, compact=True)
    elif name == "aftermath":
        ext = (70, 145, 5, 45); r = (80, 200, 1200, 570); pr, s = mapper(r, ext); graticule(d, pr, ext)
        delhi, tai, tok = pr(77.2, 28.6), pr(121.5, 25.0), pr(139.7, 35.7)
        marker(d, tai, "Taihoku", t, 0.0, CORAL, False, -40, 14)
        t5 = L("seg05", 0, "aftermath"); marker(d, tok, "Tokyo", t, t5, GOLD, False, -24, -52)
        for k in range(3):
            u = ((t - t5 - 0.55 * k) % 2.2) / 2.2
            if t > t5 + 0.55 * k and t < t5 + 3.4: rr = 8 + 70 * u; d.ellipse((tok[0] - rr, tok[1] - rr, tok[0] + rr, tok[1] + rr), outline=GOLD + (int(170 * (1 - u)),), width=2)
        ta = L("seg05", 6, "aftermath"); arc = ease3((t - ta) / 1.2)
        if arc > 0: route(d, [tai, tok], arc, GOLD, 3)
        for k, ln in enumerate(["Radio announces death;", "ashes arrive 7 Sept"]): d.text((tok[0] + 20, tok[1] - 8 + 20 * k), ln, font=F_MAP, fill=WHITE + (int(230 * clamp((t - t5) / 0.5)),))
        t6 = L("seg06", 0, "aftermath"); marker(d, delhi, "India: doubt spreads", t, t6, TEAL, True, 14, -34)
    elif name == "inquiries":
        T7 = L("seg07", 0, "inquiries"); T8 = L("seg08", 0, "inquiries")
        card(ov, d, t, T7, (84, 226, 424, 480), "1956", "Shah Nawaz Committee", ["Died in the", "plane crash"], TEAL)
        card(ov, d, t, T7 + 0.5, (450, 226, 790, 480), "1970", "Khosla Commission", ["Died in the", "plane crash"], TEAL)
        card(ov, d, t, T8, (816, 226, 1196, 480), "2005", "Mukherjee Commission", ["Did not die in the crash.", "Taiwan: no crash recorded."], GOLD)
        td = L("seg07", 14, "inquiries"); p = ease3((t - td) / 0.6)
        if p > 0:
            blend_rect(ov, (84, 500, 470, 548), (14, 18, 30, int(230 * p)), 12, outline=CORAL + (int(220 * p),))
            d.text((100, 511), "Dissent: Suresh Chandra Bose", font=F_NAME, fill=CORAL + (int(255 * p),))
        tr = L("seg08", 20, "inquiries"); p = ease3((t - tr) / 0.6)
        if p > 0:
            blend_rect(ov, (816, 500, 1196, 548), (14, 18, 30, int(230 * p)), 12, outline=WHITE + (int(160 * p),))
            d.text((832, 511), "Government did not accept it", font=F_NAME, fill=WHITE + (int(255 * p),))
    elif name == "ashes":
        T9 = L("seg09", 0, "ashes"); T10 = L("seg10", 0, "ashes")
        card(ov, d, t, T9, (84, 226, 620, 520), "Renkoji", "Temple, Tokyo", ["Commission: ashes not his.", "Relatives ask for a DNA test."], GOLD)
        card(ov, d, t, T10, (660, 226, 1196, 520), "Faizabad", "A hermit, d. 1985", ["Long rumoured to be Bose.", "Commission: nothing to show it."], TEAL)
        rng = np.random.default_rng(11)
        for k in range(30):
            x0 = 100 + rng.random() * 500; ph = rng.random(); sp = 14 + rng.random() * 14; u = (t - T9 - 0.4 + ph * 6) % 6
            if t > T9 + 0.4: d.ellipse((x0 + 8 * math.sin(u * 1.3 + k), 520 - sp * u, x0 + 8 * math.sin(u * 1.3 + k) + 3, 523 - sp * u), fill=WHITE + (int(60 * (1 - u / 6)),))
        ts = L("seg10", 12, "ashes"); p = ease3((t - ts) / 0.5)
        if p > 0:
            blend_rect(ov, (900, 530, 1196, 572), (14, 18, 30, int(230 * p)), 12, outline=CORAL + (int(220 * p),))
            d.text((918, 538), "NOT ESTABLISHED", font=F_NAME, fill=CORAL + (int(255 * p),))
    elif name == "outro":
        T11 = L("seg11", 0, "outro"); Tm = L("seg11", 12, "outro"); T12 = L("seg12", 0, "outro")
        for i, (t0, col, head, body) in enumerate([(T11, TEAL, "2016: India begins releasing its Netaji files", "100 files placed in the public domain on 23 January 2016."),
                                                    (Tm, GOLD, "A minister, 2016: only circumstantial evidence", "Not direct evidence of his death, as the minister put it."),
                                                    (T12, WHITE, "Most accounts, incl. a 1946 British inquiry: Taipei", "Yet the dispute never ended.")]):
            p = ease3((t - t0) / 0.6)
            if p > 0:
                y0 = 206 + i * 122 + 40 * (1 - p)
                blend_rect(ov, (84, y0, 1196, y0 + 106), (14, 18, 30, int(225 * p)), 16, outline=col + (int(200 * p),))
                d.rectangle((106, y0 + 20, 114, y0 + 86), fill=col + (int(255 * p),))
                d.text((136, y0 + 12), head, font=F_NAME, fill=col + (int(255 * p),))
                d.text((136, y0 + 54), body, font=F_BODY, fill=WHITE + (int(215 * p),))

STATS = {"inquiries": {"value": 3, "label": "official inquiries", "t0": 0.8},
         "outro": {"value": 100, "label": "files released, Jan 2016", "t0": 0.8}}

# ---------------- background ----------------
def scene_assets(era, seed):
    top, bot, acc, tint = THEME[era]; rng = np.random.default_rng(seed)
    g = np.linspace(0, 1, H)[:, None, None]; base = np.array(top, np.float32) * (1 - g) + np.array(bot, np.float32) * g
    base = np.broadcast_to(base, (H, W, 3)).copy()
    fog = gaussian_filter(rng.random((H, 2 * W)).astype(np.float32), 70); fog = (fog - fog.min()) / (fog.max() - fog.min())
    yy, xx = np.mgrid[0:H, 0:W]; vig = (1 - 0.55 * (((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2) / 2)[..., None].astype(np.float32)
    dots = rng.random((70, 4)); grain = [rng.normal(0, 4.5, (H, W, 1)).astype(np.float32) for _ in range(6)]
    return dict(base=base, fog=fog, vig=vig, dots=dots, grain=grain, acc=np.array(acc, np.float32), tint=np.array(tint, np.float32))

def background(A, t, f):
    fr = A["base"].copy(); off = int(t * 14) % W
    fr += (A["fog"][:, off:off + W] ** 1.6)[..., None] * A["tint"] * 0.55
    for k in range(17):
        x = int((k * 80 - t * 6) % W); fr[:, x:x + 1] += A["acc"] * 0.07
    for k in range(10): fr[k * 80:k * 80 + 1, :] += A["acc"] * 0.05
    for x0, y0, vx, ph in A["dots"]:
        x = int((x0 * W + t * (8 + 14 * vx)) % W); y = int(y0 * H); a = 0.25 + 0.35 * math.sin(t * 2 + ph * 6.28) ** 2
        fr[y:y + 3, x:x + 3] += A["acc"] * a
    fr = fr * A["vig"] + A["grain"][f % 6]
    return np.clip(fr, 0, 255).astype(np.uint8)

def frame(name, A, f, era, g):
    t = (f - SF[ORDER.index(name)]) / FPS; tg = f / FPS
    a = np.empty((H, W, 4), np.uint8); bg = background(A, t, f).astype(np.float32)
    bg *= 1 + 0.012 * math.sin(tg * 7.3) + 0.008 * math.sin(tg * 13.1 + 1)            # film flicker
    rr = np.random.default_rng(5000 + f)
    for _ in range(5):                                                                   # dust specks
        x, y = int(rr.integers(0, W - 3)), int(rr.integers(0, H - 3)); bg[y:y + rr.integers(1, 3), x:x + rr.integers(1, 4)] += rr.integers(25, 70)
    if (f // 17) % 6 == 0 and f % 17 < 2: bg[:, int(rr.integers(0, W)):][:, :1] += 28   # rare vertical scratch
    a[..., :3] = np.clip(bg, 0, 255).astype(np.uint8); a[..., 3] = 255
    m = META[name]; dur = (SF[ORDER.index(name) + 1] - SF[ORDER.index(name)]) / FPS
    if name == "outro": draw_archive(a, t, dur)
    if name != "title" and t < 0.45:                                                     # warm light-leak transition
        lk = math.exp(-t / 0.13) * np.linspace(1, 0.15, W, dtype=np.float32)[None, :, None] * np.array([90, 60, 30], np.float32)
        a[..., :3] = np.clip(a[..., :3].astype(np.float32) + lk, 0, 255).astype(np.uint8)
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    if name == "title":
        for i, line in enumerate(["The Vanishing", "of Netaji"]):
            x = (W - F_HT.getlength(line)) / 2; letters(d, line, F_HT, x, 220 + i * 100, t, 0.4 + i * 0.5, WHITE, fade=(dur - 1.2, dur - 0.4), rise=40)
        x = (W - F_SUB.getlength(m["sub"])) / 2; letters(d, m["sub"], F_SUB, x, 470, t, 1.8, GOLD, fade=(dur - 1.2, dur - 0.4), rise=24)
    else:
        diagram(name, ov, d, t)
        letters(d, m["heading"], F_H, 60, 52, t, 0.2, WHITE); letters(d, m["sub"], F_SUB, 60, 124, t, 0.7, GOLD, rise=22)
        if name in STATS: stat(d, t, STATS[name])
    draw_caption(ov, d, tg)
    out = np.asarray(Image.alpha_composite(Image.fromarray(a, "RGBA"), ov).convert("RGB"))
    ts = tg - wstart("seg03", 7)                                                         # crash: short shake + RGB split (the one loud moment)
    if 0 <= ts < 0.5:
        dx = int(round(7 * math.exp(-ts * 8) * math.sin(ts * 70))); dy = int(round(5 * math.exp(-ts * 8) * math.cos(ts * 63)))
        out = np.roll(out, (dy, dx), (0, 1))
        if ts < 0.2: out = out.copy(); out[..., 0] = np.roll(out[..., 0], 4, 1); out[..., 2] = np.roll(out[..., 2], -4, 1)
    img = Image.fromarray(np.ascontiguousarray(out))
    if name == "outro":
        fade = 1 - clamp((t - (dur - 1.0)) / 1.0)
        if fade < 1: img = Image.eval(img, lambda v: int(v * fade))
    return img

def render_scene(name):
    i = ORDER.index(name); era = META[name]["era"]; th = {"disaster": "disaster"}.get(era, era)
    A = scene_assets(th, 100 + i); out = f"build/{name}.mp4"; os.makedirs("build", exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", str(FPS), f"build/{name}.tmp.mp4"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(SF[i], SF[i + 1]): p.stdin.write(frame(name, A, f, era, None).tobytes())
    p.stdin.close(); rc = p.wait()
    if rc == 0: os.replace(f"build/{name}.tmp.mp4", out)
    print(name, "done" if rc == 0 else f"ffmpeg rc={rc}", SF[i + 1] - SF[i], "frames", flush=True)

if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--preview":   # contact sheet: one frame per scene at local time T
        T = float(a[1]); os.makedirs("build", exist_ok=True); ims = []
        for i, n in enumerate(ORDER):
            A = scene_assets(META[n]["era"], 100 + i); f = SF[i] + int(T * FPS); ims.append(frame(n, A, f, META[n]["era"], None).resize((640, 360)))
        sheet = Image.new("RGB", (1280, 1080))
        for k, im in enumerate(ims): sheet.paste(im, ((k % 2) * 640, (k // 2) * 360))
        sheet.save(f"build/sheet_{T}.png"); print("sheet saved")
    else:
        for n in (a or ORDER): render_scene(n)
