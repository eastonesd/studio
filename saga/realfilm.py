"""仿真人英語版產線（DramaBox 路線）

Claude 寫英文分鏡 → Nano Banana 定妝照與每鏡首幀（Claude 看圖驗收，不合格重生）
→ 可靈 3.0 圖生影片 → Gemini 英語配音 → FFmpeg 合成直式 1080×1920 成片。

每個階段的產物都放在 GitHub Release「rf-<slug>」，重跑時已完成的項目自動略過。
    python -m saga.realfilm all --slug s1 --ep 1
    python -m saga.realfilm frames --slug s1 --ep 1 --redo s03,s07
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

import requests

from . import ledger
from .llm import _extract_json
from .paths import read_json

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "build" / "rf"
LANG = os.environ.get("RF_LANG", "en")  # en＝英語版（DramaBox）；zh＝台灣國語版
CLAUDE_MODEL = os.environ.get("RF_CLAUDE_MODEL", "claude-opus-5-5")
IMAGE_MODEL = os.environ.get("RF_IMAGE_MODEL", "gemini-nano-banana-3")
TTS_MODEL = os.environ.get("RF_TTS_MODEL", "gemini-3.8-flash-tts")
ENGINE = os.environ.get("RF_ENGINE") or "ltx"  # kling＝可靈（付費）；ltx＝LTX-2.5 開源模型，跑 Modal 顯卡
KLING_BASE = "https://api-singapore.klingai.com"
KLING_RES = os.environ.get("RF_KLING_RES", "720p")
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
W, H, FPS = 1080, 1920, 30

STYLE = ("Photorealistic live-action vertical drama still, shot on ARRI Alexa, 35mm lens, natural skin texture, "
         "cinematic lighting, shallow depth of field, color graded like a premium streaming series. "
         "Real human actors, not CGI, not anime, not illustration. No text, no watermark, no subtitles.")

VOICES = ["Charon", "Algenib", "Orus", "Kore", "Leda", "Iapetus", "Fenrir", "Aoede", "Schedar", "Despina"]


def log(*a):
    print(*a, flush=True)


def tag(slug: str) -> str:
    return f"rf-{slug}" if LANG == "en" else f"rf-{slug}-{LANG}"


# ── Release 存取 ───────────────────────────────────────────────
class Store:
    def __init__(self, slug: str):
        self.tag = tag(slug)
        self.dir = WORK / slug
        self.dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["gh", "release", "view", self.tag], capture_output=True) .returncode == 0 or subprocess.run(
            ["gh", "release", "create", self.tag, "--title", f"颯枷寫實版 {slug}（{LANG}）", "--notes", "realfilm 產線素材與成片",
             "--prerelease"], check=True, capture_output=True)
        r = subprocess.run(["gh", "release", "view", self.tag, "--json", "assets", "-q", ".assets[].name"],
                           capture_output=True, text=True, check=True)
        self.names = set(r.stdout.split())

    def has(self, name: str) -> bool:
        return name in self.names

    def get(self, name: str) -> Path | None:
        p = self.dir / name
        if p.exists():
            return p
        if name not in self.names:
            return None
        subprocess.run(["gh", "release", "download", self.tag, "-p", name, "-D", str(self.dir), "--clobber"],
                       check=True, capture_output=True)
        return p

    def put(self, *paths: Path):
        paths = [p for p in paths if p.exists()]
        if not paths:
            return
        for i in range(0, len(paths), 20):
            subprocess.run(["gh", "release", "upload", self.tag, *map(str, paths[i:i + 20]), "--clobber"],
                           check=True, capture_output=True)
        self.names.update(p.name for p in paths)

    def drop(self, name: str):
        if name in self.names:
            subprocess.run(["gh", "release", "delete-asset", self.tag, name, "-y"], capture_output=True)
            self.names.discard(name)
        (self.dir / name).unlink(missing_ok=True)


# ── Claude ─────────────────────────────────────────────────────
LITE_MODEL = os.environ.get("RF_LITE_MODEL") or CLAUDE_MODEL   # 驗收、剪輯用的省錢款；沒設就跟編劇同一顆


def claude_lite(content, system: str = "", max_tokens: int = 16000) -> str:
    return claude(content, system, max_tokens, LITE_MODEL)


def claude(content, system: str = "", max_tokens: int = 16000, model: str = "") -> str:
    model = model or CLAUDE_MODEL
    key = os.environ["ANTHROPIC_API_KEY"].strip()
    body = {"model": model, "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": content}]}
    if system:
        body["system"] = system
    ledger.check()
    for attempt in range(4):
        r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=600,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
        if r.status_code in (429, 500, 502, 503, 529):
            time.sleep(20 * (attempt + 1))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Claude HTTP {r.status_code}: {r.text[:400]}")
        ledger.claude(model, r.json().get("usage", {}))
        if r.json().get("stop_reason") == "max_tokens":
            log(f"   ⚠️ Claude 的回覆被長度上限切斷（{max_tokens}）")
        return "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
    raise RuntimeError("Claude 連續忙線")


def img_block(path: Path, max_side: int = 1280) -> dict:
    """給 Claude 看的圖：縮成 JPEG 以免超過大小上限"""
    tmp = path.with_suffix(".qc.jpg")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(path), "-vf",
                    f"scale='min({max_side},iw)':-2", "-q:v", "3", str(tmp)], check=True)
    data = base64.b64encode(tmp.read_bytes()).decode()
    tmp.unlink(missing_ok=True)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


# ── Gemini（Nano Banana／配音）─────────────────────────────────
def gemini(model: str, body: dict) -> dict:
    key = os.environ["GEMINI_API_KEY"].strip()
    ledger.check()
    for attempt in range(9):
        r = requests.post(f"{GEMINI}/models/{model}:generateContent", json=body, timeout=300,
                          headers={"x-goog-api-key": key})
        if r.status_code in (429, 500, 503):
            why = re.sub(r"\s+", " ", r.text)[:700]
            log(f"   Gemini HTTP {r.status_code}（第 {attempt + 1} 次）：{why if attempt == 0 else why[:120]}")
            if re.search(r"PerDay", r.text):
                raise RuntimeError(f"Gemini {model} 今天的額度用完了：{why[:400]}")
            time.sleep(min(90, 15 * (attempt + 1)))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"Gemini {model} HTTP {r.status_code}: {r.text[:400]}")
        ledger.gemini(model, r.json().get("usageMetadata", {}))
        return r.json()
    raise RuntimeError(f"Gemini {model} 連續忙線")


def nano_banana(prompt: str, refs: list[Path], out: Path, aspect: str = "9:16") -> bool:
    parts = [{"text": prompt}]
    for p in refs:
        parts.append({"inlineData": {"mimeType": "image/png" if p.suffix == ".png" else "image/jpeg",
                                     "data": base64.b64encode(p.read_bytes()).decode()}})
    j = gemini(IMAGE_MODEL, {"contents": [{"parts": parts}],
                             "generationConfig": {"responseModalities": ["IMAGE"],
                                                  "imageConfig": {"aspectRatio": aspect}}})
    for c in j.get("candidates", []):
        for part in c.get("content", {}).get("parts", []):
            d = part.get("inlineData") or part.get("inline_data")
            if d and d.get("data"):
                raw = out.with_suffix(".raw")
                raw.write_bytes(base64.b64decode(d["data"]))
                subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), str(out)], check=True)
                raw.unlink()
                return True
    log("   Nano Banana 沒回圖：", json.dumps(j.get("promptFeedback") or j.get("candidates", [{}])[0].get("finishReason"))[:200])
    return False


def _tts_once(text: str, voice: str, out: Path, style: str = ""):
    """3.8 版會把 text 整段照唸：演法一定要放 speechMetadata.style，不能寫進 text"""
    j = gemini(TTS_MODEL, {
        "contents": [{"role": "user", "parts": [{"text": text, **({"speechMetadata": {"style": style}} if style else {})}]}],
        "generationConfig": {"responseModalities": ["AUDIO"],
                             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}})
    part = j["candidates"][0]["content"]["parts"][0]
    d = part.get("inlineData") or part["inline_data"]
    pcm = base64.b64decode(d["data"])
    m = re.search(r"rate=(\d+)", d.get("mimeType", ""))
    raw = out.with_suffix(".raw.wav")
    with wave.open(str(raw), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(m.group(1)) if m else 24000); w.writeframes(pcm)
    clean_voice(raw, out)
    raw.unlink(missing_ok=True)


def clean_voice(src: Path, dst: Path):
    """Gemini 配音頭尾常帶爆音／雜訊（滋滋）：以頻譜平坦度找出真正的語音段，切掉頭尾雜訊，加淡入淡出並去爆音"""
    import numpy as np
    with wave.open(str(src)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32768
    n = int(sr * 0.02)
    fr = x[:len(x) // n * n].reshape(-1, n)
    rms = np.sqrt((fr ** 2).mean(1)) + 1e-9
    spec = np.abs(np.fft.rfft(fr * np.hanning(n), axis=1)) + 1e-9
    flat = np.exp(np.log(spec).mean(1)) / spec.mean(1)
    speech = (20 * np.log10(rms) > -40) & (flat < 0.35)
    if speech.any():
        i0 = int(np.argmax(speech)); i1 = len(speech) - int(np.argmax(speech[::-1]))
        x = x[max(0, i0 * n - int(sr * 0.03)):min(len(x), i1 * n + int(sr * 0.06))].copy()
    f = int(sr * 0.012)
    if len(x) > f * 4:
        x[:f] *= np.linspace(0, 1, f); x[-f * 3:] *= np.linspace(1, 0, f * 3)
    tmp = dst.with_suffix(".c.wav")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(tmp), "-af",
                    "adeclick=w=55:o=75:t=2,lowpass=f=10000,alimiter=limit=0.89", str(dst)], check=True)
    tmp.unlink(missing_ok=True)


def spoken_secs(text: str) -> float:
    """台詞大約要唸幾秒：英文以字數、中文以字元數估"""
    if LANG == "zh":
        return len(re.sub(r"[^\w]", "", text)) / 4.2
    return len(text.split()) / 2.6


def tts(text: str, voice: str, style: str, out: Path):
    """演法放風格欄；長度明顯超過台詞就再錄一次，最後退回不給演法"""
    style = style.strip().rstrip("。.")
    limit = (len(re.sub(r"[^\w]", "", text)) / 2.4 + 1.6) if LANG == "zh" else (len(text.split()) / 1.6 + 1.5)
    for i, sty in enumerate([style, style, ""]):
        _tts_once(text, voice, out, sty)
        d = dur(out)
        if d <= limit:
            log(f"   配音 {d:.1f} 秒｜{sty or '（無演法）'}")
            return
        log(f"   配音過長（{d:.1f} 秒，上限 {limit:.1f}），重錄")
    log("   ⚠️ 三次都偏長，保留最後一版")


# ── 可靈 ───────────────────────────────────────────────────────
def kling(method: str, path: str, **kw) -> dict:
    h = {"Authorization": "Bearer " + os.environ["KLING_API_KEY"].strip(), "Content-Type": "application/json"}
    last = ""
    for attempt in range(40):
        r = requests.request(method, KLING_BASE + path, headers=h, timeout=120, **kw)
        try:
            j = r.json() if r.content else {}
        except ValueError:
            j = {}
        code = j.get("code")
        if code == 1102 or "balance" in str(j.get("message", "")).lower():
            raise RuntimeError(f"可靈點數不足（code={code} {j.get('message')}），請到可靈儲值後重跑")
        if r.status_code in (429, 500, 502, 503):
            last = f"HTTP {r.status_code} code={code} {j.get('message')}"
            log(f"   可靈忙線：{last}，{min(60, 10 * (attempt + 1))} 秒後重試")
            time.sleep(min(60, 10 * (attempt + 1)))
            continue
        if r.status_code != 200 or j.get("code") not in (0, None):
            raise RuntimeError(f"可靈 {path} HTTP {r.status_code} code={j.get('code')} {j.get('message')}")
        return j
    raise RuntimeError(f"可靈連續忙線：{last}")


# ── 1. 英文分鏡 ────────────────────────────────────────────────
SCRIPT_SYS = """You are the head writer of a hit English-language vertical short drama on DramaBox/ReelShort.
You adapt Chinese revenge dramas for a US audience while keeping the Asian cast and setting (a modern East Asian metropolis).
Write punchy, natural American English dialogue: short lines, high conflict, clear stakes, a hook in the first 3 seconds and a
cliffhanger at the end. You also act as the director: every shot is a 9:16 vertical frame of real live-action footage."""

SCRIPT_TASK = """Adapt episode {ep} into an English vertical episode of about {secs} seconds.

SERIES BIBLE (Chinese, JSON):
{bible}

EPISODE OUTLINE (Chinese):
{outline}

PREVIOUS CHINESE SHOT LIST FOR THIS EPISODE (reference only, improve freely):
{old}

Rules:
- {nshots} shots. Each shot is ONE continuous take from a single locked or gently moving camera, 3–8 seconds long (integer seconds). Durations must sum to {secs}±5.
- Each shot shows at most 2 named characters. Crowds are allowed as unnamed background.
- "frame": a vivid, concrete description of the FIRST FRAME as a photograph (who, where, pose, expression, wardrobe as in the bible, lighting, framing for a 9:16 phone screen). English. No dialogue in it. Never describe gore; imply violence.
- "motion": what moves during the take (one simple action + camera behaviour, e.g. "slow push-in; he lifts his eyes and smirks"). If someone speaks, say "<name> speaks" so the mouth moves.
- Any shot where a named character speaks on screen must frame that speaker's face large and clear (medium shot or closer, facing camera at least three-quarter), so lip sync works.
- "lines": spoken lines in this shot, each ≤ 14 words, with "speaker" = character id or "narrator", and "delivery" = a short acting direction in English (e.g. "low, ice-cold, slow"). Total spoken time must fit inside the shot (≈2.6 words per second).
- "time": day or night; consecutive shots of one scene must share the same time.
- Use English names: give every character an "en_name" (keep the Chinese surname, e.g. "Chen Feng").
- Return ONLY JSON:
{{"title": "...", "logline": "...", "characters": {{"<id>": {{"en_name": "...", "voice_gender": "male|female", "voice_age": "20s|30s|50s", "voice_quality": "e.g. deep gravelly"}}}},
  "shots": [{{"id": "s01", "secs": 5, "location": "<location id>", "time": "day|night", "characters": ["<id>"], "frame": "...", "motion": "...", "lines": [{{"speaker": "...", "text": "...", "delivery": "..."}}]}}]}}"""

SCRIPT_SYS_ZH = """你是爆款直式短劇（紅果、ReelShort 類）的首席編劇兼導演，負責把劇本改成台灣觀眾看的寫實真人版。
台詞用自然的台灣國語口語（繁體中文）：句子短、衝突強、開場 3 秒有鉤子、結尾留懸念。每一鏡都是 9:16 直式的真人實拍畫面。"""

SCRIPT_TASK_ZH = """把第 {ep} 集改編成約 {secs} 秒的直式寫實真人版。

劇本聖經（JSON）：
{bible}

本集大綱：
{outline}

舊版分鏡（僅供參考，可自由改善）：
{old}

規則：
- 共 {nshots} 鏡。每鏡是單一連續鏡頭（固定或緩慢運鏡），3–8 秒（整數秒），總秒數 {secs}±5。
- 每鏡最多 2 個有名字的角色，路人可當背景。
- "frame"：用英文寫第一格畫面的具體描述（誰、在哪、姿勢、表情、照劇本聖經的服裝、光線、9:16 構圖）。不放台詞，不寫血腥，暴力只用暗示。
- "motion"：用英文寫這一鏡的動作與運鏡（一個簡單動作＋鏡頭，例如 "slow push-in; he lifts his eyes and smirks"）。有人說話要寫 "<name> speaks"。
- 有角色在畫面上說話的鏡頭，說話者的臉要大而清楚（中景以內、至少四分之三側臉朝鏡頭），對嘴才準。
- 一鏡裡每個會露臉的人，第一格就要看得到臉（至少四分之三側臉）。不要用只露背影或肩膀的人當前景、之後才轉過來或把焦點移給他：看不到臉，模型會自己編一張。
- "lines"：這一鏡的台詞，每句不超過 18 個字，"speaker" 填角色 id 或 "narrator"，"delivery" 用中文寫簡短表演指示（例如「低沉、冷、慢」）。總台詞時間要塞得進這一鏡（約每秒 4 個字）。字幕會照標點換行，所以一句裡每一小段（標點之間）不要超過 9 個字，要在詞與詞之間斷開。
- "time"：day 或 night；同一場戲的鏡頭時間要一致。
- 台灣細節要正確：100 元鈔票是紅色、500 元是咖啡色、1000 元是藍色；frame 提到鈔票必須寫明顏色與面額。
- 道具要連戲：同一鏡只給道具一個去向（拿著、收進口袋或放下），不要甩、拋、撒；下一鏡的道具位置要接得上。
- 角色維持原本的中文名字；另給每個角色一個 "en_name"（姓名拼音，例如 "Chen Feng"），只給畫面提示用。
- 這是既有劇本：劇情順序、角色關係、關鍵台詞的意思、開場鉤子和結尾懸念都照本集大綱與舊版分鏡，不可新增或刪掉情節；只把舊版較碎的鏡頭合併、台詞修順。
- 台股漲是紅色、跌是綠色。畫面不要靠螢幕上的文字說故事：手機和螢幕只看得到走勢線、色塊，不寫可讀的字；重要數字放在台詞裡。系統出現時只拍主角臉部與眼神的反應，不要金光、不畫浮空介面。
- 不直接拍跳樓、自傷或血；威脅只用台詞和表情。
- 兩人有肢體接觸時，frame 要寫清楚誰的哪隻手放在誰身上哪裡。每鏡只有一個主要動作。
- 只回傳 JSON：
{{"title": "劇名：副標", "logline": "...", "characters": {{"<id>": {{"en_name": "...", "voice_gender": "male|female", "voice_age": "20s|30s|50s", "voice_quality": "例如 低沉沙啞"}}}},
  "shots": [{{"id": "s01", "secs": 5, "location": "<location id>", "time": "day|night", "characters": ["<id>"], "frame": "...", "motion": "...", "lines": [{{"speaker": "...", "text": "...", "delivery": "..."}}]}}]}}"""


def stage_script(st: Store, slug: str, ep: int, secs: int, force: bool) -> dict:
    name = f"ep{ep:02d}-script.json"
    pinned = ROOT / "series" / slug / LANG / name  # 人工修訂版優先
    if pinned.exists() and not force:
        p = st.dir / name
        p.write_text(pinned.read_text())
        st.put(p)
        return read_json(p)
    if st.has(name) and not force:
        return read_json(st.get(name))
    bible = read_json(ROOT / "series" / slug / "bible.json")
    outline = next(e for e in read_json(ROOT / "series" / slug / "outline.json")["episodes"] if e["ep"] == ep)
    oldp = ROOT / "series" / slug / "episodes" / f"ep{ep:02d}.json"
    old = read_json(oldp) if oldp.exists() else {}
    prompt = (SCRIPT_TASK_ZH if LANG == "zh" else SCRIPT_TASK).format(ep=ep, secs=secs, nshots=max(8, round(secs / 5)),
                                bible=json.dumps(bible, ensure_ascii=False),
                                outline=json.dumps(outline, ensure_ascii=False),
                                old=json.dumps(old, ensure_ascii=False)[:12000])
    prev = f"ep{ep - 1:02d}-script.json"
    if st.has(prev):
        prompt += "\n\n上一集最後兩鏡（這一集的服裝、位置、道具要接得上）：\n" + json.dumps(read_json(st.get(prev))["shots"][-2:], ensure_ascii=False)
    log("▶ Claude 編寫分鏡（" + LANG + "）…")
    t0 = time.time()
    script = _extract_json(claude(prompt, SCRIPT_SYS_ZH if LANG == "zh" else SCRIPT_SYS))
    tot = sum(int(s["secs"]) for s in script["shots"])
    log(f"   《{script['title']}》{len(script['shots'])} 鏡、共 {tot} 秒（{time.time() - t0:.0f} 秒）")
    p = st.dir / name
    p.write_text(json.dumps(script, ensure_ascii=False, indent=2))
    st.put(p)
    return script


# ── 2. 定妝照 ──────────────────────────────────────────────────
def cast_prompt(c: dict) -> str:
    return (f"{STYLE}\nCharacter casting photo of a real actor for a live-action drama: {c['appearance']}. "
            f"Age {c.get('age')}. Personality shows in the expression: {c.get('personality', '')}. "
            "Three-quarter body, standing, facing camera, plain neutral grey studio backdrop, soft key light. "
            "One person only.")


def stage_cast(st: Store, slug: str, script: dict, redo: set) -> dict[str, Path]:
    bible = read_json(ROOT / "series" / slug / "bible.json")
    chars = {c["id"]: c for c in bible["characters"]}
    used = sorted({c for s in script["shots"] for c in s.get("characters", []) if c in chars})
    refs = {}
    if os.environ.get("RF_CAST") == "qwen":
        for cid in used:
            if cid in redo:
                st.drop(f"cast-{cid}.png")
        new = [c for c in used if not st.has(f"cast-{c}.png")]
        if new:
            from . import qwen

            def check(cid, b):
                p = st.dir / f"cast-{cid}.png"
                p.write_bytes(b)
                return qc(p, [], f"Casting photo. Must match: {chars[cid]['appearance']}. Exactly one photoreal person.")
            for cid, b in qwen.portraits([{"id": c, "prompt": cast_prompt(chars[c])} for c in new], check, log).items():
                p = st.dir / f"cast-{cid}.png"
                p.write_bytes(b)
                st.put(p)
        redo = set()
    for cid in used:
        name = f"cast-{cid}.png"
        if cid in redo:
            st.drop(name)
        if st.has(name):
            refs[cid] = st.get(name)
            continue
        c = chars[cid]
        prompt = cast_prompt(c)
        out = st.dir / name
        for attempt in range(3):
            log(f"▶ 定妝照 {cid}（第 {attempt + 1} 次）")
            if not nano_banana(prompt, [], out, "3:4"):
                continue
            ok, why = qc(out, [], f"Casting photo. Must match: {c['appearance']}. Exactly one photoreal person.")
            log(f"   驗收：{'通過' if ok else '不通過'}｜{why}")
            if ok:
                break
            prompt += f"\nFix this problem from the last attempt: {why}"
        st.put(out)
        refs[cid] = out
    return refs


# ── 3. 每鏡首幀（Claude 看圖驗收）──────────────────────────────
QC_SYS = ("You are a strict continuity supervisor and photo editor for a live-action drama. "
          "Answer ONLY JSON: {\"pass\": true|false, \"reason\": \"one short sentence\"}.")


def qc(img: Path, refs: list[tuple[str, Path]], brief: str) -> tuple[bool, str]:
    content = []
    for label, p in refs:
        content += [{"type": "text", "text": f"Reference photo of {label}:"}, img_block(p, 768)]
    content += [{"type": "text", "text": "Candidate frame:"}, img_block(img),
                {"type": "text", "text": (
                    f"Brief: {brief}\nFail it if ANY of these: a named character's face/hair/wardrobe clearly differs from the "
                    "reference; it looks CGI, painted or plastic; deformed hands/faces/extra limbs; visible text or "
                    "watermark; wrong number of main people; the brief's key action or setting is missing. "
                    "Otherwise pass. Be strict but practical.")}]
    try:
        j = _extract_json(claude_lite(content, QC_SYS, max_tokens=1000))
        return bool(j.get("pass")), str(j.get("reason", ""))[:200]
    except Exception as e:  # 驗收失敗不擋產線
        return True, f"驗收略過（{type(e).__name__}）"


def frame_prompt(slug: str, script: dict, s: dict, cast: dict) -> tuple[str, list]:
    bible = read_json(ROOT / "series" / slug / "bible.json")
    locs = {l["id"]: l["visual"] for l in bible.get("locations", [])}
    chars = {c["id"]: c for c in bible["characters"]}
    names = script.get("characters", {})
    who = [c for c in s.get("characters", []) if c in cast]
    desc = "; ".join(f"{names.get(c, {}).get('en_name', chars[c]['name'])} = the person in reference image {i + 1} "
                     f"({chars[c]['appearance']})" for i, c in enumerate(who))
    setting, tod = locs.get(s.get("location"), s.get("location", "")), s.get("time", "")
    if tod:  # 場景設定常寫死日夜，以分鏡的時間為準
        setting = re.sub(r"[^,]*\b(night|daylight|afternoon|sunlight)\b[^,]*(,|$)", "", setting).strip(" ,")
        setting += (". It is DAYTIME: every window shows bright daylight, no night sky anywhere" if tod == "day" else ". It is NIGHT: every window is dark, no daylight anywhere")
    prompt = (f"{STYLE}\nVertical 9:16 frame from an episode. Setting: {setting}.\n"
              f"Shot: {s['frame']}\n" + (f"Characters (keep faces, hair and wardrobe IDENTICAL to the references): {desc}\n" if who else "")
              + "Natural candid moment, not posed for the camera unless the shot says so.")
    return prompt, who


def stage_frames(st: Store, slug: str, ep: int, script: dict, cast: dict, redo: set) -> dict:
    from . import art  # 場景照、道具照、構圖與肢體驗收
    return art.frames(st, slug, ep, script, cast, redo, sys.modules[__name__])


# ── 4. 可靈 3.0 動畫 ───────────────────────────────────────────
def stage_video(st: Store, ep: int, script: dict, redo: set) -> dict:
    todo = []
    for s in script["shots"]:
        name = f"ep{ep:02d}-{s['id']}.mp4"
        if s["id"] in redo:
            st.drop(name)
        if not st.has(name) and st.has(f"ep{ep:02d}-{s['id']}.png"):
            todo.append(s)
    pending, info = {}, {}
    # 上次送出但沒等到的任務（例如中途失敗），先接回來，避免重送重扣
    tasks_name = f"ep{ep:02d}-kling-tasks.json"
    old = json.loads(st.get(tasks_name).read_text()) if st.has(tasks_name) else {}
    for tid, sid in old.items():
        if any(x["id"] == sid for x in todo):
            pending[tid] = sid
            info[sid] = {"secs": 0, "submitted": time.time()}
            log(f"▶ 接回上次送出的 {sid}")
    todo = [x for x in todo if x["id"] not in pending.values()]

    def save_tasks():
        (st.dir / tasks_name).write_text(json.dumps({**old, **pending}))
        st.put(st.dir / tasks_name)

    for s in todo:
        while len(pending) >= 5:  # 試用包並發 5
            poll(st, ep, pending, info)
            time.sleep(10)
        frame = st.get(f"ep{ep:02d}-{s['id']}.png")
        jpg = frame.with_suffix(".k.jpg")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(frame), "-q:v", "2", str(jpg)], check=True)
        names = script.get("characters", {})
        talkers = {l["speaker"] for l in s.get("lines", []) if l["speaker"] in s.get("characters", [])}
        quiet = [c for c in s.get("characters", []) if c not in talkers]
        nm = lambda c: names.get(c, {}).get("en_name", c)
        mouth = (f" Only {' and '.join(map(nm, talkers))} talks." if talkers else " Nobody talks; all mouths stay closed.")
        if talkers and quiet:
            mouth += f" {' and '.join(map(nm, quiet))} keeps the mouth closed and just listens."
        prompt = (f"{s['motion']}. Realistic live-action footage, natural subtle human motion, stable identity, "
                  f"no new people entering, no text.{mouth}")
        secs = max(3, min(15, int(s["secs"])))
        j = kling("POST", "/image-to-video/kling-3.0", json={
            "contents": [{"type": "prompt", "text": prompt},
                         {"type": "first_frame", "url": base64.b64encode(jpg.read_bytes()).decode()}],
            "settings": {"resolution": KLING_RES, "duration": secs, "audio": "off", "multi_shot": False},
            "options": {"watermark_info": {"enabled": False}}})
        pending[j["data"]["id"]] = s["id"]
        info[s["id"]] = {"secs": secs, "submitted": time.time()}
        save_tasks()
        log(f"▶ 可靈送出 {s['id']}（{secs} 秒，{KLING_RES}）")
    deadline = time.time() + 60 * 60
    while pending and time.time() < deadline:
        time.sleep(15)
        poll(st, ep, pending, info)
    if pending:
        log(f"   ⚠️ 可靈逾時未回：{', '.join(pending.values())}")
    return info


def poll(st: Store, ep: int, pending: dict, info: dict):
    j = kling("GET", "/tasks", params={"task_ids": ",".join(pending)})
    for t in j.get("data", []):
        sid = pending.get(t["id"])
        if not sid or t["status"] not in ("succeeded", "failed"):
            continue
        del pending[t["id"]]
        info[sid]["min"] = round((time.time() - info[sid]["submitted"]) / 60, 1)
        info[sid]["units"] = sum(float(b.get("amount") or 0) for b in t.get("billing", []) if b.get("charge_type") == "unit")
        if t["status"] == "failed":
            info[sid]["error"] = t.get("message", "")
            log(f"   ✗ {sid} 失敗：{t.get('message')}")
            continue
        url = next(o["url"] for o in t["outputs"] if o["type"] == "video")
        out = st.dir / f"ep{ep:02d}-{sid}.mp4"
        out.write_bytes(requests.get(url, timeout=300).content)
        st.put(out)
        log(f"   ✓ {sid} 完成（{info[sid]['min']} 分，扣 {info[sid]['units']} 點）")


# ── 5. 英語配音 ────────────────────────────────────────────────
def cast_voices(script: dict) -> dict:
    """依性別與聲線，由 Claude 指定 Gemini 聲音；旁白固定 Charon"""
    pool = {"male": ["Algenib", "Orus", "Iapetus", "Fenrir", "Schedar", "Enceladus", "Rasalgethi"],
            "female": ["Kore", "Leda", "Aoede", "Despina", "Erinome", "Callirrhoe", "Autonoe"]}
    used, out = set(), {"narrator": "Charon"}
    for cid, c in script.get("characters", {}).items():
        g = "female" if str(c.get("voice_gender", "")).startswith("f") else "male"
        v = next((x for x in pool[g] if x not in used), pool[g][0])
        used.add(v)
        out[cid] = v
    return out


def stage_voice(st: Store, ep: int, script: dict, redo: set) -> dict:
    if os.environ.get("RF_VOICE") == "qwen":
        from . import qwen
        return qwen.stage_voice(st, ep, script, redo, sys.modules[__name__])
    voices = script.setdefault("voices", cast_voices(script))
    pin = ROOT / "series" / st.tag.split("-")[1] / LANG / "voices.json"  # 整季固定：同一角色每集同一把聲音
    if pin.exists():
        voices.update(read_json(pin))
    for s in script["shots"]:
        for i, ln in enumerate(s.get("lines", [])):
            name = f"ep{ep:02d}-{s['id']}-l{i + 1}.wav"
            if s["id"] in redo or "voices" in redo:
                st.drop(name)
            if st.has(name):
                continue
            out = st.dir / name
            v = voices.get(ln["speaker"], "Charon")
            tts(ln["text"], v, ln.get("delivery", "natural, dramatic"), out)
            st.put(out)
            log(f"▶ 配音 {s['id']} 第 {i + 1} 句（{v}）")
    return voices


# ── 6. 合成 ────────────────────────────────────────────────────
def dur(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def ass_time(t: float) -> str:
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def shot_plan(st: Store, ep: int, s: dict) -> dict | None:
    """一鏡的時間表：影片要多長、放慢多少、每句台詞何時開口（對嘴與合成共用）"""
    vid = st.get(f"ep{ep:02d}-{s['id']}.mp4")
    lines, at = [], 0.25
    for i, ln in enumerate(s.get("lines", [])):
        p = st.get(f"ep{ep:02d}-{s['id']}-l{i + 1}.wav")
        if p:
            d = dur(p)
            lines.append({"ln": ln, "wav": p, "at": at, "dur": d})
            at += d + 0.2
    need = at + 0.05 if lines else 0
    png = st.get(f"ep{ep:02d}-{s['id']}.png")
    if not vid and not png:
        return None
    base = dur(vid) if vid else float(s["secs"])
    slow = min(1.25, need / base) if vid and need > base else 1.0
    return {"vid": vid, "png": png, "base": base, "slow": slow, "length": max(base, need), "lines": lines}


def prep_clip(plan: dict, out: Path, w: int, h: int):
    """依時間表把影片放慢／延長最後一格，輸出無聲片段"""
    length, base, slow = plan["length"], plan["base"], plan["slow"]
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},fps={FPS},setsar=1"
    if plan["vid"]:
        vf = f"setpts={slow}*PTS," + vf + f",tpad=stop_mode=clone:stop_duration={max(0, length - base * slow) + 0.1}"
        cmd = ["ffmpeg", "-loglevel", "error", "-y", "-i", str(plan["vid"]), "-vf", vf]
    else:
        cmd = ["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-i", str(plan["png"]), "-vf",
               vf + f",zoompan=z='min(zoom+0.0006,1.08)':d=1:s={w}x{h}:fps={FPS}"]
    subprocess.run(cmd + ["-t", f"{length:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                          "-pix_fmt", "yuv420p", str(out)], check=True)


def track(plan: dict, out: Path, only=None, min_len: float = 0):
    """把（某位角色的）台詞依時間表排成一條音軌"""
    items = [x for x in plan["lines"] if only is None or x["ln"]["speaker"] == only]
    length = max(plan["length"], min_len)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-t", f"{length:.3f}", "-i", "anullsrc=r=48000:cl=mono"]
    filt = []
    for i, x in enumerate(items):
        cmd += ["-i", str(x["wav"])]
        filt.append(f"[{i + 1}:a]aresample=48000,adelay={int(x['at'] * 1000)}:all=1[a{i}]")
    filt.append("[0:a]" + "".join(f"[a{i}]" for i in range(len(items))) + f"amix=inputs={len(items) + 1}:normalize=0:duration=first[o]")
    subprocess.run(cmd + ["-filter_complex", ";".join(filt), "-map", "[o]", "-t", f"{length:.3f}", str(out)], check=True)


# ── 6. 對嘴（可靈 Lip Sync）────────────────────────────────────
MEDIA = "https://saga-media.eastone-sd.workers.dev"


def stage_lipsync(st: Store, ep: int, script: dict, cast: dict, redo: set) -> dict:
    """可靈對嘴：多鏡並行（試用包並發 5，保留 1 個給其他任務）"""
    from concurrent.futures import ThreadPoolExecutor
    report = {}
    names = script.get("characters", {})

    def one(s):
        out_name = f"ep{ep:02d}-{s['id']}-ls.mp4"
        if s["id"] in redo or "lipsync" in redo:
            st.drop(out_name)
        if st.has(out_name):
            return
        plan = shot_plan(st, ep, s)
        speakers = []
        for x in (plan or {}).get("lines", []):
            sp = x["ln"]["speaker"]
            if sp in s.get("characters", []) and sp not in speakers:
                speakers.append(sp)
        if not plan or not plan["vid"] or not speakers or plan["length"] < 2.2:
            return
        stamp = int(time.time())
        cur = st.dir / f"ep{ep:02d}-{s['id']}-ls0-{stamp}.mp4"
        prep_clip(plan, cur, 720, 1280)
        units = 0.0
        try:
            for k, sp in enumerate(speakers):
                st.put(cur)
                url = f"{MEDIA}/{st.tag}/{cur.name}"
                time.sleep(3)
                fj = kling("POST", "/v1/videos/identify-face", json={"video_url": url})["data"]
                units += float(fj.get("final_unit_deduction") or 0)
                faces = fj.get("face_data") or []
                if not faces:
                    raise RuntimeError("找不到臉")
                face = faces[0]
                if len(faces) > 1 and sp in cast:  # 多張臉：讓 Claude 對照定妝照挑出說話的人
                    content = [{"type": "text", "text": f"Reference photo of {names.get(sp, {}).get('en_name', sp)}:"},
                               img_block(cast[sp], 512)]
                    for i, f in enumerate(faces):
                        fp = st.dir / f"face-{s['id']}-{i}.jpg"
                        fp.write_bytes(requests.get(f["face_image"], timeout=60).content)
                        content += [{"type": "text", "text": f"Face {i}:"}, img_block(fp, 256)]
                    content.append({"type": "text", "text": 'Which face is the same person as the reference? Answer ONLY JSON {"face": <index>}.'})
                    try:
                        face = faces[int(_extract_json(claude(content, max_tokens=200))["face"])]
                    except Exception:
                        pass
                aud = st.dir / f"ls-{s['id']}-{sp}.wav"
                ms = int(min(plan["length"], dur(cur)) * 1000) - 60
                track(plan, aud, only=sp)
                j = kling("POST", "/v1/videos/advanced-lip-sync", json={
                    "session_id": fj["session_id"],
                    "face_choose": [{"face_id": face["face_id"], "sound_file": base64.b64encode(aud.read_bytes()).decode(),
                                     "sound_start_time": 0, "sound_end_time": ms,
                                     "sound_insert_time": 0, "sound_volume": 1, "original_audio_volume": 0}]})
                tid = j["data"]["task_id"]
                log(f"▶ 對嘴 {s['id']}（{sp}）送出")
                for _ in range(300):
                    time.sleep(10)
                    d = kling("GET", f"/v1/videos/advanced-lip-sync/{tid}")["data"]
                    if d["task_status"] in ("succeed", "succeeded", "failed"):
                        break
                if d["task_status"] not in ("succeed", "succeeded"):
                    raise RuntimeError(d.get("task_status_msg", "失敗"))
                units += float(d.get("final_unit_deduction") or 0)
                nxt = st.dir / f"ep{ep:02d}-{s['id']}-ls{k + 1}-{stamp}.mp4"
                nxt.write_bytes(requests.get(d["task_result"]["videos"][0]["url"], timeout=300).content)
                cur = nxt
            final = st.dir / out_name
            shutil.copy(cur, final)
            st.put(final)
            report[s["id"]] = {"speakers": speakers, "units": round(units, 2)}
            log(f"   ✓ {s['id']} 對嘴完成（扣 {units:.2f} 點）")
        except Exception as e:
            report[s["id"]] = {"error": str(e)[:200], "units": round(units, 2)}
            log(f"   ✗ {s['id']} 對嘴失敗，沿用原片：{e}")

    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, script["shots"]))
    return report


# ── 7. 合成 ────────────────────────────────────────────────────
def stage_assemble(st: Store, slug: str, ep: int, script: dict) -> Path:
    d = st.dir / f"asm{ep:02d}"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    clips, subs, audio, t = [], [], [], 0.0
    for s in script["shots"]:
        plan = shot_plan(st, ep, s)
        if not plan:
            log(f"   ⚠️ {s['id']} 沒有素材，略過")
            continue
        c = d / f"{s['id']}.mp4"
        ls = st.get(f"ep{ep:02d}-{s['id']}-ls.mp4")
        if ls:  # 對嘴版已照時間表剪好長度
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(ls), "-vf",
                            f"scale={W}:{H}:flags=lanczos,fps={FPS},setsar=1,tpad=stop_mode=clone:stop_duration=0.5",
                            "-t", f"{plan['length']:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                            "-pix_fmt", "yuv420p", str(c)], check=True)
        else:
            prep_clip(plan, c, W, H)
        clips.append(c)
        for x in plan["lines"]:
            audio.append((x["wav"], t + x["at"]))
            subs.append((t + x["at"], t + x["at"] + x["dur"], x["ln"]["text"]))
        t += plan["length"]
    ass = d / "subs.ass"
    ass.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n"
        "Style: D,Noto Sans CJK TC,70,&H00FFFFFF,&H00000000,&H80000000,1,0,1,4,1,2,90,90,420\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Text\n"
        + "".join(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},D,{x.replace(chr(10), ' ')}\n" for a, b, x in subs))
    lst = d / "list.txt"
    lst.write_text("".join(f"file '{c.name}'\n" for c in clips))
    silent = d / "silent.mp4"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)], check=True)
    cmd = ["ffmpeg", "-loglevel", "error", "-y", "-i", str(silent)]
    filt = []
    for i, (p, at) in enumerate(audio):
        cmd += ["-i", str(p)]
        filt.append(f"[{i + 1}:a]aresample=48000,adelay={int(at * 1000)}:all=1[a{i}]")
    if audio:
        filt.append("".join(f"[a{i}]" for i in range(len(audio))) +
                    f"amix=inputs={len(audio)}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
    filt.append(f"[0:v]ass={ass}[vout]")
    out = st.dir / f"{slug}-{LANG}-ep{ep:02d}.mp4"
    cmd += ["-filter_complex", ";".join(filt), "-map", "[vout]"] + (["-map", "[aout]"] if audio else []) + [
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "-t", f"{t:.3f}", str(out)]
    subprocess.run(cmd, check=True)
    st.put(out)
    log(f"▶ 成片 {out.name}：{dur(out):.1f} 秒")
    return out


def recut(st: Store, slug: str, ep: int, script: dict, name: str, redo=()) -> Path:
    """自動剪輯師（saga/cut）：多鏡位、跨鏡台詞、配樂音效、調色"""
    from .cut import auto
    out = auto.make(st, slug, ep, script, LANG, st.dir / name, sys.modules[__name__], redo)
    st.put(out)
    return out


def finish(st: Store, slug: str, ep: int, script: dict) -> Path:
    """剪輯：預設 HyperFrames（逐字字幕、片頭片尾）；失敗或設定 RF_EDITOR=ffmpeg 時退回 FFmpeg 合成"""
    if os.environ.get("RF_EDITOR", "auto") == "auto":
        try:
            t0 = time.time()
            out = recut(st, slug, ep, script, f"{slug}-{LANG}-ep{ep:02d}.mp4")
            log(f"▶ 成片（自動剪輯師）{out.name}：{dur(out):.1f} 秒，剪輯 {(time.time() - t0) / 60:.1f} 分")
            return out
        except Exception as e:   # 不再退回一鏡一句的舊剪法（像簡報）：寧可停下來
            log(f"   ⛔ 自動剪輯失敗，沒有出片：{str(e)[:400]}")
            raise
    if os.environ.get("RF_EDITOR", "auto") != "ffmpeg":
        try:
            from . import hframes
            t0 = time.time()
            proj = hframes.build(st, slug, ep, script, st.dir / f"hf{ep:02d}")
            out = hframes.render(proj, st.dir / f"{slug}-{LANG}-ep{ep:02d}.mp4")
            st.put(out)
            log(f"▶ 成片（HyperFrames）{out.name}：{dur(out):.1f} 秒，剪輯 {(time.time() - t0) / 60:.1f} 分")
            return out
        except Exception as e:
            log(f"   ⚠️ HyperFrames 剪輯失敗，退回 FFmpeg：{str(e)[:300]}")
    return stage_assemble(st, slug, ep, script)


# ── 主流程 ─────────────────────────────────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["all", "script", "cast", "frames", "video", "voice", "lipsync", "assemble", "post", "recut", "ltx", "reshoot", "retake", "preview", "shoot", "remix"])
    ap.add_argument("--slug", required=True)
    ap.add_argument("--ep", type=int, required=True)
    ap.add_argument("--secs", type=int, default=60)
    ap.add_argument("--lang", choices=["en", "zh"], default=None, help="en＝英語版；zh＝台灣國語版")
    ap.add_argument("--redo", default="", help="重做的鏡頭或角色 id，逗號分隔；script 表示重寫分鏡")
    a = ap.parse_args(argv)
    redo = {x.strip() for x in a.redo.split(",") if x.strip()}
    global LANG
    if a.lang:
        LANG = a.lang
        os.environ["RF_LANG"] = LANG
    st = Store(a.slug)
    ledger.open_(st, a.ep)
    t0 = time.time()
    rep_name = f"ep{a.ep:02d}-report.json"
    report = read_json(st.get(rep_name)) if st.has(rep_name) else {}
    stages = {"retake": ["script", "voice", "ltx", "assemble"], "reshoot": ["script", "ltx", "assemble"], "all": ["script", "cast", "frames", "video", "voice", "lipsync", "assemble"] if ENGINE != "ltx" else ["script", "cast", "frames", "voice", "ltx", "assemble"], "post": ["voice", "lipsync", "assemble"], "preview": ["script", "cast", "frames"], "shoot": ["script", "voice", "ltx", "assemble"]}.get(a.stage, [a.stage])
    final = f"{a.slug}-{LANG}-ep{a.ep:02d}.mp4"
    if a.stage == "all" and not redo and os.environ.get("RF_SKIP_DONE") and st.has(final):   # App 連點、重按：做好的不再做、不再花錢
        log(f"▶ {final} 已經做好，不重做；記帳：{ledger.text()}" if ledger.total() else f"▶ {final} 已經做好，不重做")
        return
    script = stage_script(st, a.slug, a.ep, a.secs, "script" in redo)
    try:
        if {"cast", "frames", "lipsync"} & set(stages):
            cast = stage_cast(st, a.slug, script, redo)
        if "frames" in stages:
            report.setdefault("frames", {}).update(stage_frames(st, a.slug, a.ep, script, cast, redo))
        if "video" in stages:
            report.setdefault("video", {}).update(stage_video(st, a.ep, script, redo))
        if "voice" in stages:
            report["voices"] = stage_voice(st, a.ep, script, {x[2:] for x in redo if x.startswith("v-")} if a.stage == "retake" else redo)  # retake：v-s10 才重錄 s10 的配音
        if "ltx" in stages:
            from . import ltx
            report.setdefault("ltx", {}).update(ltx.stage(st, a.ep, script, redo, sys.modules[__name__]))
        if "lipsync" in stages:
            report.setdefault("lipsync", {}).update(stage_lipsync(st, a.ep, script, cast, redo))
        if "recut" in stages:  # 只重剪，另存新檔，不覆蓋原成片
            report["recut"] = recut(st, a.slug, a.ep, script, f"{a.slug}-{LANG}-ep{a.ep:02d}-cut.mp4", redo).name
        if "remix" in stages:  # 只換聲音
            from .cut import auto
            log("▶ 只換聲音 " + auto.remix(st, a.slug, a.ep, script, LANG, sys.modules[__name__]).name)
        if "assemble" in stages:
            report["final"] = finish(st, a.slug, a.ep, script).name
    finally:
        report.setdefault("runs", []).append({"stages": stages, "redo": sorted(redo), "min": round((time.time() - t0) / 60, 1)})
        p = st.dir / rep_name
        p.write_text(json.dumps(report, ensure_ascii=False, indent=2))
        st.put(p)
        ledger.save()
        log("▶ 記帳：" + ledger.text())
        units = sum(v.get("units", 0) for k in ("video", "lipsync") for v in report.get(k, {}).values())
        log(f"▶ {f'本集累計可靈扣點：{units}；' if units else ''}耗時 {(time.time() - t0) / 60:.1f} 分")


if __name__ == "__main__":
    sys.exit(main())
