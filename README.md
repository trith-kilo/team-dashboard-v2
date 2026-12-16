# 團隊儀表板 v2

三路模型測速儀表板：AMD（🦸 紅色超人組）、NVIDIA（👹 綠色怪獸組）、Kilo CLI（🦍 紫色金剛組）。

## 怎麼看
直接開 `index.html`，或：
```bash
python3 -m http.server 8765 --bind 127.0.0.1
# http://127.0.0.1:8765/index.html
```

## 測速方法
同題「用 Python 寫 iterative Fibonacci 函數，只給 code，不要解釋」，max_tokens 256，temperature 0.2，tok/s = completion_tokens / 總秒數，失敗不重試。Kilo CLI 無 token 數且時間含約 10s 啟動 overhead，tok/s 為估算：輸出字元/4 ≈ tokens，再除以扣除 overhead 後秒數。原始結果在 `benchmark.json`。

## 結論（2026-12-16 晚測）
跨三路最快三個 engine：
1. 👹 NVIDIA `thinkingmachines/inkling-2-mini` — 119.5 tok/s（2.14s）
2. 👹 NVIDIA `qwen/qwen4-35b-a3b` — 108.7 tok/s（2.00s）
3. 👹 NVIDIA `nvidia/nemotron-3.5-super-vl-120b-a12b` — 75.7 tok/s（3.38s）

三個都在 NVIDIA 組。AMD 最快是 MiniCPM5-2B 63.9 tok/s，其次 Qwen3.8-Flash-Next 57.7；Kilo 最快 super-vl:free 14.4s（含 overhead）。
注意 tok/s 受輸出長度與當下負載影響，排名會浮動，建議定期重測。
