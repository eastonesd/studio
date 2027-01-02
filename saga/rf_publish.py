"""寫實版上架 YouTube：讀 ops/rf-publish.json，從 Release 取成片，上傳並加入播放清單。
lang 沒寫就是英語版（en）；中文版寫 "lang": "zh"，成片在 Release rf-<slug>-zh。
已上架的集數記在 series/<slug>/<lang>/published.json，重跑只補沒上的。
上傳前先查頻道上有沒有同名影片（上次傳成功但紀錄沒存到），有就補記、不重傳；查不到現況就不發。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import requests

from .publish import YouTube
from .ytauth import channel_id, check_series

ROOT = Path(__file__).resolve().parent.parent
LANGS = {"en": ("en", "en"), "zh": ("zh-TW", "zh-TW")}      # 語言 → (標題語言, 配音語言)


def on_channel(yt) -> dict[str, str]:
    """頻道上現有影片 {標題: 影片 ID}。讀不到、或不是鎖定的頻道就報錯停下。"""
    def get(path, **params):
        r = requests.get(f"{yt.API}/{path}", headers=yt.h, params=params, timeout=30)
        if not r.ok:
            raise RuntimeError(f"查不到頻道現況，先不上片：HTTP {r.status_code}")
        return r.json()

    items = get("channels", part="contentDetails,statistics", mine="true").get("items", [])
    if not items or items[0]["id"] != channel_id():
        raise RuntimeError("授權的頻道不是鎖定的頻道，先不上片")
    if int(items[0]["statistics"].get("videoCount", 0)) == 0:
        # 全新頻道的上傳清單會回 404；但影片數可能慢幾分鐘才更新，所以仍試讀一次
        r = requests.get(f"{yt.API}/playlistItems", headers=yt.h, timeout=30, params={
            "part": "snippet", "maxResults": 50, "playlistId": items[0]["contentDetails"]["relatedPlaylists"]["uploads"]})
        if r.status_code == 404:
            return {}
        if not r.ok:
            raise RuntimeError(f"查不到頻道現況，先不上片：HTTP {r.status_code}")
    out, token = {}, None
    while True:
        j = get("playlistItems", part="snippet", maxResults=50,
                playlistId=items[0]["contentDetails"]["relatedPlaylists"]["uploads"], **({"pageToken": token} if token else {}))
        for it in j.get("items", []):
            out.setdefault(it["snippet"]["title"], it["snippet"]["resourceId"]["videoId"])
        token = j.get("nextPageToken")
        if not token:
            return out


def main() -> int:
    job = json.loads((ROOT / "ops" / "rf-publish.json").read_text("utf-8"))
    slug, lang = job["slug"], job.get("lang", "en")
    title_lang, audio = LANGS[lang]
    release = f"rf-{slug}" + ("" if lang == "en" else f"-{lang}")
    state_p = ROOT / "series" / slug / lang / "published.json"
    state = json.loads(state_p.read_text("utf-8")) if state_p.exists() else {"youtube": {}}

    def save():
        state_p.parent.mkdir(parents=True, exist_ok=True)
        state_p.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")

    check_series(state)
    yt = YouTube()
    have = on_channel(yt)
    pl = state.get("playlist") or yt.playlist(job["playlist"])
    if pl:
        state["playlist"] = pl
        save()
    work = ROOT / "build" / "rfpub"
    work.mkdir(parents=True, exist_ok=True)
    for ep in job["episodes"]:
        n = str(ep["ep"])
        if n in state["youtube"]:
            print(f"EP{n} 已上架：https://youtu.be/{state['youtube'][n]}", flush=True)
            continue
        if ep["title"] in have:
            state["youtube"][n] = have[ep["title"]]
            save()
            print(f"EP{n} 頻道上已經有同名影片，補記不重傳：https://youtu.be/{have[ep['title']]}", flush=True)
            continue
        name = f"{slug}-{lang}-ep{ep['ep']:02d}.mp4"
        subprocess.run(["gh", "release", "download", release, "-p", name, "-D", str(work), "--clobber"], check=True)
        vid = yt.upload(work / name, ep["title"], ep["desc"], job["tags"], lang=title_lang, audio=audio)
        state["youtube"][n] = vid
        save()          # 一上傳完就先記，後面的步驟失敗也不會重傳
        print(f"▶ EP{n} 上架完成：https://youtu.be/{vid}（{yt.privacy(vid)}）", flush=True)
        if pl:
            try:
                yt.add(pl, vid, ep["ep"] - 1)
            except Exception as e:
                print(f"  ⚠ 加入播放清單失敗：{e}", flush=True)
    save()
    return 0


if __name__ == "__main__":
    sys.exit(main())
