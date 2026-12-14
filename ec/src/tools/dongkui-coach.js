/**
 * dongkui.c 經營教練（115/12/09，主人要求）：
 *   MODE=scout  每天早上：關鍵字找別人在聊保險/理賠/住院/車禍的串文，AI 擬 60–120 字回覆草稿，私訊主人 Discord。
 *               只擬草稿，絕不自動留言（自動到別人串文留言是垃圾訊息行為，會被限流或停權）。
 *   MODE=weekly 每週日晚上：自己過去 7 天的主文與回覆成效（瀏覽、讚、回覆、轉發），前 3 名＋下週建議，私訊主人。
 * 結果不寫進 repo（repo 公開，別人的貼文與草稿不能放這裡）；用 GitHub OIDC 交給 Supabase gh-relay 轉私訊。
 * 權杖：DONGKUI_THREADS_TOKEN、ANTHROPIC_API_KEY
 */
import { Threads } from "../threads.js";
import { askClaude } from "../copywriter.js";
import { relay } from "../relay.js";
import { checkCompliance, describe } from "../compliance.js";

const MODE = process.env.MODE || "scout";
const MODEL = "claude-sonnet-5-5";
const KEYWORDS = ["理賠", "住院", "醫療險", "實支實付", "保險推薦", "車禍", "強制險", "癌症險", "意外險", "長照", "保單健檢", "保費"];

const th = new Threads(process.env.DONGKUI_THREADS_TOKEN);
const me = await th.username();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const draftPrompt = (p) => `你是台灣保險經紀人「東逵」（帳號 @${me}），在 Threads 經營「理賠真實故事、家庭財務、保單實用知識」。
現在要在別人的串文底下留一則回覆。目標：提供真正有用的實戰經驗，讓路人願意停下來看、點進主頁。

規則：
- 60～120 個中文字，口語、像一般人聊天，不用條列、不用 hashtag、不加表情符號以外的符號裝飾
- 先接住對方的處境，再給一個具體、可做的建議或經驗（例如要準備哪份文件、哪個條款要注意）
- 絕對不推銷、不提任何保險商品名稱、不留聯絡方式、不叫人私訊、不說「我是業務」
- 不保證能理賠、不批評特定保險公司、不給投資建議
- 如果貼文跟保險/理賠/家庭財務無關、是廣告、是在吵架、是政治、或是有人過世等悲傷事件 → 只輸出 SKIP

貼文作者：@${p.username}
貼文內容：
${p.text}

只輸出回覆本文（或 SKIP）。`;

// demo=true：給 Meta 審核錄影用（MODE=demo）。審核通過前只搜得到自己的貼文，所以自己的貼文也列入、時間放寬到 30 天，標題中英對照
async function scout(demo = false) {
  const since = Math.floor(Date.now() / 1000) - (demo ? 30 * 86400 : 36 * 3600);
  const seen = new Set(), found = [];
  let ownOnly = true, errors = 0;
  for (const kw of KEYWORDS) {
    try {
      const rows = await th.search(kw, { since, limit: 25 });
      for (const r of rows) {
        if (r.username !== me) ownOnly = false;
        if (seen.has(r.id) || (!demo && r.username === me) || r.is_reply || (r.text || "").length < 30) continue;
        seen.add(r.id);
        found.push({ ...r, kw });
      }
    } catch (e) { errors++; console.log(`[scout] ${kw}: ${e.message}`); }
    await sleep(800);
  }
  if (!found.length) {
    const why = errors === KEYWORDS.length ? "關鍵字搜尋權限還沒開（threads_keyword_search）。"
      : ownOnly ? "Meta 還沒核准「關鍵字搜尋」進階權限，目前只搜得到自己的貼文。"
      : "這 36 小時內沒有找到合適的串文。";
    return relay(`🧭 **dongkui.c 今日回覆候選**\n今天沒有候選串文：${why}`);
  }
  // 有人回覆的串優先（討論正熱），其次越新越前
  found.sort((a, b) => (b.has_replies ? 1 : 0) - (a.has_replies ? 1 : 0) || Date.parse(b.timestamp) - Date.parse(a.timestamp));
  const picks = [];
  for (const p of found.slice(0, 12)) {
    if (picks.length >= 5) break;
    try {
      const d = await askClaude(draftPrompt(p), MODEL, 400);
      if (!d || /^\s*SKIP\b/i.test(d)) continue;
      const draft = d.replace(/^["「]|["」]$/g, "");
      const cc = checkCompliance(draft);
      if (!cc.ok) { console.log(`[compliance] 草稿踩線，丟掉：${describe(cc)}`); continue; }
      picks.push({ ...p, draft, warn: describe(cc) });
    } catch (e) { console.log(`[draft] ${e.message}`); }
  }
  if (!picks.length) return relay("🧭 **dongkui.c 今日回覆候選**\n找到的串文都不適合回（廣告、離題或敏感話題），今天休息。");
  const blocks = picks.map((p, i) =>
    `**${i + 1}. @${p.username}**（關鍵字：${p.kw}）\n> ${(p.text || "").replace(/\s+/g, " ").slice(0, 120)}…\n${p.permalink}\n✏️ 草稿：\n${p.draft}${p.warn ? `\n🛡️ 合規提醒：\n${p.warn}` : ""}`);
  if (demo) return relay(`🧭 **Reply candidates for @${me} / 今日回覆候選**（${picks.length}）\nFound by threads_keyword_search. The owner reads each post and, if useful, replies manually in the Threads app. Nothing is posted automatically.\n找到的串文由本人閱讀後，自行在 Threads 手動回覆；系統不會自動留言。\n\n${blocks.join("\n\n")}`);
  await relay(`🧭 **dongkui.c 今日回覆候選**（${picks.length} 篇）\n挑 3 篇以上，用自己的話改一改再去回，別整段照貼。\n\n${blocks.join("\n\n")}`);
}

async function weekly() {
  const since = Date.now() - 7 * 864e5;
  const fields = "id,text,timestamp,permalink,is_reply";
  const posts = (await th.mine("threads", fields)).filter((p) => Date.parse(p.timestamp) >= since);
  let replies = [];
  try { replies = (await th.mine("replies", fields)).filter((p) => Date.parse(p.timestamp) >= since); } catch (e) { console.log(`[replies] ${e.message}`); }
  const all = [...posts.map((p) => ({ ...p, kind: "主文" })), ...replies.map((p) => ({ ...p, kind: "回覆" }))];
  for (const p of all) { try { p.m = await th.insights(p.id); } catch { p.m = {}; } await sleep(300); }
  const sum = (k) => all.reduce((s, p) => s + (p.m?.[k] || 0), 0);
  let followers = "";
  try { followers = String(await th.followers()); } catch { /* 沒有權限就略過 */ }
  const top = [...all].sort((a, b) => (b.m?.views || 0) - (a.m?.views || 0)).slice(0, 3);
  const line = (p) => `・${p.kind}｜👁 ${p.m?.views ?? 0}　❤️ ${p.m?.likes ?? 0}　💬 ${p.m?.replies ?? 0}　🔁 ${p.m?.reposts ?? 0}\n　${(p.text || "").replace(/\s+/g, " ").slice(0, 40)}… ${p.permalink || ""}`;
  let advice = "";
  if (all.length) {
    try {
      advice = await askClaude(`以下是 Threads 帳號 @${me}（保險經紀人，主題：理賠故事、家庭財務、保單知識）過去 7 天每篇主文與回覆的成效。
請用繁體中文給下週 3 條具體建議（每條一句，30 字內），依據 Meta 官方說法：回覆也會被推薦給非粉絲、系統看「會不會停下來看」、留言要推進討論、主題要聚焦。
不要客套、不要重複數據。
${all.map((p) => `${p.kind}｜views ${p.m?.views ?? 0} likes ${p.m?.likes ?? 0} replies ${p.m?.replies ?? 0}｜${(p.text || "").replace(/\s+/g, " ").slice(0, 60)}`).join("\n")}`, MODEL, 300);
    } catch (e) { console.log(`[advice] ${e.message}`); }
  }
  await relay([
    `📊 **dongkui.c 本週成效**（近 7 天）`,
    `主文 ${posts.length} 篇・回覆 ${replies.length} 則・總瀏覽 ${sum("views")}・讚 ${sum("likes")}・留言 ${sum("replies")}${followers ? `・目前追蹤 ${followers}` : ""}`,
    all.length ? `\n**瀏覽前 3 名**\n${top.map(line).join("\n")}` : "\n這週還沒有主文或回覆。",
    advice ? `\n**下週建議**\n${advice}` : "",
  ].filter(Boolean).join("\n"));
}

// MODE=probe：只檢查關鍵字搜尋權限，日誌只印數量（repo 公開，不印別人的貼文）
async function probe() {
  const since = Math.floor(Date.now() / 1000) - 36 * 3600;
  for (const kw of KEYWORDS.slice(0, 4)) {
    try {
      const rows = await th.search(kw, { since, limit: 25 });
      console.log(`[probe] ${kw}: ${rows.length} 筆，其中別人的 ${rows.filter((r) => r.username !== me).length} 筆`);
    } catch (e) { console.log(`[probe] ${kw}: 錯誤 ${String(e.message).slice(0, 160)}`); }
    await sleep(800);
  }
}

await (MODE === "weekly" ? weekly() : MODE === "probe" ? probe() : MODE === "demo" ? scout(true) : scout());
