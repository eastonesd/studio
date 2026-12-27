"""一句話短片：5 個空景＋一句字，約 9～12 秒直式短片（家辦發給工坊的第一種案子）。跟短劇產線分開，不共用素材。
    python -m saga.lineclip frames --id baodan            # 畫首幀（不開顯卡），人看過再往下
    python -m saga.lineclip motion --id baodan --usd 2    # LTX-2.5 讓畫面動起來
    python -m saga.lineclip cut --id baodan               # 剪輯、上字、配樂，成片 final.mp4
寫腳本的規矩（115/12/27 第一案學到的）：要有一件看得懂的事，結尾給一個今晚就能做的動作；只丟一句問題，客戶會滿頭問號。
規格：lines/<id>.json；素材放 Release line-<id>。畫面只拍情境，不冒充真實客戶或理賠案。"""
from __future__ import annotations
import argparse, json, subprocess
from pathlib import Path
from . import ltx, realfilm as rf

ROOT = Path(__file__).resolve().parent.parent
STYLE = ("Photorealistic live-action film still, shot on 35mm film, natural texture, no CGI, no illustration. "
         "Absolutely no readable text, letters, numbers, logos, watermark or subtitles anywhere.")


def store(cid: str) -> rf.Store:
    rf.tag = lambda _s: f"line-{cid}"
    return rf.Store("line-" + cid)


def frames(st, spec, redo):
    for s in spec["shots"]:
        name = s["id"] + ".png"
        if s["id"] in redo: st.drop(name); st.drop(s["id"] + ".mp4")
        if st.has(name): continue
        prompt = f"{STYLE}\nVertical 9:16 frame. World: {spec['look']}\nShot: {s['frame']}"
        for k in range(2):
            out = st.dir / name
            if not rf.nano_banana(prompt, [], out): continue
            ok, why = rf.qc(out, [], s["frame"])
            rf.log(f"▶ 首幀 {s['id']} 第 {k + 1} 次：{'通過' if ok else '不通過'}｜{why}")
            if ok: break
            prompt += f"\nThe previous attempt was rejected: {why} Fix that."
        st.put(st.dir / name)


def motion(st, spec, redo, cap):
    jobs = []
    for s in spec["shots"]:
        i = s["id"]
        if i in redo: st.drop(i + ".mp4")
        if st.has(i + ".mp4"): continue
        n = round(s["secs"] * ltx.FPS / 8) * 8 + 1; png, wav = st.dir / f"{i}-c.png", st.dir / f"{i}.wav"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(st.get(i + ".png")), "-vf",
                        f"scale={ltx.W}:{ltx.H}:force_original_aspect_ratio=increase:flags=lanczos,crop={ltx.W}:{ltx.H}", str(png)], check=True)
        # 模型要吃聲音；空景給很小的室內底噪，不讓它以為有人說話
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"anoisesrc=c=brown:a=0.02:r=48000:d={n / ltx.FPS + .1}", "-ac", "2", str(wav)], check=True)
        jobs.append({"id": i, "png": png.read_bytes(), "wav": wav.read_bytes(), "frames": n, "seed": s.get("seed", 7),
                     "prompt": f"{s['motion']} Nobody speaks; mouths stay closed. {spec['look']} Realistic live-action footage, natural subtle motion, stable objects, no text."})
    out, spent = ltx.generate(jobs, cap, rf.log) if jobs else ({}, 0)
    for i, b in out.items(): (st.dir / f"{i}.mp4").write_bytes(b); st.put(st.dir / f"{i}.mp4")
    rf.log(f"▶ 完成 {len(out)}／{len(jobs)} 鏡，顯卡約 {spent:.2f} 美元")
    return 0 if len(out) == len(jobs) else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("stage", choices=["frames", "motion", "cut"]); p.add_argument("--id", required=True)
    p.add_argument("--redo", default=""); p.add_argument("--usd", type=float, default=2.0); a = p.parse_args()
    spec = json.loads((ROOT / "lines" / f"{a.id}.json").read_text()); st = store(a.id); redo = {x for x in a.redo.split(",") if x}
    if a.stage == "cut":
        from .linecut import cut
        out = st.dir / "final.mp4"; rf.log(f"▶ 成片 {cut(spec, st.get, st.dir, out):.1f} 秒"); st.put(out); raise SystemExit(0)
    raise SystemExit(frames(st, spec, redo) if a.stage == "frames" else motion(st, spec, redo, a.usd))
