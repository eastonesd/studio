// 同一篇不能發兩次：用假的 Threads 跑真正的發文程式（115/12/28）
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, cpSync, symlinkSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const EC = resolve(import.meta.dirname, "..");
const MOCK = `
import fs from "node:fs";
const F = process.env.FAKE_WALL, load = () => JSON.parse(fs.readFileSync(F, "utf8"));
const ok = (b) => new Response(JSON.stringify(b)), bad = () => new Response(JSON.stringify({ error: { message: "壞了" } }), { status: 500 });
const st = globalThis.setTimeout; globalThis.setTimeout = (f, ms, ...a) => st(f, 0, ...a);
globalThis.fetch = async (u, o = {}) => {
  const url = new URL(u), w = load(), path = url.pathname, q = url.searchParams;
  if (o.method === "HEAD") return new Response("");
  if (path.endsWith("/threads_publish")) {
    const d = w.box[q.get("creation_id")]; w.n++;
    if (process.env.FAIL_PUBLISH_AT === String(w.n)) { fs.writeFileSync(F, JSON.stringify(w)); return bad(); }
    const id = "p" + w.n; w.wall.unshift({ id, text: d.text.replace("#", ""), reply_to: d.reply_to_id, permalink: "https://x/" + id, timestamp: new Date().toISOString() });
    fs.writeFileSync(F, JSON.stringify(w));
    return process.env.LOSE_REPLY_AT === String(w.n) ? bad() : ok({ id });
  }
  if (path.endsWith("/threads") && o.method === "POST") { const id = "c" + Object.keys(w.box).length; w.box[id] = Object.fromEntries(q); fs.writeFileSync(F, JSON.stringify(w)); return ok({ id }); }
  if (path.endsWith("/threads")) return process.env.FAIL_LIST ? bad() : ok({ data: w.wall.filter((x) => !x.reply_to) });
  if (path.endsWith("/conversation")) return ok({ data: w.wall.filter((x) => x.reply_to).map((x) => ({ ...x, is_reply_owned_by_me: true })) });
  if (path.endsWith("/me")) return ok({ username: "ambition._6268" });
  return ok({ permalink: "https://x/y", status: "FINISHED" });
};`;

function box() {
  const d = mkdtempSync(join(tmpdir(), "norepeat-"));
  cpSync(join(EC, "src"), join(d, "src"), { recursive: true });
  for (const f of ["package.json", "config.yaml"]) cpSync(join(EC, f), join(d, f));
  if (existsSync(join(EC, "node_modules"))) symlinkSync(join(EC, "node_modules"), join(d, "node_modules"));
  writeFileSync(join(d, "mock.mjs"), MOCK); writeFileSync(join(d, "wall.json"), JSON.stringify({ n: 0, box: {}, wall: [] }));
  mkdirSync(join(d, "content/dongkui"), { recursive: true });
  const at = new Date(Date.now() - 60e3).toISOString();
  writeFileSync(join(d, "content/dongkui/queue.json"), JSON.stringify([{ id: "a", at, text: "第一篇\n內容 #理賠客棧" }, { id: "b", at, text: "第二篇內容" }]));
  writeFileSync(join(d, "content/dongkui/posted.json"), JSON.stringify({ _refreshed: new Date().toISOString() }));
  const run = (args, env = {}) => { try { execFileSync("node", ["--import", "./mock.mjs", ...args], { cwd: d, env: { ...process.env, FAKE_WALL: join(d, "wall.json"), DONGKUI_THREADS_TOKEN: "x", THREADS_ACCESS_TOKEN: "x", ...env }, stdio: "pipe" }); return true; } catch (e) { return false; } };
  const json = (f) => JSON.parse(readFileSync(join(d, f), "utf8"));
  return { d, run, json, main: () => json("wall.json").wall.filter((x) => !x.reply_to).map((x) => x.text) };
}
const DK = ["src/tools/dongkui-post.js"], EMPTY = JSON.stringify({ _refreshed: new Date().toISOString() });

test("正常：兩篇各發一次，再跑一次不會重發", () => {
  const b = box(); assert.ok(b.run(DK)); assert.ok(b.run(DK));
  assert.equal(b.main().length, 2); assert.equal(b.json("content/dongkui/posted.json").a.url, "https://x/y");
});
test("拿到舊紀錄再跑：帳號上已經有了，不重發，並補回紀錄", () => {
  const b = box(); assert.ok(b.run(DK));
  writeFileSync(join(b.d, "content/dongkui/posted.json"), EMPTY);
  assert.ok(b.run(DK)); assert.equal(b.main().length, 2); assert.ok(b.json("content/dongkui/posted.json").b.id);
});
test("第二篇失敗：第一篇的紀錄已經存好，重跑只補第二篇", () => {
  const b = box(); assert.equal(b.run(DK, { FAIL_PUBLISH_AT: "2" }), false);
  assert.ok(b.json("content/dongkui/posted.json").a); assert.ok(b.run(DK)); assert.equal(b.main().length, 2);
});
test("其實發出去了但沒收到回覆：重跑不會再發", () => {
  const b = box(); assert.equal(b.run(DK, { LOSE_REPLY_AT: "1" }), false); assert.ok(b.run(DK)); assert.equal(b.main().length, 2);
});
test("查不到帳號現況：不發", () => { const b = box(); assert.equal(b.run(DK, { FAIL_LIST: "1" }), false); assert.equal(b.main().length, 0); });
test("帶貨片：留言失敗後重跑，主文只有一則、留言補上", () => {
  const b = box(); mkdirSync(join(b.d, "promo")); mkdirSync(join(b.d, "dashboard/data"), { recursive: true });
  writeFileSync(join(b.d, "config.yaml"), readFileSync(join(b.d, "config.yaml"), "utf8").replace(/paused: true/, "paused: false"));
  writeFileSync(join(b.d, "promo/x.json"), JSON.stringify({ slug: "x", account: "ambition._6268", name: "n", link: "l", video_url: "https://v/a.mp4", text: "主文", reply: "留言", approved_at: "2026-01-01", post_at: "2026-01-01T00:00:00Z" }));
  assert.equal(b.run(["src/tools/promo-post.js", "--due"], { FAIL_PUBLISH_AT: "2" }), false);
  assert.equal(b.main().length, 1); assert.equal(b.json("dashboard/data/posts.json").length, 1);
  writeFileSync(join(b.d, "dashboard/data/posts.json"), "[]");          // 紀錄整份沒存到的最壞情況
  assert.ok(b.run(["src/tools/promo-post.js", "--due"]));
  const w = b.json("wall.json").wall; assert.equal(w.filter((x) => !x.reply_to).length, 1); assert.equal(w.filter((x) => x.reply_to).length, 1);
});
