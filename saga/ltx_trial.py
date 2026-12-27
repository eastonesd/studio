"""LTX-2.5 小考：拿可靈做過的首幀＋同一句配音，讓開源模型各生成一次，並排比較。
    python -m saga.ltx_trial check                     # 只檢查模型檔權限，不開顯卡
    python -m saga.ltx_trial run s05,s07,s10,s12       # 開 Modal 顯卡生成
費用上限 RF_TRIAL_USD（預設 5 美元）：依顯卡秒數計，超過就不再送下一鏡。"""
from __future__ import annotations
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
import requests

REPO = "Lightricks/LTX-2.5"; TAG = "rf-s1"
R2 = os.environ.get("RF_TRIAL_ROUND") == "2"; OUT = "ltx-trial2" if R2 else "ltx-trial"
FILES = ["diffusion_models/ltx-2.5-22b-dev-transformer-bf16.safetensors", "text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors",
         "vae/ltx-2.5-video-vae-conv-bf16.safetensors", "vae/ltx-2.5-audio-vae-bf16.safetensors",
         "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors", "loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors"]
RATE = 0.000694 + 0.00012   # A100 80GB 每秒＋CPU／記憶體概估（美元）
CAP = float(os.environ.get("RF_TRIAL_USD", "5"))
W, H, FPS = 704, 1280, 24
COMMIT = "c3a7efb18256cba2d76cc32f5b47811d7c9ad642"  # 驗過能裝能跑的版本

PROMPTS = {  # 第二輪：先講誰在說話、說話的情緒，鏡頭鎖住
 "s05": "A man in a black wool coat sits in the back seat of a parked car and talks quietly to the person beside him. He speaks right away, his lips clearly forming every word: \"Good.\" He pauses, then says softly, amused and deadly: \"I'd hate to show up empty-handed.\" After the last word he closes his mouth and gives a faint smirk. The camera is locked on a tripod, medium close-up, no zoom, the red gift box stays in frame. Realistic live-action footage, natural skin.",
 "s07": "A woman in an emerald dress stands in a luxurious penthouse talking mockingly to a friend. She speaks right away, her lips clearly forming every word: \"Chen Feng?\" She scoffs, then says carelessly: \"That fall guy's probably rotting in a cell.\" While talking she lowers her raised hand to chest height so her whole mouth stays visible, then smirks. The camera is locked on a tripod, no zoom. Realistic live-action footage, natural skin.",
 "s10": "A terrified woman on stage stares past the camera as if she sees a ghost. Her smile is gone from the very first moment, her eyes are wide and she trembles. She stammers right away, her lips clearly forming every word: \"Ch-Chen Feng? You... you're supposed to be dead!\" She lowers the microphone below her chin so her whole mouth is visible, stays frightened to the end and never smiles. The camera is locked on a tripod, no zoom. Realistic live-action footage, natural skin.",
}

def access() -> int:
    return requests.head(f"https://huggingface.co/{REPO}/resolve/main/{FILES[3]}", headers={"Authorization": "Bearer " + os.environ.get("HF_TOKEN", "").strip()}, allow_redirects=True, timeout=60).status_code

def token_ok() -> str:
    t = os.environ.get("HF_TOKEN", "").strip()
    if not t: return "沒有設定"
    r = requests.get("https://huggingface.co/api/whoami-v2", headers={"Authorization": "Bearer " + t}, timeout=60)
    return "有效" if r.status_code == 200 else f"無效（HTTP {r.status_code}）"

def modal_ok() -> str:
    if not os.environ.get("MODAL_TOKEN_ID"): return "沒有設定"
    r = subprocess.run(["modal", "app", "list", "--json"], capture_output=True, text=True)
    return "可連線" if r.returncode == 0 else "連不上：" + r.stderr.strip()[-200:]

def run(ids):
    import modal
    cap = CAP - float(os.environ.get("RF_TRIAL_SPENT", "0"))
    vol = modal.Volume.from_name("ltx25-weights", create_if_missing=True)
    sec = modal.Secret.from_dict({"HF_TOKEN": os.environ["HF_TOKEN"].strip()})
    img = (modal.Image.debian_slim(python_version="3.12").apt_install("git", "ffmpeg").pip_install("uv", "huggingface_hub")
           .run_commands("git clone --depth 1 https://github.com/Lightricks/LTX-2 /opt/ltx", f"cd /opt/ltx && git fetch -q --depth 1 origin {COMMIT} && git checkout -q {COMMIT} && uv venv --python 3.12 .venv && VIRTUAL_ENV=/opt/ltx/.venv UV_LINK_MODE=copy uv pip install --no-sources "
                         "torch==2.11.0 torchvision==0.26.0 torchaudio==2.11.0 -e packages/ltx-core -e packages/ltx-pipelines",
                         "/opt/ltx/.venv/bin/python -m ltx_pipelines.a2vid_two_stage --help > /dev/null"))
    app = modal.App("saga-ltx-trial", image=img)

    @app.function(volumes={"/w": vol}, secrets=[sec], timeout=3600, cpu=4, serialized=True)
    def fetch(files):   # 下載不佔顯卡
        from huggingface_hub import snapshot_download
        snapshot_download(REPO, local_dir="/w/m", allow_patterns=files, max_workers=6); vol.commit()

    @app.function(gpu="A100-80GB", volumes={"/w": vol}, timeout=1500, max_containers=1, retries=0, memory=65536, serialized=True)
    def gen(job, files):
        import subprocess, tempfile, time
        from pathlib import Path
        t0 = time.time(); d = Path(tempfile.mkdtemp()); (d / "f.png").write_bytes(job["png"]); (d / "a.wav").write_bytes(job["wav"]); m = "/w/m/"
        p = subprocess.run(["/opt/ltx/.venv/bin/python", "-m", "ltx_pipelines.a2vid_two_stage", "--transformer-path", m + files[0], "--text-encoder-path", m + files[1],
            "--video-vae-path", m + files[2], "--audio-vae-path", m + files[3], "--spatial-upsampler-path", m + files[4], "--distilled-lora", m + files[5], "1.0",
            "--image", str(d / "f.png"), "0", "1.0", "--audio-path", str(d / "a.wav"), "--num-frames", str(job["frames"]), "--frame-rate", str(job["fps"]),
            "--width", str(job["w"]), "--height", str(job["h"]), "--seed", str(job.get("seed", 42)), *job.get("extra", []), "--prompt", job["prompt"], "--output-path", str(d / "o.mp4")],
            cwd="/opt/ltx", capture_output=True, text=True)
        o = d / "o.mp4"
        return {"id": job["id"], "secs": time.time() - t0, "mp4": o.read_bytes() if o.exists() else b"", "log": (p.stdout + p.stderr)[-2500:]}

    work = Path(tempfile.mkdtemp())
    dl = lambda n: (subprocess.run(["gh", "release", "download", TAG, "-p", n, "-D", str(work), "--clobber"], check=True), work / n)[1]
    script = json.loads(dl("ep01-script.json").read_text()); shots = {s["id"]: s for s in script["shots"]}; names = script["characters"]; jobs = []
    for i in ids:
        s = shots[i]; png = work / f"{i}-c.png"; wav = work / f"{i}-a.wav"; n = round(s["secs"] * FPS / 8) * 8 + 1
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(dl(f"ep01-{i}.png")), "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}", str(png)], check=True)
        dl(f"ep01-{i}-l1.wav"); subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(work / f"ep01-{i}-l1.wav"), "-af", "adelay=250:all=1,apad", "-t", str(n / FPS + .1), "-ar", "48000", "-ac", "2", str(wav)], check=True)
        l = s["lines"][0]; who = names.get(l["speaker"], {}).get("en_name", "narrator")
        jobs.append({"id": i, "png": png.read_bytes(), "wav": wav.read_bytes(), "frames": n, "fps": FPS, "w": W, "h": H,
                     "seed": 7 if R2 else 42, "extra": ["--a2v-guidance-scale", "5.0"] if R2 else [], "prompt": PROMPTS[i] if R2 and i in PROMPTS else f"{s['motion']} {s['frame']} {who} says, {l['delivery']}: \"{l['text']}\" Only {who} speaks, lips precisely matching the words. Realistic live-action footage, natural skin, subtle natural motion, stable identity, no text."})
    spent, rep = 0.0, []
    with modal.enable_output(), app.run():
        t = time.time(); fetch.remote(FILES); print(f"▶ 模型檔就緒（{time.time()-t:.0f} 秒）", flush=True)
        for j in jobs:
            if spent + (max([r["usd"] for r in rep] or [1.25])) > cap: print(f"⛔ 已用約 {spent:.2f} 美元，接近剩餘額度 {cap:.2f}，停在 {j['id']} 之前", flush=True); break
            t = time.time()
            try: r = gen.remote(j, FILES)
            except Exception as e: spent += (time.time() - t) * RATE; print(f"✗ {j['id']} 失敗：{str(e)[:600]}", flush=True); break
            usd = max(r["secs"], time.time() - t) * RATE; spent += usd
            if not r["mp4"]: print(f"✗ {j['id']} 沒有產出：\n{r['log']}", flush=True); break
            (work / f"{OUT}-{j['id']}.mp4").write_bytes(r["mp4"]); subprocess.run(["gh", "release", "upload", TAG, str(work / f"{OUT}-{j['id']}.mp4"), "--clobber"], check=True)
            rep.append({"id": j["id"], "secs": round(r["secs"]), "usd": round(usd, 3)}); print(f"✓ {j['id']}：顯卡 {r['secs']:.0f} 秒，約 {usd:.2f} 美元", flush=True)
    print("▶ 小考結果", json.dumps({"shots": rep, "usd": round(spent, 2)}, ensure_ascii=False), flush=True)
    return 0 if len(rep) == len(jobs) else 1

if __name__ == "__main__":
    print(f"▶ HF 通行碼：{token_ok()}；Modal：{modal_ok()}", flush=True)
    c = access(); print(f"▶ 模型檔權限：HTTP {c}", flush=True)
    if c != 200: print("⛔ 還沒取得 LTX-2.5 授權，或 HF_TOKEN 沒有讀取權限；沒有開顯卡。"); sys.exit(2)
    if len(sys.argv) > 1 and sys.argv[1] == "run": sys.exit(run((sys.argv[2] if len(sys.argv) > 2 else "s05,s07,s10,s12").split(",")))
