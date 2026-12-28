/**
 * 防重複發文：發之前先看帳號上是不是已經有同一篇（平台才是準的，我們自己的紀錄可能沒存到）。
 * 查不到（API 出錯）就丟錯誤、不發：寧可晚發，不要發兩次。
 */
// 空白和「#」不比：脆會把話題標籤的 # 拿掉（115/12/28 用真帳號驗過）
const norm = (s) => String(s || "").normalize("NFC").replace(/[\s#＃]+/g, "");

/** 最近 hours 小時內，帳號上文字相同的主文；沒有就回 null */
export async function findPosted(threads, text, { hours = 72, now = Date.now() } = {}) {
  const want = norm(text);
  if (!want) return null;
  const mine = await threads.mine("threads", "id,text,permalink,timestamp");
  return mine.find((m) => norm(m.text) === want && now - Date.parse(m.timestamp) < hours * 3600e3) || null;
}
