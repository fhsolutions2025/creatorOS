#!/usr/bin/env python3
"""Derive scenes.json (scene-level narration) from segments.json. Run from the project folder."""
import json
d = json.load(open("segments.json"))
out = {"title": d["title"], "scenes": []}
total_words = 0
for sc in d["scenes"]:
    segs = [s for s in d["segments"] if s["scene"] == sc["id"]]
    text = " ".join(s["text"] for s in segs)
    total_words += len(text.split())
    out["scenes"].append({**sc, "narration": text, "segments": [s["id"] for s in segs]})
json.dump(out, open("scenes.json", "w"), indent=2, ensure_ascii=False)
pauses = sum(s["pause_after"] for s in d["segments"])
print(f"words={total_words} pauses={pauses:.1f}s  est. at 2.4 w/s: {total_words/2.4+pauses:.0f}s")
