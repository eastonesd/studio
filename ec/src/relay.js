// GitHub Actions → Supabase gh-relay → 主人 Discord 私訊（用 GitHub OIDC 驗證，repo 裡不放任何密鑰）
// workflow 需要 permissions: id-token: write；本機執行時直接印出。
const RELAY = "https://czjfgvyevbaputokstdv.supabase.co/functions/v1/gh-relay";
export const relay = (text) => send({ text });
// 貼文每小時觀看數：存進 Supabase post_views（115/12/29 發文時間測試）
export const relayViews = (views) => send({ views });
async function send(body) {
  const { ACTIONS_ID_TOKEN_REQUEST_URL: u, ACTIONS_ID_TOKEN_REQUEST_TOKEN: t } = process.env;
  if (!u || !t) { console.log(body.text ?? JSON.stringify(body)); return; }
  const { value } = await (await fetch(`${u}&audience=eastone-relay`, { headers: { Authorization: `Bearer ${t}` } })).json();
  const r = await fetch(RELAY, { method: "POST", headers: { Authorization: `Bearer ${value}`, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  console.log("relay", r.status, await r.text());
  if (body.views && !r.ok) throw new Error(`觀看數沒存到（${r.status}）`);
}
