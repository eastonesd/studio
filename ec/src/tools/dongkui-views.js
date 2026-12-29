/**
 * dongkui.c 貼文觀看數：發文後 26 小時內的貼文，每小時記一次（主人 115/12/29 要比較 07:00 和 12:00 發文）。
 * 只讀不發文；數字經 gh-relay 存進 Supabase post_views，同一小時重跑不會多一筆。
 * CHECK_ONLY=1：不管發多久，只抓最新一篇印出來，不存；=2：抓最新一篇並存（測整條路通不通）。
 */
import fs from "node:fs";
import { Threads } from "../threads.js";
import { relayViews } from "../relay.js";

const posted = JSON.parse(fs.readFileSync("content/dongkui/posted.json", "utf8"));
const th = new Threads(process.env.DONGKUI_THREADS_TOKEN), now = Date.now();
const all = Object.entries(posted).filter(([id]) => !id.startsWith("_")).sort((a, b) => Date.parse(b[1].at) - Date.parse(a[1].at));
const mode = process.env.CHECK_ONLY || "0", check = mode !== "0";
const list = check ? all.slice(0, 1) : all.filter(([, p]) => now - Date.parse(p.at) < 26 * 3600e3);
const rows = [];
for (const [id, p] of list) {
  const m = await th.insights(p.id);
  rows.push({ post_id: id, posted_at: p.at, views: m.views ?? 0, likes: m.likes ?? 0, replies: m.replies ?? 0, reposts: (m.reposts ?? 0) + (m.quotes ?? 0) });
}
console.log(rows.length ? rows : "目前沒有 26 小時內的貼文");
if (rows.length && mode !== "1") await relayViews(rows);
