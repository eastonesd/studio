"""記帳：Claude、Gemini、Modal 每次呼叫都入帳，同一批（RF_BATCH）共用總上限 RF_CAP（美元），到頂就停。
帳本存在 Release：ledger-<批次>.json。Claude、Gemini 依回傳的實際用量計價；Modal 依顯卡秒數概估。"""
import json, os, threading

CLAUDE = {"opus": (4, 20), "sonnet": (2, 10), "haiku": (.5, 2.5)}       # 每百萬 token：輸入、輸出
GEMINI = {"image": (1.5, 7.5, 30), "tts": (1, 20, 20)}                  # 輸入、思考、圖片／聲音輸出；配音取保守值
_L, _S = threading.Lock(), {"st": None, "items": {}, "ep": "?", "local": 0.0}


class OverBudget(SystemExit): pass   # 不是 Exception：一般的「失敗就退回」不會把它吃掉


def _name(): return f"ledger-{os.environ['RF_BATCH']}.json"


def open_(st, ep):
    _S.update(ep=f"ep{ep:02d}", st=st, items={})
    if os.environ.get("RF_BATCH") and st.has(_name()): _S["items"] = json.loads(st.get(_name()).read_text())
    for v in _S["items"].values():
        if "首幀圖" in v: v["圖片"] = round(v.pop("首幀圖") * .67, 5)   # 舊帳把思考用量算貴了，折算回來


def total(): return sum(sum(v.values()) for v in _S["items"].values())


def cap(): return float(os.environ.get("RF_CAP") or 0)


def left(): return cap() - total() if cap() else 1e9


def check(need=0.0):
    if cap() and total() + need > cap(): save(); raise OverBudget(f"⛔ 這一批已花約 {total():.2f} 美元，到總上限 {cap():.0f}，停止")


def add(kind, usd):
    with _L: e = _S["items"].setdefault(_S["ep"], {}); e[kind] = round(e.get(kind, 0) + usd, 5)


def claude(model, u):
    a, b = next((v for k, v in CLAUDE.items() if k in model), CLAUDE["opus"]); add("claude" if "opus" in model else "claude省錢款", ((u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)) * a + u.get("output_tokens", 0) * b) / 1e6)


def gemini(model, u):
    k = "tts" if "tts" in model else "image"; a, t, b = GEMINI[k]
    add("圖片" if k == "image" else "配音", (u.get("promptTokenCount", 0) * a + u.get("thoughtsTokenCount", 0) * t + u.get("candidatesTokenCount", 0) * b) / 1e6)


def save():
    st = _S["st"]
    if st and os.environ.get("RF_BATCH"): p = st.dir / _name(); p.write_text(json.dumps(_S["items"], ensure_ascii=False, indent=1)); st.put(p)


def text(): return "；".join(f"{e} {sum(v.values()):.2f}（" + "、".join(f"{k} {x:.2f}" for k, x in v.items()) + "）" for e, v in sorted(_S["items"].items())) + f"；合計約 {total():.2f} 美元"
