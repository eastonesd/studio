/** Threads 貼文：優先用 Claude，失敗或沒金鑰時退回模板 */
import { env } from "./config.js";

const prompt = (p, tone) => `你是台灣 Threads 上的生活好物分享者。為以下商品寫一篇貼文主文。
規則：
- 繁體中文、${tone}
- 120 字以內，開頭一句要能讓人停下來滑
- 不要放網址、不要寫「點連結」，連結會放在留言
- 不誇大功效、不寫「最便宜」「保證」等無法證實的字眼
- 結尾可以丟一個問題引導留言
商品：${p.name}
${p.price ? `價格：NT$${Math.round(p.price)}　` : ""}${p.rating ? `評分：${p.rating}　` : ""}${p.sales ? `已售：${p.sales}` : ""}
${p.note ? `賣點：${p.note}` : ""}
${previousBlock(p)}只輸出貼文本文。`;

/** 舊品重推：把之前發過的文給 AI 看，要求換角度，避免被當成重複內容 */
function previousBlock(p) {
  const prev = (p.previous_texts || []).slice(-2);
  if (!prev.length) return "";
  const angles = "使用情境、解決的小困擾、送禮、和同類商品比較、季節或節日、開箱感想";
  return `這個商品之前發過，以下是舊文：
${prev.map((t, i) => `【舊文${i + 1}】${t.split("\n#")[0].trim()}`).join("\n")}
這次請換一個切入角度（例如：${angles}），開頭第一句和句型都不要和舊文相同。
`;
}

const short = (name) => name.replace(/[【】\[\]()（）]/g, " ").trim().slice(0, 24);

const TEMPLATES = [
  (p) => `最近入手的${short(p.name)}，用了一陣子覺得真的有感 👀\n${stats(p)}\n你們平常會選哪種？`,
  (p) => `幫大家省點踩雷時間：${short(p.name)}\n${stats(p)}\n有用過的來說說心得？`,
  (p) => `想找${p.keyword || "好用小物"}的可以看看這款👇\n${short(p.name)}\n${stats(p)}`,
];

/** 範本：舊品重推時避開上次用過的開頭 */
export function pickTemplate(p) {
  const used = (p.previous_texts || []).map((t) => t.slice(0, 8));
  const fresh = TEMPLATES.map((f) => f(p)).filter((t) => !used.includes(t.slice(0, 8)));
  const pool = fresh.length ? fresh : TEMPLATES.map((f) => f(p));
  return pool[Math.floor(Math.random() * pool.length)];
}

function stats(p) {
  const s = [];
  if (p.rating) s.push(`評分 ${p.rating}`);
  if (p.sales) s.push(`已售 ${p.sales.toLocaleString()}`);
  if (p.price) s.push(`約 NT$${Math.round(p.price)}`);
  if (p.note) s.push(p.note);
  return s.join("｜") || "評價看了一圈都不錯";
}

export async function writePost(p, cfg) {
  const { copywriter: cw, posting } = cfg;
  let body = null;
  if (cw.provider === "claude" && env("ANTHROPIC_API_KEY")) {
    try {
      body = await claude(p, cw);
    } catch (e) {
      console.log(`[copywriter] Claude 失敗，改用模板：${e.message}`);
    }
  }
  body ||= pickTemplate(p);
  const tags = posting.hashtags.map((t) => `#${t}`).join(" ");
  return [body, "", tags, posting.disclosure].filter((x, i) => i < 3 || x).join("\n").trim().slice(0, posting.max_chars);
}

export const writeReply = (link) => `🔗 商品連結在這：${link}`;

// ── 爆文格式（參考 @pick.n.daily 219 萬瀏覽那篇）─────────────────
//   主文：一句生活情境／吐槽，不提商品、不放價格、不加 hashtag，讓人好奇想看影片或點串文
//   串文第 2 則：一句反轉或笑點 ＋ 連結
//   話題標籤：一個大眾生活話題（男友、失眠、租屋…），不是商品類別
const hookPrompt = (p, moods = []) => `你是台灣 Threads 上很會寫爆文的生活帳號小編，要用「兩則串文」帶出一個商品。
第一則（主文）：一句話，25 字以內。寫一個讓人有共鳴、好奇或想吐槽的生活情境或問題，像朋友在聊天八卦，不像廣告。
  不可以出現商品名、品牌、價格、規格、hashtag；表情符號最多 1 個；不要「推薦」「好物」「必買」這類字。
第二則（後面會接連結）：一句反轉、吐槽或笑點，20 字以內，可加 1～2 個表情符號。不要寫「點連結」「商品在這」「下單」。
話題：一個 Threads 話題，2～6 字，挑會有最多人逛的生活大話題（例如：男友、女友、上班族、租屋、失眠、養貓、媽媽），不是商品類別。
規則：不編造數據、不保證效果、不假裝自己用過。
參考風格（不要照抄）：主文「男友已經玩了三個小時還不睡？」第二則「祝他明天鐵腿！🤣🤣」話題「男友」
商品：${p.name}
${p.keyword ? `分類：${p.keyword}\n` : ""}${p.note ? `賣點：${p.note}\n` : ""}${moods.length ? `迷因圖：第二則會配一張迷因圖，從這些情緒挑一個最搭笑點的：${moods.join("、")}\n` : ""}${previousBlock(p)}只輸出 JSON：{"hook":"…","punchline":"…","topic":"…"${moods.length ? ',"mood":"…"' : ""}}`;

const HOOKS = [
  (k) => [`原來${k}還可以這樣？`, "我也是今天才知道😳"],
  (k) => [`${k}到底要怎麼挑才不會踩雷？`, "先收藏，下次不用再找👇"],
  (k) => [`這個${k}，看完應該會想要一個`, "別說我沒提醒你🤣"],
];

/** 爆文格式：回傳 { text 主文, punchline 串文笑點, topic 話題, mood 迷因情緒 } */
export async function writeHook(p, cfg, moods = []) {
  const cw = cfg.copywriter;
  if (cw.provider === "claude" && env("ANTHROPIC_API_KEY")) {
    try {
      const raw = await askClaude(hookPrompt(p, moods), cw.model, 300);
      const j = JSON.parse(raw.slice(raw.indexOf("{"), raw.lastIndexOf("}") + 1));
      const text = cleanHook(j.hook);
      if (text) return { text, punchline: String(j.punchline || "").trim().slice(0, 80), topic: j.topic || p.keyword || "", mood: j.mood || "" };
    } catch (e) {
      console.log(`[copywriter] 爆文格式失敗，改用範本：${e.message}`);
    }
  }
  const used = (p.previous_texts || []).map((t) => t.slice(0, 6));
  const pool = HOOKS.map((f) => f(p.keyword || "這個"));
  const [text, punchline] = pool.find(([t]) => !used.includes(t.slice(0, 6))) || pool[0];
  return { text, punchline, topic: p.keyword || "", mood: "" };
}

/** 主文保險：拿掉 hashtag 和網址，最多 60 字 */
export function cleanHook(t = "") {
  return String(t).replace(/https?:\/\/\S+/g, "").replace(/#\S+/g, "").replace(/\s+\n/g, "\n").trim().slice(0, 60);
}

/** 串文第 2 則：笑點 ＋ 連結 */
export const writeHookReply = (punchline, link) => [punchline, link].filter(Boolean).join("\n");

async function claude(p, cw) {
  return askClaude(prompt(p, cw.tone), cw.model, 400);
}

/** 共用：丟一段 prompt 給 Claude，回傳純文字 */
export async function askClaude(text, model, maxTokens = 400) {
  const r = await fetch("https://api.anthropic.com/v1/messages", {
    method: "POST",
    headers: {
      "x-api-key": env("ANTHROPIC_API_KEY"),
      "anthropic-version": "2023-06-01",
      "content-type": "application/json",
    },
    body: JSON.stringify({ model, max_tokens: maxTokens, messages: [{ role: "user", content: text }] }),
  });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return (await r.json()).content.map((b) => b.text || "").join("").trim();
}
