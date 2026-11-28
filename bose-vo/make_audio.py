#!/usr/bin/env python3
"""Seeded score + SFX, ducked under the real narration. Writes mix.wav (48 kHz stereo 16-bit). Deterministic."""
import json, subprocess
import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, lfilter
from scipy.ndimage import uniform_filter1d

SR = 48000
TAIL = 2.0
tl = json.load(open("timeline.json"))
segs = {s["id"]: s for s in tl["segments"]}
T = tl["total"] + TAIL
N = int(T * SR)
sr_n, nar = wavfile.read("narration.wav"); assert sr_n == SR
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
A2, E3, A3, C4, D3, F3 = 110.0, 164.81, 220.0, 261.63, 146.83, 174.61
for i, name in enumerate(order):
    rng = np.random.default_rng(1000 + i); s0, s1 = starts[i], ends[i]; d = s1 - s0
    buf = np.zeros(int(d * SR))
    if name == "title":
        buf += pad([A2, E3, A3], d, rng, 700); put(buf, bell(A3 * 2, 4), 1.2, 0.5)
    elif name == "crash":
        buf += pad([A2, A2 * 1.0595 * 1.4142 / 1.0595, 116.54], d, rng, 900)
        for k in np.arange(0.4, d, 0.8): put(buf, drum(0.5, 110, rng), k, 0.35)
    elif name == "aftermath":
        buf += pad([D3, F3, 220.0], d, rng, 800)
        for k in np.arange(0.5, d, 0.9): put(buf, tick(rng), k, 0.18)
    elif name == "inquiries":
        buf += pad([D3, A2 * 1.5], d, rng, 700)
        scale = [293.66, 329.63, 349.23, 392.0, 440.0, 493.88, 523.25]
        for k in np.arange(0.3, d, 1.2): put(buf, pluck(float(rng.choice(scale)), 1.6, rng), k, 0.45)
    elif name == "ashes":
        buf += pad([A2, E3], d, rng, 600)
        for k in np.arange(0.4, d, 1.5): put(buf, drum(0.6, 90, rng), k, 0.3)
    else:
        buf += pad([A2, E3, A3], d, rng, 900)
        late = int(max(d - 6, 0) * SR); buf[late:] += pad([A2, 138.59, 164.81, 220.0], d - max(d - 6, 0), rng, 1000) * np.linspace(0, 1, len(buf) - late)
        put(buf, bell(440, 3.5), d - 6.2, 0.4)
    buf *= env(len(buf), 0.8, 0.8)
    buf /= np.max(np.abs(buf)) + 1e-9
    put(music, buf.astype(np.float32), s0, 1.0)
    # whoosh centred on the cut
    if i > 0:
        w = bp(rng.uniform(-1, 1, SR), 400, 2500) * np.hanning(SR); put(sfx, w, s0 - 0.5, 0.18)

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
put(sfx, drum(0.4, 80, rng), wt("seg10", 12), 0.22)          # 'NOT ESTABLISHED' stamp
put(sfx, bell(196, 3.5), wt("seg09", 8), 0.16)              # Renkoji bell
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
wavfile.write("mix.wav", SR, (out * 32767).astype(np.int16))
act = np.abs(nar) > 0.02; m = out.mean(1) - nar * (0.89 / np.max(np.abs(np.stack([L, R], 1))))
db = lambda x: 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9)
print(f"mix.wav {T:.2f}s; voice-vs-bed gap during speech: {db(nar[act]*0.89/np.max(np.abs(np.stack([L,R],1)))) - db(m[act]):.1f} dB")
