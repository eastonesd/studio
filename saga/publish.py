"""發行部：把成片批次上架到 YouTube 與 Instagram Reels。

已上架的集數記在 series/<slug>/published.json，重跑只補沒上的，不會重複發。

YouTube 需要：YT_CLIENT_ID、YT_CLIENT_SECRET、YT_REFRESH_TOKEN
Instagram 需要：IG_TOKEN（Instagram 專業帳號的長效權杖）
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests

from . import paths

REPO = os.environ.get("GITHUB_REPOSITORY", "eastonesd/saga.ai")
TAGS = ["短劇", "AI短劇", "爽劇", "追劇", "逆襲", "動畫短劇"]


# ── 共用：文案 ─────────────────────────────────────────────

def _meta(slug: str) -> tuple[dict, dict[int, dict]]:
    bible = paths.read_json(paths.bible_path(slug))
    outline = {int(e["ep"]): e for e in paths.read_json(paths.outline_path(slug))["episodes"]}
    return bible, outline


def _keep(xs):
    return [x for x in xs if x is not None]


def _tags(bible: dict) -> list[str]:
    extra = [t.strip("#＃ ") for t in str(bible.get("genre", "")).replace("、", "/").split("/") if t.strip()]
    return list(dict.fromkeys(TAGS + extra))[:10]


def youtube_text(bible: dict, ep: dict, n: int) -> tuple[str, str]:
    total = bible["episode_count"]
    title = f"《{bible['title']}》ep{n:02d}｜{ep.get('title', '')}"[:100]
    body = "\n".join(_keep([
        ep.get("hook") or ep.get("summary", ""),
        "",
        f"《{bible['title']}》全 {total} 集",
        bible.get("logline", ""),
        "",
        "⚠️ 本片影像與配音皆為 AI 生成內容",
        " ".join("#" + t for t in _tags(bible)),
    ]))
    return title, body[:4900]


def short_tags(bible: dict) -> str:
    """使用者固定格式的 hashtag：#saga #短劇 #類型 #劇名主標 ＋ 固定一行"""
    main = bible["title"].split("：")[0]
    genre = str(bible.get("genre", "")).replace("都市", "").replace("復仇", "")[:2]
    tags = list(dict.fromkeys(t for t in ["saga", "短劇", genre, main] if t))
    return " ".join("#" + t for t in tags) + "\n#因為一個片段看了整部劇"


IG_BATCH = 3


def instagram_caption(bible: dict, ep: dict, n: int) -> str:
    """與 TikTok 手動上架相同的格式（第一集多放一行劇情簡介）"""
    hook = (ep.get("hook") or ep.get("summary") or "").strip()
    if n == 1 and bible.get("logline"):
        hook = f"{bible['logline']}\n\n{hook}"
    return (f"《{bible['title']}》ep{n:02d}\n{hook}\n\n🔍點擊主頁連結，觀看完整版劇情\n\n"
            f"{short_tags(bible)}")[:2100]


# ── 記錄 ──────────────────────────────────────────────────

def _state_path(slug: str) -> Path:
    return paths.series_dir(slug) / "published.json"


def _load(slug: str) -> dict:
    p = _state_path(slug)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save(slug: str, state: dict) -> None:
    _state_path(slug).write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _video_file(slug: str, n: int, folder: Path) -> Path:
    v = folder / f"{slug}-ep{n:02d}-v.mp4"  # 直式版優先（Shorts／Reels）
    f = v if v.exists() else folder / f"{slug}-ep{n:02d}.mp4"
    if not f.exists():
        raise FileNotFoundError(f"找不到 {f}（release {slug} 裡沒有這集？）")
    return f


# ── YouTube ───────────────────────────────────────────────

class YouTube:
    API = "https://www.googleapis.com/youtube/v3"
    UPLOAD = "https://www.googleapis.com/upload/youtube/v3"

    def __init__(self):
        from .ytauth import access_token
        self.h = {"Authorization": f"Bearer {access_token()}"}

    def _my_playlists(self) -> list[dict]:
        out, token = [], None
        while True:
            r = requests.get(f"{self.API}/playlists", headers=self.h, params={
                "part": "snippet,contentDetails", "mine": "true", "maxResults": 50,
                **({"pageToken": token} if token else {})}, timeout=30)
            r.raise_for_status()
            j = r.json()
            out += j.get("items", [])
            token = j.get("nextPageToken")
            if not token:
                return out

    def playlist(self, title: str, keyword: str = "") -> str | None:
        """找既有播放清單：完全同名，或標題含劇名主標（手動建的也算）→ 取集數最多的；都沒有才新建。"""
        try:
            mine = self._my_playlists()
            hits = [p for p in mine if p["snippet"]["title"] == title or (keyword and keyword in p["snippet"]["title"])]
            if hits:
                best = max(hits, key=lambda p: p.get("contentDetails", {}).get("itemCount", 0))
                print(f"  播放清單：{best['snippet']['title']}（{best['id']}）", flush=True)
                return best["id"]
            r = requests.post(f"{self.API}/playlists", headers=self.h, params={"part": "snippet,status"}, json={
                "snippet": {"title": title, "description": f"《{title}》全集，依集數排序"},
                "status": {"privacyStatus": "public"}}, timeout=30)
            r.raise_for_status()
            return r.json()["id"]
        except requests.RequestException as e:
            print(f"  ⚠ 播放清單建立失敗（不影響上傳）：{e}", flush=True)
            return None

    def upload(self, file: Path, title: str, desc: str, tags: list[str], lang: str = "zh-Hant", audio: str = "zh") -> str:
        # 類別：電影與動畫（1）；非兒童專屬；AI 生成（變造或合成內容）；不含付費宣傳
        meta = {
            "snippet": {"title": title, "description": desc, "tags": tags, "categoryId": "1",
                        "defaultLanguage": lang, "defaultAudioLanguage": audio},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": True},
            "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
        }
        size = file.stat().st_size
        hdr = {**self.h, "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)}
        r = requests.post(f"{self.UPLOAD}/videos", headers=hdr, timeout=60, json=meta,
                          params={"uploadType": "resumable", "part": "snippet,status,paidProductPlacementDetails"})
        if r.status_code == 400 and "paidProductPlacement" in r.text:  # 舊版 API 不認得這欄：預設本來就是「否」
            meta.pop("paidProductPlacementDetails")
            r = requests.post(f"{self.UPLOAD}/videos", headers=hdr, timeout=60, json=meta,
                              params={"uploadType": "resumable", "part": "snippet,status"})
        if not r.ok:
            raise RuntimeError(f"HTTP {r.status_code} {r.text[:300]}")
        loc = r.headers["Location"]
        for attempt in range(5):
            try:
                with file.open("rb") as f:
                    up = requests.put(loc, headers={**self.h, "Content-Type": "video/mp4"}, data=f, timeout=900)
                if up.ok:
                    return up.json()["id"]
                if up.status_code < 500:
                    raise RuntimeError(f"HTTP {up.status_code} {up.text[:300]}")
            except requests.RequestException as e:
                print(f"  … 上傳中斷（{e}），重試", flush=True)
            time.sleep(10 * (attempt + 1))
        raise RuntimeError("上傳重試 5 次仍失敗")

    def thumbnail(self, vid: str, jpg: Path) -> None:
        if not jpg.exists():
            return
        r = requests.post(f"{self.UPLOAD}/thumbnails/set", headers={**self.h, "Content-Type": "image/jpeg"},
                          params={"videoId": vid}, data=jpg.read_bytes(), timeout=60)
        if not r.ok:
            print(f"  ⚠ 縮圖沒設成（頻道需先完成手機驗證）：HTTP {r.status_code}", flush=True)

    def add(self, playlist: str, vid: str, pos: int) -> None:
        r = requests.post(f"{self.API}/playlistItems", headers=self.h, params={"part": "snippet"}, json={
            "snippet": {"playlistId": playlist, "position": pos,
                        "resourceId": {"kind": "youtube#video", "videoId": vid}}}, timeout=30)
        if not r.ok:  # 位置超出範圍時改成加到最後
            requests.post(f"{self.API}/playlistItems", headers=self.h, params={"part": "snippet"}, json={
                "snippet": {"playlistId": playlist,
                            "resourceId": {"kind": "youtube#video", "videoId": vid}}}, timeout=30)

    def sort_playlist(self, playlist: str) -> str:
        """依標題裡的集數（ep01／第1集）由上到下排好；認不出集數的放最後。回傳摘要。"""
        import re
        items, token = [], None
        while True:
            r = requests.get(f"{self.API}/playlistItems", headers=self.h, params={
                "part": "snippet", "playlistId": playlist, "maxResults": 50,
                **({"pageToken": token} if token else {})}, timeout=30)
            r.raise_for_status()
            j = r.json()
            items += j.get("items", [])
            token = j.get("nextPageToken")
            if not token:
                break

        # 影片已被刪除的空殼（標題固定是 "Deleted video"）直接從清單移除
        removed = 0
        for it in [x for x in items if x["snippet"]["title"] == "Deleted video"]:
            r = requests.delete(f"{self.API}/playlistItems", headers=self.h, params={"id": it["id"]}, timeout=30)
            if r.ok:
                items.remove(it)
                removed += 1
        for i, it in enumerate(sorted(items, key=lambda it: it["snippet"]["position"])):
            it["snippet"]["position"] = i

        def ep_of(it):
            m = re.search(r"(?:ep|EP|Ep)\s*0*(\d+)|第\s*0*(\d+)\s*集", it["snippet"]["title"])
            return int(m.group(1) or m.group(2)) if m else 10_000

        cur = sorted(items, key=lambda it: it["snippet"]["position"])
        want = sorted(cur, key=lambda it: (ep_of(it), it["snippet"]["position"]))
        moved = 0
        for i, it in enumerate(want):
            if cur[i]["id"] == it["id"]:
                continue
            body = {"id": it["id"], "snippet": {"playlistId": playlist, "position": i,
                                                "resourceId": it["snippet"]["resourceId"]}}
            r = requests.put(f"{self.API}/playlistItems", headers=self.h, params={"part": "snippet"}, json=body, timeout=30)
            if not r.ok:
                return f"排序中斷（已調整 {moved} 支）：HTTP {r.status_code} {r.text[:200]}"
            cur.remove(it)
            cur.insert(i, it)
            moved += 1
        odd = [it["snippet"]["title"] for it in want if ep_of(it) == 10_000]
        return f"已依集數排序（共 {len(items)} 支，調整 {moved} 支）" + (f"；移除 {removed} 筆已刪除影片" if removed else "") + (f"；認不出集數放最後：{'、'.join(odd)[:200]}" if odd else "")

    def privacy(self, vid: str) -> str:
        r = requests.get(f"{self.API}/videos", headers=self.h, params={"part": "status", "id": vid}, timeout=30)
        items = r.json().get("items", []) if r.ok else []
        return items[0]["status"]["privacyStatus"] if items else "?"


# ── Instagram Reels ───────────────────────────────────────

class Instagram:
    def __init__(self):
        from .monetize import ig_account, ig_token
        self.token = ig_token()
        a = ig_account(self.token)
        if a.get("error"):
            raise RuntimeError(f"Instagram：{a['error']}")
        self.G, self.uid, self.username = a["base"], a["id"], a.get("username", "")

    def quota_left(self) -> int:
        try:
            r = requests.get(f"{self.G}/{self.uid}/content_publishing_limit",
                             params={"fields": "quota_usage,config", "access_token": self.token}, timeout=30)
            d = r.json()["data"][0]
            return int(d["config"]["quota_total"]) - int(d.get("quota_usage", 0))
        except Exception:
            return 25

    def _container(self, file: Path, caption: str, cover: str | None, video_url: str | None = None) -> str:
        base = {"media_type": "REELS", "caption": caption, "share_to_feed": "true", "access_token": self.token}
        if cover:
            base["cover_url"] = cover
        errors = []
        if video_url:  # 首選：給公開網址，由 Instagram 自己抓（統一登入權杖的直傳通道常回 ProcessingFailedError）
            r = requests.post(f"{self.G}/{self.uid}/media", data={**base, "video_url": video_url}, timeout=60)
            if r.ok:
                return r.json()["id"]
            errors.append(f"網址模式 HTTP {r.status_code} {r.text[:200]}")
        r = requests.post(f"{self.G}/{self.uid}/media", data={**base, "upload_type": "resumable"}, timeout=60)
        if not r.ok:
            raise RuntimeError("；".join(errors + [f"建立 Reels 失敗：HTTP {r.status_code} {r.text[:200]}"]))
        cid = r.json()["id"]
        uri = r.json().get("uri") or f"https://rupload.facebook.com/ig-api-upload/v23.0/{cid}"
        with file.open("rb") as f:
            up = requests.post(uri, headers={"Authorization": f"OAuth {self.token}", "offset": "0",
                                             "file_size": str(file.stat().st_size)}, data=f, timeout=900)
        if not up.ok:
            raise RuntimeError("；".join(errors + [f"影片傳送失敗：HTTP {up.status_code} {up.text[:200]}"]))
        return cid

    def find(self, caption: str) -> str | None:
        """帳號上最近 50 則裡，說明文字相同的那一則（上次發出去但沒收到回覆時，用來避免重發）。"""
        r = requests.get(f"{self.G}/{self.uid}/media", params={"fields": "id,caption", "limit": 50, "access_token": self.token}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"查不到帳號現有貼文，先不發：HTTP {r.status_code}")
        want = "".join(caption.split())
        return next((m["id"] for m in r.json().get("data", []) if "".join((m.get("caption") or "").split()) == want), None)

    def post(self, file: Path, caption: str, cover: str | None, video_url: str | None = None) -> str:
        if hit := self.find(caption):
            print("  ↷ 帳號上已經有這一集，不再發，只補紀錄", flush=True)
            return hit
        cid = self._container(file, caption, cover, video_url)
        for _ in range(60):  # Instagram 轉檔，最多等 10 分鐘
            time.sleep(10)
            s = requests.get(f"{self.G}/{cid}", params={"fields": "status_code,status",
                                                        "access_token": self.token}, timeout=30).json()
            if s.get("status_code") == "FINISHED":
                break
            if s.get("status_code") in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram 轉檔失敗：{s.get('status')}")
        else:
            raise RuntimeError("Instagram 轉檔逾時")
        r = requests.post(f"{self.G}/{self.uid}/media_publish",
                          data={"creation_id": cid, "access_token": self.token}, timeout=60)
        if not r.ok:
            raise RuntimeError(f"發布失敗：HTTP {r.status_code} {r.text[:300]}")
        return r.json()["id"]


# ── 上架前檢查（不發布任何東西）──────────────────────────

def check(slug: str | None = None) -> str:
    lines = ["## 📤 上架前檢查（未發布任何內容）", ""]
    try:
        yt = YouTube()
        tok = yt.h["Authorization"].split()[1]
        scopes = requests.get("https://oauth2.googleapis.com/tokeninfo", params={"access_token": tok}, timeout=30).json().get("scope", "")
        ch = requests.get(f"{YouTube.API}/channels", headers=yt.h, params={"part": "snippet", "mine": "true"},
                          timeout=30).json().get("items", [{}])[0].get("snippet", {}).get("title", "?")
        import re
        can = "youtube.upload" in scopes or bool(re.search(r"auth/youtube(\s|$)", scopes))
        lines.append(f"- **YouTube** ✅ 頻道「{ch}」；上傳權限：{'有' if can else '❌ 沒有（授權時要勾 youtube 或 youtube.upload）'}")
        # 讀回頻道上最近幾支影片的實際設定（作為自動上架的範本）
        ups = requests.get(f"{YouTube.API}/channels", headers=yt.h, params={"part": "contentDetails", "mine": "true"},
                           timeout=30).json()["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        ids = [i["contentDetails"]["videoId"] for i in requests.get(f"{YouTube.API}/playlistItems", headers=yt.h, params={
            "part": "contentDetails", "playlistId": ups, "maxResults": 3}, timeout=30).json().get("items", [])]
        vids = requests.get(f"{YouTube.API}/videos", headers=yt.h, params={
            "part": "snippet,status,contentDetails", "id": ",".join(ids)}, timeout=30).json().get("items", [])
        for v in vids:
            sn, st = v["snippet"], v["status"]
            lines.append(f"  - 範本「{sn['title'][:40]}」：瀏覽權限 {st.get('privacyStatus')}、兒童內容 {st.get('madeForKids')}"
                         f"（自行聲明 {st.get('selfDeclaredMadeForKids')}）、AI 合成標示 {st.get('containsSyntheticMedia')}、"
                         f"類別 {sn.get('categoryId')}、授權 {st.get('license')}、可嵌入 {st.get('embeddable')}、"
                         f"公開統計 {st.get('publicStatsViewable')}、語言 {sn.get('defaultLanguage')}/{sn.get('defaultAudioLanguage')}、"
                         f"標籤 {len(sn.get('tags', []))} 個、長度 {v['contentDetails'].get('duration')}")
            lines.append(f"    說明欄：{sn.get('description', '')[:160]!r}")
    except Exception as e:  # noqa: BLE001
        lines.append(f"- **YouTube** ❌ {str(e)[:200]}")
    try:
        ig = Instagram()
        lines.append(f"- **Instagram** ✅ 帳號 @{ig.username}；24 小時內還能發 {ig.quota_left()} 則")
        media = requests.get(f"{ig.G}/{ig.uid}/media", params={
            "fields": "caption,media_type,media_product_type,timestamp", "limit": 10, "access_token": ig.token},
            timeout=30).json().get("data", [])
        if slug:  # 預演：建立 Reels 草稿並等 IG 轉檔完成，但不發布（草稿 24 小時後自動失效）
            name = f"{slug}-ep01-v.mp4"
            vurl = _resolve(f"https://github.com/{REPO}/releases/download/{slug}/{name}")
            r = requests.post(f"{ig.G}/{ig.uid}/media", data={"media_type": "REELS", "video_url": vurl,
                              "caption": "預演（不會發布）", "access_token": ig.token}, timeout=60)
            if not r.ok:
                lines.append(f"  - 預演 ❌ 建立草稿失敗：{r.text[:200]}")
            else:
                cid, st = r.json()["id"], {}
                for _ in range(40):
                    time.sleep(8)
                    st = requests.get(f"{ig.G}/{cid}", params={"fields": "status_code,status", "access_token": ig.token},
                                      timeout=30).json()
                    if st.get("status_code") in ("FINISHED", "ERROR", "EXPIRED"):
                        break
                ok = st.get("status_code") == "FINISHED"
                lines.append(f"  - 預演 {'✅' if ok else '❌'} {name}：IG 轉檔狀態 {st.get('status_code')}"
                             f"{'' if ok else '（' + str(st.get('status'))[:150] + '）'}；未發布")
        for m in media:
            first = " ／ ".join(l for l in (m.get("caption") or "").splitlines() if l.strip(" -"))[:70] or "（無文案）"
            lines.append(f"  - 已發：{m.get('timestamp', '')[:10]} {m.get('media_product_type')}「{first}」")
    except Exception as e:  # noqa: BLE001
        lines.append(f"- **Instagram** ❌ {str(e)[:200]}")
    return "\n".join(lines)


# ── 調度 ──────────────────────────────────────────────────

def publish(slug: str, eps: list[int], platforms: list[str], folder: Path, limit: int = 0,
            gap: int = 0) -> dict:
    """回傳 {platform: {"ok": [...], "fail": {ep: msg}, "note": str}}"""
    bible, outline = _meta(slug)
    state = _load(slug)
    report: dict = {}
    for plat in platforms:
        done = state.setdefault(plat, {})
        todo = [n for n in eps if str(n) not in done]
        rep = report[plat] = {"ok": [], "fail": {}, "skip": len(eps) - len(todo), "note": ""}
        if not todo and not (plat == "youtube" and state.get("youtube_playlist")):
            continue
        try:
            if plat == "youtube":
                from .ytauth import check_series
                check_series(state)
            client = YouTube() if plat == "youtube" else Instagram()
        except (KeyError, RuntimeError) as e:
            rep["note"] = f"沒上傳：{'缺少金鑰 ' + str(e) if isinstance(e, KeyError) else e}"
            print(f"✗ {plat}：{rep['note']}", flush=True)
            continue
        if plat == "instagram":
            left = client.quota_left()
            if left < len(todo):
                rep["note"] = f"Instagram 24 小時內只剩 {left} 則額度，其餘下次再跑"
                todo = todo[:max(0, left)]
        if limit:
            todo = todo[:limit]
        elif plat == "instagram":  # Instagram 預設一次只上 3 集，細水長流
            todo = todo[:IG_BATCH]
        if not todo:  # 全部上過了：只整理播放清單
            print(f"▶ {plat}：沒有新集數，只整理播放清單", flush=True)
        playlist = None
        if plat == "youtube":
            playlist = state.get("youtube_playlist") or client.playlist(f"《{bible['title']}》", bible["title"].split("：")[0])
            if playlist:
                state["youtube_playlist"] = playlist
        print(f"▶ {plat}：上架 {len(todo)} 集", flush=True)
        for i, n in enumerate(todo):
            ep = outline.get(n, {"title": f"第{n}集"})
            try:
                file = _video_file(slug, n, folder)
                if plat == "youtube":
                    title, desc = youtube_text(bible, ep, n)
                    vid = client.upload(file, title, desc, _tags(bible))
                    done[str(n)] = vid
                    _save(slug, state)          # 一上傳完就先記：縮圖或播放清單失敗，重跑也不會再傳一次
                    # 劇的統一封面（series/<slug>/poster/thumb.jpg）優先，沒有才用該集截圖
                    thumb = paths.series_dir(slug) / "poster" / "thumb.jpg"
                    client.thumbnail(vid, thumb if thumb.exists() else folder / f"{slug}-ep{n:02d}.jpg")
                    if playlist:
                        client.add(playlist, vid, n - 1)
                    if not rep["ok"]:
                        rep["privacy"] = client.privacy(vid)
                else:
                    cover = f"https://github.com/{REPO}/releases/download/{slug}/{slug}-ep{n:02d}.jpg"
                    vurl = _resolve(f"https://github.com/{REPO}/releases/download/{slug}/{file.name}")
                    done[str(n)] = client.post(file, instagram_caption(bible, ep, n), _resolve(cover), vurl)
                rep["ok"].append(n)
                print(f"  ✓ 第 {n} 集 → {done[str(n)]}", flush=True)
            except Exception as e:  # 單集失敗不拖垮整批
                rep["fail"][n] = str(e)[:300]
                print(f"  ✗ 第 {n} 集：{e}", flush=True)
                if "quota" in str(e).lower() or "uploadLimitExceeded" in str(e):
                    rep["note"] = "今日額度用完，明天重跑會自動接續"
                    break
            finally:
                _save(slug, state)
            if gap and i < len(todo) - 1:
                time.sleep(gap)
        if playlist:
            rep["playlist"] = playlist
            try:
                rep["sort"] = client.sort_playlist(playlist)
                print(f"  {rep['sort']}", flush=True)
            except requests.RequestException as e:
                rep["sort"] = f"排序失敗：{e}"
    return report


def _resolve(url: str) -> str | None:
    """GitHub release 下載網址會轉址到短效簽名網址；給 Instagram 最終網址比較穩。"""
    try:
        r = requests.head(url, allow_redirects=True, timeout=20)
        return r.url if r.ok else None
    except requests.RequestException:
        return None
