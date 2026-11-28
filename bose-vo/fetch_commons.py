#!/usr/bin/env python3
"""Fetch licence-filtered free media candidates from Wikimedia Commons. Needs network, so it runs in the Action.
Writes commons/manifest.json (every candidate + accept/reject reason) and downloads accepted files.
Skips anything whose title suggests a portrait of a person (Bose/Subhas/Netaji/portrait/bust/statue)."""
import json, os, re, sys, time, urllib.parse, urllib.request
UA = {"User-Agent": "DocuseriesBose/1.0 (https://github.com/fhsolutions2025/creatoros; educational video research)"}
API = "https://commons.wikimedia.org/w/api.php"
IMG_Q = ["National Archives of India building New Delhi", "National Archives of India Janpath", "declassified files archive documents",
         "old newspaper clipping 1945", "Taipei Songshan airport historic", "Renkoji temple Suginami"]
AUD_Q = ["airplane propeller engine", "aircraft engine drone", "typewriter", "paper rustle", "temple bell", "radio static", "clock ticking"]
OK_LIC = re.compile(r"(public domain|^pd|cc0|cc[- ]by(?![- ](nc|nd))|cc[- ]by[- ]sa(?![- ](nc|nd))|gfdl|government of india|edict)", re.I)
BAD_LIC = re.compile(r"(\bnc\b|-nc|\bnd\b|-nd|fair use|non-?commercial|no derivatives)", re.I)
PERSON = re.compile(r"(bose|subhas|subhash|netaji|portrait|bust|statue|selfie)", re.I)
strip = lambda h: re.sub(r"<[^>]+>", "", h or "").strip()

def get(url, binary=False):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r: b = r.read()
            return b if binary else json.loads(b)
        except Exception as e:
            print("  retry", i, type(e).__name__, e, file=sys.stderr); time.sleep(2 * (i + 1))
    raise SystemExit(f"giving up on {url}")

def search(q, kind):
    ft = "bitmap" if kind == "image" else "audio"
    p = dict(action="query", generator="search", gsrnamespace=6, gsrsearch=f"{q} filetype:{ft}", gsrlimit=12,
             prop="imageinfo", iiprop="url|size|mime|extmetadata", iiurlwidth=1600, format="json")
    return list((get(API + "?" + urllib.parse.urlencode(p)).get("query", {}).get("pages", {})).values())

os.makedirs("commons/images", exist_ok=True); os.makedirs("commons/audio", exist_ok=True)
manifest, seen = [], set()
for kind, queries, cap, maxb in (("image", IMG_Q, 3, 8_000_000), ("audio", AUD_Q, 3, 3_000_000)):
    for q in queries:
        taken = 0
        for pg in sorted(search(q, kind), key=lambda x: x.get("index", 99)):
            ii = (pg.get("imageinfo") or [{}])[0]; em = ii.get("extmetadata", {}); title = pg["title"]
            lic = strip(em.get("LicenseShortName", {}).get("value", "")); mime = ii.get("mime", "")
            rec = dict(kind=kind, query=q, title=title, page=ii.get("descriptionurl"), license=lic, mime=mime, size=ii.get("size"),
                       artist=strip(em.get("Artist", {}).get("value", "")), attribution_required=strip(em.get("AttributionRequired", {}).get("value", "")),
                       description=strip(em.get("ImageDescription", {}).get("value", ""))[:200])
            why = None
            if title in seen: why = "duplicate"
            elif kind == "image" and PERSON.search(title): why = "title suggests portrait/person"
            elif kind == "audio" and not mime.startswith(("audio/", "application/ogg")): why = "not audio"
            elif kind == "image" and not mime.startswith("image/"): why = "not image"
            elif not lic or BAD_LIC.search(lic) or not OK_LIC.search(lic): why = f"licence not accepted: {lic or 'unknown'}"
            elif (ii.get("size") or 0) > maxb and kind == "audio": why = "too large"
            if taken >= cap and not why: why = "cap per query"
            rec["accepted"] = why is None; rec["reason"] = why
            if why is None:
                seen.add(title); taken += 1
                url = ii.get("thumburl") if kind == "image" else ii.get("url")
                ext = os.path.splitext(urllib.parse.urlparse(url).path)[1] or (".jpg" if kind == "image" else ".ogg")
                fn = f"commons/{"images" if kind == "image" else "audio"}/{len(manifest):03d}_{re.sub(r'[^A-Za-z0-9]+','_',title[5:])[:50]}{ext}"
                open(fn, "wb").write(get(url, True)); rec["file"] = fn; time.sleep(1)
            manifest.append(rec)
        print(f"{kind} '{q}': accepted {taken}")
json.dump(manifest, open("commons/manifest.json", "w"), indent=2, ensure_ascii=False)
print("manifest entries:", len(manifest), "| accepted:", sum(m["accepted"] for m in manifest))
