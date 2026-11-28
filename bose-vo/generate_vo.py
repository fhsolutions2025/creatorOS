#!/usr/bin/env python3
"""Synthesise each cue with edge-tts (Microsoft Edge neural voice) and save MP3 + word-level timings.

Needs network (Microsoft speech service), so it runs in GitHub Actions, not in the offline sandbox.
Usage: python generate_vo.py [segments.json] [outdir] [seg01 seg05 ...]   (no ids = all cues)
"""
import asyncio, json, pathlib, sys
import edge_tts

TICKS = 1e7  # edge-tts offsets/durations are 100 ns ticks
SEGF = sys.argv[1] if len(sys.argv) > 1 else "segments.json"
OUTD = sys.argv[2] if len(sys.argv) > 2 else "audio"
d = json.load(open(SEGF))
v = d["voice"]
out = pathlib.Path(OUTD); out.mkdir(exist_ok=True)
only = set(sys.argv[3:])

def cached(seg):
    j, m = out / f"{seg['id']}.json", out / f"{seg['id']}.mp3"
    if j.exists() and m.exists():
        o = json.load(open(j))
        return o.get("tts") == seg["tts"] and o.get("voice") == v and not only
    return False

async def synth(seg, tries=3):
    last = None
    if cached(seg):
        print(f"{seg['id']}: unchanged, kept"); return
    for attempt in range(1, tries + 1):
        try:
            comm = edge_tts.Communicate(seg["tts"], v["id"], rate=v["rate"], pitch=v["pitch"],
                                        boundary="WordBoundary")  # v7 default is SentenceBoundary
            words, audio = [], bytearray()
            async for ch in comm.stream():
                if ch["type"] == "audio":
                    audio += ch["data"]
                elif ch["type"] == "WordBoundary":
                    words.append({"text": ch["text"], "start": ch["offset"] / TICKS,
                                  "end": (ch["offset"] + ch["duration"]) / TICKS})
            if not audio or not words:
                raise RuntimeError(f"empty result: audio={len(audio)}B words={len(words)}")
            (out / f"{seg['id']}.mp3").write_bytes(audio)
            json.dump({"id": seg["id"], "text": seg["text"], "tts": seg["tts"], "voice": v, "words": words},
                      open(out / f"{seg['id']}.json", "w"), indent=2, ensure_ascii=False)
            print(f"{seg['id']}: {len(audio)/1024:.0f} KB, {len(words)} words, ends {words[-1]['end']:.2f}s")
            return
        except Exception as e:  # report the exact error; do not silently switch voice/service
            last = e
            print(f"{seg['id']}: attempt {attempt} failed: {type(e).__name__}: {e}", file=sys.stderr)
            await asyncio.sleep(2 * attempt)
    raise SystemExit(f"{seg['id']}: giving up. Last error: {type(last).__name__}: {last}")

async def main():
    for seg in d["segments"]:
        if not only or seg["id"] in only:
            await synth(seg)

asyncio.run(main())
