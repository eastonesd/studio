"""一句話短片的剪輯：接鏡、提亮偏暖、上字、配原創鋼琴，輸出 1080×1920。不用顯卡。
規格 lines/<id>.json：cut＝每段用哪個鏡頭、從第幾格到第幾格、上什麼字（slow 可放慢）；turn＝第幾段開始音樂轉輕快；mark＝結尾小字。"""
from __future__ import annotations
import subprocess as sp
from pathlib import Path
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy.io import wavfile
from .cut import sound as S

W, H, F, SR = 1080, 1920, 24, 48000
Y0, Y1 = 1220, 1650                      # 字的範圍：避開畫面主體和 IG 底部按鈕
WHITE, GOLD = np.array([232, 242, 246], np.float32), np.array([130, 200, 236], np.float32)


def font(d: Path) -> str:
    p = d / "wk.ttf"
    if not p.exists():
        sp.run(["curl", "-sfL", "--retry", "3", "-o", str(p), "https://github.com/lxgw/LxgwWenkaiTC/releases/latest/download/LXGWWenKaiTC-Regular.ttf"], check=True)
    return str(p)


def layer(items, ttf):
    im = Image.new("L", (W, H), 0); d = ImageDraw.Draw(im)
    for t, y, s in items:
        while d.textlength(t, font=ImageFont.truetype(ttf, s)) > W - 120: s -= 2   # 太長就縮，不出框
        d.text((W // 2, y), t, font=ImageFont.truetype(ttf, s), fill=255, anchor="mm", stroke_width=1)
    sh = np.minimum(np.asarray(im.filter(ImageFilter.GaussianBlur(18))).astype(np.float32) * 1.9, 255) * .72
    return np.asarray(im).astype(np.float32)[Y0:Y1, :, None] / 255, sh[Y0:Y1, :, None] / 255


def put(f, l, col, k):
    r, a, s = f[Y0:Y1].astype(np.float32), l[0] * k, l[1] * k
    f[Y0:Y1] = np.clip(r * (1 - s) * (1 - a) + col * a, 0, 255).astype(np.uint8)


def music(lens, turn, out: Path):
    t0 = np.cumsum([0] + lens) / F; n = int(t0[-1] * SR); y = np.zeros((n + SR * 5, 2))
    def note(t, m, g):
        x = S.rev(S.piano(m, 2.6, g), S.HALL, .3); i = int(t * SR); x = x[:len(y) - i]; y[i:i + len(x)] += x * .55
    ask = [[57, 64, 72, 71], [53, 60, 69, 67, 65], [55, 62, 65]]          # 疑問：停在半空
    glad = [[60, 67, 72, 76, 79, 76], [65, 69, 72, 77]]                    # 轉折後：輕快
    for i, c in enumerate(lens):
        d, t, last = c / F, t0[i], i == len(lens) - 1
        if i < turn:
            q = ask[i % 3]; note(t, q[0], .56); note(t, q[1], .37)
            for k, m in enumerate(q[2:]): note(t + .65 * (k + 1), m, .4)
        else:
            g = glad[(i - turn) % 2]
            for k in range(int((d - (2.2 if last else 0)) / .42)): note(t + k * .42, g[k % len(g)], .5 if k == 0 else .42)
        if last:
            e = t0[-1] - 2.35
            for dt, m, v in [(0, 55, .45), (0, 71, .4), (.42, 74, .4), (.85, 48, .55), (.85, 64, .4), (.85, 72, .5), (1.27, 76, .35)]: note(e + dt, m, v)
    y = y[:n]; f = int(.3 * SR); y[-f:] *= np.linspace(1, 0, f)[:, None]; y = y / np.abs(y).max() * .8
    raw = out.with_name("raw.wav"); wavfile.write(raw, SR, (y * 32767).astype(np.int16))
    sp.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-af", "loudnorm=I=-16:TP=-1.5:LRA=9", "-ar", str(SR), str(out)], check=True)


def cut(spec, get, d: Path, out: Path) -> float:
    """get(檔名) 回傳鏡頭檔的路徑"""
    C = spec["cut"]; ttf = font(d); lens = [c["to"] - c["from"] for c in C]; wav = d / "mix.wav"
    music(lens, spec.get("turn", max(1, len(C) - 2)), wav)
    x = (np.arange(256) / 255.) ** .74
    lut = np.clip(np.stack([x * .95, x, x * 1.05], 1) * 255, 0, 255).astype(np.uint8).reshape(1, 256, 3)
    mark = layer([(spec["mark"], 1566, 44)], ttf)
    p = sp.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(F), "-i", "-", "-i", str(wav),
                  "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709",
                  "-colorspace", "bt709", "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)], stdin=sp.PIPE)
    for j, c in enumerate(C):
        src = Path(get(c["shot"] + ".mp4"))
        if c.get("slow"):
            s2 = d / f"{c['shot']}-slow.mp4"
            sp.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(src), "-an", "-vf", f"setpts={c['slow']}*PTS,minterpolate=fps={F}:mi_mode=mci", "-crf", "12", str(s2)], check=True); src = s2
        T = c["text"]; l = layer([(t, 1390 + (k - (len(T) - 1) / 2) * 112, 84) for k, t in enumerate(T)], ttf)
        v = cv2.VideoCapture(str(src))
        for k in range(c["to"]):
            ok, f = v.read()
            if not ok: raise SystemExit(f"鏡頭 {c['shot']} 只有 {k} 格，剪輯要到 {c['to']} 格")
            if k < c["from"]: continue
            f = cv2.LUT(cv2.resize(f, (W, 1964), interpolation=cv2.INTER_LANCZOS4)[22:22 + H], lut).copy(); q = k - c["from"]
            put(f, l, WHITE, 1 if j == 0 else min(1, (q + 3) / 7))       # 第一格就有字，封面看得懂
            if j == len(C) - 1 and q > 38: put(f, mark, GOLD, min(1, (q - 38) / 10))
            p.stdin.write(f.tobytes())
    p.stdin.close()
    if p.wait(): raise SystemExit("輸出影片失敗")
    return sum(lens) / F
