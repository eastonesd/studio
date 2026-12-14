import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { checkCompliance } from "../src/compliance.js";

const blocked = (t) => checkCompliance(t).blocks.map((h) => h.id);
const warned = (t) => checkCompliance(t).warns.map((h) => h.id);

test("明確違規會擋下", () => {
  assert.ok(blocked("這張儲蓄險保證獲利").includes("guarantee"));
  assert.ok(blocked("報酬打敗定存").includes("vs-deposit"));
  assert.ok(blocked("宣告利率 2.5% 很漂亮").includes("return-figure"));
  assert.ok(blocked("富邦這張美元保單很好").includes("named-product"));
  assert.ok(blocked("這張快停售了！").includes("urgency"));
  assert.ok(blocked("客戶說：謝謝你幫我賺了 10%！").includes("testimonial-return"));
  assert.ok(blocked("教你怎麼節稅").includes("tax-word"));
  assert.ok(blocked("存錢也要抗通膨").includes("inflation"));
});

test("灰色地帶只提醒", () => {
  assert.deepEqual(blocked("如果有不懂的地方，我免費幫妳保單健診"), []);
  assert.ok(warned("如果有不懂的地方，我免費幫妳保單健診").includes("free-checkup"));
  assert.ok(warned("有問題私訊我").includes("dm-me"));
  assert.ok(warned("#理財 #保單健診").includes("invest-tags"));
});

test("一般理賠知識不會誤擋", () => {
  const ok = "很多人不知道：保險理賠的請求權時效是兩年（保險法第 65 條），門診手術也可能可以賠。";
  assert.equal(checkCompliance(ok).ok, true);
  assert.deepEqual(warned(ok), []);
});

test("排程中的 dongkui.c 貼文全部合規", () => {
  const queue = JSON.parse(fs.readFileSync("content/dongkui/queue.json", "utf8"));
  for (const p of queue) {
    const r = checkCompliance(p.text);
    assert.equal(r.ok, true, `${p.id} 有違規字眼：${r.blocks.map((h) => h.hit).join("、")}`);
  }
});
