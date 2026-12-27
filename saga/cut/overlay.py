"""颯枷剪輯核心：用 HyperFrames 疊片名、字幕、片尾。"""
import html, shutil
from pathlib import Path

def starts(segs):
    st, t = {}, 0.0
    for s in segs: st[s['id']] = t; t += s['d']
    return st, round(t, 3)

def when(segs, st, line, v):
    """台詞時間 → 成片時間（台詞可能被拆在好幾段；停頓被剪掉時取下一段開頭）"""
    best = None
    for s in segs:
        if s.get('vo') and s['vo'][0] == line:
            _, a, dl = s['vo'][:3]; b = a + s['d'] - dl
            if a - .001 <= v < b: return st[s['id']] + dl + v - a
            if v < a: return st[s['id']] + dl if best is None or v > best[1] else best[0]
            best = (st[s['id']] + s['d'], b)
    return best[0] if best else None

def cues(edl, linedur, voiced=None):
    voiced = voiced or {}
    segs = edl['segs']; st, tot = starts(segs); caps = edl['caps']; out = []
    for i, c in enumerate(caps):
        a = when(segs, st, c['line'], c['from'])
        if a is None: continue
        nx = caps[i + 1] if i + 1 < len(caps) else None
        to = nx['from'] if nx and nx['line'] == c['line'] else linedur[c['line']]
        to = max([min(q, to) for p, q in voiced.get(c['line'], []) if p < to - .05 and q > c['from']] or [to])  # 收在說完的地方
        b = when(segs, st, c['line'], to - .02)
        out.append([max(0, a - .04), b + .15, c['text'], c.get('sub', '')])
    cards = [st[edl[k]] for k in ('title_seg', 'end_seg') if edl.get(k) in st]
    for i, x in enumerate(out):
        lim = min([out[i + 1][0] - .03 if i + 1 < len(out) else 1e9] + [t - .01 for t in cards if t > x[0] + .05])
        x[1] = min(max(x[1], x[0] + .55), lim, tot)
    return [x for x in out if x[1] > x[0] + .08]

def project(edl, linedur, cut, mix, out: Path, title, title_sub, end, end_sub, lang='en', fps=24, voiced=None):
    shutil.rmtree(out, ignore_errors=True); (out / 'assets').mkdir(parents=True)
    shutil.copy(cut, out / 'assets/cut.mp4'); shutil.copy(mix, out / 'assets/mix.wav')
    st, tot = starts(edl['segs']); e = html.escape; zh = lang == 'zh'; tags = []; js = []
    for i, (a, b, tx, sub) in enumerate(cues(edl, linedur, voiced)):
        tags.append(f'<div id="c{i}" class="clip cap" data-start="{a:.3f}" data-duration="{b-a:.3f}" data-track-index="2"><div class="en">{e(tx)}</div>' + (f'<div class="zh">{e(sub)}</div>' if sub else '') + '</div>')
    T = st.get(edl.get('title_seg')); E = st.get(edl.get('end_seg')); d = {s['id']: s['d'] for s in edl['segs']}
    if T is not None:
        D = d[edl['title_seg']]; tags.append(f'<div id="title" class="clip card" data-start="{T:.3f}" data-duration="{D:.3f}" data-track-index="1" style="top:700px"><div id="ti"><div class="t1">{"<br>".join(e(x) for x in title)}</div><div class="t2">{e(title_sub)}</div></div></div>')
        js.append(f'tl.fromTo("#ti",{{scale:1.10}},{{scale:1,duration:{D:.2f},ease:"expo.out"}},{T:.3f});')
    if E is not None:
        D = d[edl['end_seg']]; tags.append(f'<div id="end" class="clip card" data-start="{E+.6:.3f}" data-duration="{max(.5,D-.65):.3f}" data-track-index="1" style="top:820px"><div id="ei"><div class="t1" style="font-size:84px">{e(end)}</div><div class="t2">{e(end_sub)}</div></div></div>')
        js.append(f'tl.fromTo("#ei",{{opacity:0}},{{opacity:1,duration:.5}},{E+.6:.3f});')
    (out / 'index.html').write_text(f'''<!doctype html><html lang="{"zh-Hant" if zh else "en"}"><head><meta charset="utf-8"><title>{e(" ".join(title))}</title>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.12.5/dist/gsap.min.js"></script>
<style>html,body{{margin:0;background:#000}}#root{{position:relative;width:1080px;height:1920px;overflow:hidden;background:#000}}
.cap{{position:absolute;left:80px;right:80px;top:1330px;text-align:center;color:#fff;text-wrap:balance;paint-order:stroke fill;-webkit-text-stroke:7px rgba(0,0,0,.82);text-shadow:0 2px 14px rgba(0,0,0,.7)}}
.en{{font:700 {68 if zh else 58}px/1.22 "Noto Sans CJK TC",sans-serif}}.zh{{font:700 48px/1.3 "Noto Sans CJK TC",sans-serif;margin-top:8px}}
.card{{position:absolute;left:0;right:0;text-align:center;color:#e9dcc0}}
.t1{{font:700 132px/1.08 "Noto Serif CJK TC",serif;letter-spacing:.02em}}.t2{{font:400 46px/1.4 "Noto Serif CJK TC",serif;letter-spacing:.28em;margin-top:34px;padding-left:.28em;color:#c9a45c}}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{tot}" data-width="1080" data-height="1920" data-fps="{fps}">
<video id="v" class="clip" data-start="0" data-duration="{tot}" data-track-index="0" src="assets/cut.mp4" muted playsinline style="position:absolute;left:0;top:0;width:1080px;height:1920px"></video>
<audio id="a" data-start="0" data-duration="{tot}" data-track-index="3" data-volume="1" src="assets/mix.wav"></audio>
{chr(10).join(tags)}
</div><script>window.__timelines=window.__timelines||{{}};const tl=gsap.timeline({{paused:true}});
{chr(10).join(js)}
window.__timelines["main"]=tl;</script></body></html>''')
    return tot
