import { test } from "node:test";
import assert from "node:assert/strict";
import { pendingComments, rankPatrol, patrolKeywords } from "../src/engage.js";

test("自動回覆：略過自己的留言、已回過的、太短的", () => {
  const cs = [
    { id: "1", username: "me", text: "🔗 商品連結在這", is_reply_owned_by_me: true },
    { id: "2", username: "amy", text: "這個會壓眼睛嗎？" },
    { id: "3", username: "bob", text: "好看" },
    { id: "4", username: "cat", text: "👍" },
  ];
  assert.deepEqual(pendingComments(cs, ["3"], "me").map((c) => c.id), ["2"]);
});

test("巡邏：排除自己與看過的，發問的優先，每個關鍵字最多 2 篇", () => {
  const now = Date.parse("2026-12-03T10:00:00Z");
  const t = (h) => new Date(now - h * 36e5).toISOString();
  const rs = [
    { id: "a", username: "me", text: "我自己的眼罩貼文啦啦", keyword: "眼罩", timestamp: t(1) },
    { id: "b", username: "u1", text: "最近一直失眠，眼罩有推薦的嗎？", keyword: "眼罩", timestamp: t(30) },
    { id: "c", username: "u2", text: "今天買了新的眼罩好開心", keyword: "眼罩", timestamp: t(1) },
    { id: "d", username: "u3", text: "眼罩戴著睡真的有差欸", keyword: "眼罩", timestamp: t(2) },
    { id: "e", username: "u4", text: "手機殼哪個牌子比較耐摔", keyword: "手機殼", timestamp: t(5) },
    { id: "f", username: "u5", text: "看過的那篇貼文內容很長", keyword: "手機殼", timestamp: t(1) },
  ];
  const out = rankPatrol(rs, { me: "me", seen: ["f"], now });
  assert.ok(!out.some((r) => ["a", "f"].includes(r.id)));
  assert.deepEqual(out.slice(0, 2).map((r) => r.id).sort(), ["b", "e"]); // 兩篇都在發問
  assert.equal(out.filter((r) => r.keyword === "眼罩").length, 2);
  assert.ok(out.some((r) => r.id === "e"));
});

test("巡邏關鍵字：設定檔優先、去重、有上限", () => {
  const cfg = { engage: { patrol_keywords: ["失眠"], patrol_max_keywords: 3 } };
  const kws = patrolKeywords(cfg, [{ keyword: "保護貼" }, { keyword: "失眠" }], [{ keyword: "眼罩" }, { keyword: "手機殼" }]);
  assert.deepEqual(kws, ["失眠", "保護貼", "眼罩"]);
});
