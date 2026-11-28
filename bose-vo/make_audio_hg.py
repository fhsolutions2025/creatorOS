#!/usr/bin/env python3
"""Seeded score + SFX, ducked under the real narration. Writes mix_hg.wav (48 kHz stereo 16-bit). Deterministic."""
import json, subprocess
import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, lfilter
from scipy.ndimage import uniform_filter1d

SR = 48000
TAIL = 2.0
tl = json.load(open("timeline_hg.json"))
segs = {s["id"]: s for s in tl["segments"]}
T = tl["total"] + TAIL
N = int(T * SR)
sr_n, nar = wavfile.read("narration_hg.wav"); assert sr_n == SR
nar = nar.astype(np.float32) / 32768
nar = np.pad(nar, (0, N - len(nar)))[:N]

def wt(seg, i): return segs[seg]["words"][i]["start"]
# scene starts: first cue of each scene minus 0.3 s (same rule render.py uses)
firsts = {"title": 0.0, "crash": "seg03", "aftermath": "seg05", "inquiries": "seg07", "ashes": "seg09", "outro": "seg11"}
order = ["title", "crash", "aftermath", "inquiries", "ashes", "outro"]
starts = [0.0 if firsts[k] == 0.0 else segs[firsts[k]]["start"] - 0.3 for k in order]
ends = starts[1:] + [T]

def lp(x, fc, o=2): b, a = butter(o, fc / (SR / 2)); return lfilter(b, a, x)
def hp(x, fc, o=2): b, a = butter(o, fc / (SR / 2), "high"); return lfilter(b, a, x)
def bp(x, lo, hi): b, a = butter(2, [lo / (SR / 2), hi / (SR / 2)], "band"); return lfilter(b, a, x)
def tt(d): return np.arange(int(d * SR)) / SR
def env(n, a=0.01, r=0.3):
    e = np.ones(n); na, nr = int(a * SR), int(r * SR)
    e[:na] = np.linspace(0, 1, max(na, 1)); e[-nr:] = np.minimum(e[-nr:], np.linspace(1, 0, nr)); return e

def pad(freqs, d, rng, bright=1200):
    t = tt(d); out = np.zeros_like(t)
    for f in freqs:
        for det in (-0.004, 0.0, 0.004):
            ph = rng.uniform(0, 6.28)
            out += np.sin(2 * np.pi * f * (1 + det) * t + ph) + 0.3 * np.sin(2 * np.pi * 2 * f * (1 + det) * t) + 0.15 * np.sin(2 * np.pi * 3 * f * t)
    out *= 0.6 + 0.4 * np.sin(2 * np.pi * 0.11 * t + rng.uniform(0, 6.28))
    return lp(out, bright) / (len(freqs) * 3)

def pluck(f, d, rng):
    n = int(SR / f); x = np.zeros(int(d * SR)); x[:n] = rng.uniform(-1, 1, n)
    a = np.zeros(n + 2); a[0] = 1; a[n] = -0.498; a[n + 1] = -0.498
    return lfilter([1], a, x) * np.exp(-tt(d) * 2.2)

def bell(f, d=3.0):
    t = tt(d); out = np.zeros_like(t)
    for r, g in zip((0.5, 1, 1.19, 1.5, 2, 2.51, 3.2, 4.2), (0.5, 1, 0.6, 0.4, 0.35, 0.25, 0.15, 0.1)):
        out += g * np.sin(2 * np.pi * f * r * t) * np.exp(-t * (1.2 + 0.5 * r))
    return out / 3

def drum(d=0.5, f0=110, rng=None):
    t = tt(d); f = 45 + (f0 - 45) * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9) + 0.25 * rng.uniform(-1, 1, len(t)) * np.exp(-t * 40)

def crackle(d, rng, density=40):
    x = np.zeros(int(d * SR))
    for p in rng.uniform(0, d, int(d * density)):
        i = int(p * SR); n = min(int(0.01 * SR), len(x) - i); x[i:i + n] += rng.uniform(-1, 1, n) * np.exp(-np.arange(n) / (0.003 * SR))
    return hp(x, 1500)

def roar(d, rng):
    x = np.cumsum(rng.uniform(-1, 1, int(d * SR))); x -= uniform_filter1d(x, 4000); x = lp(x, 400)
    return x / (np.max(np.abs(x)) + 1e-9) * np.linspace(0.15, 1, len(x)) ** 2 * np.exp(-tt(d) * 0.9)

def tick(rng): t = tt(0.05); return np.sin(2 * np.pi * 1800 * t) * np.exp(-t * 120)

def put(buf, x, at, g=1.0):
    i = int(at * SR)
    if i >= len(buf): return
    x = x[: len(buf) - i]; buf[i:i + len(x)] += x * g

music = np.zeros(N, np.float32); sfx = np.zeros(N, np.float32)
SA = 138.59                                    # C#3 tonic
SEMI = lambda k, base=SA: base * 2 ** (k / 12)

def tanpura(d, rng):
    """Pa - Sa - Sa - low Sa, jawari-bright plucks that ring over each other."""
    out = np.zeros(int(d * SR)); order_ = [SEMI(7), SEMI(12), SEMI(12), SEMI(0)]; k = 0; t0 = 0.0
    while t0 < d - 0.2:
        f = order_[k % 4]; n = int(SR / f); x = np.zeros(int(4.5 * SR)); x[:n] = rng.uniform(-1, 1, n)
        a_ = np.zeros(n + 2); a_[0] = 1; a_[n] = -0.4985; a_[n + 1] = -0.4985
        y = lfilter([1], a_, x) * np.exp(-tt(4.5) * 0.75)
        y += 0.35 * np.sin(2 * np.pi * f * 3 * tt(4.5)) * np.exp(-tt(4.5) * 1.6) * (np.sin(2 * np.pi * 0.7 * tt(4.5)) ** 2)   # jawari shimmer
        put(out, lp(y, 5200), t0, 0.5); t0 += 1.15 if k % 4 != 3 else 1.5; k += 1
    return out

def bansuri(notes, rng, glide=0.14):
    """notes: [(semitone or None, dur)] -> bamboo-flute line with meend (glide), vibrato and breath."""
    notes = [(s_, int(dd * SR) / SR) for s_, dd in notes]; n = sum(int(dd * SR) for _, dd in notes); f = np.zeros(n); amp = np.zeros(n); i = 0; last = SEMI(0, SA * 2)
    for st, dd in notes:
        m = int(dd * SR)
        if st is None: f[i:i + m] = last
        else: last = SEMI(st, SA * 2); f[i:i + m] = last; e = np.ones(m); a_ = min(int(0.16 * SR), m // 2); r_ = min(int(0.25 * SR), m // 2); e[:a_] = np.linspace(0, 1, a_); e[-r_:] *= np.linspace(1, 0.15, r_); e *= 1 + 0.12 * np.sin(2 * np.pi * 3.2 * np.arange(m) / SR); amp[i:i + m] = e
        i += m
    f = uniform_filter1d(f, int(glide * SR)); t = np.arange(n) / SR
    f = f * (1 + 0.005 * np.sin(2 * np.pi * 5.1 * t) * np.minimum(1, t / 0.6))
    ph = 2 * np.pi * np.cumsum(f) / SR; x = np.sin(ph) + 0.28 * np.sin(2 * ph) + 0.09 * np.sin(3 * ph)
    br = bp(rng.uniform(-1, 1, n), 1800, 5200) * 0.10 * (amp > 0.05)
    amp = uniform_filter1d(amp, int(0.03 * SR)); return lp((x + br) * amp, 6000) * 0.8

def na(rng, g=1.0):
    t = tt(0.35); f = 520 * (1 + 0.04 * np.exp(-t * 40)); x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 22) + 0.4 * np.sin(2 * np.pi * 1040 * t) * np.exp(-t * 35)
    x += 0.3 * hp(rng.uniform(-1, 1, len(t)), 3000) * np.exp(-t * 90); return x * g
def ge(rng, g=1.0):
    t = tt(0.7); f = 62 + 55 * np.exp(-t * 14); return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 5.5) + 0.12 * lp(rng.uniform(-1, 1, len(t)), 500) * np.exp(-t * 40)) * g

BHAIRAVI = dict(S=0, r=1, g=3, m=5, P=7, d=8, n=10, S2=12)
for i, name in enumerate(order):
    rng = np.random.default_rng(1000 + i); s0, s1 = starts[i], ends[i]; d = s1 - s0
    buf = tanpura(d, rng) * 1.0
    B = BHAIRAVI
    if name == "title":
        fl = bansuri([(None, 2.0), (B["P"], 1.7), (B["d"], 1.3), (B["P"], 1.5), (B["m"], 1.2), (B["g"], 1.4), (B["r"], 1.2), (B["S"], 2.6)], rng); buf[: len(fl)] += fl[: len(buf)] * 0.55
    elif name == "crash":
        for k in np.arange(0.5, d, 1.6): put(buf, ge(rng, 0.8), k, 0.5)
        for k in np.arange(0.5, d, 0.8): put(buf, na(rng, 0.5), k + 0.4, 0.22)
        tcl = wt("seg03", 7) - s0; fl = bansuri([(B["n"], 1.2), (B["d"], 1.0), (B["P"], 2.4), (B["m"], 1.6), (B["g"], 3.0)], rng); put(buf, fl, tcl + 1.0, 0.45)
    elif name == "aftermath":
        fl = bansuri([(B["g"], 2.0), (B["r"], 1.2), (B["S"], 2.4), (None, 0.8), (B["d"] - 12, 1.6), (B["S"], 1.6), (B["r"], 1.4), (B["S"], 2.6)], rng); put(buf, fl, 1.0, 0.5)
    elif name == "inquiries":
        for j, k in enumerate(np.arange(0.4, d, 0.6)):
            put(buf, na(rng, 0.7 if j % 4 else 1.0), k, 0.20)
            if j % 4 == 0: put(buf, ge(rng, 0.8), k, 0.32)
        fl = bansuri([(B["S2"], 0.9), (B["n"], 0.8), (B["d"], 1.2), (B["P"], 1.8), (None, 1.0), (B["g"], 0.9), (B["m"], 0.9), (B["P"], 2.0)], rng); put(buf, fl, 2.0, 0.40); put(buf, fl, 12.0, 0.36)
    elif name == "ashes":
        fl = bansuri([(B["P"], 2.2), (B["m"], 1.4), (B["g"], 1.8), (B["r"], 1.6), (B["S"], 3.0), (None, 0.8), (B["S"] - 5, 2.0), (B["S"], 2.0)], rng); put(buf, fl, 0.8, 0.5); put(buf, fl, 9.0, 0.42)
    else:
        fl = bansuri([(B["P"], 1.6), (B["d"], 1.2), (B["P"], 1.2), (B["g"], 1.5), (B["r"], 1.2), (B["S"], 3.2), (None, 1.0), (B["P"] - 12, 2.0), (B["S"], 4.0)], rng); put(buf, fl, 0.6, 0.5)
        if d > 14: put(buf, bell(SA * 4, 4.0), d - 6.0, 0.30)
    buf *= env(len(buf), 0.8, 0.8)
    buf /= np.max(np.abs(buf)) + 1e-9
    put(music, buf.astype(np.float32), s0, 1.0)
    if i > 0:
        w = bp(rng.uniform(-1, 1, SR), 400, 2500) * np.hanning(SR); put(sfx, w, s0 - 0.5, 0.14)

# ---- helpers for Commons samples + new synth effects ----
def load(path, maxdur=None):
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR)] + (["-t", str(maxdur)] if maxdur else []) + ["-f", "f32le", "-"]
    x = np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32).copy()
    return x / (np.max(np.abs(x)) + 1e-9)

def engine(d, rng):
    t = tt(d); f = 52 + 14 * (t / d)                         # blade-pass climbs as it flies
    ph = 2 * np.pi * np.cumsum(f) / SR; x = np.zeros_like(t)
    for k in range(1, 8): x += np.sin(k * ph + rng.uniform(0, 6.28)) / k
    x *= 1 + 0.25 * np.sin(2 * np.pi * 9 * t)                # beating between the two engines
    x += 0.5 * lp(rng.uniform(-1, 1, len(t)), 700)
    x = lp(x, 1100); x /= np.max(np.abs(x)) + 1e-9
    return x * np.minimum(1, t / 0.8) * (0.35 + 0.65 * t / d)

def creak(d, rng):
    t = tt(d); n = rng.uniform(-1, 1, len(t)); out = np.zeros_like(t)
    for lo in (300, 700, 1500):
        out += bp(n, lo, lo * 1.6) * (0.5 + 0.5 * np.sin(2 * np.pi * (3 + lo / 400) * t))
    return out / np.max(np.abs(out)) * np.exp(-t * 2.2)

def riser(d, rng):
    n = bp(rng.uniform(-1, 1, int(d * SR)), 800, 4000); return n * np.linspace(0, 1, len(n)) ** 2

rng = np.random.default_rng(2000)
tc = wt("seg03", 7)
# plane in the air from the start of the crash scene until the crash; cut hard on impact
eng = engine(tc - (starts[1] + 0.2), rng); eng[-int(0.04 * SR):] *= np.linspace(1, 0, int(0.04 * SR)); put(sfx, eng, starts[1] + 0.2, 0.30)
put(sfx, drum(0.9, 60, rng), tc, 0.38); put(sfx, creak(1.6, rng), tc + 0.05, 0.22); put(sfx, roar(2.6, rng), tc + 0.1, 0.22)
put(sfx, crackle(2.0, rng), tc + 0.5, 0.10)
# radio: Commons CC0 static sample (086), band-limited and looped, under 'Japanese radio announces...'
st = bp(load("commons/audio/086_Static_B_wav.wav"), 300, 3500); reps = int(2.2 * SR / len(st)) + 1
loop = np.concatenate([st] * reps)[: int(2.2 * SR)] * env(int(2.2 * SR), 0.2, 0.5); put(sfx, loop, segs["seg05"]["start"] - 0.2, 0.16)
# inquiries: Commons public-domain clock tick (097) as a quiet time-passing bed
ck = load("commons/audio/097_Clock_ticking_ogg.ogg", 12); ck = ck * env(len(ck), 0.5, 1.0); put(sfx, ck, starts[3] + 0.5, 0.07)
# card taps (soft) at each reveal
for sid, i in (("seg07", 0), ("seg07", 3), ("seg08", 0), ("seg09", 0), ("seg10", 0), ("seg11", 0), ("seg11", 10), ("seg12", 0)): put(sfx, tick(rng), wt(sid, i), 0.10)
put(sfx, drum(0.4, 80, rng), wt("seg10", 16), 0.22); put(sfx, drum(0.4, 80, rng), wt("seg08", 25), 0.22)          # 'NOT ESTABLISHED' stamp
put(sfx, bell(196, 3.5), wt("seg09", 4), 0.16)              # Renkoji bell
put(sfx, bell(392, 4.0), wt("seg12", 8), 0.14)
for i in range(1, len(order)):                                 # restrained transitions: low impact + short riser
    put(sfx, drum(0.9, 55, rng), starts[i], 0.14); put(sfx, riser(1.0, rng), starts[i] - 1.0, 0.07)

# duck: music about 14 dB under speech, effects about 8 dB
e = uniform_filter1d(np.abs(nar), int(0.18 * SR)); e = np.clip(e / 0.06, 0, 1); e = uniform_filter1d(e, int(0.25 * SR))
music = music / (np.max(np.abs(music)) + 1e-9) * 0.7 * 0.16 * (1 - 0.8 * e)
sfx = sfx * (1 - 0.6 * e)
bus = music + sfx
L = bus.copy(); R = np.concatenate([np.zeros(int(0.017 * SR)), bus])[:N]
for dly, g in ((0.11, 0.25), (0.19, 0.18), (0.31, 0.12)):
    k = int(dly * SR); L[k:] += bus[:-k] * g; R[k:] += bus[:-k] * g
L += nar; R += nar
out = np.stack([L, R], 1); out *= 0.89 / np.max(np.abs(out))
wavfile.write("mix_hg.wav", SR, (out * 32767).astype(np.int16))
act = np.abs(nar) > 0.02; m = out.mean(1) - nar * (0.89 / np.max(np.abs(np.stack([L, R], 1))))
db = lambda x: 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9)
print(f"mix_hg.wav {T:.2f}s; voice-vs-bed gap during speech: {db(nar[act]*0.89/np.max(np.abs(np.stack([L,R],1)))) - db(m[act]):.1f} dB")
