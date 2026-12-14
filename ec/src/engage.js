/**
 * 互動：
 *   1. 自動回覆「自己貼文底下」的留言（官方允許、沒有封號風險）
 *   2. 巡邏：用關鍵字找別人的相關貼文，AI 擬留言草稿，放到儀表板，由主人親手去留言
 *
 * 刻意不做「自動到別人貼文留言」：數量固定、時間規律、帶導購目的，正是垃圾訊息偵測的目標。
 */
import * as store from "./storage.js";
import { askClaude } from "./copywriter.js";
import { env } from "./config.js";

const iso = () => new Date().toISOString();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const jitter = (lo, hi) => lo + Math.floor(Math.random() * (hi - lo));
const SKIP = /^\s*SKIP\b/i;
const NO_PERMISSION = /permission|scope|not authorized|\(#10\)|\(#200\)/i;

// ── 1. 自動回覆自己貼文的留言 ─────────────────────────────────

/** 至少兩個文字或數字（只有貼圖表情的不回） */
const hasWords = (t = "") => (t.match(/[\p{L}\p{N}]/gu) || []).length >= 2;

/** 挑出還沒回、不是自己寫的留言（純函式，方便測試） */
export function pendingComments(comments, handled, me) {
  const done = new Set(handled);
  return comments.filter(
    (c) => c.id && !done.has(c.id) && !c.is_reply_owned_by_me && c.username !== me && hasWords(c.text),
  );
}

const replyPrompt = (post, c) => `你是 Threads 帳號的小編，正在回覆「自己貼文」底下的留言。
貼文內容：${post.text.split("\n#")[0].trim()}
商品：${post.name}
留言者 @${c.username} 說：${c.text}
規則：
- 繁體中文，口語、親切、像真人小編，40 字以內
- 針對對方說的話回應；是問題就誠實回答，不確定就說「商品頁上有寫，可以點進去看看」
- 問連結、價格、哪裡買 → 告訴他「連結在留言區第一則」
- 不貼網址、不加 hashtag、不推銷其他商品、不保證效果
- 若留言是廣告、洗版、惡意、看不懂、或只有貼圖表情 → 只輸出 SKIP
只輸出回覆內容。`;

export async function replyToComments(cfg, modes, threads) {
  const ec = cfg.engage || {};
  const state = store.load("engage", { handled: [], log: [] });
  state.status ||= {};
  if (!threads || ec.auto_reply === false) return state;
  if (!env("ANTHROPIC_API_KEY")) {
    state.status.replies = "no_ai";
    console.log("[engage] 沒有 ANTHROPIC_API_KEY，略過自動回覆（範本回覆太像機器人）");
    return save(state);
  }

  const me = await threads.username().catch(() => "");
  const cutoff = Date.now() - (ec.reply_window_days ?? 14) * 864e5;
  const posts = store.load("posts").filter((p) => p.post_id && Date.parse(p.posted_at) >= cutoff);
  let budget = ec.max_replies_per_run ?? 5;
  state.status.replies = "ok";

  for (const post of posts) {
    if (budget <= 0) break;
    let comments;
    try {
      comments = await threads.conversation(post.post_id);
    } catch (e) {
      if (NO_PERMISSION.test(e.message)) {
        state.status.replies = "no_permission";
        console.log("[engage] 權杖缺少 threads_read_replies，請到儀表板的授權頁重新授權一次");
        break;
      }
      console.log(`[engage] 讀取留言失敗 ${post.post_id}：${e.message}`);
      continue;
    }
    for (const c of pendingComments(comments, state.handled, me)) {
      if (budget <= 0) break;
      state.handled.push(c.id);
      let reply = "";
      try {
        reply = (await askClaude(replyPrompt(post, c), cfg.copywriter.model, 200)).trim();
      } catch (e) {
        console.log(`[engage] AI 失敗：${e.message}`);
        state.handled.pop(); // 下次再試
        continue;
      }
      const entry = { post_name: post.name, permalink: post.permalink, username: c.username, comment: c.text, at: iso() };
      if (!reply || SKIP.test(reply)) {
        state.log.push({ ...entry, status: "skipped" });
        continue;
      }
      reply = reply.slice(0, 480);
      if (modes.threads !== "api") {
        state.log.push({ ...entry, reply, status: "draft" });
        continue;
      }
      try {
        await sleep(jitter(15_000, 45_000)); // 不要秒回、也不要固定間隔
        await threads.publishText(reply, c.id);
        state.log.push({ ...entry, reply, status: "replied" });
        budget--;
        console.log(`[engage] ✓ 回覆 @${c.username}`);
      } catch (e) {
        state.handled.pop();
        console.log(`[engage] ✗ 回覆 @${c.username}：${e.message}`);
      }
    }
  }
  return save(state);
}

function save(state) {
  state.updated_at = iso();
  state.handled = state.handled.slice(-2000);
  state.log = state.log.slice(-100);
  store.save("engage", state);
  return state;
}

// ── 2. 巡邏：找別人的貼文，擬留言草稿（不自動發） ───────────────

const ASKING = /[?？]|推薦|求|有人|哪[個款家裡]|請問|怎麼|好用嗎|值得|該買|要買|想買|選哪/;

/** 巡邏關鍵字：設定檔＋佇列商品＋近期貼文的關鍵字，去重 */
export function patrolKeywords(cfg, queue, posts) {
  const extra = cfg.engage?.patrol_keywords || [];
  const fromItems = [...queue, ...posts.slice(-20)].map((x) => x.keyword).filter(Boolean);
  return [...new Set([...extra, ...fromItems])].slice(0, cfg.engage?.patrol_max_keywords ?? 6);
}

/** 為搜尋結果打分並挑選（純函式）：在問問題的優先、越新越好、每個關鍵字最多 2 篇 */
export function rankPatrol(results, { me, seen = [], max = 8, now = Date.now() }) {
  const done = new Set(seen);
  const fresh = results.filter(
    (r) => r.id && !done.has(r.id) && r.username && r.username !== me && !r.is_reply && (r.text || "").length >= 8,
  );
  const scored = fresh
    .map((r) => {
      const ageH = (now - Date.parse(r.timestamp || 0)) / 36e5;
      const score = (ASKING.test(r.text) ? 2 : 0) + (r.has_replies ? 0.5 : 0) + Math.max(0, 1 - ageH / 48);
      return { ...r, score };
    })
    .sort((a, b) => b.score - a.score);
  const perKw = {}, out = [], ids = new Set();
  for (const r of scored) {
    if (ids.has(r.id) || (perKw[r.keyword] || 0) >= 2) continue;
    perKw[r.keyword] = (perKw[r.keyword] || 0) + 1;
    ids.add(r.id);
    out.push(r);
    if (out.length >= max) break;
  }
  return out;
}

const patrolPrompt = (r) => `你是台灣 Threads 上一個愛分享生活好物的一般使用者，要在別人的貼文底下留言。
對方 @${r.username} 的貼文：${r.text}
規則：
- 繁體中文，口語、真誠，60 字以內
- 針對貼文內容回應：回答他的問題、給具體實用的建議、或真心附和
- 不要假裝自己用過某個特定商品，不要編造經驗
- 絕對不放網址、不提蝦皮、不叫人看主頁、不推銷
- 如果貼文和「${r.keyword}」這類生活用品無關、是廣告、或屬於爭議／悲傷／政治話題 → 只輸出 SKIP
只輸出留言內容。`;

export async function patrol(cfg, threads, queue, { force = false } = {}) {
  const ec = cfg.engage || {};
  const state = store.load("patrol", { items: [], seen: [] });
  if (!threads || ec.patrol === false) return state;
  const hours = (Date.now() - Date.parse(state.updated_at || 0)) / 36e5;
  if (!force && hours < (ec.patrol_every_hours ?? 20)) return state;
  if (!env("ANTHROPIC_API_KEY")) {
    console.log("[patrol] 沒有 ANTHROPIC_API_KEY，略過巡邏");
    return state;
  }

  const me = await threads.username().catch(() => "");
  const keywords = patrolKeywords(cfg, queue, store.load("posts"));
  const since = Math.floor((Date.now() - 48 * 36e5) / 1000);
  let results = [], own = 0, status = "ok";
  for (const kw of keywords) {
    try {
      const found = await threads.search(kw, { since, limit: 25 });
      own += found.filter((r) => r.username === me).length;
      results.push(...found.map((r) => ({ ...r, keyword: kw })));
    } catch (e) {
      status = NO_PERMISSION.test(e.message) ? "no_permission" : `error: ${e.message}`;
      console.log(`[patrol] 搜尋「${kw}」失敗：${e.message}`);
      if (status === "no_permission") break;
    }
  }
  const others = results.filter((r) => r.username && r.username !== me);
  if (status === "ok" && !others.length) status = own ? "not_approved" : "no_results";

  const picked = rankPatrol(results, { me, seen: state.seen, max: ec.patrol_max_drafts ?? 8 });
  const items = [];
  for (const r of picked) {
    state.seen.push(r.id);
    try {
      const draft = (await askClaude(patrolPrompt(r), cfg.copywriter.model, 250)).trim();
      if (!draft || SKIP.test(draft)) continue;
      items.push({
        id: r.id, keyword: r.keyword, username: r.username, permalink: r.permalink,
        text: r.text.slice(0, 300), timestamp: r.timestamp, draft: draft.slice(0, 480),
      });
    } catch (e) {
      console.log(`[patrol] AI 失敗：${e.message}`);
    }
  }
  const out = { updated_at: iso(), status, keywords, items, seen: state.seen.slice(-3000) };
  store.save("patrol", out);
  console.log(`[patrol] 關鍵字 ${keywords.length} 個、找到別人的貼文 ${others.length} 篇、擬好草稿 ${items.length} 則（${status}）`);
  return out;
}
