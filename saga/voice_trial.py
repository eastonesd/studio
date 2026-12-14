"""配音試聽：同一段台詞、同一組聲線，IndexTTS-2.5 與 CosyVoice3 各錄一次，做成對照音檔。

  python -m saga.voice_trial s1 1 14     # s1 第 1 集前 14 句
輸出到 build/voice-trial/：compare.mp3（每句先 A＝IndexTTS、再 B＝CosyVoice）、A_index.mp3、B_cosy.mp3、lines.txt
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from . import paths, render, tts, voice

OUT = Path("build/voice-trial")
COSY_TEMPLATE = Path(__file__).with_name("kaggle_cosy.py")


def ff(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def silence(path: Path, sec: float) -> Path:
    ff("-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", str(sec), "-ar", "24000", "-ac", "1", str(path))
    return path


def norm(src: Path, dst: Path) -> Path:
    ff("-i", str(src), "-af", "loudnorm=I=-16:TP=-1.5", "-ar", "24000", "-ac", "1", str(dst))
    return dst


def concat(parts: list[Path], dst: Path) -> None:
    lst = dst.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    ff("-f", "concat", "-safe", "0", "-i", str(lst), "-c:a", "libmp3lame", "-q:a", "3", str(dst))
    lst.unlink()


def run_cosy(items: list[dict], dl: Path) -> dict[str, Path]:
    voices = sorted({it["voice"] for it in items})
    job = {"job_id": uuid.uuid4().hex[:12], "hf_token": os.environ.get("HF_TOKEN") or None,
           "voices": {v: {"ref_url": f"{tts.VOICE_BASE_URL}/{v}.wav"} for v in voices},
           "lines": [{"key": it["key"], "voice": it["voice"], "text": it["text"], "emo": it.get("emo")} for it in items]}
    code = COSY_TEMPLATE.read_text(encoding="utf-8").replace(
        "__JOB_B64__", base64.b64encode(json.dumps(job, ensure_ascii=False).encode()).decode())
    slug = "saga-cosy"
    kid = f"{render._user()}/{slug}"
    print(f"▶ 送出 Kaggle CosyVoice3：{len(items)} 句", flush=True)
    render._push(slug, code, gpu=True, sources=[])
    render._wait(kid, "CosyVoice 配音", 90)
    shutil.rmtree(dl, ignore_errors=True)
    dl.mkdir(parents=True)
    render._kaggle("kernels", "output", kid, "-p", str(dl), "-o")
    m = json.loads(next(dl.rglob("manifest.json")).read_text(encoding="utf-8"))
    if m.get("job_id") != job["job_id"]:
        raise RuntimeError("下載到舊的 CosyVoice 輸出（job_id 不符）")
    for e in m.get("errors", [])[:10]:
        print("  ⚠", e, flush=True)
    print(f"  ✓ {len(m.get('done', []))} 句完成；{m.get('speed', '')}；共 {m.get('elapsed_min')} 分", flush=True)
    return {p.stem: p for p in dl.rglob("*.wav")}


def main(slug: str, ep: int, n: int) -> None:
    bible = paths.read_json(paths.bible_path(slug))
    cast = (bible.get("tts") or {}).get("cast") or tts.auto_cast(bible)
    names = {c["id"]: c.get("name", c["id"]) for c in bible["characters"]}
    _, plan = voice._plan(slug, ep, "indextts", cast, {}, "")
    items = []
    for line, say, v, emo, _ in plan:
        if say and v:
            items.append({"key": f"L{len(items) + 1:02d}", "voice": v, "text": say, "emo": emo,
                          "who": names.get(line["speaker"], line["speaker"])})
        if len(items) >= n:
            break
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    (OUT / "lines.txt").write_text("".join(f"{it['key']}［{it['who']}｜{it['voice']}｜{it['emo'] or '平'}］{it['text']}\n"
                                           for it in items), encoding="utf-8")
    print((OUT / "lines.txt").read_text(encoding="utf-8"), flush=True)

    errors = []
    try:
        a = tts.synthesize_kaggle(items, OUT / "_index")
    except Exception as e:
        a = {}
        errors.append(f"IndexTTS 失敗：{str(e)[:800]}")
    try:
        b = run_cosy(items, OUT / "_cosy")
    except Exception as e:
        b = {}
        errors.append(f"CosyVoice 失敗：{str(e)[:2500]}")

    tmp = OUT / "_n"
    tmp.mkdir()
    gap, beat = silence(tmp / "gap.wav", 0.5), silence(tmp / "beat.wav", 1.2)
    cmp_parts, a_parts, b_parts = [], [], []
    for it in items:
        k = it["key"]
        na = norm(a[k], tmp / f"a_{k}.wav") if k in a else None
        nb = norm(b[k], tmp / f"b_{k}.wav") if k in b else None
        if na:
            a_parts += [na, gap]
        if nb:
            b_parts += [nb, gap]
        cmp_parts += [p for p in (na, gap, nb, beat) if p]
    if a_parts:
        concat(a_parts, OUT / "A_index.mp3")
    if b_parts:
        concat(b_parts, OUT / "B_cosy.mp3")
    if a_parts and b_parts:
        concat(cmp_parts, OUT / "compare.mp3")
    shutil.rmtree(tmp)
    (OUT / "result.json").write_text(json.dumps({"index": len(a), "cosy": len(b), "lines": len(items),
                                                 "errors": errors}, ensure_ascii=False, indent=1), encoding="utf-8")
    for e in errors:
        print("✗", e, flush=True)
    if not (a or b):
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 14)
