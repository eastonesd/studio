/**
 * dongkui.c（東逵個人帳號）排程發文：讀 content/dongkui/queue.json，時間到的貼文發到脆。
 * - 只發「到點後 6 小時內」的貼文，避免排程停擺後一次補發一堆
 * - 發過的記在 content/dongkui/posted.json（貼文 ID、網址），不會重發
 * - 每 7 天延長一次 token（長效 token 60 天到期），新 token 寫進 .new-token 由 workflow 存回 Secrets
 * - 發文前先過合規檢查（src/compliance.js）：踩線（⛔）的不發、私訊主人；灰色地帶（⚠️）照發但私訊提醒（115/12/10）
 * 權杖：DONGKUI_THREADS_TOKEN（與蝦皮機器人的 THREADS_ACCESS_TOKEN 分開）
 */
import fs from "node:fs";
import { Threads } from "../threads.js";
import { checkCompliance, describe } from "../compliance.js";
import { relay } from "../relay.js";

const DIR = "content/dongkui";
const queue = JSON.parse(fs.readFileSync(`${DIR}/queue.json`, "utf8"));
const posted = JSON.parse(fs.readFileSync(`${DIR}/posted.json`, "utf8"));
const token = process.env.DONGKUI_THREADS_TOKEN;
if (!token) { console.error("缺少 DONGKUI_THREADS_TOKEN"); process.exit(1); }
const th = new Threads(token);
if (process.env.CHECK_ONLY === "1") { console.log("✓ 已連上脆帳號：@" + (await th.username())); process.exit(0); }
const now = Date.now(), WINDOW = 6 * 3600e3;

const due = queue.filter((p) => !posted[p.id] && Date.parse(p.at) <= now && now - Date.parse(p.at) < WINDOW);
console.log(`排程 ${queue.length} 篇，這次要發 ${due.length} 篇`);
for (const p of due) {
  if (p.text.length > 500) { console.error(`✗ ${p.id} 超過 500 字（${p.text.length}），略過`); continue; }
  const cc = checkCompliance(p.text);
  if (!cc.ok) {
    console.error(`✗ ${p.id} 合規檢查沒過，不發`);
    await relay(`🛡️ **dongkui.c 貼文被攔下**：${p.id}\n這篇有踩線字眼，我先不發。改好之後跟亞瑟說一聲。\n${describe(cc)}`);
    continue;
  }
  if (cc.warns.length) await relay(`🛡️ **dongkui.c 合規提醒**：${p.id} 照常發出，但有灰色地帶：\n${describe(cc)}`);
  const id = await th.publishText(p.text, null, { topic: p.topic });
  posted[p.id] = { id, at: new Date().toISOString(), url: await th.permalink(id) };
  console.log(`✓ ${p.id} 已發：${posted[p.id].url}`);
}

const last = posted._refreshed ? Date.parse(posted._refreshed) : 0;
if (now - last > 7 * 86400e3) {
  const t = await th.refreshToken();
  if (t) { fs.writeFileSync(".new-token", t); posted._refreshed = new Date().toISOString(); console.log("✓ token 已延長"); }
  else console.log("！token 延長失敗（下次再試）");
}
fs.writeFileSync(`${DIR}/posted.json`, JSON.stringify(posted, null, 1) + "\n");
