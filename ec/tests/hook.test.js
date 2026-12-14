import { test } from "node:test";
import assert from "node:assert/strict";
import { writeHook, cleanHook, writeHookReply } from "../src/copywriter.js";
import { topicParam } from "../src/threads.js";

const cfg = { copywriter: { provider: "claude", model: "m" } };

test("爆文格式：AI 回 JSON → 主文一句、笑點、話題", async () => {
  process.env.ANTHROPIC_API_KEY = "x";
  const orig = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ content: [{ text: '好的：{"hook":"男友已經玩了三個小時還不睡？ #好物","punchline":"祝他明天鐵腿！🤣🤣","topic":"男友"}' }] }) });
  const h = await writeHook({ name: "投影跑酷機", keyword: "體感遊戲" }, cfg);
  globalThis.fetch = orig;
  delete process.env.ANTHROPIC_API_KEY;
  assert.equal(h.text, "男友已經玩了三個小時還不睡？");
  assert.equal(h.punchline, "祝他明天鐵腿！🤣🤣");
  assert.equal(h.topic, "男友");
});

test("爆文格式：沒有 AI 時用範本，主文不含商品名與 hashtag，重推換開頭", async () => {
  const p = { name: "SL光速頂級無塵艙滿版玻璃保護貼", keyword: "保護貼" };
  const a = await writeHook(p, cfg);
  assert.ok(!a.text.includes("SL光速") && !a.text.includes("#"));
  const b = await writeHook({ ...p, previous_texts: [a.text] }, cfg);
  assert.notEqual(b.text.slice(0, 6), a.text.slice(0, 6));
});

test("主文保險與串文組合", () => {
  assert.equal(cleanHook("看這個 https://x.tw/a #好物推薦"), "看這個");
  assert.equal(writeHookReply("祝他明天鐵腿！", "https://s.shopee.tw/x"), "祝他明天鐵腿！\nhttps://s.shopee.tw/x");
});

test("話題標籤：去掉 # 與不允許的字元，空的就不送", () => {
  assert.deepEqual(topicParam("#男友"), { topic_tag: "男友" });
  assert.deepEqual(topicParam("A&B. C"), { topic_tag: "ABC" });
  assert.deepEqual(topicParam(""), {});
});

import { pickMeme, memeUrl, loadMemes } from "../src/memes.js";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

test("迷因圖庫：資料夾＝情緒，挑對應情緒、避開最近用過的", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "memes-"));
  for (const [m, f] of [["幸災樂禍", "a.jpg"], ["幸災樂禍", "b.png"], ["崩潰", "c.jpg"], ["崩潰", "readme.txt"]]) {
    fs.mkdirSync(path.join(dir, m), { recursive: true });
    fs.writeFileSync(path.join(dir, m, f), "x");
  }
  const lib = loadMemes(dir);
  assert.deepEqual(lib["崩潰"], ["崩潰/c.jpg"]);
  assert.equal(pickMeme(lib, "幸災樂禍", ["幸災樂禍/a.jpg"]), "幸災樂禍/b.png");
  assert.equal(pickMeme(lib, "不存在", ["幸災樂禍/a.jpg", "幸災樂禍/b.png"]), "崩潰/c.jpg");
  assert.equal(pickMeme({}, "崩潰"), null);
  assert.ok(memeUrl("幸災樂禍/b.png").endsWith("/memes/%E5%B9%B8%E7%81%BD%E6%A8%82%E7%A6%8D/b.png"));
});
