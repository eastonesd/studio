/**
 * Threads Graph API：發文、在「自己的貼文」下留言與回覆留言、抓成效、關鍵字搜尋、延長 token。
 * 刻意不支援「自動到別人貼文底下留言」—— 那是垃圾訊息行為，會被限流或停權。
 * 巡邏只負責找貼文、擬草稿，由主人親手去留言（見 src/engage.js）。
 */
const BASE = "https://graph.threads.net/v1.0";
const METRICS = "views,likes,replies,reposts,quotes";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** 話題標籤：每篇只能一個，1～50 字，不能有「.」和「&」 */
export function topicParam(topic) {
  const t = String(topic || "").replace(/^#/, "").replace(/[.&\s#]/g, "").slice(0, 50);
  return t ? { topic_tag: t } : {};
}

export class Threads {
  // 一律用 "me"：Threads 的使用者 ID 有 17 位數，超過 JavaScript 數字精度，
  // 經過 JSON.parse 後尾數會被四捨五入，變成「不存在的物件」（Threads 400）。
  constructor(token) {
    this.token = token;
    this.userId = "me";
  }

  async #req(method, path, params = {}) {
    const url = new URL(`${BASE}/${path}`);
    for (const [k, v] of Object.entries({ ...params, access_token: this.token })) url.searchParams.set(k, v);
    const r = await fetch(url, { method });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(`Threads ${r.status}: ${body.error?.message || ""}`);
    return body;
  }

  async publishText(text, replyTo, { topic } = {}) {
    const params = { media_type: "TEXT", text, ...(replyTo && { reply_to_id: replyTo }), ...topicParam(topic) };
    const { id: creation_id } = await this.#req("POST", `${this.userId}/threads`, params);
    await sleep(3000); // 官方建議建立容器後稍等再發布
    return (await this.#req("POST", `${this.userId}/threads_publish`, { creation_id })).id;
  }

  /** 影片貼文：video_url 要是公開可下載的網址；影片要先在 Threads 處理完（FINISHED）才能發布 */
  async publishVideo(text, videoUrl, replyTo, { topic } = {}) {
    const params = { media_type: "VIDEO", video_url: videoUrl, text, ...(replyTo && { reply_to_id: replyTo }), ...topicParam(topic) };
    const { id: creation_id } = await this.#req("POST", `${this.userId}/threads`, params);
    for (let i = 0; i < 60; i++) {           // 最多等 5 分鐘
      await sleep(5000);
      const s = await this.#req("GET", creation_id, { fields: "status,error_message" });
      if (s.status === "FINISHED") break;
      if (s.status === "ERROR" || s.status === "EXPIRED") throw new Error(`Threads 影片處理失敗：${s.error_message || s.status}`);
      if (i === 59) throw new Error("Threads 影片處理逾時");
    }
    return (await this.#req("POST", `${this.userId}/threads_publish`, { creation_id })).id;
  }

  /** 圖片貼文（例如串文第 2 則的迷因圖）：image_url 要是公開網址 */
  async publishImage(text, imageUrl, replyTo, { topic } = {}) {
    const params = { media_type: "IMAGE", image_url: imageUrl, text, ...(replyTo && { reply_to_id: replyTo }), ...topicParam(topic) };
    const { id: creation_id } = await this.#req("POST", `${this.userId}/threads`, params);
    for (let i = 0; i < 24; i++) {           // 最多等 2 分鐘
      await sleep(5000);
      const s = await this.#req("GET", creation_id, { fields: "status,error_message" });
      if (s.status === "FINISHED") break;
      if (s.status === "ERROR" || s.status === "EXPIRED") throw new Error(`Threads 圖片處理失敗：${s.error_message || s.status}`);
      if (i === 23) throw new Error("Threads 圖片處理逾時");
    }
    return (await this.#req("POST", `${this.userId}/threads_publish`, { creation_id })).id;
  }

  /** 某篇貼文底下的所有留言（含巢狀）。需要 threads_read_replies 權限 */
  async conversation(id) {
    const fields = "id,text,username,timestamp,is_reply_owned_by_me,replied_to";
    const { data = [] } = await this.#req("GET", `${id}/conversation`, { fields, reverse: "false" });
    return data;
  }

  /** 關鍵字搜尋公開貼文。需要 threads_keyword_search；審核通過前只搜得到自己的貼文 */
  async search(q, { since, limit = 25 } = {}) {
    const fields = "id,text,permalink,timestamp,username,has_replies,is_reply";
    const params = { q, search_type: "RECENT", limit, fields, ...(since && { since }) };
    const { data = [] } = await this.#req("GET", "keyword_search", params);
    return data;
  }

  async username() {
    return (await this.#req("GET", this.userId, { fields: "username" })).username || "";
  }

  async permalink(id) {
    try {
      return (await this.#req("GET", id, { fields: "permalink" })).permalink || "";
    } catch {
      return "";
    }
  }

  /** 自己的主文（edge="threads"）或回覆（edge="replies"），最新 50 則 */
  async mine(edge, fields) {
    const { data = [] } = await this.#req("GET", `${this.userId}/${edge}`, { fields, limit: 50 });
    return data;
  }

  /** 目前追蹤人數（需要 threads_manage_insights） */
  async followers() {
    const { data = [] } = await this.#req("GET", `${this.userId}/threads_insights`, { metric: "followers_count" });
    return data[0]?.total_value?.value ?? 0;
  }

  async insights(id) {
    const { data = [] } = await this.#req("GET", `${id}/insights`, { metric: METRICS });
    return Object.fromEntries(data.map((m) => [m.name, m.values?.[0]?.value ?? m.total_value?.value ?? 0]));
  }

  /** 長效 token 效期 60 天，回傳延長後的 token */
  async refreshToken() {
    const url = new URL("https://graph.threads.net/refresh_access_token");
    url.searchParams.set("grant_type", "th_refresh_token");
    url.searchParams.set("access_token", this.token);
    const r = await fetch(url);
    return r.ok ? (await r.json()).access_token : null;
  }
}
