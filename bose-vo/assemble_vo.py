#!/usr/bin/env python3
"""Cues -> 48 kHz WAV, trim silence (keep natural edges), match loudness, insert scripted pauses,
write narration.wav, timeline.json (absolute word times) and cue_sheet.csv. Needs ffmpeg + numpy + scipy.
Run from the project folder after audio/segNN.mp3 + segNN.json exist."""
import csv, json, pathlib, subprocess, sys
import numpy as np
from scipy.io import wavfile

SR = 48000
TARGET_RMS_DB = -20.0     # active-speech RMS target
PEAK_CEIL_DB = -1.5
THRESH_DB = -45.0         # silence threshold for trimming
PAD_IN, PAD_OUT = 0.06, 0.12  # keep this much natural air at the edges (s)
SEGF = sys.argv[1] if len(sys.argv) > 1 else "segments.json"
AD = sys.argv[2] if len(sys.argv) > 2 else "audio"
WD = sys.argv[3] if len(sys.argv) > 3 else "wav"
SUF = sys.argv[4] if len(sys.argv) > 4 else ""
d = json.load(open(SEGF))
a = pathlib.Path(AD); w = pathlib.Path(WD); w.mkdir(exist_ok=True)
db = lambda x: 20 * np.log10(max(x, 1e-9))

pieces, timeline, rows, t = [], [], [], 0.0
for seg in d["segments"]:
    sid = seg["id"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(a / f"{sid}.mp3"), "-ac", "1", "-ar", str(SR),
                    "-c:a", "pcm_s16le", str(w / f"{sid}_raw.wav")], check=True)
    sr, x = wavfile.read(w / f"{sid}_raw.wav"); x = x.astype(np.float32) / 32768
    assert sr == SR
    live = np.abs(x) > 10 ** (THRESH_DB / 20)
    i0 = max(0, int(np.argmax(live)) - int(PAD_IN * SR))
    i1 = min(len(x), len(x) - int(np.argmax(live[::-1])) + int(PAD_OUT * SR))
    y = x[i0:i1]; trim = i0 / SR
    act = y[np.abs(y) > 10 ** (THRESH_DB / 20)]
    gain_db = TARGET_RMS_DB - db(float(np.sqrt(np.mean(act ** 2))))
    gain_db = min(gain_db, PEAK_CEIL_DB - db(float(np.max(np.abs(y)))))  # never clip
    y = y * 10 ** (gain_db / 20)
    fade = int(0.004 * SR); y[:fade] *= np.linspace(0, 1, fade); y[-fade:] *= np.linspace(1, 0, fade)
    wavfile.write(w / f"{sid}.wav", SR, (np.clip(y, -1, 1) * 32767).astype(np.int16))
    meta = json.load(open(a / f"{sid}.json"))
    words = [{"text": q["text"], "start": round(t + q["start"] - trim, 3), "end": round(t + q["end"] - trim, 3)}
             for q in meta["words"]]
    dur = len(y) / SR
    timeline.append({"id": sid, "scene": seg["scene"], "start": round(t, 3), "end": round(t + dur, 3),
                     "pause_after": seg["pause_after"], "gain_db": round(gain_db, 1), "words": words})
    rows.append([f"{sid}.wav", seg["text"], f"{t:.2f}", f"{t + dur:.2f}", seg["action"]])
    pieces += [y, np.zeros(int(seg["pause_after"] * SR), np.float32)]
    t += dur + seg["pause_after"]

nar = np.concatenate(pieces)
wavfile.write(f"narration{SUF}.wav", SR, (np.clip(nar, -1, 1) * 32767).astype(np.int16))
json.dump({"total": round(t, 3), "segments": timeline}, open(f"timeline{SUF}.json", "w"), indent=2)
with open(f"cue_sheet{SUF}.csv", "w", newline="") as f:
    cw = csv.writer(f); cw.writerow(["file", "exact words", "start_s", "end_s", "on-screen action"]); cw.writerows(rows)
print(f"narration{SUF}.wav {t:.1f}s; per-cue gains dB: " + ", ".join(str(s['gain_db']) for s in timeline))
