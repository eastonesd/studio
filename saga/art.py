"""美術組：場景照、道具照、跑龍套的臉先定好，整季共用；每一鏡挑對角度的參考圖再畫首幀，並逐項驗收。
Release 裡 set-*.png／prop-*.png／extra-*.png 是素材，art.json 是清單，epNN-art.json 是每鏡用法。"""
from __future__ import annotations
import json, re, subprocess

SEED = {  # 115/12/28 試作時定下的小套房與道具
    "s6": {"set-cramped_rental_room-day": ("nb3-room-day.png", "daytime wide eye-level view from the front door: desk with three OFF monitors on the left wall, window with iron grille on the back wall, narrow bed on the right"),
           "set-cramped_rental_room-night": ("nb3-room-night.png", "same view at night, monitors on with red falling charts"),
           "set-cramped_rental_room-door": ("nb3-room-door.png", "daytime, seen from the corridor through the open front door"),
           "prop-wallet": ("nb3-prop-wallet.png", "Lu Yu's worn dark brown leather wallet"), "prop-phone": ("nb3-prop-phone.png", "Lu Yu's old black smartphone"),
           "prop-notes": ("nb3-prop-notes.png", "five crumpled red NT$100 notes")}}

DESIGN = """You are the production designer of a realistic live-action vertical drama. Below: the locations, the shot list of one episode, and the reference pictures that already exist.
List only the NEW reference pictures needed so every shot can be drawn with the same rooms, props and bit players. Reuse what exists.
- set-<location id>-<view>: EMPTY location, no people. The first one of a location (or of a new time of day) is a wide eye-level master. Every other view has "base" = the master, so the room stays the same. Order: a base always comes before pictures built on it. Make a view only when some shot really needs that angle: straight top-down, low angle, the opposite direction (what is behind the camera of the master), entrance from outside. 1–4 new per location.
- prop-<name>: an object that appears in two or more shots or is important (one object, plain grey background). Not for generic clutter. At most 4.
- extra-<name>: an unnamed person who appears in two or more shots (casting photo, plain grey, age, face, hair, clothes). At most 3. The named characters already have photos: never list them.
"prompt": 40–90 words of concrete English. Say what stands where. Taiwan look. On screens only coloured lines and shapes, never readable text; no logos.
"note": 5–20 words saying what the picture shows, so others can pick it.
Locations: %s
Existing: %s
Shots: %s
Return JSON only: {"new": [{"id": "...", "prompt": "...", "base": "<id or null>", "note": "..."}]}"""

ASSIGN = """You are the director of photography and script supervisor. For each shot choose the reference pictures and write the checks. The pictures are shown below with their ids.
For every shot return:
- "size": extreme close-up | close-up (cut at collarbone) | medium close-up (cut at chest) | medium (cut at waist) | full | wide
- "angle": eye level | low angle | high angle | straight top-down | over-the-shoulder
- "set": the one set picture whose viewing direction fits what is BEHIND the actors in this shot. The image model copies the framing of this picture, so the angle must match; for a straight top-down shot use a top-down set or null.
- "crop": [cx, cy, zoom] part of that set picture that lies behind the actors: zoom 1 for wide/full, about 1.6 for medium, 2.2–3 for close-ups (centre in 0–1, keep the crop inside the picture)
- "props": ids of props and extras really visible in this shot (max 4)
- "after": id of the directly preceding shot if it is the same place, same time and the same people continue standing/sitting where they were; else null
- "contacts": every touch between people or between a hand and a prop, one unambiguous sentence each, naming the owner of the hand and the thing touched: "Zhang Wei's left palm is flat on Lu Yu's chest; Lu Yu's hands do NOT touch Zhang Wei". Also who holds what. [] if none.
- "count": sentences fixing the number of each important object and of people: "exactly one wallet in the frame", "exactly two people"
Shots: %s
Return JSON only: {"<shot id>": {...}}"""

QC = """You are a strict script supervisor. Compare the candidate frame (last picture) with the plan. Answer every question from what you SEE, then decide.
Plan: size = %s; angle = %s.
Shot: %s
Touches and who holds what: %s
Counts: %s
Return JSON only (no double quotes inside strings): {"size_seen": "...", "angle_seen": "...", "touches_seen": "<for each planned touch: whose hand is really where; follow the sleeve colour back to the shoulder>", "faults": ["..."], "pass": true|false, "fix": "<one English sentence: what to change>"}
Fail it if ANY: the framing is off by two or more steps of the scale (e.g. medium instead of close-up is one step: allowed; wide instead of close-up: fail); a top-down or low-angle shot is drawn from eye level; a touch or an object is with the wrong person; a wrong number of important objects or people; a named character's face, hair or clothes clearly differ from the photo; deformed hands or bodies; it looks painted or CGI; readable text or a watermark; the key action or expression is missing. Small deviations in furniture or light pass."""


def _json(h, content, tokens=8000, ask=None):
    for k in range(3):
        try: return h._extract_json((ask or h.claude)(content, "Return JSON only.", max_tokens=tokens))
        except Exception as x: h.log(f"   美術組回覆讀不懂（{type(x).__name__}），再問一次")
    raise RuntimeError("美術組三次都沒有給出可用的回覆")


def _brief(script): return json.dumps([{k: s.get(k) for k in ("id", "location", "time", "characters", "frame", "motion")} for s in script["shots"]], ensure_ascii=False)


def library(st, slug):
    lib = json.loads(st.get("art.json").read_text()) if st.has("art.json") else {}
    for i, (f, note) in SEED.get(slug, {}).items():
        if i not in lib and st.has(f): lib[i] = {"file": f, "note": note}
    return lib


def prepare(st, slug, script, h, redo=()):
    """補齊這一集需要的場景、道具、龍套照片"""
    lib = library(st, slug); locs = {l["id"]: l["visual"] for l in h.read_json(h.ROOT / "series" / slug / "bible.json").get("locations", [])}
    for r in redo:
        if r in lib and r not in SEED.get(slug, {}): lib.pop(r)
    used = {s.get("location") for s in script["shots"]}
    new = _json(h, DESIGN % (json.dumps({k: v for k, v in locs.items() if k in used}, ensure_ascii=False), json.dumps({k: v["note"] for k, v in lib.items()}, ensure_ascii=False), _brief(script)))["new"]
    for n in new[:12]:
        i = re.sub(r"[^\w-]", "", n["id"]); base = n.get("base") if n.get("base") in lib else None
        if i in lib or not i.startswith(("set-", "prop-", "extra-")): continue
        kind = i.split("-")[0]; asp = {"set": "9:16", "prop": "1:1", "extra": "3:4"}[kind]; p = st.dir / f"{i}.png"
        pr = {"set": "Empty film location, NO people at all. ", "prop": "Prop photo, exactly one object, plain grey background. ", "extra": "Casting photo of one real person, three-quarter body, facing camera, plain grey studio. "}[kind] + n["prompt"] + " Photorealistic photo, muted colours, natural light. No text."
        if base: pr += " This is the SAME place as the reference photo: same walls, furniture, materials and colours, only the camera position (or time of day) changes as described."
        for k in range(2):
            if not h.nano_banana(pr, [st.get(lib[base]["file"])] if base else [], p, asp): continue
            ok, why = h.qc(p, [], n["prompt"] + (" An empty place without any person." if kind == "set" else "")); h.log(f"▶ 美術 {i}（第 {k + 1} 次）：{'通過' if ok else '不通過'}｜{why}")
            if ok: break
            pr += f" The previous attempt was rejected: {why} Fix that."
        if p.exists(): st.put(p); lib[i] = {"file": p.name, "note": n["note"]}
    f = st.dir / "art.json"; f.write_text(json.dumps(lib, ensure_ascii=False, indent=1)); st.put(f); return lib


def assign(st, ep, script, lib, h, force):
    """人工指定的構圖（series/<劇>/<語言>/epNN-art.json，只寫要改的鏡）優先"""
    A = _assign(st, ep, script, lib, h, force); pin = h.ROOT / "series" / st.tag.split("-")[1] / h.LANG / f"ep{ep:02d}-art.json"
    return {**A, **json.loads(pin.read_text())} if pin.exists() else A


def _assign(st, ep, script, lib, h, force):
    name = f"ep{ep:02d}-art.json"
    if st.has(name) and not force: return json.loads(st.get(name).read_text())
    content = []
    for i, v in lib.items(): content += [{"type": "text", "text": f"{i}: {v['note']}"}, h.img_block(st.get(v["file"]), 420)]
    a = _json(h, content + [{"type": "text", "text": ASSIGN % _brief(script)}], 14000)
    p = st.dir / name; p.write_text(json.dumps(a, ensure_ascii=False, indent=1)); st.put(p); return a


def _crop(src, crop, out):
    cx, cy, z = [float(x) for x in (list(crop or []) + [.5, .5, 1])[:3]] if crop else (.5, .5, 1); z = max(1, min(3.2, z)); w = 1 / z; x, y = min(max(cx - w / 2, 0), 1 - w), min(max(cy - w / 2, 0), 1 - w)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-vf", f"crop=iw*{w:.4f}:ih*{w:.4f}:iw*{x:.4f}:ih*{y:.4f},scale=768:-2:flags=lanczos", "-frames:v", "1", str(out)], check=True); return out


def frames(st, slug, ep, script, cast, redo, h):
    todo = [s for s in script["shots"] if s["id"] in redo or not st.has(f"ep{ep:02d}-{s['id']}.png")]
    if not todo: return {}
    fresh = not st.has(f"ep{ep:02d}-art.json"); lib = prepare(st, slug, script, h, redo) if fresh or "art" in redo else library(st, slug); A = assign(st, ep, script, lib, h, "art" in redo); A = A if all(s["id"] in A for s in todo) else assign(st, ep, script, lib, h, True); rep = {}; nm = lambda c: script.get("characters", {}).get(c, {}).get("en_name", c)
    for s in todo:
        i = s["id"]; name = f"ep{ep:02d}-{i}.png"; st.drop(name); a = A.get(i, {}); base, who = h.frame_prompt(slug, script, s, cast); refs = [cast[c] for c in who]; say = []
        if a.get("set") in lib:
            z = (a.get("crop") or [0, 0, 1])[2]; refs.append(_crop(st.get(lib[a["set"]]["file"]), a.get("crop"), st.dir / f"bg-{i}.png"))
            say.append(f"Reference image {len(refs)} is the real location behind the actors: keep its walls, window, furniture and colours" + (", out of focus. It is a background only, do not copy its distance." if z >= 1.5 else "."))
        for p in (a.get("props") or [])[:4]:
            if p in lib: refs.append(st.get(lib[p]["file"])); say.append(f"Reference image {len(refs)}: {lib[p]['note']}. Same look" + ("." if p.startswith("extra-") else ", drawn only once."))
        if a.get("after") and st.has(f"ep{ep:02d}-{a['after']}.png"): refs.append(st.get(f"ep{ep:02d}-{a['after']}.png")); say.append(f"Reference image {len(refs)} is the previous shot: same light and wardrobe, but NOT its pose, framing or expression.")
        lock = f"FRAMING FIRST: {a.get('size', '')}, {a.get('angle', '')}. The framing must be obvious at first glance.\n" + "".join(f"MUST: {x}\n" for x in (a.get("contacts") or []) + (a.get("count") or [])); fixes, best = "", None
        for k in range(3):
            out = st.dir / f"try{k}-{name}"
            if not h.nano_banana(lock + base + "\n" + "\n".join(say) + fixes, refs, out): continue
            c = []
            for x in who: c += [{"type": "text", "text": f"Photo of {nm(x)}:"}, h.img_block(cast[x], 512)]
            c += [{"type": "text", "text": "Candidate frame:"}, h.img_block(out, 1280), {"type": "text", "text": QC % (a.get("size"), a.get("angle"), s["frame"], a.get("contacts") or "none", a.get("count") or "none")}]
            try: q = _json(h, c, 2500, h.claude_lite)
            except RuntimeError: q = {"pass": False, "faults": ["驗收沒有結論"], "fix": ""}
            f = [str(x) for x in q.get("faults", [])]; h.log(f"▶ 首幀 {i}（第 {k + 1} 次）：{'通過' if q.get('pass') else '不通過'}｜{'；'.join(f)[:260]}"); rep.setdefault(i, []).append(("✓ " if q.get("pass") else "✗ ") + "；".join(f))
            if best is None or q.get("pass") or len(f) < best[0]: best = (len(f), out)
            if q.get("pass"): break
            fixes += f"\nThe previous attempt was rejected: {'; '.join(f)}. {q.get('fix', '')}"
        if best: p = st.dir / name; p.write_bytes(best[1].read_bytes()); st.put(p)
    return rep
