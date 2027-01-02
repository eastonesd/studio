"""仿真人英語版上架 YouTube：讀 ops/rf-publish.json，從 Release rf-<slug> 取成片，上傳並加入播放清單。
已上架的集數記在 series/<slug>/en/published.json，重跑只補沒上的。"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from .publish import YouTube
from .ytauth import check_series

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    job = json.loads((ROOT / "ops" / "rf-publish.json").read_text())
    slug = job["slug"]
    state_p = ROOT / "series" / slug / "en" / "published.json"
    state = json.loads(state_p.read_text()) if state_p.exists() else {"youtube": {}}
    check_series(state)
    yt = YouTube()
    pl = state.get("playlist") or yt.playlist(job["playlist"])
    if pl:
        state["playlist"] = pl
    work = ROOT / "build" / "rfpub"
    work.mkdir(parents=True, exist_ok=True)
    for ep in job["episodes"]:
        n = str(ep["ep"])
        if n in state["youtube"]:
            print(f"EP{n} 已上架：https://youtu.be/{state['youtube'][n]}", flush=True)
            continue
        name = f"{slug}-en-ep{ep['ep']:02d}.mp4"
        subprocess.run(["gh", "release", "download", f"rf-{slug}", "-p", name, "-D", str(work), "--clobber"], check=True)
        vid = yt.upload(work / name, ep["title"], ep["desc"], job["tags"], lang="en", audio="en")
        state["youtube"][n] = vid
        state_p.parent.mkdir(parents=True, exist_ok=True)
        state_p.write_text(json.dumps(state, ensure_ascii=False, indent=2))
        print(f"▶ EP{n} 上架完成：https://youtu.be/{vid}", flush=True)
        if pl:
            try:
                yt.add(pl, vid, ep["ep"] - 1)
            except Exception as e:
                print(f"  ⚠ 加入播放清單失敗：{e}", flush=True)
    state_p.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
