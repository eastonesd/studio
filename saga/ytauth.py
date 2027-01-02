"""YouTube 授權（重新授權不必改 GitHub 金鑰）

主人 115/12/05：舊的 YT_REFRESH_TOKEN 在 11/19 失效（invalid_grant）。
新流程：主人打開 docs/yt-auth.html 按「重新授權」→ Google 登入 → 回到 Supabase 的 yt-auth 函式，
函式把一次性代碼寫進 .yt/code.json → 觸發 yt-auth.yml 換成長期 refresh token，
加密後存在 .yt/refresh.json（金鑰由 YT_CLIENT_SECRET 推導，沒有它解不開）。

這裡的 refresh_token() 優先用 .yt/refresh.json，沒有或解不開才退回環境變數 YT_REFRESH_TOKEN。
只用標準函式庫（SHA-256 計數器模式加密＋HMAC 驗證），不需另外安裝套件。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import pathlib

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / ".yt" / "refresh.json"
CODE_FILE = ROOT / ".yt" / "code.json"
REDIRECT = "https://czjfgvyevbaputokstdv.supabase.co/functions/v1/yt-auth"
SCOPES = "https://www.googleapis.com/auth/youtube https://www.googleapis.com/auth/yt-analytics.readonly"
CHANNEL_MARK = "故事放映室"      # 第一次只接受名稱含這幾個字的頻道，之後鎖定頻道 ID（防止別人的帳號被換進來）


def _key() -> bytes:
    sec = os.environ.get("YT_CLIENT_SECRET", "")
    if not sec:
        raise RuntimeError("缺少 YT_CLIENT_SECRET")
    return hashlib.sha256(("saga-yt-refresh|" + sec).encode()).digest()


def _stream(key: bytes, nonce: bytes, n: int) -> bytes:
    out, i = b"", 0
    while len(out) < n:
        out += hashlib.sha256(key + nonce + i.to_bytes(4, "big")).digest()
        i += 1
    return out[:n]


def seal(text: str) -> dict:
    k, nonce, data = _key(), os.urandom(16), text.encode()
    ct = bytes(a ^ b for a, b in zip(data, _stream(k, nonce, len(data))))
    tag = hmac.new(k, nonce + ct, hashlib.sha256).digest()
    b = lambda x: base64.b64encode(x).decode()
    return {"v": 1, "nonce": b(nonce), "ct": b(ct), "tag": b(tag)}


def unseal(d: dict) -> str | None:
    try:
        k = _key()
        nonce, ct, tag = (base64.b64decode(d[x]) for x in ("nonce", "ct", "tag"))
        if not hmac.compare_digest(tag, hmac.new(k, nonce + ct, hashlib.sha256).digest()):
            return None
        return bytes(a ^ b for a, b in zip(ct, _stream(k, nonce, len(ct)))).decode()
    except Exception:
        return None


def refresh_token() -> str:
    if TOKEN_FILE.exists():
        try:
            tok = unseal(json.loads(TOKEN_FILE.read_text("utf-8")))
            if tok:
                return tok
        except Exception:
            pass
    return os.environ.get("YT_REFRESH_TOKEN", "")


def configured() -> bool:
    return bool(os.environ.get("YT_CLIENT_ID") and os.environ.get("YT_CLIENT_SECRET") and refresh_token())


def access_token() -> str:
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["YT_CLIENT_ID"], "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": refresh_token(), "grant_type": "refresh_token"}, timeout=30)
    if not r.ok:
        raise RuntimeError(f"YouTube 授權失敗（請打開 https://eastonesd.github.io/studio/yt-auth.html 重新授權）：{r.text[:200]}")
    return r.json()["access_token"]


def exchange_code() -> str:
    """yt-auth.yml 用：把 .yt/code.json 的一次性代碼換成 refresh token，確認是 SAGA 頻道後加密存檔。回傳頻道名稱。"""
    code = json.loads(CODE_FILE.read_text("utf-8"))["code"]
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["YT_CLIENT_ID"], "client_secret": os.environ["YT_CLIENT_SECRET"],
        "code": code, "redirect_uri": REDIRECT, "grant_type": "authorization_code"}, timeout=30)
    if not r.ok:
        raise RuntimeError(f"代碼換權杖失敗（代碼只有 10 分鐘效期，請重新授權一次）：{r.text[:200]}")
    j = r.json()
    if not j.get("refresh_token"):
        raise RuntimeError("Google 沒有給長期權杖，請重新授權一次（記得選頻道帳號並按允許）")
    h = {"Authorization": f"Bearer {j['access_token']}"}
    items = requests.get("https://www.googleapis.com/youtube/v3/channels", headers=h,
                         params={"part": "snippet", "mine": "true"}, timeout=30).json().get("items", [])
    if not items:
        raise RuntimeError("這個 Google 帳號底下沒有 YouTube 頻道，請改用 SAGA 頻道的帳號授權")
    ch = items[0]
    lock = ROOT / ".yt" / "channel.json"
    want_id = json.loads(lock.read_text("utf-8")).get("id") if lock.exists() else None
    # 換頻道（主人 116/01/02）：.yt/next.json 寫好要換去的頻道代號，那個頻道授權成功才把鎖換過去，在那之前舊頻道照常用
    nxt = ROOT / ".yt" / "next.json"
    want_next = json.loads(nxt.read_text("utf-8")).get("handle", "").lower() if nxt.exists() else ""
    moving = bool(want_next) and ch["id"] != want_id and ch["snippet"].get("customUrl", "").lower() == want_next
    if moving:
        pass
    elif want_next and ch["id"] == want_id:
        raise RuntimeError(f"這次選到的還是舊頻道「{ch['snippet']['title']}」，請重按一次並改選 {want_next} 的帳號（舊授權沒有變動）")
    elif (want_id and ch["id"] != want_id) or (not want_id and CHANNEL_MARK not in ch["snippet"]["title"]):
        raise RuntimeError(f"授權的頻道是「{ch['snippet']['title']}」，不是 SAGA 頻道，已拒絕")
    TOKEN_FILE.write_text(json.dumps(seal(j["refresh_token"])) + "\n", "utf-8")
    lock.write_text(json.dumps({"id": ch["id"], "title": ch["snippet"]["title"]}, ensure_ascii=False) + "\n", "utf-8")
    if moving:
        nxt.unlink()
    return ch["snippet"]["title"]


FIRST_CHANNEL = "UC7tFdgfD3xnKsYqMIWj2ZcQ"     # 116/01/02 以前的紀錄沒寫頻道，都是在這個舊頻道


def channel_id() -> str:
    """目前鎖定的頻道 ID"""
    lock = ROOT / ".yt" / "channel.json"
    return json.loads(lock.read_text("utf-8"))["id"] if lock.exists() else FIRST_CHANNEL


def check_series(state: dict) -> None:
    """同一部劇只上在同一個頻道：已經在別的頻道上過的劇先停下，不讓它從中間的集數開始出現在新頻道。"""
    now = channel_id()
    if state.get("youtube") and state.get("youtube_channel", FIRST_CHANNEL) != now:
        raise RuntimeError(f"這部劇前 {len(state['youtube'])} 集在舊頻道，沒有上傳。要在新頻道從第 1 集重上，請先跟亞瑟說")
    state["youtube_channel"] = now
