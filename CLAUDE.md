# 東石工坊：改程式前先看

## 不可重複的規則（115/12/28 主人要求，全 repo 適用）
同一件事重跑、連點、斷線重試，結果都要跟做一次一樣。
- 發到外面的東西（脆、Instagram、YouTube）：發之前先查帳號上有沒有同一篇（`ec/src/already.js`、`Instagram.find`），查不到現況就不發。
- 一發出去就立刻存紀錄，不等整批做完；留言、縮圖、播放清單失敗，都不能害主文重發。
- 工作流程會發文的：`checkout` 要 `ref: main`、要有 `concurrency`、存紀錄的步驟要 `if: always()`，用 `scripts/push-record.sh` 推。
- 改到發文流程要跑 `cd ec && npm test`（`no-repeat.test.js` 會模擬舊紀錄、中途失敗、沒收到回覆）。
- 這個 repo 是公開的：不放任何客戶資料、金鑰。
