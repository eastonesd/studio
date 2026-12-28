# 東石工坊：改程式前先看

## 不可重複的規則（115/12/28 主人要求，全 repo 適用）
同一件事重跑、連點、斷線重試，結果都要跟做一次一樣。
- 發到外面的東西（脆、Instagram、YouTube）：發之前先查帳號上有沒有同一篇（`ec/src/already.js`、`Instagram.find`），查不到現況就不發。
- 一發出去就立刻存紀錄，不等整批做完；留言、縮圖、播放清單失敗，都不能害主文重發。
- 工作流程會發文的：`checkout` 要 `ref: main`、要有 `concurrency`、存紀錄的步驟要 `if: always()`，用 `scripts/push-record.sh` 推。
- 改到發文流程要跑 `cd ec && npm test`（`no-repeat.test.js` 會模擬舊紀錄、中途失敗、沒收到回覆）。
- 這個 repo 是公開的：不放任何客戶資料、金鑰。

## 版本號（115/12/28 起）

版本寫在 `docs/version.json`。每次上線都要一起改：小修改第三碼（1.0.0→1.0.1），新功能改第二碼（1.0.1→1.1.0），整個重做才改第一碼。`note` 用一句話寫這次改了什麼，`date` 用民國年。資料自動更新的提交不用改。
上線後用 `python3 tools/check_versions.py`（在 arthur）核對網站上的版本跟這裡一不一樣。
