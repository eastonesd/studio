# ─────────────────────────────────────────────────────────────
# 在 Kaggle GPU 上跑 Fun-CosyVoice3-0.5B 配音（試驗用；模型與程式碼皆 Apache 2.0，可商用）。
#   聲線來源：與 IndexTTS 相同的 AISHELL-3 參考音檔（Apache 2.0）
#   __JOB_B64__ 由 saga/voice_trial.py 換成工作清單：
#   {"job_id", "voices": {voice_id: {"ref_url"}}, "lines": [{"key", "voice", "text", "emo"}]}
# ─────────────────────────────────────────────────────────────
import base64
import json
import os
import subprocess
import sys
import time
import traceback

T0 = time.time()
OUT = "/kaggle/working"
JOB = json.loads(base64.b64decode("__JOB_B64__").decode("utf-8"))
manifest = {"job_id": JOB["job_id"], "done": [], "errors": []}


def log(*a):
    print(f"[{(time.time() - T0) / 60:5.1f}m]", *a, flush=True)


def save():
    manifest["elapsed_min"] = round((time.time() - T0) / 60, 1)
    with open(f"{OUT}/manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)


def sh(cmd, **kw):
    log("$", cmd if isinstance(cmd, str) else " ".join(cmd))
    return subprocess.run(cmd, shell=isinstance(cmd, str), check=True, **kw)


save()
if JOB.get("hf_token"):
    os.environ["HF_TOKEN"] = JOB["hf_token"]

# ── 1. 安裝 CosyVoice（官方建議 Python 3.10，用 uv 建獨立環境）────────
REPO = "/kaggle/temp/CosyVoice"
try:
    sh([sys.executable, "-m", "pip", "install", "-q", "uv", "huggingface_hub"])
    if not os.path.exists(REPO):
        sh(["git", "clone", "--depth", "1", "https://github.com/FunAudioLLM/CosyVoice.git", REPO])
        sh("git submodule update --init --depth 1", cwd=REPO)
    # 去掉用不到又很重的套件（網頁介面、TensorRT、DeepSpeed）
    skip = ("deepspeed", "tensorrt", "gradio", "fastapi", "uvicorn", "grpcio")
    with open(f"{REPO}/requirements.txt", encoding="utf-8") as f:
        req = [l for l in f if not l.strip().lower().startswith(skip)]
    with open(f"{REPO}/req_saga.txt", "w", encoding="utf-8") as f:
        f.writelines(req)
    env = dict(os.environ, UV_LINK_MODE="copy")
    sh("uv venv --python 3.10 -q .venv", cwd=REPO, env=env)
    sh("uv pip install -q --index-strategy unsafe-best-match --python .venv/bin/python -r req_saga.txt huggingface_hub", cwd=REPO, env=env)
    from huggingface_hub import snapshot_download  # noqa: E402

    snapshot_download("FunAudioLLM/Fun-CosyVoice3-0.5B-2512", local_dir=f"{REPO}/pretrained_models/Fun-CosyVoice3-0.5B",
                      max_workers=16)
    log("CosyVoice 安裝完成")
except Exception:
    manifest["errors"].append("安裝失敗：" + traceback.format_exc()[-1500:])
    save()
    raise

# ── 2. 下載參考音檔 ─────────────────────────────────────────
REFDIR = "/kaggle/temp/refs"
os.makedirs(REFDIR, exist_ok=True)
refs = {}
for vid, v in JOB["voices"].items():
    ref = f"{REFDIR}/{vid}.wav"
    try:
        sh(["curl", "-sSfL", "--retry", "3", "-o", ref, v["ref_url"]])
        refs[vid] = ref
    except Exception:
        manifest["errors"].append(f"{vid}: 下載參考音檔失敗")
lines = [ln for ln in JOB["lines"] if ln["voice"] in refs]
with open("/kaggle/temp/lines.json", "w", encoding="utf-8") as f:
    json.dump({"lines": lines, "refs": refs}, f, ensure_ascii=False)

# ── 3. 合成 ─────────────────────────────────────────────────
RUNNER = r'''
import json, sys, time, traceback
sys.path.append("third_party/Matcha-TTS")
import torch, torchaudio
try:
    from cosyvoice.cli.cosyvoice import AutoModel as M
except ImportError:
    from cosyvoice.cli.cosyvoice import CosyVoice3 as M
from cosyvoice.utils.file_utils import load_wav
EMO = {"angry": "请用愤怒的语气说。", "sad": "请用悲伤的语气说。", "happy": "请用开心的语气说。",
       "afraid": "请用害怕、紧张的语气说。", "surprised": "请用惊讶的语气说。", "disdain": "请用轻蔑、不屑的语气说。"}
data = json.load(open("/kaggle/temp/lines.json", encoding="utf-8"))
cv = M(model_dir="pretrained_models/Fun-CosyVoice3-0.5B")
SYS = "You are a helpful assistant."
t0 = time.time(); n = 0
def run(fn, *a):
    try:
        return list(fn(*a, stream=False))
    except Exception:
        a = list(a); a[-1] = load_wav(a[-1], 16000)   # 舊版介面要傳音訊而不是路徑
        return list(fn(*a, stream=False))
for ln in data["lines"]:
    ref = data["refs"][ln["voice"]]
    try:
        inst = EMO.get(ln.get("emo") or "")
        if inst:
            out = run(cv.inference_instruct2, ln["text"], f"{SYS} {inst}<|endofprompt|>", ref)
        else:
            out = run(cv.inference_cross_lingual, f"{SYS}<|endofprompt|>{ln['text']}", ref)
        speech = torch.cat([o["tts_speech"] for o in out], dim=1)
        torchaudio.save(f"/kaggle/working/{ln['key']}.wav", speech, cv.sample_rate)
        n += 1
        print("OK", ln["key"], flush=True)
    except Exception as e:
        traceback.print_exc()
        print("ERR", ln["key"], str(e)[:150], flush=True)
print(f"DONE {n} lines in {time.time() - t0:.0f}s", flush=True)
'''
with open(f"{REPO}/saga_run.py", "w", encoding="utf-8") as f:
    f.write(RUNNER)
try:
    p = subprocess.run([f"{REPO}/.venv/bin/python", "saga_run.py"], cwd=REPO, capture_output=True, text=True)
    print(p.stdout[-8000:], p.stderr[-4000:], flush=True)
    for line in p.stdout.splitlines():
        if line.startswith("OK "):
            manifest["done"].append(line.split()[1])
        elif line.startswith("ERR "):
            manifest["errors"].append(line[4:200])
        elif line.startswith("DONE"):
            manifest["speed"] = line
    if p.returncode != 0:
        manifest["errors"].append(f"runner exit {p.returncode}: {p.stderr[-1500:]}")
except Exception:
    manifest["errors"].append(traceback.format_exc()[-600:])
save()
log("完成", len(manifest["done"]), "句；錯誤", len(manifest["errors"]))
