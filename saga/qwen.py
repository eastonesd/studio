"""Qwen 開源模型做首幀圖、定妝照與配音，跑在 Modal 雲端顯卡（取代 Gemini）。三個模型都是 Apache 2.0，可商用；
Qwen-Image-2.1 較新但只准研究用，不可換上。
    python -m saga.qwen trial --slug s6 --ep 1 [--parts voice,frames,cast]   # 另存 qwen- 開頭，不動原素材
圖：同一鏡最多兩輪，Claude 驗收。聲音：每句唸多個版本，選「字唸對、長度正常、最像該角色」的一個。"""
from __future__ import annotations
import argparse, base64, builtins, io, json, math, os, re, subprocess, sys, time
from pathlib import Path

EDIT, EDIT_LORA = "Qwen/Qwen-Image-Edit-2511", ("lightx2v/Qwen-Image-Edit-2511-Lightning", "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors")
T2I, T2I_LORA = "Qwen/Qwen-Image-2512", ("lightx2v/Qwen-Image-2512-Lightning", "Qwen-Image-2512-Lightning-4steps-V1.0-bf16.safetensors")
DESIGN, BASE, ASR = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "openai/whisper-large-v3-turbo"
A100, A10 = 0.000747 + 0.00012, 0.000306 + 0.00008   # 每秒美元（顯卡＋CPU／記憶體概估）
COST = {"usd": 0.0}


def _app(kind: str):
    import modal
    vol = modal.Volume.from_name("qwen-weights", create_if_missing=True)
    base = modal.Image.debian_slim(python_version="3.12").apt_install("ffmpeg", "sox", "libsndfile1").env({"HF_HOME": "/w/hf"})
    if kind == "img":
        img = base.pip_install("torch==2.8.0", "torchvision==0.23.0", "diffusers==0.36.0", "transformers==4.57.3", "accelerate==1.12.0", "peft==0.18.0", "pillow", "huggingface_hub")
    else:
        img = base.pip_install("torch==2.8.0", "torchaudio==2.8.0", "qwen-tts==0.1.1", "pypinyin", "opencc-python-reimplemented", "huggingface_hub")
    return modal, vol, modal.App("saga-qwen-" + kind, image=img)


def _fetch(modal, app, vol):
    @app.function(volumes={"/w": vol}, timeout=3600, cpu=4, serialized=True)
    def fetch(repos):
        from huggingface_hub import snapshot_download, hf_hub_download
        for r in repos: hf_hub_download(*r) if isinstance(r, (list, tuple)) else snapshot_download(r, max_workers=8, ignore_patterns=["*.bin", "*.pt", "*.msgpack", "*fp32*"])
        vol.commit()
    return fetch


class Painter:
    """with Painter(log) as p: p([{id,prompt,refs:[bytes],w,h,seed}]) → {id: png}；模型只載入一次"""
    def __init__(self, log=print, t2i=False): self.log, self.t2i = log, t2i

    def __enter__(self):
        modal, vol, self.app = _app("img"); fetch = _fetch(modal, self.app, vol)
        repo, lora = (T2I, T2I_LORA) if self.t2i else (EDIT, EDIT_LORA); t2i = self.t2i

        @self.app.function(gpu="A100-80GB", volumes={"/w": vol}, timeout=1500, max_containers=1, retries=0, memory=65536, scaledown_window=90, serialized=True)
        def paint(jobs):
            import builtins, io, math, time, torch
            from PIL import Image
            t0 = time.time(); p = getattr(builtins, "_qp", None)
            if p is None:
                from diffusers import FlowMatchEulerDiscreteScheduler, QwenImageEditPlusPipeline, QwenImagePipeline
                s = FlowMatchEulerDiscreteScheduler.from_config({"base_image_seq_len": 256, "base_shift": math.log(3), "invert_sigmas": False, "max_image_seq_len": 8192, "max_shift": math.log(3),
                    "num_train_timesteps": 1000, "shift": 1.0, "shift_terminal": None, "stochastic_sampling": False, "time_shift_type": "exponential", "use_beta_sigmas": False,
                    "use_dynamic_shifting": True, "use_exponential_sigmas": False, "use_karras_sigmas": False})
                p = (QwenImagePipeline if t2i else QwenImageEditPlusPipeline).from_pretrained(repo, scheduler=s, torch_dtype=torch.bfloat16)
                p.load_lora_weights(lora[0], weight_name=lora[1]); p.fuse_lora(); p.unload_lora_weights(); p.to("cuda"); p.set_progress_bar_config(disable=True); builtins._qp = p
            load, out = time.time() - t0, {}
            for j in jobs:
                kw = {} if t2i else {"image": [Image.open(io.BytesIO(b)).convert("RGB") for b in j["refs"]]}
                im = p(prompt=j["prompt"], negative_prompt=" ", true_cfg_scale=1.0, num_inference_steps=4, width=j["w"], height=j["h"],
                       generator=torch.Generator("cuda").manual_seed(j["seed"]), **kw).images[0]
                b = io.BytesIO(); im.save(b, "PNG"); out[j["id"]] = b.getvalue()
            return out, load, time.time() - t0
        self.paint = paint; self.run = self.app.run(); self.run.__enter__()
        try: t = time.time(); fetch.remote([repo, list(lora)]); self.log(f"   圖像模型就緒（{time.time() - t:.0f} 秒）")
        except BaseException: self.run.__exit__(*sys.exc_info()); raise
        return self

    def __call__(self, jobs):
        out, load, secs = self.paint.remote(jobs); usd = (secs + 15) * A100; COST["usd"] += usd
        self.log(f"   畫 {len(jobs)} 張：載入 {load:.0f} 秒、作畫 {secs - load:.0f} 秒，約 {usd:.2f} 美元"); return out

    def __exit__(self, *a): COST["usd"] += 90 * A100; return self.run.__exit__(*a)   # 收工前待命時間也算錢


def speak(lines: list[dict], anchors: dict, log=print, n=6):
    """lines：[{id,text,who,style}]；anchors：{角色: {desc, wav 或 None}}。
    回傳 {id: {design: wav, clone: wav, …分數}}, {角色: 定聲 wav}"""
    modal, vol, app = _app("tts"); fetch = _fetch(modal, app, vol); models = (DESIGN, BASE, ASR)

    @app.function(gpu="A10G", volumes={"/w": vol}, timeout=2400, retries=0, memory=24576, scaledown_window=5, serialized=True)
    def run(lines, anchors):
        import difflib, io, re, time, numpy as np, soundfile as sf, torch
        from opencc import OpenCC
        from pypinyin import lazy_pinyin
        from qwen_tts import Qwen3TTSModel
        from transformers import pipeline
        t0 = time.time(); cc = OpenCC("t2s"); kw = dict(device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"); torch.manual_seed(7)
        load = lambda m: Qwen3TTSModel.from_pretrained(m, **kw)
        wav = lambda x, sr: (lambda b: (sf.write(b, x, sr, format="WAV", subtype="PCM_16"), b.getvalue())[1])(io.BytesIO())
        py = lambda s: lazy_pinyin(re.sub(r"[^\u4e00-\u9fff]", "", cc.convert(s)))
        base = load(BASE); asr = pipeline("automatic-speech-recognition", ASR, torch_dtype=torch.float16, device="cuda:0")
        def emb(x, sr):
            e = base.create_voice_clone_prompt(ref_audio=(x, sr), x_vector_only_mode=True)[0].ref_spk_embedding.float().flatten(); return e / e.norm()
        def right(x, sr, text):
            import librosa
            got = asr({"raw": librosa.resample(np.asarray(x, dtype=np.float32), orig_sr=sr, target_sr=16000), "sampling_rate": 16000}, generate_kwargs={"language": "chinese", "task": "transcribe"})["text"]
            return difflib.SequenceMatcher(None, py(text), py(got)).ratio(), got
        def best(cands, sr, text, ref):
            chars = len(re.sub(r"[^\w]", "", text)); rows = []
            for x in cands:
                r, got = right(x, sr, text); d = len(x) / sr; sim = float(emb(x, sr) @ ref) if ref is not None else 0.0
                long = max(0.0, d - (chars / 2.2 + 1.5)); rows.append((2.0 * min(r, .95) + sim - .5 * long, x, r, sim, d, got))
            return max(rows, key=lambda z: z[0])
        des = load(DESIGN); A = "你听好了，这件事情我只说一次。今天的账，我们慢慢算，谁都跑不掉。"; ref, aw = {}, {}
        for c, a in anchors.items():
            if a.get("wav"): x, sr = sf.read(io.BytesIO(a["wav"]), dtype="float32")
            else:
                xs, sr = des.generate_voice_design(text=[A] * 4, language=["Chinese"] * 4, instruct=[a["desc"] + "语气自然平稳，像真人演员在对戏。"] * 4); x = best(xs, sr, A, None)[1]
            ref[c] = emb(x, sr); aw[c] = wav(x, sr)
            anchors[c]["prompt"] = base.create_voice_clone_prompt(ref_audio=(np.asarray(x), sr), ref_text=A)
        out = {}
        for l in lines:
            t = cc.convert(l["text"]); a = anchors[l["who"]]; o = {}
            xs, sr = des.generate_voice_design(text=[t] * n, language=["Chinese"] * n, instruct=[a["desc"] + "这一句的演法：" + cc.convert(l["style"]) + "。情绪要演足，像电视剧演员。"] * n)
            ys, sr2 = base.generate_voice_clone(text=[t] * 3, language=["Chinese"] * 3, voice_clone_prompt=a["prompt"])
            for k, zs, s in (("design", xs, sr), ("clone", ys, sr2)):
                _, x, r, sim, d, got = best(zs, s, t, ref[l["who"]]); o[k] = wav(x, s); o[k + "_q"] = dict(right=round(r, 2), sim=round(sim, 2), secs=round(d, 2), heard=got)
            out[l["id"]] = o
        return out, aw, time.time() - t0

    with app.run():
        t = time.time(); fetch.remote(list(models)); log(f"   配音模型就緒（{time.time() - t:.0f} 秒）")
        out, aw, secs = run.remote(lines, anchors)
    usd = (secs + 60) * A10; COST["usd"] += usd; log(f"   {len(lines)} 句完成，顯卡 {secs:.0f} 秒，約 {usd:.2f} 美元"); return out, aw


def frames(shots, prompts: dict, refs: dict, check, painter, log=print, rounds=2):
    """refs：{鏡: [Path]}；check(鏡, png bytes) → (過, 原因)。回傳 {鏡: png}, 報告"""
    best, rep, wait, prompts = {}, {}, [s["id"] for s in shots], dict(prompts)
    for k in range(rounds):
        got = painter([{"id": i, "prompt": prompts[i], "refs": [p.read_bytes() for p in refs[i]], "w": 928, "h": 1664, "seed": 7 + 100 * k} for i in wait]); again = []
        for i in wait:
            ok, why = check(i, got[i]); rep.setdefault(i, []).append(("✓ " if ok else "✗ ") + why); log(f"   驗收 {i}：{'通過' if ok else '不通過'}｜{why}")
            if ok or i not in best: best[i] = got[i]
            if not ok: prompts[i] += f"\nThe previous attempt was rejected: {why} Fix that."; again.append(i)
        wait = again
        if not wait: break
    return best, rep


def voice_desc(cid: str, c: dict) -> str:
    if cid == "narrator": return "成年男性旁白，声音低沉、冷、有磁性，台湾国语口音，不卷舌。"
    age = str(c.get("voice_age", "20s")).replace("s", "多岁"); sex = "女性" if str(c.get("voice_gender", "")).startswith("f") else "男性"
    return f"{age}的年轻{sex}，声音{c.get('voice_quality', '自然')}，台湾国语口音，不卷舌、不带北京腔。"


def trial(slug: str, ep: int, parts: set):
    os.environ["RF_LANG"] = "zh"
    from . import realfilm as h
    from .paths import read_json
    h.LANG = "zh"; st = h.Store(slug); script = h.stage_script(st, slug, ep, 60, False); bible = read_json(h.ROOT / "series" / slug / "bible.json"); chars = {c["id"]: c for c in bible["characters"]}
    P = f"qwen-ep{ep:02d}-"; rep = {}
    def save(name, b): p = st.dir / name; p.write_bytes(b); st.put(p); return p
    if "voice" in parts:
        h.log("▶ Qwen 配音"); lines = [{"id": f"{s['id']}-l{i + 1}", "text": l["text"], "who": l["speaker"], "style": l.get("delivery", "")} for s in script["shots"] for i, l in enumerate(s.get("lines", []))]
        out, aw = speak(lines, {c: {"desc": voice_desc(c, script["characters"].get(c, {}))} for c in {l["who"] for l in lines}}, h.log)
        for c, b in aw.items(): save(f"qwen-voice-{c}.wav", b)
        for i, o in out.items():
            for k in ("design", "clone"): save(f"{P}{i}-{k}.wav", o[k]); h.log(f"   {i} {k}：{json.dumps(o[k + '_q'], ensure_ascii=False)}")
        rep["voice"] = {i: {k: v for k, v in o.items() if k.endswith("_q")} for i, o in out.items()}
    if "frames" in parts:
        h.log("▶ Qwen 首幀"); cast = {c: st.get(f"cast-{c}.png") for s in script["shots"] for c in s.get("characters", []) if st.has(f"cast-{c}.png")}
        pr, refs = {}, {}
        for s in script["shots"]:
            pr[s["id"]], who = h.frame_prompt(slug, script, s, cast); pr[s["id"]] = pr[s["id"]].replace("reference image", "Picture"); refs[s["id"]] = [cast[c] for c in who]
        by = {s["id"]: s for s in script["shots"]}
        def check(i, b):
            p = st.dir / f"{P}{i}.png"; p.write_bytes(b); s = by[i]
            return h.qc(p, [(script["characters"].get(c, {}).get("en_name", c), cast[c]) for c in s["characters"] if c in cast], s["frame"])
        with Painter(h.log) as paint: best, rep["frames"] = frames(script["shots"], pr, refs, check, paint, h.log)
        for i, b in best.items(): save(f"{P}{i}.png", b)
    if "cast" in parts:   # 之後要登場的新角色，試做定妝照
        h.log("▶ Qwen 定妝照"); new = [c for c in chars if not st.has(f"cast-{c}.png")][:2]
        with Painter(h.log, t2i=True) as paint:
            got = paint([{"id": c, "prompt": h.cast_prompt(chars[c]), "refs": [], "w": 1104, "h": 1472, "seed": 7} for c in new])
        for c, b in got.items(): p = save(f"qwen-cast-{c}.png", b); h.log(f"   {c}：{h.qc(p, [], 'Casting photo. Must match: ' + chars[c]['appearance'] + '. Exactly one photoreal person.')}")
    rep["usd"] = round(COST["usd"], 2); save(f"{P}report.json", json.dumps(rep, ensure_ascii=False, indent=1).encode()); h.log(f"▶ Qwen 試作完成，顯卡約 {COST['usd']:.2f} 美元")


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("mode"); a.add_argument("--slug", default="s6"); a.add_argument("--ep", type=int, default=1); a.add_argument("--parts", default="voice,frames,cast"); x = a.parse_args()
    trial(x.slug, x.ep, set(x.parts.split(",")))
