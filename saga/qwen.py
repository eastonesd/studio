"""Qwen 開源模型做首幀圖、定妝照與配音，跑在 Modal 雲端顯卡。三個模型都是 Apache 2.0，可商用；
Qwen-Image-2.1 較新但只准研究用，不可換上。
    python -m saga.qwen trial --slug s6 --ep 1 [--parts voice,frames,cast]   # 另存 qwen- 開頭，不動原素材
已接進產線：配音（10 國語言，ops 設 "voice":"qwen"）、定妝照（"cast":"qwen"）。
每鏡首幀 115/12/28 試作不合格（動作、道具數量、台幣樣式常畫錯，24 步版每張又比 Gemini 貴），仍用 Gemini，程式留著等新模型。
聲音：每句唸多個版本，選「字唸對、長度正常、最像該角色」的一個。"""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time

EDIT, EDIT_LORA = "Qwen/Qwen-Image-Edit-2511", ("lightx2v/Qwen-Image-Edit-2511-Lightning", "Qwen-Image-Edit-2511-Lightning-8steps-V1.0-bf16.safetensors")
T2I, T2I_LORA = "Qwen/Qwen-Image-2512", ("lightx2v/Qwen-Image-2512-Lightning", "Qwen-Image-2512-Lightning-4steps-V1.0-bf16.safetensors")
DESIGN, BASE, ASR = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "openai/whisper-large-v3-turbo"
A100, A10 = 0.000747 + 0.00012, 0.000306 + 0.00008   # 每秒美元（顯卡＋CPU／記憶體概估）
COST = {"usd": 0.0}
# 配音支援的 10 種語言：代碼 → (Qwen 名稱, 驗收用聽寫模型的名稱, 中文名)
LANGS = {"zh": ("Chinese", "chinese", "國語"), "en": ("English", "english", "英語"), "ja": ("Japanese", "japanese", "日語"), "ko": ("Korean", "korean", "韓語"), "de": ("German", "german", "德語"),
         "fr": ("French", "french", "法語"), "ru": ("Russian", "russian", "俄語"), "pt": ("Portuguese", "portuguese", "葡萄牙語"), "es": ("Spanish", "spanish", "西班牙語"), "it": ("Italian", "italian", "義大利語")}
NEG = "anime, cartoon, illustration, painting, 3d render, plastic skin, oversharpened, oversaturated, extra monitors, text, watermark, deformed hands"
SLIM = """Rewrite each shot for Qwen-Image-Edit, which builds a NEW photo from reference photos of the actors. It follows short, concrete prompts and ignores long ones; whatever is described at length fills the frame.
For each shot write 50-90 words of English:
1. Framing first and unmistakable, with where the frame cuts the body: "Extreme close-up, the face fills the frame, cut at the collarbone" / "Straight top-down shot from the ceiling" / "Two-shot from the waist up".
2. Who is where, by "the man in Picture 1" etc. in the order of the refs list. Say the face, hair and clothes stay the same as in the picture.
3. The body action, each hand, the prop (exact count and colour), facial expression, where the eyes look.
4. One short clause on place and light: only what is visible in this framing. In close-ups the background is "blurred". Never list monitors, charts or clutter unless they are the subject.
End with: "Realistic photo from a live-action TV drama, 35mm film look, natural skin, muted colours." No other style words. Never ask for text.
Shots: %s
Return JSON {"<id>": "<prompt>"}"""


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
    def __init__(self, log=print, t2i=False, full=False): self.log, self.t2i, self.full = log, t2i, full   # full：不用加速，24 步

    def __enter__(self):
        modal, vol, self.app = _app("img"); fetch = _fetch(modal, self.app, vol)
        repo, lora = (T2I, T2I_LORA) if self.t2i else (EDIT, EDIT_LORA); t2i, full = self.t2i, self.full; neg = NEG if full else " "

        @self.app.function(gpu="A100-80GB", volumes={"/w": vol}, timeout=1500, max_containers=1, retries=0, memory=65536, scaledown_window=90, serialized=True)
        def paint(jobs):
            import builtins, io, math, time, torch
            from PIL import Image
            t0 = time.time(); p = getattr(builtins, "_qp", None)
            if p is None:
                from diffusers import FlowMatchEulerDiscreteScheduler, QwenImageEditPlusPipeline, QwenImagePipeline
                C = QwenImagePipeline if t2i else QwenImageEditPlusPipeline
                if full: p = C.from_pretrained(repo, torch_dtype=torch.bfloat16)
                else:
                    s = FlowMatchEulerDiscreteScheduler.from_config({"base_image_seq_len": 256, "base_shift": math.log(3), "invert_sigmas": False, "max_image_seq_len": 8192, "max_shift": math.log(3),
                        "num_train_timesteps": 1000, "shift": 1.0, "shift_terminal": None, "stochastic_sampling": False, "time_shift_type": "exponential", "use_beta_sigmas": False,
                        "use_dynamic_shifting": True, "use_exponential_sigmas": False, "use_karras_sigmas": False})
                    p = C.from_pretrained(repo, scheduler=s, torch_dtype=torch.bfloat16); p.load_lora_weights(lora[0], weight_name=lora[1]); p.fuse_lora(); p.unload_lora_weights()
                p.to("cuda"); p.set_progress_bar_config(disable=True); builtins._qp = p
            load, out = time.time() - t0, {}
            for j in jobs:
                kw = {} if t2i else {"image": [Image.open(io.BytesIO(b)).convert("RGB") for b in j["refs"]]}
                im = p(prompt=j["prompt"], negative_prompt=neg, true_cfg_scale=4.0 if full else 1.0, num_inference_steps=24 if full else (4 if t2i else 8), width=j["w"], height=j["h"],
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
    """lines：[{id,text,who,style,lang}]，lang 見 LANGS，預設 zh；anchors：{角色: {desc, wav 或 None}}。
    回傳 {id: {design: wav, clone: wav, …分數}}, {角色: 定聲 wav}"""
    modal, vol, app = _app("tts"); fetch = _fetch(modal, app, vol); models = (DESIGN, BASE, ASR); langs = LANGS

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
        def right(x, sr, text, lg="zh"):
            import librosa
            got = asr({"raw": librosa.resample(np.asarray(x, dtype=np.float32), orig_sr=sr, target_sr=16000), "sampling_rate": 16000}, generate_kwargs={"language": langs[lg][1], "task": "transcribe"})["text"]
            f = py if lg == "zh" else (lambda z: re.sub(r"[\W_]", "", z.lower()))
            return difflib.SequenceMatcher(None, f(text), f(got)).ratio(), got
        def pitch(x, sr):
            import librosa
            f, v, _ = librosa.pyin(np.asarray(x, dtype=np.float32), fmin=65, fmax=500, sr=sr, frame_length=2048); f = f[v & ~np.isnan(f)]; return float(np.median(f)) if len(f) else 0.0
        def best(cands, sr, text, ref, hi=1e9, lg="zh"):
            chars = len(re.sub(r"[^\w]", "", text)) / (1 if lg in ("zh", "ja", "ko") else 3); rows = []
            for x in cands:
                r, got = right(x, sr, text, lg); d = len(x) / sr; sim = float(emb(x, sr) @ ref) if ref is not None else 0.0
                long = max(0.0, d - (chars / 2.2 + 1.5)); f = pitch(x, sr); rows.append((2.0 * min(r, .95) + sim - .5 * long - max(0.0, f / hi - 1) * 3, x, r, f, d, got))
            return max(rows, key=lambda z: z[0])
        des = load(DESIGN); A = "你听好了，这件事情我只说一次。今天的账，我们慢慢算，谁都跑不掉。"; ref, aw = {}, {}
        for c, a in anchors.items():
            if a.get("wav"): x, sr = sf.read(io.BytesIO(a["wav"]), dtype="float32")
            else:
                xs, sr = des.generate_voice_design(text=[A] * 4, language=["Chinese"] * 4, instruct=[a["desc"] + "语气自然平稳，像真人演员在对戏。"] * 4); x = best(xs, sr, A, None, a.get("hi", 1e9) * .7)[1]
            ref[c] = emb(x, sr); aw[c] = wav(x, sr)
            anchors[c]["prompt"] = base.create_voice_clone_prompt(ref_audio=(np.asarray(x), sr), ref_text=A)
        out = {}
        for l in lines:
            lg = l.get("lang", "zh"); L = langs[lg][0]; t = cc.convert(l["text"]) if lg == "zh" else l["text"]; a = anchors[l["who"]]; o = {}
            xs, sr = des.generate_voice_design(text=[t] * n, language=[L] * n, instruct=[(a["desc"] if lg == "zh" else a["desc"].replace("台湾国语口音，不卷舌、不带北京腔。", "母语者的自然口音。")) + "这一句的演法：" + cc.convert(l["style"]) + "。情绪要演足，像电视剧演员。"] * n)
            ys, sr2 = base.generate_voice_clone(text=[t] * 3, language=[L] * 3, voice_clone_prompt=a["prompt"])
            for k, zs, s in (("design", xs, sr), ("clone", ys, sr2)):
                _, x, r, f, d, got = best(zs, s, t, ref[l["who"]], a.get("hi", 1e9), lg); o[k] = wav(x, s); o[k + "_q"] = dict(right=round(r, 2), hz=round(f), secs=round(d, 2), heard=got)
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


def slim(h, script, cast) -> dict:
    info = [{"id": s["id"], "refs": [script["characters"].get(c, {}).get("en_name", c) for c in s.get("characters", []) if c in cast], "time": s.get("time"), "shot": s["frame"]} for s in script["shots"]]
    return h._extract_json(h.claude(SLIM % json.dumps(info, ensure_ascii=False), "Return JSON only."))


def voice_desc(cid: str, c: dict) -> str:
    if cid == "narrator": return "成年男性旁白，声音低沉、冷、有磁性，台湾国语口音，不卷舌。"
    age = str(c.get("voice_age", "20s")).replace("s", "多岁"); sex = "女性" if str(c.get("voice_gender", "")).startswith("f") else "男性"
    return f"{age}的年轻{sex}，声音{c.get('voice_quality', '自然')}，台湾国语口音，不卷舌、不带北京腔。" + ("嗓音是成年男声的中低音，激动时变大声、变粗，但不变尖。" if sex == "男性" else "")


def anchor(st, cid: str, c: dict) -> dict:
    p = st.get(f"qwen-voice-{cid}.wav") if st.has(f"qwen-voice-{cid}.wav") else None   # 定聲檔：同一角色整季用同一把聲音
    return {"desc": voice_desc(cid, c), "hi": 1e9 if str(c.get("voice_gender", "")).startswith("f") else 230, "wav": p.read_bytes() if p else None}


def stage_voice(st, ep: int, script: dict, redo: set, h) -> dict:
    """取代 Gemini 配音。RF_QWEN_VOICE：design＝情緒足（預設）；clone＝音色最一致"""
    todo = []
    for s in script["shots"]:
        for i, l in enumerate(s.get("lines", [])):
            name = f"ep{ep:02d}-{s['id']}-l{i + 1}.wav"
            if s["id"] in redo or "voices" in redo: st.drop(name)
            if not st.has(name): todo.append({"id": name, "text": l["text"], "who": l["speaker"], "style": l.get("delivery", ""), "lang": h.LANG})
    if not todo: return {"engine": "qwen"}
    who = {l["who"] for l in todo}; h.log(f"▶ Qwen 配音 {len(todo)} 句（{LANGS[h.LANG][2]}）"); kind = os.environ.get("RF_QWEN_VOICE") or "design"
    out, aw = speak(todo, {c: anchor(st, c, script.get("characters", {}).get(c, {})) for c in who}, h.log)
    for c, b in aw.items():
        if not st.has(f"qwen-voice-{c}.wav"): p = st.dir / f"qwen-voice-{c}.wav"; p.write_bytes(b); st.put(p)
    for n, o in out.items():
        k = kind if o[kind + "_q"]["right"] >= .8 else max(("design", "clone"), key=lambda z: o[z + "_q"]["right"])
        raw, p = st.dir / ("raw-" + n), st.dir / n; raw.write_bytes(o[k]); h.clean_voice(raw, p); level(p); st.put(p); h.log(f"   {n}：{json.dumps(o[k + '_q'], ensure_ascii=False)}")
    return {"engine": "qwen", "kind": kind, "usd": round(COST["usd"], 2)}


def level(p):   # 每句音量拉齊
    t = p.with_suffix(".lv.wav"); subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(p), "-af", "loudnorm=I=-18:TP=-2:LRA=11", "-ar", "24000", str(t)], check=True); t.replace(p)


def portraits(jobs: list[dict], check, log=print) -> dict:
    """定妝照：[{id,prompt}]，每人一次畫 3 個版本，取第一個過關的。check(id, bytes) → (過, 原因)"""
    with Painter(log, t2i=True) as paint: got = paint([{"id": f"{j['id']}#{k}", "prompt": j["prompt"], "refs": [], "w": 1104, "h": 1472, "seed": 7 + 50 * k} for j in jobs for k in range(3)])
    out = {}
    for j in jobs:
        for k in range(3):
            b = got[f"{j['id']}#{k}"]; ok, why = check(j["id"], b); log(f"   定妝照 {j['id']} 第 {k + 1} 版：{'通過' if ok else '不通過'}｜{why}"); out.setdefault(j["id"], b)
            if ok: out[j["id"]] = b; break
    return out


def trial(slug: str, ep: int, parts: set, only=()):
    os.environ["RF_LANG"] = "zh"
    from . import realfilm as h
    from .paths import read_json
    h.LANG = "zh"; st = h.Store(slug); script = h.stage_script(st, slug, ep, 60, False); bible = read_json(h.ROOT / "series" / slug / "bible.json"); chars = {c["id"]: c for c in bible["characters"]}
    P = f"qwen-ep{ep:02d}-"; rep = {}
    def save(name, b): p = st.dir / name; p.write_bytes(b); st.put(p); return p
    if "voice" in parts:
        h.log("▶ Qwen 配音"); lines = [{"id": f"{s['id']}-l{i + 1}", "text": l["text"], "who": l["speaker"], "style": l.get("delivery", "")} for s in script["shots"] for i, l in enumerate(s.get("lines", []))]
        out, aw = speak(lines, {c: {"desc": voice_desc(c, script["characters"].get(c, {})), "hi": 1e9 if str(script["characters"].get(c, {}).get("voice_gender", "")).startswith("f") else 230} for c in {l["who"] for l in lines}}, h.log)
        for c, b in aw.items(): save(f"qwen-voice-{c}.wav", b)
        for i, o in out.items():
            for k in ("design", "clone"): save(f"{P}{i}-{k}.wav", o[k]); h.log(f"   {i} {k}：{json.dumps(o[k + '_q'], ensure_ascii=False)}")
        rep["voice"] = {i: {k: v for k, v in o.items() if k.endswith("_q")} for i, o in out.items()}
    if "langs" in parts:   # 同一句台詞、同一把聲音，十種語言各唸一次
        h.log("▶ 十國語言試唸"); src = "放下！那是我最後的飯錢！"
        tr = h._extract_json(h.claude(f"Translate this furious, desperate drama line for a dub, natural spoken register, same length: {src}\nReturn JSON only, keys: {', '.join(k for k in LANGS if k != 'zh')}", max_tokens=1500)); tr["zh"] = src
        out, _ = speak([{"id": k, "text": t, "who": "lu_yu", "style": "暴怒大吼、急得破音", "lang": k} for k, t in tr.items()], {"lu_yu": anchor(st, "lu_yu", script["characters"]["lu_yu"])}, h.log)
        for k, o in out.items():
            for m in ("design", "clone"): p = save(f"qwen-lang-{k}-{m}.wav", o[m]); h.log(f"   {LANGS[k][2]} {m}：{tr[k]}｜{json.dumps(o[m + '_q'], ensure_ascii=False)}")
        save("qwen-lang.json", json.dumps(tr, ensure_ascii=False).encode())
    if "frames" in parts:
        h.log("▶ Qwen 首幀"); cast = {c: st.get(f"cast-{c}.png") for s in script["shots"] for c in s.get("characters", []) if st.has(f"cast-{c}.png")}
        shots = [s for s in script["shots"] if not only or s["id"] in only]; pr = slim(h, {**script, "shots": shots}, cast)
        refs = {s["id"]: [cast[c] for c in s.get("characters", []) if c in cast] for s in shots}; by = {s["id"]: s for s in shots}
        save(f"{P}prompts.json", json.dumps(pr, ensure_ascii=False, indent=1).encode())
        for mode in ("fast", "full"):
            h.log(f"— {mode}")
            def check(i, b):
                p = st.dir / f"{P}{i}-{mode}.png"; p.write_bytes(b); s = by[i]
                return h.qc(p, [(script["characters"].get(c, {}).get("en_name", c), cast[c]) for c in s["characters"] if c in cast], s["frame"])
            with Painter(h.log, full=mode == "full") as paint: best, rep[mode] = frames(shots, pr, refs, check, paint, h.log, rounds=1)
            for i, b in best.items(): save(f"{P}{i}-{mode}.png", b)
    if "cast" in parts:   # 之後要登場的新角色，試做定妝照
        h.log("▶ Qwen 定妝照"); new = [c for c in chars if not st.has(f"cast-{c}.png")][:2]
        with Painter(h.log, t2i=True) as paint:
            got = paint([{"id": c, "prompt": h.cast_prompt(chars[c]), "refs": [], "w": 1104, "h": 1472, "seed": 7} for c in new])
        for c, b in got.items(): p = save(f"qwen-cast-{c}.png", b); h.log(f"   {c}：{h.qc(p, [], 'Casting photo. Must match: ' + chars[c]['appearance'] + '. Exactly one photoreal person.')}")
    rep["usd"] = round(COST["usd"], 2); save(f"{P}report.json", json.dumps(rep, ensure_ascii=False, indent=1).encode()); h.log(f"▶ Qwen 試作完成，顯卡約 {COST['usd']:.2f} 美元")


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("mode"); a.add_argument("--slug", default="s6"); a.add_argument("--ep", type=int, default=1); a.add_argument("--parts", default="voice,frames,cast"); a.add_argument("--only", default=""); x = a.parse_args()
    trial(x.slug, x.ep, set(x.parts.split(",")), {i for i in x.only.split(",") if i})
