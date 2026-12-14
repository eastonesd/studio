/**
 * 保險招攬合規檢查（115/12/10，主人要求）：dongkui.c 每篇貼文、每則回覆草稿，發出前先過一遍。
 * 依據：保險業招攬廣告自律規範第 4、4-1 條、業務員管理規則第 15 條（文宣須經公司核可）。
 *   block：明確踩線，不發（保證獲利、跟定存比、報酬數字、點名商品、急迫促銷、客戶報酬見證、主人禁語）
 *   warn ：灰色地帶，標出來給主人看（免費健診、私訊諮詢、理財投資標籤、誇大用語）
 * 這是第一道把關，不是法律意見；灰色地帶以信安法遵書面答覆為準。
 */

const INSURERS = "富邦|國泰|南山|新光|台灣人壽|台壽|全球人壽|遠雄|三商美邦|凱基|安聯|保誠|宏泰|元大人壽|第一金人壽|合庫人壽|合作金庫人壽|法國巴黎|中國人壽|友邦|安達|台銀人壽|保德信|康健|新安東京|和泰|明台|兆豐產險|旺旺友聯|泰安|華南產險|臺灣產物|第一產物|國華";
const PRODUCTS = "儲蓄險|增額終身|美元保單|利變型|利率變動型|投資型|年金險|類全委|還本型|分紅保單";

export const RULES = [
  // ── block：明確違規 ──
  { id: "guarantee", level: "block", re: /保證.{0,6}(獲利|賺|收益|報酬|保本|領回|配息)|穩賺|穩穩賺|不會賠|不賠錢|零風險|無風險|保本保息/, why: "保證獲利或保本（自律規範：不得使人誤信能保證本金安全或保證獲利）" },
  { id: "vs-deposit", level: "block", re: /(打敗|贏過|勝過|優於|高於|比|強過|好過).{0,8}(定存|銀行存款)|(定存|銀行存款).{0,8}(還高|更高|不如|輸|比不上|好太多)/, why: "跟定存或銀行存款比較（自律規範第 4 條第 2 款）" },
  { id: "return-figure", level: "block", re: /(報酬率?|年化|IRR|利率|宣告利率|預定利率|收益率?|配息率?|分紅率?|賺了?)[^\n]{0,10}\d+(\.\d+)?\s*[%％]|\d+(\.\d+)?\s*[%％][^\n]{0,6}(報酬|年化|利率|收益|配息|分紅)/, why: "出現報酬率、利率等數字（只能用公司核可的文宣）" },
  { id: "named-product", level: "block", re: new RegExp(`(${INSURERS})[^\\n]{0,12}(${PRODUCTS}|這張|商品|保單)`), why: "點名特定保險公司的商品（網路上不得透露足以辨別特定商品的內容）" },
  { id: "urgency", level: "block", re: /快停售|即將停售|停售前|要停售|最後機會|錯過就沒|限時加碼|趕快買|搶購/, why: "急迫促銷特定商品" },
  { id: "testimonial-return", level: "block", re: /(幫我|讓我|害我)?賺了?[^\n]{0,4}\d+|謝謝.{0,12}(賺|報酬|獲利)|還好有買.{0,10}(儲蓄|保單)/, why: "客戶報酬見證（等同認可保證獲利、以過去績效暗示未來）" },
  { id: "tax-word", level: "block", re: /節稅/, why: "主人禁語：對外不說「節稅」" },
  { id: "inflation", level: "block", re: /抗通膨|對抗通膨|打敗通膨/, why: "以抗通膨作為商品訴求（主管機關點名的不當話術）" },

  // ── warn：灰色地帶，主人決定 ──
  { id: "free-checkup", level: "warn", re: /免費.{0,6}(健診|健檢|試算|規劃|諮詢)/, why: "「免費健診／試算」可能被認定為招攬誘因，待信安法遵確認" },
  { id: "dm-me", level: "warn", re: /私訊我|私我|密我|加我賴|加我line|找我諮詢|歡迎諮詢|留言.{0,4}(\+1|我傳|給你)/i, why: "邀請私訊或留言索取資料，容易被認定為招攬" },
  { id: "invest-tags", level: "warn", re: /#(理財|投資|儲蓄|保單健診|理財規劃|財富自由)/, why: "理財／投資類標籤容易被同業當成檢舉線索" },
  { id: "superlative", level: "warn", re: /最便宜|最划算|最好的保單|第一名|CP值最高|全台最/, why: "誇大或比較用語" },
  { id: "product-word", level: "warn", re: new RegExp(PRODUCTS), why: "提到商品類型；只能談觀念，不能談特定商品的特色" },
  { id: "rate-word", level: "warn", re: /宣告利率|預定利率|報酬率|年化/, why: "提到利率／報酬字眼，確認沒有暗示特定商品收益" },
];

/** 檢查一段文字。回傳 { ok, blocks, warns }；ok=false 代表有 block，不能發。 */
export function checkCompliance(text = "") {
  const t = String(text);
  const hits = [];
  for (const r of RULES) {
    const m = t.match(r.re);
    if (m) hits.push({ id: r.id, level: r.level, why: r.why, hit: m[0] });
  }
  const blocks = hits.filter((h) => h.level === "block");
  const warns = hits.filter((h) => h.level === "warn");
  return { ok: blocks.length === 0, blocks, warns };
}

/** 給 Discord 看的一行摘要。 */
export function describe(res) {
  const fmt = (h) => `「${h.hit}」— ${h.why}`;
  return [
    ...res.blocks.map((h) => `⛔ ${fmt(h)}`),
    ...res.warns.map((h) => `⚠️ ${fmt(h)}`),
  ].join("\n");
}
