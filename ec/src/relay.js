// GitHub Actions → Supabase gh-relay → 主人 Discord 私訊（用 GitHub OIDC 驗證，repo 裡不放任何密鑰）
// workflow 需要 permissions: id-token: write；本機執行時直接印出。
const RELAY = "https://kocyedkngpxckixtudku.supabase.co/functions/v1/gh-relay";
export async function relay(text) {
  const { ACTIONS_ID_TOKEN_REQUEST_URL: u, ACTIONS_ID_TOKEN_REQUEST_TOKEN: t } = process.env;
  if (!u || !t) { console.log(text); return; }
  const { value } = await (await fetch(`${u}&audience=eastone-relay`, { headers: { Authorization: `Bearer ${t}` } })).json();
  const r = await fetch(RELAY, { method: "POST", headers: { Authorization: `Bearer ${value}`, "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
  console.log("relay", r.status, await r.text());
}
