"""首幀圖新做法試作：場景照＋道具照＋同場前一鏡當參考圖。結果以 nb3- 開頭另存，不動原素材。
    RF_IMAGE_MODEL=gemini-nano-banana-3 python -m saga.art --slug s6 --ep 1 --usd 1"""
import argparse, json, os

PRICE = 0.0336 * 1.15   # 每張 1K（含參考圖與提示詞的輸入費概估）
SHOTS = ["s02", "s03", "s05", "s09", "s10", "s11"]
ROOM = ("Empty film set, no people: a small cramped studio apartment in Taipei. Peeling beige wallpaper; ONE old wooden desk against the left wall with exactly three old monitors in a row; "
        "ONE small dirty window on the back wall to the right of the desk; a narrow unmade bed along the right wall; bare worn floor; a few empty noodle cups and papers. "
        "Wide eye-level view from the front door. Photorealistic location photo, 24mm, muted colours. No text.")
SETS = {  # 名稱: (提示詞, 以哪張為底, 比例)
    "room-day": (ROOM + " Soft morning daylight from the window. The three monitors are OFF, black screens.", None, "9:16"),
    "room-night": ("The same empty room as the reference photo, same camera, same furniture in the same places. Now it is night: the window is dark blue, the ceiling light is off, the three monitors are ON "
                   "with red falling stock charts and are the only light. No people. No readable text.", "room-day", "9:16"),
    "room-door": ("The same room as the reference photo, now seen from outside in the corridor through its open flimsy wooden front door: door frame in the foreground, the room with the desk and three black monitors "
                  "and the window behind, soft daylight inside, cool fluorescent light in the corridor. No people. No text. Photorealistic.", "room-day", "9:16"),
    "prop-wallet": ("Product photo of ONE worn dark brown leather bifold wallet, scuffed corners, closed, on plain grey. No text.", None, "1:1"),
    "prop-phone": ("Product photo of ONE older black smartphone, about 2019, thick bezels, small scratches, screen lit with a plain wallpaper, on plain grey. No text.", None, "1:1"),
    "prop-notes": ("A fan of exactly FIVE crumpled pinkish-red paper banknotes, stylised drama prop money loosely in the colour of Taiwanese hundred-dollar notes, blurred unreadable printing, no portrait of Mao, on plain grey.", None, "1:1")}
USE = {"s02": ["room-night"], "s03": ["room-night", "prop-phone"], "s05": ["room-day", "prop-phone"], "s09": ["room-day", "prop-wallet"],
       "s10": ["room-day", "prop-wallet"], "s11": ["room-door", "prop-wallet", "prop-notes"]}
PREV = {"s10": "s09", "s11": "s10"}
SAY = {"room-day": "the real location; keep the wallpaper, desk, monitors, window and bed exactly as they are, seen from whatever angle this shot needs", "prop-wallet": "the wallet; there is only ONE in the whole frame",
       "prop-phone": "the phone; there is only ONE in the whole frame", "prop-notes": "the five banknotes"}
SAY["room-night"] = SAY["room-day"]; SAY["room-door"] = "the real doorway and the room behind it; keep it exactly"


def main(slug, ep, usd):
    os.environ["RF_LANG"] = "zh"
    from . import realfilm as h
    h.LANG = "zh"; st = h.Store(slug); script = h.stage_script(st, slug, ep, 60, False); by = {s["id"]: s for s in script["shots"]}
    cast = {c: st.get(f"cast-{c}.png") for c in ("lu_yu", "zhang_wei")}; n = 0; rep = {"model": h.IMAGE_MODEL}
    def draw(prompt, refs, name, aspect="9:16"):
        nonlocal n
        if (n + 1) * PRICE > usd: raise SystemExit(f"到上限 {usd} 美元，停")
        n += 1; p = st.dir / name
        if not h.nano_banana(prompt, refs, p, aspect): return None
        st.put(p); return p
    def judge(p, s):
        for _ in range(3):
            ok, why = h.qc(p, [(script["characters"][c]["en_name"], cast[c]) for c in s["characters"]], s["frame"])
            if not why.startswith("驗收略過"): return ok, why
        return False, "驗收三次無結論"
    h.log(f"▶ 模型 {h.IMAGE_MODEL}：場景與道具"); sets = {}
    for k, (pr, base, asp) in SETS.items(): sets[k] = draw(pr, [sets[base]] if base else [], f"nb3-{k}.png", asp); h.log(f"   {k} {'✓' if sets[k] else '✗'}")
    done = {}
    for mode in ("old", "new"):   # old：只換模型；new：再加場景、道具、前一鏡
        h.log(f"▶ {'只換模型' if mode == 'old' else '換模型＋參考圖'}")
        for i in SHOTS:
            s = by[i]; prompt, who = h.frame_prompt(slug, script, s, cast); refs = [cast[c] for c in who]
            if mode == "new":
                for k in USE[i]:
                    if sets.get(k): refs.append(sets[k]); prompt += f"\nReference image {len(refs)} is {SAY[k]}."
                if done.get(PREV.get(i)): refs.append(done[PREV[i]]); prompt += f"\nReference image {len(refs)} is the previous shot of the same scene: match its light, room and wardrobe, but NOT its pose or framing."
                prompt += "\nFollow the shot description for framing and action; the references only fix how things look."
            for t in range(1 if mode == "old" else 2):
                p = draw(prompt, refs, f"nb3-ep{ep:02d}-{i}-{mode}{t + 1}.png")
                if not p: continue
                ok, why = judge(p, s); rep[f"{i}-{mode}{t + 1}"] = [ok, why]; h.log(f"   {i} 第 {t + 1} 次：{'通過' if ok else '不通過'}｜{why}")
                if mode == "new": done[i] = p
                if ok: break
                prompt += f"\nThe previous attempt was rejected: {why} Fix that."
    rep["images"], rep["usd"] = n, round(n * PRICE, 2); p = st.dir / "nb3-report.json"; p.write_text(json.dumps(rep, ensure_ascii=False, indent=1)); st.put(p); h.log(f"▶ 完成：{n} 張，約 {n * PRICE:.2f} 美元")


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--slug", default="s6"); a.add_argument("--ep", type=int, default=1); a.add_argument("--usd", type=float, default=1); x = a.parse_args(); main(x.slug, x.ep, x.usd)
