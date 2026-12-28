"""颯枷自動剪輯師：看素材 → Claude 排剪輯表 → 程式檢查與修正 → 出片。
    python -m saga.realfilm recut --slug s1 --ep 2 --lang en
手工剪的《鐵獄逆襲》第 1 集（example.json）是範本。"""
from __future__ import annotations
import json, re, subprocess
from pathlib import Path
from . import render, sound, overlay

HERE = Path(__file__).parent
SYS = """You are a feature-film editor cutting a vertical (9:16) short drama. Your one goal: it must play like a real film, never like slides
(one picture per line of dialogue is the failure you are fixing). You receive the raw takes as contact sheets and the recorded lines, and return an edit decision list as JSON only."""

GUIDE = """HOW TO CUT
- 32–42 segments for a ~60 s episode; most last 0.7–2.4 s, never over 3.3 s. Total 48–62 s including cards.
- Use each take several times: wide first, then punch in (crop) for a face, a hand, a prop, feet, a background extra. Never show the same framing twice in a row; consecutive segments from one take must change zoom by ≥0.35 or subject.
- Let voices run across cuts: start a line on the speaker, continue it over the listener's reaction or an insert, come back. Insert silent reactions after a shocking line. Cut on movement.
- Put a title card (src "black", ~1.5 s) after the opening hook (within the first 12 s), and an end card (src "black", 2.6 s) as the last segment.
- Hard moments (door kick, slap, reveal): 0.2–0.4 s black silence before, then "hit":20–40 camera shake and "fl":0.12 flash.
- Subtitles sit at 69–78% of the screen height. In every close or medium shot of a face, the eyes belong at 30–40% and the whole mouth and chin above 64% of the visible frame: put cy BELOW the face (about the collarbone), e.g. a face centred at y=.36 with zoom 1.8 needs cy≈.45. Never centre the crop on the face itself.
- Some takes have garbled writing burned in by the generator (floating subtitles). It must NEVER be visible: use moments without it, or crop so that it is fully outside the visible frame (check c, c2 and zoom: visible half-height is .5/zoom, half-width .5/zoom). Numbers and charts on props are fine.
- Keep story order. Skip frames that look wrong (closed door, distorted faces, blurry morphing).

SEGMENT FIELDS
 id; src = take id or "black"; in = start second in the take; d = duration on screen; sp = speed (default 1; only 0.8–1.3; must be 1 when the speaker's mouth is visible);
 c = [cx,cy,zoom] crop centre in 0–1 of the frame (grid lines on the sheets are at .25/.5/.75) and zoom 1.0–2.4; c2 = crop at the end (slow push: zoom +0.05–0.15; reframing up to 0.4);
 g = grade "cold"|"warm"|"none" (keep one per location); hh = handheld 1–2.5; hit; fl; fi = fade-in seconds (first segment only); ease = 1 for moves;
 vo = [line id, start second in the line, delay after segment start]; muffle = 1 when the voice is heard from another room; raw = 1 to use the version before lip-sync (only when nobody talks on screen).
 LIP SYNC: a line is baked into its own take at "at": take_time = at + line_time. When the speaker's face is visible while talking, use the speaker's own take with sp 1 and in + delay = at + line_start. Over inserts/reactions any take is fine.
 Every line must be heard completely, once, in order. Consecutive pieces of a line continue exactly where the last stopped (or skip a pause listed in the silences). A piece ends when its segment ends.
 Every in + d*sp must stay inside the take.

ALSO RETURN
 caps: subtitles, [{"line","from","text"%SUB%}]; split each line at its pauses/punctuation; "from" = second within the line where that phrase starts (use the voiced intervals); texts joined must equal the line.
 sfx: [{"seg","t","k"}] t = offset from segment start (may be negative); k one of %SFX%. Footsteps on walking feet, thuds on impacts, a riser into the title and big cuts; 15–35 cues.
 scenes: [{"from": seg id, "amb": one of %AMB%, "music": one of %MUS%}] covering the film from the first segment; music "none" on the silence before a hit, "tail" on the end card. crowd only where people are present.
 title_seg, end_seg: ids of the two cards.
JSON keys: title_seg,end_seg,segs,caps,sfx,scenes. No comments, no markdown."""

def probe(p):
    return float(subprocess.check_output(["ffprobe", "-v", "0", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]))

def voiced(p, d):
    e = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(p), "-af", "silencedetect=n=-38dB:d=0.18", "-f", "null", "-"], capture_output=True, text=True).stderr
    a = [float(x) for x in re.findall(r"silence_start: ([\d.-]+)", e)]; b = [float(x) for x in re.findall(r"silence_end: ([\d.-]+)", e)]
    out, t = [], 0.0
    for i, x in enumerate(a):
        if x - t > .05: out.append((round(max(0, t), 2), round(x, 2)))
        t = b[i] if i < len(b) else d
    if d - t > .05: out.append((round(t, 2), round(d, 2)))
    return out or [(0.0, d)]

def sheet(p, out, name):
    d = probe(p); n = 10
    import cv2, numpy as np
    fr, f = render.frames(str(p)); tiles = []
    for i in range(n):
        t = i * d / n; im = cv2.resize(fr[min(len(fr) - 1, int(t * f))], (252, 448), interpolation=cv2.INTER_AREA)
        for q in (.25, .5, .75):
            cv2.line(im, (int(252 * q), 0), (int(252 * q), 448), (170, 170, 170), 1); cv2.line(im, (0, int(448 * q)), (252, int(448 * q)), (170, 170, 170), 1)
        cv2.rectangle(im, (0, 0), (118, 22), (0, 0, 0), -1); cv2.putText(im, f"{name} {t:.2f}s", (4, 16), cv2.FONT_HERSHEY_SIMPLEX, .46, (0, 255, 255), 1, cv2.LINE_AA); tiles.append(im)
    cv2.imwrite(str(out), np.vstack([np.hstack(tiles[:5]), np.hstack(tiles[5:])]), [cv2.IMWRITE_JPEG_QUALITY, 86])

def gather(st, ep, script, shot_plan):
    M = {"src": {}, "len": {}, "lines": {}, "wav": {}, "dur": {}, "voiced": {}, "order": []}
    for s in script["shots"]:
        i = s["id"]; plan = shot_plan(st, ep, s)
        if not plan or not plan["vid"]: continue
        ls = st.get(f"ep{ep:02d}-{i}-ls.mp4"); M["src"][i] = str(ls or plan["vid"]); M["src"][i + "r"] = str(plan["vid"])
        for k in (i, i + "r"): M["len"][k] = probe(M["src"][k])
        for k, x in enumerate(plan["lines"]):
            n = f"{i}-l{k+1}"; M["wav"][n] = str(x["wav"]); M["dur"][n] = x["dur"]; M["voiced"][n] = voiced(x["wav"], x["dur"]); M["order"].append(n)
            M["lines"][n] = {"shot": i, "at": round(x["at"], 2), "speaker": x["ln"]["speaker"], "text": x["ln"]["text"], "lipsynced": bool(ls)}
    return M

def fix(e, M):
    """能自動修的先修，回傳修不了的問題清單"""
    bad = []; segs = e["segs"]; ids = [s["id"] for s in segs]
    if len(set(ids)) != len(ids): return ["segment ids must be unique"]
    for s in segs:
        s["d"] = round(float(s["d"]), 3)
        if s["src"] == "black": s.pop("raw", None); continue
        if s["src"] not in M["len"]: bad.append(f"{s['id']}: unknown take {s['src']}"); continue
        s["key"] = s["src"] + ("r" if s.get("raw") and s["src"] + "r" in M["src"] else "")
        for k in ("c", "c2"):
            if k in s: x, y, z = s[k]; s[k] = [min(1, max(0, x)), min(1, max(0, y)), min(2.5, max(1, z))]
        s.setdefault("c", [.5, .5, 1.0]); s["in"] = max(0, float(s.get("in", 0))); sp = float(s.get("sp", 1)); s["sp"] = min(1.35, max(.75, sp))
        v = s.get("vo")
        if v:
            if v[0] not in M["lines"]: bad.append(f"{s['id']}: unknown line {v[0]}"); continue
            L = M["lines"][v[0]]; v[1] = max(0, float(v[1])); v[2] = float(v[2]) if len(v) > 2 else 0.0; s["vo"] = v = v[:3]
            if L["shot"] == s["src"] and L["speaker"] != "narrator" and L["lipsynced"]:
                s["sp"] = 1.0; s.pop("raw", None); s["key"] = s["src"]; want = L["at"] + v[1] - v[2]
                if want < 0: v[2] = round(L["at"] + v[1], 3); want = 0
                s["in"] = round(want, 3)
        over = s["in"] + s["d"] * s["sp"] - M["len"][s["key"]]
        if over > .06:
            if v and M["lines"][v[0]]["shot"] == s["src"]: bad.append(f"{s['id']}: runs {over:.2f}s past the end of take {s['src']} (length {M['len'][s['key']]:.2f}); shorten d")
            else: s["in"] = round(max(0, s["in"] - over), 3)
            if s["in"] + s["d"] * s["sp"] - M["len"][s["key"]] > .3 and not v: bad.append(f"{s['id']}: longer than take {s['src']}")
        if s["d"] > 3.6: bad.append(f"{s['id']}: {s['d']}s is too long, split it into different framings")
    if bad: return bad
    # 台詞必須完整、照順序、不重複
    heard = {n: [] for n in M["order"]}; seq = []
    for s in segs:
        if s.get("vo"):
            n, a, dl = s["vo"]; b = min(M["dur"][n], a + s["d"] - dl)
            if b > a: heard[n].append([a, b, s]); seq.append(n)
    for n, h in heard.items():
        for p, q in zip(h, h[1:]):
            gap = q[0] - p[1]
            if abs(gap) < .12 and gap:  # 小縫直接接上
                s = q[2]; L = M["lines"][n]; s["vo"][1] = round(p[1], 3); q[0] = p[1]
                if L["shot"] == s["src"] and L["lipsynced"] and L["speaker"] != "narrator": s["in"] = round(max(0, L["at"] + p[1] - s["vo"][2]), 3)
            elif gap < -.12: bad.append(f"line {n}: {q[2]['id']} repeats {-gap:.2f}s already heard; its start should be {p[1]:.2f}")
        for a, b in M["voiced"][n]:
            miss = b - a - sum(max(0, min(b, y) - max(a, x)) for x, y, _ in h)
            if miss > .14: bad.append(f"line {n} \"{M['lines'][n]['text']}\": {miss:.2f}s of speech inside {a:.2f}–{b:.2f} is never heard (heard: {[(round(x,2),round(y,2)) for x,y,_ in h]})")
    k = [M["order"].index(n) for n in seq]
    if k != sorted(k): bad.append("lines are out of order or interleaved")
    tot = sum(s["d"] for s in segs); pics = [s for s in segs if s["src"] != "black"]
    if len(pics) < 24: bad.append(f"only {len(pics)} pictures; cut at least 30")
    if not 40 <= tot <= 75: bad.append(f"total {tot:.1f}s is outside 45–65")
    for p, q in zip(segs, segs[1:]):
        if p["src"] == q["src"] != "black":
            z0, z1 = (p.get("c2") or p["c"]), q["c"]
            if abs(z0[2] - z1[2]) < .25 and abs(z0[0] - z1[0]) + abs(z0[1] - z1[1]) < .22: bad.append(f"{p['id']}→{q['id']}: same take, nearly same framing (jump cut); change zoom or subject")
    for k in ("title_seg", "end_seg"):
        if e.get(k) not in ids: bad.append(f"{k} is missing")
    norm = lambda t: re.sub(r"[\W_]+", "", t).lower()
    for n in M["order"]:
        t = norm("".join(c["text"] for c in e["caps"] if c["line"] == n))
        if t != norm(M["lines"][n]["text"]): bad.append(f"captions of {n} do not add up to the line text")
    e["caps"] = sorted((c for c in e["caps"] if c["line"] in M["order"]), key=lambda c: (M["order"].index(c["line"]), c["from"]))
    if M["order"] and not e["caps"]: bad.append("caps missing")
    e["sfx"] = [c for c in e.get("sfx", []) if c.get("k") in sound.SFX_NAMES and c.get("seg") in ids]
    e["scenes"] = [c for c in e.get("scenes", []) if c.get("from") in ids and c.get("amb", "none") in sound.AMB_NAMES and c.get("music", "none") in sound.MUS_NAMES]
    if not e["scenes"]: bad.append("scenes missing")
    return bad

def eyeball(segs, cut, claude, img_block, work, log):
    """成片逐段抽 4 格給 Claude 看：有沒有燒進的字、道具跳接。只抽秒數會漏掉半秒的鏡頭，所以以「段」為單位"""
    import cv2, numpy as np
    fr, f = render.frames(str(cut)); t = 0.0; rows = []; bad = {}
    for s in segs:
        if s["src"] != "black":
            ims = [cv2.resize(fr[min(len(fr) - 1, int((t + s["d"] * q) * f))], (225, 400), interpolation=cv2.INTER_AREA) for q in (.06, .35, .65, .94)]
            r = np.hstack(ims); cv2.rectangle(r, (0, 0), (70, 24), (0, 0, 0), -1); cv2.putText(r, s["id"], (5, 18), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 255), 2, cv2.LINE_AA); rows.append(r)
        t += s["d"]
    for k in range(0, len(rows), 8):
        c = rows[k:k + 8]; c += [np.zeros_like(rows[0])] * (len(c) % 2); p = work / f"eye{k}.jpg"
        cv2.imwrite(str(p), np.vstack([np.hstack(c[i:i + 2]) for i in range(0, len(c), 2)]), [cv2.IMWRITE_JPEG_QUALITY, 88])
        a = claude([{"type": "text", "text": """Each block of 4 frames is one segment of a finished cut (segment id in yellow, frames in time order; subtitles are added later, so ANY floating lettering is a defect).
List segments that show (a) floating or burned-in lettering, even partly cut off by the frame edge, or (b) no face, no clear prop and no readable action while a person is meant to be talking (e.g. only a torso). Ignore stock charts, numbers on banknotes, the yellow id.
Return JSON only: {"<segment id>": "<what is wrong and where in the frame>"} or {}."""}, img_block(p, 1800)], max_tokens=1500)
        try: bad.update({i: w for i, w in json.loads(a[a.find("{"):a.rfind("}") + 1]).items() if any(s["id"] == i for s in segs)})
        except Exception as x: log(f"   成片目檢略過一頁（{type(x).__name__}）")
    return bad

def plan(M, script, claude, img_block, work: Path, lang, log=print, note=""):
    guide = GUIDE.replace("%SFX%", ", ".join(sound.SFX_NAMES)).replace("%AMB%", ", ".join(sound.AMB_NAMES)).replace("%MUS%", ", ".join(sound.MUS_NAMES)).replace("%SUB%", "" if lang == "zh" else ', "sub": Traditional Chinese translation')
    content = [{"type": "text", "text": guide + "\n\nEXAMPLE of an edit list made by a human editor for another episode (style reference; its takes and lines are different):\n" + (HERE / "example.json").read_text() + "\n\nNOW THIS EPISODE. Takes:"}]
    for s in script["shots"]:
        i = s["id"]
        if i not in M["src"]: continue
        j = work / f"sheet-{i}.jpg"; sheet(M["src"][i], j, i)
        ln = [{"id": n, **L, "dur": round(M["dur"][n], 2), "voiced": M["voiced"][n]} for n, L in M["lines"].items() if L["shot"] == i]
        content += [{"type": "text", "text": f"TAKE {i}: length {M['len'][i]:.2f}s, location {s.get('location')}, characters {s.get('characters')}. {s['frame']} Action: {s['motion']}\nLines: {json.dumps(ln, ensure_ascii=False)}"}, img_block(j)]
    content.append({"type": "text", "text": "Return the JSON edit list."})
    best = None
    for k in range(5):
        r = claude(content + ([{"type": "text", "text": note}] if note else []), SYS, 32000); r = r[r.find("{"):r.rfind("}") + 1]
        try:
            try: e = json.loads(r)
            except ValueError:
                from json_repair import repair_json; e = repair_json(r, return_objects=True)   # 少個逗號就修，不整份重來
                if not isinstance(e, dict) or not e.get("segs"): raise ValueError("沒有收到完整的 JSON")
            bad = fix(e, M)
        except Exception as x: log(f"   剪輯表第 {k+1} 版讀不懂：{x}"); note = f"Your last answer was not usable ({x}). Return valid JSON."; continue
        log(f"   剪輯表第 {k+1} 版：{len(e['segs'])} 段、{sum(s['d'] for s in e['segs']):.1f} 秒、待修 {len(bad)} 處" + "".join("\n     · " + b for b in bad[:12]))
        if best is None or len(bad) < best[0]: best = (len(bad), e, bad)
        if not bad: return e
        note = "Your previous list:\n" + json.dumps(e, ensure_ascii=False) + "\n\nFix these problems and return the full corrected JSON:\n- " + "\n- ".join(bad)
    if best and not any(re.search(r"never heard|repeats|out of order|unknown|past the end|missing", b) for b in best[2]): return best[1]  # 只剩小瑕疵就照用
    raise RuntimeError("自動剪輯師排不出合格的剪輯表：" + ("；".join(best[2][:3]) if best else "沒有可讀的回覆"))

def title_lines(t):
    """中文片名斷行：在「之」「的」後面斷，否則對半，不拆成一長一短"""
    if len(t) <= 6: return [t]
    k = next((i + 1 for i, ch in enumerate(t) if ch in "之的" and 2 <= i + 1 <= len(t) - 2), (len(t) + 1) // 2)
    return [t[:k], t[k:]]

def make(st, slug, ep, script, lang, out: Path, h, redo=()):
    """h：realfilm 模組（借用 claude／img_block／shot_plan／log）"""
    from .. import hframes
    from ..paths import read_json
    work = st.dir / f"cut{ep:02d}"; work.mkdir(exist_ok=True); M = gather(st, ep, script, h.shot_plan)
    name = f"ep{ep:02d}-edl.json"; e = None
    if redo and 'edl' in redo: st.drop(name)
    pin = h.ROOT / "series" / slug / lang / name   # 人工剪輯表優先，也不再叫 AI 重排
    if pin.exists():
        e = read_json(pin); bad = fix(e, M)
        if bad: raise RuntimeError("人工剪輯表有問題：" + "；".join(bad[:8]))
        h.log("▶ 使用人工剪輯表")
    elif st.has(name):
        e = read_json(st.get(name))
        if fix(e, M): e = None
    if not e:
        h.log("▶ 自動剪輯師看素材、排剪輯表…"); e = plan(M, script, h.claude_lite, h.img_block, work, lang, h.log)
        (st.dir / name).write_text(json.dumps(e, ensure_ascii=False)); st.put(st.dir / name)
    segs = [dict(s, src=s.get("key", s["src"])) for s in e["segs"]]
    cut, mix = work / "cut.mp4", work / "mix.wav"
    render.render(segs, M["src"], str(cut))
    for k in range(0 if pin.exists() else 3):   # 成片目檢：看到亂碼就退回剪輯師重排
        w = eyeball(segs, cut, h.claude_lite, h.img_block, work, h.log); h.log(f"   成片目檢第 {k+1} 次：" + ("乾淨" if not w else "；".join(f"{i} {x}" for i, x in w.items())[:700]))
        if not w or k == 2: break
        clean = {**e, "segs": [{a: b for a, b in s.items() if a != "key"} for s in e["segs"]]}
        e = plan(M, script, h.claude_lite, h.img_block, work, lang, h.log, "Your previous list:\n" + json.dumps(clean, ensure_ascii=False) + "\n\nThe rendered cut was checked. Fix only these segments (other crop, other moment, other take) and return the full JSON:\n- " + "\n- ".join(f"{i}: {x}" for i, x in w.items()))
        (st.dir / name).write_text(json.dumps(e, ensure_ascii=False)); st.put(st.dir / name)
        segs = [dict(s, src=s.get("key", s["src"])) for s in e["segs"]]; render.render(segs, M["src"], str(cut))
    h.log("   畫面完成；各聲軌音量", sound.mixdown(e, M["wav"], mix))
    t = script["title"]; main, _, tail = t.partition("：" if "：" in t else ":")
    bible = read_json(h.ROOT / "series" / slug / "bible.json")
    if lang == "zh": title, sub, end, es = title_lines(main), f"第 {ep} 集", "未完待續", ""
    else:
        w = main.upper().split(); k = (len(w) + 1) // 2; title, sub, end, es = [" ".join(w[:k])] + ([" ".join(w[k:])] if w[k:] else []), bible["title"].split("：")[0], "TO BE CONTINUED", "待續"
    overlay.project(e, M["dur"], cut, mix, work / "hf", title, sub, end, es, lang, voiced=M["voiced"])
    return hframes.render(work / "hf", out, fps=24)


def remix(st, slug, ep, script, lang, h):
    """只換聲音：畫面與字幕沿用正式檔，照同一份剪輯表重混一次。不叫 AI、不花錢"""
    from ..paths import read_json
    M = gather(st, ep, script, h.shot_plan); name = f"ep{ep:02d}-edl.json"; pin = h.ROOT / "series" / slug / lang / name
    e = read_json(pin if pin.exists() else st.get(name)); bad = fix(e, M)
    if bad: raise RuntimeError("剪輯表對不上素材：" + "；".join(bad[:5]))
    final = f"{slug}-{lang}-ep{ep:02d}.mp4"; mix, tmp = st.dir / f"mix{ep:02d}.wav", st.dir / f"remix{ep:02d}.mp4"; src = st.get(final)
    if abs(probe(src) - sum(s["d"] for s in e["segs"])) > .4: raise RuntimeError("正式檔長度和剪輯表不符，請先重剪")
    h.log("   重新混音，各聲軌音量", sound.mixdown(e, M["wav"], mix))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-i", str(mix), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(tmp)], check=True)
    tmp.replace(src); st.put(src); return src
