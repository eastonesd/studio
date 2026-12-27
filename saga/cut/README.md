# 颯枷自動剪輯師

看素材 → Claude 排剪輯表（EDL）→ 程式檢查修正 → 出片。產線的「合成」階段預設就用它；失敗才退回舊剪法。

- `auto.py`：素材對照表、排剪輯表、檢查（台詞漏字、重複、對嘴、跳接）
- `render.py`：畫面（裁切推移、變速、調色、晃動、閃白）
- `sound.py`：台詞、音效、環境聲、配樂混音（全部程式合成，無版權問題）
- `overlay.py`：HyperFrames 片名、字幕、片尾
- `example.json`：手工剪的《鐵獄逆襲》第 1 集，當範本

只重剪、不覆蓋原片：`python -m saga.realfilm recut --slug s1 --ep 2 --lang en` → `s1-en-ep02-cut.mp4`
