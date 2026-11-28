#!/usr/bin/env python3
import json, re, sys
MAXRUN, COVER, N = 6, 0.15, 5
WHITELIST = []  # proper-noun phrases that legitimately repeat, lower-case
def norm(t):
    t = t.lower().replace("’", "'")
    for w in WHITELIST: t = t.replace(w, " ")
    return re.findall(r"[a-z0-9']+", t)
def longest_run(a, b):
    best, ra, idx = 0, (), {}
    for j, w in enumerate(b): idx.setdefault(w, []).append(j)
    for i, w in enumerate(a):
        for j in idx.get(w, []):
            k = 0
            while i+k < len(a) and j+k < len(b) and a[i+k] == b[j+k]: k += 1
            if k > best: best, ra = k, tuple(a[i:i+k])
    return best, " ".join(ra)
def grams(w): return {tuple(w[i:i+N]) for i in range(len(w)-N+1)}
src = json.load(open("sources.json"))["corpus"]
scenes = json.load(open("scenes.json"))["scenes"]
bad = False
for s in scenes:
    n = norm(s["narration"]); g = grams(n); worst, wu, wtxt, hit = 0, "", "", set()
    for c in src:
        b = norm(c["text"]); r, t = longest_run(n, b)
        if r > worst: worst, wu, wtxt = r, c["url"], t
        hit |= g & grams(b)
    cov = len(hit)/max(1, len(g)); ok = worst < MAXRUN and cov < COVER; bad |= not ok
    print(f"{s['id']:10} run={worst:2} cover={cov:.0%} {'PASS' if ok else 'FAIL'}" + ("" if ok else f" <- '{wtxt}' [{wu}]"))
sys.exit(1 if bad else 0)
