"""LTX-2.5（開源）生成影片：首幀＋配音 → 會說話的鏡頭，跑在 Modal 雲端顯卡。
產線順序：分鏡 → 定妝 → 首幀 → 配音 → 這裡 → 自動剪輯。對嘴在生成時一起完成，不另外處理。
每集顯卡費用上限 RF_LTX_USD（預設 4 美元）：每批送出前先估，會超過就停。"""
from __future__ import annotations
import base64, json, os, re, subprocess, tempfile, time
from pathlib import Path
from . import ledger

REPO = "Lightricks/LTX-2.5"
FILES = ["diffusion_models/ltx-2.5-22b-dev-transformer-bf16.safetensors", "text_encoders/gemma4-12b-with-proj-ltx-2.5-bf16.safetensors",
         "vae/ltx-2.5-video-vae-conv-bf16.safetensors", "vae/ltx-2.5-audio-vae-bf16.safetensors",
         "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors", "loras/ltx-2.5-22b-distilled-lora-450-bf16.safetensors"]
COMMIT = "c3a7efb18256cba2d76cc32f5b47811d7c9ad642"          # 驗過能裝能跑的版本
RATE = 0.000694 + 0.00012    # A100 80GB 每秒＋CPU／記憶體概估（美元）
W, H, FPS, PAR = 704, 1280, 24, 4
NEG = 'has_subtitles, subtitles, captions, burned-in text, Chinese characters, watermark, speech bubble, morphing face, extra people, has_subtitles, has_blurbox, transition from black, transition to black, speech_ending_short, blurry, out of focus, overexposed, underexposed, low contrast, washed out colors, excessive noise, grainy texture, poor lighting, flickering, motion blur, distorted proportions, unnatural skin tones, deformed facial features, asymmetrical face, missing facial features, extra limbs, disfigured hands, wrong hand count, artifacts around text, inconsistent perspective, camera shake, incorrect depth of field, background too sharp, background clutter, distracting reflections, harsh shadows, inconsistent lighting direction, color banding, cartoonish rendering, 3D CGI look, unrealistic materials, uncanny valley effect, incorrect ethnicity, wrong gender, exaggerated expressions, wrong gaze direction, mismatched lip sync, silent or muted audio, distorted voice, robotic voice, echo, background noise, off-sync audio, incorrect dialogue, added dialogue, repetitive speech, jittery movement, awkward pauses, incorrect timing, unnatural transitions, inconsistent framing, tilted camera, flat lighting, inconsistent tone, cinematic oversaturation, stylized filters, or AI artifacts.'

PROMPT_SYS = "You write prompts for LTX-2.5, an audio-driven image-to-video model, for a realistic live-action vertical drama. Return JSON only."
PROMPT_TASK = """For every shot below write ONE prompt (80–150 words, English, one flowing paragraph, present tense). The model already sees the first frame and hears the recorded voice; the prompt must tell it what happens next.
Lessons from our tests:
- The recorded voice already drives the mouth. NEVER write what is being said: no quotes, no translation, no paraphrase, no summary of the meaning, no name of the language. The model paints any dialogue it reads into the picture as garbled subtitles. Describe only HOW the person talks: volume, speed, pauses (in seconds), emotion, jaw, lips opening and closing on every syllable, breath. Say who talks right away and that the mouth closes after the last word.
- State the emotion from the very first moment. If the first frame shows a different expression, say it changes immediately.
- If a hand or object covers the mouth, have it lowered at once so the whole mouth stays visible.
- With two speakers say who talks first and that the other keeps the mouth closed and listens, then the turn changes.
- If nobody on screen speaks (narration only): say everyone's mouth stays closed, nobody talks. Never mention or quote narration.
- The model loves to push in and cut heads and props off: say "The camera is locked on a tripod, no zoom" and which prop or person must stay in frame. Only use a gentle move if the action needs it.
- Never mention subtitles, captions, text or writing at all, not even to forbid them.
- Say where the eyes look, at the height of the other person's face; never at the ceiling or sky.
- Light on skin never changes: do not ask for a glow, beam or golden light appearing on a face (it comes out as a hard band across the eyes).
- Props: a held object has exactly one fate in the shot (stays in the hand, or goes into a pocket, or is put down). Never throw, scatter, drop or wave paper or money, and never ask that a prop 'stays in frame' if it is put away.
- One simple action, physically plausible, continuing the first frame. Describe concrete bodies and faces, never abstract ideas. No new people.
- End with: Realistic live-action footage, natural skin.
Shots (JSON, "at"/"dur" are seconds in the clip):
%s
Return {"<shot id>": "<prompt>", ...}"""

QC_TASK = """These are 10 frames in order (left to right, top row first) from one generated shot of a realistic drama.
Intended: %s
On-screen speech: %s
Reject ONLY for a defect a viewer would notice: a face morphing into someone else, broken hands or bodies, the speaker's head cut off or mouth hidden for most of the line, clearly wrong emotion, a face or body turned away for most of the line, extra people, a prop that vanishes, multiplies or jumps back into a hand, ANY burned-in subtitle or overlay text, or the speaker's mouth never opening. Follow every held object frame by frame: if it ends up with the wrong person or against the intended action, reject.
The camera moving although it was meant to be static, small missing gestures and a slightly different ending are NOT reasons to reject: an editor will crop and trim.
Return JSON {"ok": true|false, "why": "<short, in Traditional Chinese>", "fix": "<one English sentence to add to the prompt>"}"""


def generate(jobs: list[dict], cap: float, log=print):
    """jobs：[{id,png,wav,frames,prompt,seed}] → {id: mp4 bytes}, 花費（美元）"""
    import modal
    vol = modal.Volume.from_name("ltx25-weights", create_if_missing=True)
    sec = modal.Secret.from_dict({"HF_TOKEN": os.environ["HF_TOKEN"].strip()})
    img = (modal.Image.debian_slim(python_version="3.12").apt_install("git", "ffmpeg").pip_install("uv", "huggingface_hub")
           .run_commands("git clone --depth 1 https://github.com/Lightricks/LTX-2 /opt/ltx",
                         f"cd /opt/ltx && git fetch -q --depth 1 origin {COMMIT} && git checkout -q {COMMIT} && uv venv --python 3.12 .venv && VIRTUAL_ENV=/opt/ltx/.venv UV_LINK_MODE=copy uv pip install --no-sources "
                         "torch==2.11.0 torchvision==0.26.0 torchaudio==2.11.0 -e packages/ltx-core -e packages/ltx-pipelines",
                         "/opt/ltx/.venv/bin/python -m ltx_pipelines.a2vid_two_stage --help > /dev/null"))
    app = modal.App("saga-ltx", image=img); repo, w, h, fps, neg = REPO, W, H, FPS, NEG

    @app.function(volumes={"/w": vol}, secrets=[sec], timeout=3600, cpu=4, serialized=True)
    def fetch(files):
        from huggingface_hub import snapshot_download
        snapshot_download(repo, local_dir="/w/m", allow_patterns=files, max_workers=6); vol.commit()

    @app.function(gpu="A100-80GB", volumes={"/w": vol}, timeout=1200, max_containers=PAR, retries=0, memory=65536, scaledown_window=10, serialized=True)
    def gen(job, files):
        import subprocess, tempfile, time
        from pathlib import Path
        t0 = time.time(); d = Path(tempfile.mkdtemp()); (d / "f.png").write_bytes(job["png"]); (d / "a.wav").write_bytes(job["wav"]); m = "/w/m/"
        p = subprocess.run(["/opt/ltx/.venv/bin/python", "-m", "ltx_pipelines.a2vid_two_stage", "--transformer-path", m + files[0], "--text-encoder-path", m + files[1],
            "--video-vae-path", m + files[2], "--audio-vae-path", m + files[3], "--spatial-upsampler-path", m + files[4], "--distilled-lora", m + files[5], "1.0",
            "--image", str(d / "f.png"), "0", "1.0", "--audio-path", str(d / "a.wav"), "--num-frames", str(job["frames"]), "--frame-rate", str(fps),
            "--width", str(w), "--height", str(h), "--seed", str(job["seed"]), "--a2v-guidance-scale", "5.0", "--negative-prompt", neg, "--prompt", job["prompt"], "--output-path", str(d / "o.mp4")],
            cwd="/opt/ltx", capture_output=True, text=True)
        o = d / "o.mp4"
        return {"id": job["id"], "secs": time.time() - t0, "mp4": o.read_bytes() if o.exists() else b"", "log": (p.stdout + p.stderr)[-1500:]}

    out, spent, est = {}, 0.0, 0.16
    with app.run():
        t = time.time(); fetch.remote(FILES); log(f"   模型檔就緒（{time.time() - t:.0f} 秒）")
        for k in range(0, len(jobs), PAR):
            batch = jobs[k:k + PAR]
            if spent + est * len(batch) > cap:
                log(f"   ⛔ 顯卡費用約 {spent:.2f} 美元，再送一批會超過上限 {cap:.2f}，停止"); break
            for r in gen.map(batch, kwargs={"files": FILES}, order_outputs=False, return_exceptions=True):
                if isinstance(r, Exception): spent += est; log(f"   ✗ 一鏡失敗：{str(r)[:300]}"); continue
                usd = (r["secs"] + 12) * RATE; spent += usd; est = max(est, usd)
                if r["mp4"]: out[r["id"]] = r["mp4"]; log(f"   ✓ {r['id']}：顯卡 {r['secs']:.0f} 秒，約 {usd:.2f} 美元")
                else: log(f"   ✗ {r['id']} 沒有產出：{r['log'][-600:]}")
    return out, spent


def _sheet(mp4: Path, out: Path):
    from .cut.auto import probe
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(mp4), "-vf", f"fps={10 / probe(mp4):.4f},scale=300:-2,tile=5x2", "-frames:v", "1", "-q:v", "3", str(out)], check=True)


def stage(st, ep: int, script: dict, redo: set, h) -> dict:
    """h：realfilm 模組。產出 epNN-sXX.mp4（畫面）與 epNN-sXX-ls.mp4（有人開口的鏡頭，表示已對嘴）"""
    names = script.get("characters", {}); nm = lambda c: names.get(c, {}).get("en_name", c); plans, todo = {}, []
    for s in script["shots"]:
        base = f"ep{ep:02d}-{s['id']}"
        if s["id"] in redo or "ltx" in redo: st.drop(base + ".mp4"); st.drop(base + "-ls.mp4")
        if st.has(base + ".mp4") or not st.has(base + ".png"): continue
        p = h.shot_plan(st, ep, s); need = max(float(s["secs"]), p["length"] + .35); n = int(-(-(need * FPS) // 8)) * 8 + 1
        p["length"] = n / FPS; plans[s["id"]] = p; p["frames"] = min(n, 241); todo.append(s)
    if not todo: return {}
    st.drop(f"ep{ep:02d}-edl.json")   # 素材換了，剪輯表要重排
    info = [{"id": s["id"], "first_frame": s["frame"], "action": s["motion"], "emotion_and_lines": [
        {"speaker": nm(x["ln"]["speaker"]) if x["ln"]["speaker"] in s.get("characters", []) else "NARRATION (off screen)", "text": x["ln"]["text"], "acting": x["ln"].get("delivery", ""),
         "at": round(x["at"], 2), "dur": round(x["dur"], 2)} for x in plans[s["id"]]["lines"]]} for s in todo]
    pin = h.ROOT / "series" / st.tag.split("-")[1] / h.LANG / f"ep{ep:02d}-ltx.json"   # 人工指定的提示詞優先
    pinned = json.loads(pin.read_text()) if pin.exists() else {}
    content = [{"type": "text", "text": PROMPT_TASK % json.dumps(info, ensure_ascii=False)}]
    for s in todo: content += [{"type": "text", "text": f"First frame of {s['id']}:"}, h.img_block(st.get(f"ep{ep:02d}-{s['id']}.png"), 640)]
    prompts = {} if all(x["id"] in pinned for x in todo) else h._extract_json(h.claude(content, PROMPT_SYS))   # 全部有人工提示詞就不必問
    prompts.update({x["id"]: pinned[x["id"]] for x in todo if x["id"] in pinned})
    h.log(f"▶ LTX 生成 {len(todo)} 鏡（最多 {PAR} 張顯卡同時）")
    cap, spent, rep, seed = min(float(os.environ.get("RF_LTX_USD") or "4"), ledger.left() - 0.6), 0.0, {}, {}
    talk = lambda s: [x for x in plans[s["id"]]["lines"] if x["ln"]["speaker"] in s.get("characters", [])]

    def job(s):
        i, tmp = s["id"], st.dir; png, wav, raw = tmp / f"ltx-{i}.png", tmp / f"ltx-{i}.wav", tmp / f"ltx-{i}-m.wav"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(st.get(f"ep{ep:02d}-{i}.png")), "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H}", str(png)], check=True)
        h.track(dict(plans[i], lines=talk(s)), raw, min_len=plans[i]["frames"] / FPS + .3)   # 旁白不餵給模型，免得畫面上的人跟著張嘴
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-ar", "48000", "-ac", "2", str(wav)], check=True)
        return {"id": i, "png": png.read_bytes(), "wav": wav.read_bytes(), "frames": plans[i]["frames"], "prompt": prompts[i], "seed": seed.get(i, int(os.environ.get("RF_LTX_SEED") or 7))}

    def face(s):   # 定妝照：抓「中途換了一張臉、換了衣服」
        out = [{"type": "text", "text": "Casting photos follow. In EVERY frame where a named character's face can be seen it must be this same person, with this haircut and these clothes (check collar, shirt and tie too). A different-looking face or different clothes in any frame = reject."}]
        for c in s.get("characters", []):
            if st.has(f"cast-{c}.png"): out += [{"type": "text", "text": f"{nm(c)}:"}, h.img_block(st.get(f"cast-{c}.png"), 512)]
        return out if len(out) > 1 else []

    best, wait = {}, list(todo)
    for rnd in range(2):
        res, usd = generate([job(s) for s in wait], cap - spent, h.log); spent += usd; ledger.add("顯卡", usd); ledger.save(); again = []
        for s in wait:
            i = s["id"]
            if i not in res:
                if i not in best: again.append(s)
                continue
            f = st.dir / f"ltx-{i}-r{rnd}.mp4"; f.write_bytes(res[i]); j = st.dir / f"ltx-{i}-q.jpg"; _sheet(f, j)
            q = None
            for _ in range(3):   # 驗收一定要有結論，讀不懂就再問
                try:
                    q = h._extract_json(h.claude_lite([{"type": "text", "text": QC_TASK % (s["motion"], json.dumps([x["ln"]["text"] for x in talk(s)], ensure_ascii=False) or "none") + "\nInside the JSON strings use no double quotes."}, h.img_block(j, 1500)] + face(s), max_tokens=1500)); q["ok"]; break
                except Exception as x: h.log(f"   驗收 {i} 讀不懂（{type(x).__name__}），再問一次"); q = None
            q = q or {"ok": False, "why": "驗收三次都沒有結論", "fix": ""}
            h.log(f"   驗收 {i}：{'通過' if q['ok'] else '不通過'}｜{q.get('why', '')}")
            rep.setdefault(i, []).append(("✓ " if q["ok"] else "✗ ") + str(q.get("why", "")))
            if q["ok"] or i not in best: best[i] = f
            if not q["ok"]:   # 修正句若提到字幕就拿掉：提到反而會誘發字幕
                fix = re.sub(r"[^.]*\b(subtitle|caption|text|lettering|word)\w*\b[^.]*\.?", "", str(q.get("fix", "")), flags=re.I).strip()
                prompts[i] += " " + fix; seed[i] = 131 + rnd; again.append(s)
        wait = again
        if not wait: break
    for s in todo:
        if s["id"] not in best: continue
        for suf in ("", "-ls") if talk(s) else ("",):
            o = st.dir / f"ep{ep:02d}-{s['id']}{suf}.mp4"; o.write_bytes(best[s["id"]].read_bytes()); st.put(o)
    pj = st.dir / f"ep{ep:02d}-ltx-prompts.json"
    if st.has(pj.name): prompts = {**json.loads(st.get(pj.name).read_text()), **prompts}
    pj.write_text(json.dumps(prompts, ensure_ascii=False, indent=1)); st.put(pj)
    miss = [s["id"] for s in todo if s["id"] not in best]
    h.log(f"▶ LTX 完成 {len(best)}／{len(todo)} 鏡，顯卡約 {spent:.2f} 美元")
    if miss: raise RuntimeError(f"LTX 還缺 {'、'.join(miss)}（已花約 {spent:.2f} 美元），重跑會接著做")
    return {"qc": rep, "usd": round(spent, 2)}
