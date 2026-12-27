"""颯枷剪輯：用 HyperFrames（HTML 轉影片）合成仿真人英語版成片

素材沿用 realfilm 的時間表（shot_plan）：每鏡先剪成 1080×1920 的無聲片段，
再生成一個 HyperFrames 專案（index.html＋字幕／片頭片尾兩個子合成），交給 `hyperframes render` 出片。
    python -m saga.hframes --slug s1 --ep 1          # 用 Release rf-s1 的素材
失敗時 realfilm 會退回原本的 FFmpeg 合成。
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .paths import read_json

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1080, 1920, 30
END_CARD = 2.8            # 片尾「待續」卡秒數
GOLD = "#ffc400"
HF_VERSION = os.environ.get("HYPERFRAMES_VERSION", "0.10.39")


def lang() -> str:
    return os.environ.get("RF_LANG", "en")


def esc(s: str) -> str:
    return html.escape(s, quote=True)


def series_info(slug: str, script: dict) -> dict:
    p = ROOT / "series" / slug / lang() / "series.json"
    info = read_json(p) if p.exists() else {}
    t = script.get("title", "")
    if lang() == "zh":
        b = ROOT / "series" / slug / "bible.json"
        t = (read_json(b).get("title") if b.exists() else "") or t
        t = t.replace("：", ":")
    info.setdefault("title", t.split(":")[0].strip() or t)
    info.setdefault("subtitle", t.split(":", 1)[1].strip() if ":" in t else "")
    return info


# ── 字幕分組：每句依標點與 4 字上限切組，字的時間依字母數平均分配 ──
def caption_groups(text: str, start: float, dur: float) -> list[dict]:
    if lang() == "zh":
        return caption_groups_zh(text, start, dur)
    words = text.split()
    if not words:
        return []
    weight = [len(re.sub(r"[^\w]", "", w)) + 2 for w in words]
    tot = sum(weight)
    t, timed = start, []
    for w, k in zip(words, weight):
        d = dur * k / tot
        timed.append({"text": w, "start": t, "end": t + d})
        t += d
    groups, cur = [], []
    for w in timed:
        cur.append(w)
        if len(cur) >= 4 or re.search(r"[.,!?;:—…]$", w["text"]):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return [{"start": g[0]["start"], "end": g[-1]["end"], "words": g} for g in groups]


# 中文：逐字亮金，每組最多 9 個字，遇標點換組；標點不佔時間也不顯示在句尾
def caption_groups_zh(text: str, start: float, dur: float) -> list[dict]:
    import math
    punct = "，。！？、；：…—「」『』,.!?;:"
    segs, cur = [], ""
    for c in text.strip():
        if c.isspace():
            continue
        if c in punct:
            if c in "！？!?" and cur:
                cur += c
            if cur:
                segs.append(cur)
            cur = ""
        else:
            cur += c
    if cur:
        segs.append(cur)
    # 太長的句子平均切成幾段（每段最多 9 字），避免在詞中間硬切成一長一短
    parts = []
    for sg in segs:
        n = len(sg.rstrip("！？!?"))
        k = max(1, math.ceil(n / 9))
        size = math.ceil(len(sg) / k)
        parts += [sg[i:i + size] for i in range(0, len(sg), size)]
    spoken = sum(len(x.rstrip("！？!?")) for x in parts) or 1
    step = dur / spoken
    t, groups = start, []
    for x in parts:
        g = []
        for c in x:
            if c in "！？!?" and g:
                g[-1]["text"] += c
                continue
            g.append({"text": c, "start": t, "end": t + step})
            t += step
        if g:
            groups.append({"start": g[0]["start"], "end": g[-1]["end"], "words": g})
    return groups


def build(st, slug: str, ep: int, script: dict, out_dir: Path, next_ep: bool = True) -> Path:
    """產生 HyperFrames 專案資料夾，回傳該資料夾"""
    from .realfilm import shot_plan, prep_clip, dur

    shutil.rmtree(out_dir, ignore_errors=True)
    (out_dir / "assets" / "shots").mkdir(parents=True)
    (out_dir / "assets" / "vo").mkdir(parents=True)
    (out_dir / "compositions").mkdir()
    info = series_info(slug, script)

    videos, audios, groups, t = [], [], [], 0.0
    shots = script["shots"]
    for i, s in enumerate(shots):
        plan = shot_plan(st, ep, s)
        if not plan:
            continue
        last = i == len(shots) - 1
        length = plan["length"] + (END_CARD if last else 0)
        clip = out_dir / "assets" / "shots" / f"{s['id']}.mp4"
        ls = st.get(f"ep{ep:02d}-{s['id']}-ls.mp4")
        if ls:  # 對嘴版已照時間表剪好，只需放大到 1080×1920
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(ls), "-vf",
                            f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},fps={FPS},"
                            f"setsar=1,tpad=stop_mode=clone:stop_duration={END_CARD + 0.6}",
                            "-t", f"{length:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "15",
                            "-pix_fmt", "yuv420p", str(clip)], check=True)
        else:
            p2 = dict(plan, length=length)
            prep_clip(p2, clip, W, H)
        videos.append({"id": s["id"], "start": t, "dur": length})
        for k, x in enumerate(plan["lines"]):
            name = f"{s['id']}-l{k + 1}.wav"
            shutil.copy(x["wav"], out_dir / "assets" / "vo" / name)
            audios.append({"id": f"vo-{s['id']}-{k + 1}", "src": f"assets/vo/{name}", "start": t + x["at"], "dur": x["dur"]})
            groups += caption_groups(x["ln"]["text"], t + x["at"], x["dur"])
        t += length
    total = round(t, 3)

    # ── index.html ──
    vtags = "\n".join(
        f'    <video id="v-{v["id"]}" class="clip" data-start="{v["start"]:.3f}" data-duration="{v["dur"]:.3f}" '
        f'data-track-index="0" src="assets/shots/{v["id"]}.mp4" muted playsinline '
        f'style="position:absolute;left:0;top:0;width:{W}px;height:{H}px;object-fit:cover;z-index:1"></video>'
        for v in videos)
    atags = "\n".join(
        f'    <audio id="{a["id"]}" data-start="{a["start"]:.3f}" data-duration="{a["dur"]:.3f}" '
        f'data-track-index="3" data-volume="1" src="{a["src"]}"></audio>' for a in audios)
    (out_dir / "index.html").write_text(f"""<!doctype html>
<html lang="{'zh-Hant' if lang() == 'zh' else 'en'}">
<head>
  <meta charset="utf-8">
  <title>{esc(info['title'])} EP{ep:02d}</title>
  <script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script>
  <style>html,body{{margin:0;background:#000}}</style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{total}" data-width="{W}" data-height="{H}" data-fps="{FPS}">
{vtags}
    <div id="cards" data-composition-id="cards" data-composition-src="compositions/cards.html" data-start="0"
         data-duration="{total}" data-track-index="1" data-track-kind="graphics" data-width="{W}" data-height="{H}" style="z-index:5"></div>
    <div id="captions" data-composition-id="captions" data-composition-src="compositions/captions.html" data-start="0"
         data-duration="{total}" data-track-index="2" data-track-kind="captions" data-width="{W}" data-height="{H}" style="z-index:6"></div>
{atags}
  </div>
  <script>
    window.__timelines = window.__timelines || {{}};
    window.__timelines["main"] = gsap.timeline({{ paused: true }});
  </script>
</body>
</html>
""")

    # ── 字幕：逐字亮金色 ──
    gtags, js = [], []
    groups.sort(key=lambda g: g["start"])
    for gi, g in enumerate(groups):
        a = max(0.0, g["start"] - 0.06)
        nxt_a = groups[gi + 1]["start"] - 0.06 if gi + 1 < len(groups) else 1e9
        b = max(a + 0.2, min(g["end"] + 0.12, nxt_a - 0.01))  # 同一時間只顯示一組字幕
        words = "".join(f'<span id="cw{gi}-{wi}" class="w">{esc(w["text"])}</span>' for wi, w in enumerate(g["words"]))
        gtags.append(f'    <div id="cg{gi}" class="clip cg" data-start="{a:.3f}" data-duration="{b - a:.3f}">'
                     f'<div id="cgi{gi}" class="in">{words}</div></div>')
        js.append(f'tl.fromTo("#cgi{gi}", {{opacity: 0, scale: 0.9, y: 14}}, {{opacity: 1, scale: 1, y: 0, duration: 0.14, ease: "back.out(2)"}}, {a:.3f});')
        for wi, w in enumerate(g["words"]):
            js.append(f'tl.fromTo("#cw{gi}-{wi}", {{color: "#ffffff", scale: 1}}, {{color: "{GOLD}", scale: 1.08, duration: 0.08, ease: "power2.out"}}, {w["start"]:.3f});')
            js.append(f'tl.to("#cw{gi}-{wi}", {{color: "#ffffff", scale: 1, duration: 0.1}}, {max(w["end"], w["start"] + 0.12):.3f});')
        js.append(f'tl.to("#cgi{gi}", {{opacity: 0, duration: 0.1, ease: "power2.in"}}, {b - 0.1:.3f});')
    zh = lang() == "zh"
    CAP_FONT = '"Noto Sans CJK TC", "Noto Sans TC", sans-serif' if zh else '"Montserrat", sans-serif'
    CAP_WEIGHT, CAP_SIZE, CAP_GAP = (900, 72, 1) if zh else (800, 66, 13)
    (out_dir / "compositions" / "captions.html").write_text(f"""<template>
  <style>
    #root {{ position: absolute; inset: 0; }}
    .cg {{ position: absolute; left: 0; right: 0; top: 1060px; height: 190px; overflow: visible; }}
    .in {{ width: 100%; text-align: center; font-family: {CAP_FONT}; font-weight: {CAP_WEIGHT}; font-size: {CAP_SIZE}px;
          line-height: 1.18; color: #fff; padding: 0 130px; box-sizing: border-box;
          text-shadow: 0 0 2px #000, 0 3px 0 #000, 0 0 18px rgba(0,0,0,.85); }}
    .w {{ display: inline-block; margin: 0 {CAP_GAP}px; -webkit-text-stroke: 3px #000; paint-order: stroke fill; transform-origin: 50% 70%; }}
  </style>
  <div id="root" data-composition-id="captions" data-width="{W}" data-height="{H}" data-layout-allow-caption-zone>
{chr(10).join(gtags)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10) + '    '.join(js)}
    window.__timelines["captions"] = tl;
  </script>
</template>
""")

    # ── 片頭標題＋片尾「待續」──
    t_end = total - END_CARD
    zh = lang() == "zh"
    nxt = (f"第 {ep + 1} 集" if zh else f"EP {ep + 1:02d}") if next_ep else ""
    CJK = '"Noto Sans CJK TC", "Noto Sans TC", sans-serif'
    EP_TXT = f"第 {ep} 集" if zh else f"EPISODE {ep:02d}"
    TBC = "未完<br>待續" if zh else "TO BE<br>CONTINUED"
    NEXT_TXT = f"下一集 · {nxt}" if zh else f"NEXT · {nxt}"
    (out_dir / "compositions" / "cards.html").write_text(f"""<template>
  <style>
    #root {{ position: absolute; inset: 0; }}
    .title {{ position: absolute; left: 0; right: 0; top: 230px; text-align: center; color: #fff; }}
    .kick {{ font-family: "Oswald", sans-serif; font-size: 30px; letter-spacing: 12px; color: {GOLD}; }}
    .name {{ font-family: "Oswald", sans-serif; font-weight: 700; font-size: 96px; line-height: 1; letter-spacing: 4px;
             text-transform: uppercase; text-shadow: 0 4px 24px rgba(0,0,0,.9); margin-top: 14px; }}
    .sub {{ font-family: "Montserrat", sans-serif; font-weight: 700; font-size: 34px; letter-spacing: 3px; margin-top: 12px;
            text-shadow: 0 2px 12px rgba(0,0,0,.9); }}
    .ep {{ display: inline-block; margin-top: 22px; font-family: "Oswald", sans-serif; font-size: 34px; letter-spacing: 6px;
           color: #000; background: {GOLD}; padding: 6px 22px; }}
    .shade {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(0,0,0,.55), rgba(0,0,0,.82)); }}
    .end {{ position: absolute; left: 0; right: 0; top: 760px; text-align: center; color: #fff; }}
    .tbc {{ font-family: "Oswald", sans-serif; font-weight: 700; font-size: 104px; letter-spacing: 6px; line-height: 1.02; }}
    .next {{ margin-top: 34px; font-family: "Montserrat", sans-serif; font-weight: 800; font-size: 40px; color: {GOLD}; letter-spacing: 3px; }}
    {'.name, .sub, .tbc, .next, .ep { font-family: ' + CJK + ' !important; font-weight: 900 !important; letter-spacing: 8px !important; }' if zh else ''}
    .brand {{ margin-top: 70px; font-family: "Oswald", sans-serif; font-size: 30px; letter-spacing: 14px; color: rgba(255,255,255,.8); }}
  </style>
  <div id="root" data-composition-id="cards" data-width="{W}" data-height="{H}">
    <div id="ttl" class="clip title" data-start="0.15" data-duration="3.1"><div id="ttl-in">
      <div class="kick">SAGA ORIGINAL</div>
      <div class="name">{esc(info['title'])}</div>
      {f'<div class="sub">{esc(info["subtitle"])}</div>' if info.get("subtitle") else ""}
      <div class="ep">{EP_TXT}</div>
    </div></div>
    <div id="endc" class="clip" data-start="{t_end:.3f}" data-duration="{END_CARD:.3f}" style="position:absolute;inset:0">
      <div id="end-shade" class="shade"></div>
      <div id="end-in" class="end">
        <div class="tbc">{TBC}</div>
        {f'<div class="next">{NEXT_TXT}</div>' if nxt else ""}
        <div class="brand">SAGA · STORY ROOM</div>
      </div>
    </div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#ttl-in", {{opacity: 0, y: -30}}, {{opacity: 1, y: 0, duration: 0.5, ease: "power3.out"}}, 0.15);
    tl.to("#ttl-in", {{opacity: 0, y: -20, duration: 0.4, ease: "power2.in"}}, 2.8);
    tl.fromTo("#end-shade", {{opacity: 0}}, {{opacity: 1, duration: 0.5}}, {t_end:.3f});
    tl.fromTo("#end-in", {{opacity: 0, scale: 1.08}}, {{opacity: 1, scale: 1, duration: 0.6, ease: "power3.out"}}, {t_end + 0.2:.3f});
    window.__timelines["cards"] = tl;
  </script>
</template>
""")
    (out_dir / "timing.json").write_text(json.dumps({"total": total, "videos": videos, "audios": audios,
                                                     "caption_groups": len(groups)}, indent=2))
    return out_dir


def hf(args: list[str], cwd: Path, timeout: int = 3600) -> subprocess.CompletedProcess:
    env = dict(os.environ, HYPERFRAMES_NO_TELEMETRY="1")
    return subprocess.run(["npx", "--yes", f"hyperframes@{HF_VERSION}", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=timeout)


def render(project: Path, out: Path, quality: str = "delivery", fps: int = FPS) -> Path:
    chk = hf(["check", "--json"], project, 900)
    print("   HyperFrames 檢查：", (chk.stdout or chk.stderr)[-600:], flush=True)
    raw = out.with_suffix(".raw.mp4")
    r = hf(["render", "--quality", quality, "--fps", str(fps), "-o", str(raw)], project)
    if r.returncode != 0 or not raw.exists():
        raise RuntimeError(f"HyperFrames 出片失敗：{(r.stderr or r.stdout)[-1200:]}")
    for ln in r.stdout.splitlines():
        if "rendered in" in ln:
            print("   " + ln.strip(), flush=True)
    # 響度統一到 -16 LUFS（社群平台標準），畫質 CRF 18 壓到合理檔案大小
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-c:v", "libx264", "-preset", "medium",
                    "-crf", "20", "-maxrate", "8M", "-bufsize", "16M", "-pix_fmt", "yuv420p", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], check=True)
    raw.unlink(missing_ok=True)
    return out


def main(argv=None):
    from .realfilm import Store, stage_script
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True)
    ap.add_argument("--ep", type=int, required=True)
    ap.add_argument("--quality", default="delivery")
    a = ap.parse_args(argv)
    st = Store(a.slug)
    script = stage_script(st, a.slug, a.ep, 60, False)
    proj = build(st, a.slug, a.ep, script, st.dir / f"hf{a.ep:02d}")
    out = render(proj, st.dir / f"{a.slug}-{lang()}-ep{a.ep:02d}-hf.mp4", a.quality)
    st.put(out)
    print(f"▶ HyperFrames 成片 {out.name}", flush=True)


if __name__ == "__main__":
    main()
