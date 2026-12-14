"""單張圖片 → 可靈 3.0 圖生影片（給個人影片用，不進短劇產線）。
圖片從環境變數 KC_IMG（base64 JPEG）讀，不落地進 repo；結果存到 build/kling/clip.mp4。"""
import base64, os, sys, time
from pathlib import Path
import requests
from .realfilm import kling, KLING_RES

out = Path("build/kling"); out.mkdir(parents=True, exist_ok=True)
img = os.environ["KC_IMG"].strip()
base64.b64decode(img)  # 格式檢查
prompt = os.environ["KC_PROMPT"]
secs = int(os.environ.get("KC_SECS", "5"))
j = kling("POST", "/image-to-video/kling-3.0", json={
    "contents": [{"type": "prompt", "text": prompt}, {"type": "first_frame", "url": img}],
    "settings": {"resolution": KLING_RES, "duration": secs, "audio": "off", "multi_shot": False},
    "options": {"watermark_info": {"enabled": False}}})
tid = j["data"]["id"]
print("▶ 可靈送出", tid, flush=True)
t0 = time.time()
while True:
    time.sleep(15)
    t = next((x for x in kling("GET", "/tasks", params={"task_ids": tid}).get("data", []) if x["id"] == tid), None)
    if t and t["status"] in ("succeeded", "failed"):
        break
    print(f"  …{(time.time() - t0) / 60:.1f} 分：{t and t['status']}", flush=True)
    if time.time() - t0 > 40 * 60:
        sys.exit("可靈超過 40 分鐘")
units = sum(float(b.get("amount") or 0) for b in t.get("billing", []) if b.get("charge_type") == "unit")
if t["status"] == "failed":
    sys.exit(f"可靈失敗：{t.get('message')}（扣 {units} 點）")
url = next(o["url"] for o in t["outputs"] if o["type"] == "video")
(out / "clip.mp4").write_bytes(requests.get(url, timeout=300).content)
print(f"✓ 完成，扣 {units} 點", flush=True)
