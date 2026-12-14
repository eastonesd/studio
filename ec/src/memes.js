/**
 * 迷因圖庫：memes/<情緒>/<檔名>.jpg
 * 資料夾名稱就是情緒（例如 幸災樂禍、崩潰、得意、無言、震驚、心動），AI 寫笑點時順便挑一個情緒，
 * 機器人再從那個資料夾隨機拿一張、避開最近用過的，貼在串文第 2 則。
 * 圖片從 GitHub 公開網址提供給 Threads 抓取。
 */
import fs from "node:fs";
import path from "node:path";
import { ROOT } from "./config.js";

const DIR = path.join(ROOT, "memes");
const IMG = /\.(jpe?g|png|webp)$/i;
const RAW = "https://raw.githubusercontent.com/eastonesd/studio/main/ec/memes/";

/** 讀圖庫：{ 情緒: [相對路徑, …] } */
export function loadMemes(dir = DIR) {
  const out = {};
  if (!fs.existsSync(dir)) return out;
  for (const mood of fs.readdirSync(dir)) {
    const sub = path.join(dir, mood);
    if (!fs.statSync(sub).isDirectory()) continue;
    const files = fs.readdirSync(sub).filter((f) => IMG.test(f));
    if (files.length) out[mood] = files.map((f) => `${mood}/${f}`);
  }
  return out;
}

/** 挑圖：指定情緒優先，沒有就從全部挑；避開最近用過的（純函式） */
export function pickMeme(lib, mood, recent = [], rand = Math.random) {
  const all = Object.values(lib).flat();
  if (!all.length) return null;
  const used = new Set(recent);
  const pools = [lib[mood] || [], all];
  for (const pool of pools) {
    const fresh = pool.filter((f) => !used.has(f));
    if (fresh.length) return fresh[Math.floor(rand() * fresh.length)];
  }
  return all[Math.floor(rand() * all.length)];
}

export const memeUrl = (rel) => RAW + rel.split("/").map(encodeURIComponent).join("/");
