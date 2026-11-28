#!/usr/bin/env python3
"""9:16 (720x1280) cut of the Hinglish mixed-style film. Reuses render_hg scenes; a camera pans a 472x590 window over the
1280-wide stage and re-lays headings/captions for portrait. Deterministic. Usage: render_vert.py [scene ...] | --still scene T out.png"""
import os, sys
os.environ["MIXED"] = "1"; os.environ["VERT"] = "1"
import math, subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import render_hg as R
from render_hg import *

PW, PH, SZY, SZH = 720, 1280, 120, 900
CW, CH = 472, 590
OUTV = "build_v"
def cam(t, kfs):
    k = [(q[0], q[1], q[2] if len(q) > 2 else CW) for q in kfs]
    if t <= k[0][0]: return k[0][1], k[0][2]
    for (t0, x0, w0), (t1, x1, w1) in zip(k[:-1], k[1:]):
        if t < t1: u = smooth((t - t0) / max(1e-6, t1 - t0)); return x0 + (x1 - x0) * u, w0 + (w1 - w0) * u
    return k[-1][1], k[-1][2]
def A(sid, i, S): return TOK[sid][i][0] - S

def keyframes(name, S, dur):
    a = lambda sid, i: A(sid, i, S)
    if name == "title":
        we = TOK["seg02"][-1][1] - S - 1.8
        return [(0, 260), (3.0, 260), (we, 760), (we + 0.5, 900), (dur, 1000)]
    if name == "crash":
        tc = a("seg03", 7); Z4 = a("seg04", 0) - 0.45
        return [(0, 300), (tc - 1.1, 640), (tc, 800), (Z4, 800), (Z4 + 0.01, 380), (a("seg04", 7), 380), (a("seg04", 11), 700), (dur, 780)]
    if name == "aftermath":
        t1 = a("seg06", 0) - 0.45
        return [(0, 330), (a("seg05", 7), 330), (a("seg05", 8) + 0.4, 700), (t1 - 0.3, 700), (t1 + 0.01, 330), (dur - 0.4, 940), (dur, 940)]
    if name == "inquiries":
        return [(0, 236), (a("seg07", 2), 236), (a("seg07", 3) + 0.6, 640), (a("seg08", 0) - 0.2, 640), (a("seg08", 0) + 0.6, 1000), (dur, 1000)]
    if name == "ashes":
        t1 = a("seg10", 0) - 0.35
        return [(0, 430), (a("seg09", 10), 430), (a("seg09", 11) + 0.6, 880), (t1 - 0.2, 880), (t1 + 0.01, 300), (a("seg10", 6), 560), (a("seg10", 15), 560), (a("seg10", 16) + 0.5, 650), (dur, 650)]
    t1 = a("seg12", 0) - 0.35
    return [(0, 330), (a("seg11", 7), 330), (a("seg11", 8) + 0.6, 700), (a("seg11", 14), 700), (a("seg11", 15) + 0.8, 960), (t1 - 0.2, 960), (t1 + 0.01, 640, 640), (dur, 640, 640)]

def source(name, f):
    i = ORDER.index(name); S = STARTS[i]; t = (f - SF[i]) / FPS; tg = f / FPS; dur = (SF[i + 1] - SF[i]) / FPS
    Z4 = TOK["seg04"][0][0] - S - 0.45
    if name in DIRECT and (name != "crash" or t < Z4):
        return np.asarray(DIRECT[name](t, tg, S, dur).convert("RGB")), True, t, tg, S, dur
    hide = Image.new("RGB", (W, H), (255, 255, 255)); d = ImageDraw.Draw(hide)
    lamp = SCENES[name](d, t, tg, S, dur); hide = hide.filter(ImageFilter.GaussianBlur(0.9)); base = light(hide, lamp, tg)
    if name == "crash":
        ts = t - (TOK["seg03"][7][0] - S)
        if 0 <= ts < 0.55:
            dx = int(round(9 * math.exp(-ts * 7) * math.sin(ts * 66))); dy = int(round(6 * math.exp(-ts * 7) * math.cos(ts * 59))); base = np.roll(base, (dy, dx), (0, 1))
        base = (base * clamp((t - Z4) / 0.4)).astype(np.uint8)
    return base, False, t, tg, S, dur

# portrait captions
def split_fit_v(toks, maxw=610):
    wid = sum(F_CAP.getlength(t[0] + " ") for t in toks)
    if wid <= maxw or len(toks) < 2: return [toks]
    cm = [i for i, t in enumerate(toks[:-1]) if t[0].endswith(",")]; mid = len(toks) // 2
    k = min(cm, key=lambda i: abs(i + 1 - mid)) + 1 if cm else mid
    return split_fit_v(toks[:k], maxw) + split_fit_v(toks[k:], maxw)
CV = []
for s in sg["segments"]:
    toks = TEXT[s["id"]].split(); tk = [(toks[i], TOK[s["id"]][i][0], TOK[s["id"]][i][1]) for i in range(len(toks))]
    sent, cur = [], []
    for t_ in tk:
        cur.append(t_)
        if t_[0][-1] in "।.?!": sent.append(cur); cur = []
    if cur: sent.append(cur)
    for st in sent: CV += split_fit_v(st)
SHV = [c[0][1] - 0.05 for c in CV]
HDV = [min(c[-1][2] + 0.45, (SHV[i + 1] - 0.02) if i + 1 < len(CV) else 1e9) for i, c in enumerate(CV)]
F_CAPV, F_CAPBV = fnt("FreeSans.ttf", 40), fnt("FreeSansBold.ttf", 43)
def caption_v(d, tg):
    for i, c in enumerate(CV):
        if SHV[i] <= tg < HDV[i]:
            fs = [F_CAPBV if strip(t[0]) in EMPH else F_CAPV for t in c]; ws = [fs[k].getlength(t[0]) for k, t in enumerate(c)]
            sp = F_CAPV.getlength(" ") + 2; x = (PW - (sum(ws) + sp * (len(c) - 1))) / 2
            for j, t in enumerate(c):
                nxt = c[j + 1][1] if j + 1 < len(c) else t[2] + 0.2; a = ease3((tg - t[1]) / 0.2)
                if a > 0:
                    cur = t[1] <= tg < nxt; col = GOLD if cur else (CORAL if strip(t[0]) in EMPH else WHITE); y = 1085 + 10 * (1 - a)
                    d.text((x + 1, y + 2), t[0], font=fs[j], fill=(0, 0, 0, int(200 * a))); d.text((x, y), t[0], font=fs[j], fill=col + (int(255 * a),))
                x += ws[j] + sp
            return

def fit_font(text, base_name, size, maxw):
    while size > 28:
        f = fnt(base_name, size)
        if f.getlength(text) <= maxw: return f
        size -= 2
    return fnt(base_name, 28)

VAL = Image.new("RGBA", (PW, 60), (0, 0, 0, 0)); _d = ImageDraw.Draw(VAL)
for k in range(0, PW + 60, 60):
    _d.pieslice((k - 30, -34, k + 30, 40), 0, 180, fill=(124, 26, 22, 255)); _d.arc((k - 30, -34, k + 30, 40), 0, 180, fill=(232, 168, 60, 255), width=3)

def vframe(name, f):
    base, direct, t, tg, S, dur = source(name, f)
    kf = keyframes(name, S, dur); cx, cw = cam(t, kf); cw = int(cw)
    if direct: x0 = int(clamp(cx - cw / 2, 0, W - cw)); y0 = 130 if name == "inquiries" else 0
    else: x0 = int(clamp(cx - cw / 2, SX0, SX1 - cw)); y0 = SY0
    sc_ = PW / cw; oh = int(round(CH * sc_))
    crop = Image.fromarray(np.ascontiguousarray(base[y0:y0 + CH, x0:x0 + cw])).resize((PW, oh), Image.LANCZOS).filter(ImageFilter.UnsharpMask(1.4, 55, 2))
    if oh < SZH:
        a_ = np.asarray(crop); top = (SZH - oh) // 2; a_ = np.pad(a_, ((top, SZH - oh - top), (0, 0), (0, 0)), mode="edge"); crop = Image.fromarray(a_)
    img = Image.new("RGBA", (PW, PH), (18, 11, 8, 255)); img.paste(crop, (0, SZY))
    d0 = ImageDraw.Draw(img); d0.line((0, SZY + SZH, PW, SZY + SZH), fill=(200, 140, 56, 255), width=3)
    if not direct: img.alpha_composite(VAL, (0, SZY - 2))
    else: d0.line((0, SZY, PW, SZY), fill=(200, 140, 56, 255), width=3)
    ov = Image.new("RGBA", (PW, PH), (0, 0, 0, 0)); od = ImageDraw.Draw(ov); m = META[name]
    fa = (5.4, 6.2) if name != "title" else (dur - 1.4, dur - 0.5)
    if name == "title":
        for line, base_f, size, y, c, t0 in ((m["heading"], "FreeSerifBold.ttf", 58, 14, WHITE, 0.5), (m["sub"], "FreeSans.ttf", 26, 86, GOLD, 2.0)):
            fo = fit_font(line, base_f, size, 660); words_reveal(od, line, fo, (PW - fo.getlength(line)) / 2, y, t, t0, c, fa, 0.2)
    else:
        fh = fit_font(m["heading"], "FreeSerifBold.ttf", 54, 640); fs_ = fit_font(m["sub"], "FreeSans.ttf", 28, 640)
        words_reveal(od, m["heading"], fh, (PW - fh.getlength(m["heading"])) / 2, 22, t, 0.2, WHITE, fa, 0.12, 18); words_reveal(od, m["sub"], fs_, (PW - fs_.getlength(m["sub"])) / 2, 82, t, 0.7, GOLD, fa, 0.1, 14)
    if name == "crash" and direct:
        tc = TOK["seg03"][7][0] - S; st = "TRACK: IN FLIGHT" if t < tc - 1.1 else ("TRACK: DEGRADED" if t < tc else ("CONTACT LOST" if int(t * 3) % 2 == 0 or t - tc > 1.2 else ""))
        od.text((PW - 20, SZY + 16), "TAIHOKU · 18 AUG 1945", font=MONO, fill=(120, 205, 235, 255), anchor="ra")
        if st: od.text((PW - 20, SZY + 42), st, font=MONOB, fill=(255, 172, 64, 255) if t >= tc - 1.1 else (120, 205, 235, 255), anchor="ra")
    caption_v(od, tg)
    if name == "outro" and t > TOK["seg12"][0][0] - S + 2:
        od.text((PW / 2, 1230), "Photo: Pinakpani, CC BY-SA 4.0, via Wikimedia Commons", font=F_SM, fill=(180, 150, 110, 255), anchor="mm")
        od.text((PW / 2, 1252), "Sounds: Wikimedia Commons (CC0 / public domain)", font=F_SM, fill=(180, 150, 110, 255), anchor="mm")
    return Image.alpha_composite(img, ov).convert("RGB")

def render_scene(name):
    i = ORDER.index(name); os.makedirs(OUTV, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{PW}x{PH}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-crf", "19", "-preset", "veryfast", "-pix_fmt", "yuv420p", f"{OUTV}/{name}.tmp.mp4"]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in range(SF[i], SF[i + 1]): p.stdin.write(vframe(name, f).tobytes())
    p.stdin.close(); rc = p.wait()
    if rc == 0: os.replace(f"{OUTV}/{name}.tmp.mp4", f"{OUTV}/{name}.mp4")
    print(name, "done" if rc == 0 else f"rc={rc}", flush=True)

if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--sheet":
        shots = [("title", 8), ("crash", 1.5), ("inquiries", 5), ("inquiries", 14), ("inquiries", 19.5), ("outro", 6), ("outro", 17), ("outro", 21), ("ashes", 12), ("aftermath", 8.5)]
        ims = [vframe(n, SF[ORDER.index(n)] + int(T * FPS)).resize((288, 512)) for n, T in shots]
        sh = Image.new("RGB", (288 * 5, 512 * 2))
        for k, im in enumerate(ims): sh.paste(im, ((k % 5) * 288, (k // 5) * 512))
        sh.save("build_v_sheet.png"); print("sheet")
    else:
        for n in (a or ORDER): render_scene(n)
