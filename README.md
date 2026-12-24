<div align="center">
<h1 align="center">Text2Video-ForkyEdition 🎬</h1>

<p align="center">
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/stargazers"><img src="https://img.shields.io/github/stars/terryuuang/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="Stargazers"></a>
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/issues"><img src="https://img.shields.io/github/issues/terryuuang/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="Issues"></a>
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/network/members"><img src="https://img.shields.io/github/forks/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="Forks"></a>
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/blob/main/LICENSE"><img src="https://img.shields.io/github/license/terryuuang/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="License"></a>
</p>

只需提供一個影片 <b>主題</b> 或 <b>關鍵字</b>，就可以全自動產生影片腳本、素材、字幕與背景音樂，然後合成一個高畫質短影片。

本專案 Fork 自 <a href="https://github.com/harry0703/MoneyPrinterTurbo">harry0703/MoneyPrinterTurbo</a>，並在此基礎上做了一定程度的「重寫級」最佳化。

</div>

## 與原專案的差異 ✨

| | 原專案 | 本 Fork |
|---|---|---|
| 程式碼行數（app + webui） | 5,937 行 | **4,422 行（-26%）** |
| 影片合併 | 逐段重編碼＋O(n²) 迭代串接 | ffmpeg 單段處理＋**無損 stream-copy 串接** |
| 素材搜尋／下載 | 批次逐一下載 | **並行搜尋＋並行下載** |
| 影片合併實測（60 秒旁白，12 段素材） | 375.7 秒 | **23.0 秒（16.3 倍快）** |
| 端到端後製實測（6 段素材→62 秒成片＋25 條字幕＋BGM，`python test/bench_render.py` 可重現） | 657.3 秒 | **兩趟 43.4 秒（15.1 倍）→ 單趟融合 23.0 秒（28.5 倍）** |
| 測試 | 少數範例腳本 | **40 項測試**，修復過的錯誤全部轉為**屬性測試** |
| 已知錯誤 | — | 修復 10+ 個（見下方更新記錄） |
| 憑證安全 | 錯誤訊息會印出**全部** API Key | 完整遮蔽；`/stream` 路徑穿越漏洞已補 |
| 依賴套件 | 含 g4f、dashscope 等殭屍套件 | 精簡並升級至最新穩定版；**runtime 不再依賴 moviepy／ImageMagick**（純 ffmpeg＋Pillow） |
| ImageMagick | Windows 需手動安裝 | **不再需要**（渲染全面改走 ffmpeg＋Pillow） |

### 新增能力（對齊上游）

- **CLI 模式**：不用開 WebUI 也能產片
- **方形 1:1 輸出**：IG 限動/貼文尺寸
- **DeepSeek / 阿里雲通義千問** 等 OpenAI 相容供應商（RAP、OpenAI、Gemini、Azure、Ollama、OneAPI 一應俱全）
- **自訂腳本提示詞**：產生腳本可插入自己的 prompt

## 影片示範 📺

### 直式 9:16

<table>
<thead>
<tr>
<th align="center">▶️《如何增加生活的樂趣》</th>
<th align="center">▶️《金錢的作用》<br>更真實的合成聲音</th>
<th align="center">▶️《生命的意義是什麼》</th>
</tr>
</thead>
<tbody>
<tr>
<td align="center"><video src="https://github.com/terryuuang/Text2Video-ForkyEdition/assets/4928832/a84d33d5-27a2-4aba-8fd0-9fb2bd91c6a6"></video></td>
<td align="center"><video src="https://github.com/terryuuang/Text2Video-ForkyEdition/assets/4928832/af2f3b0b-002e-49fe-b161-18ba91c055e8"></video></td>
<td align="center"><video src="https://github.com/terryuuang/Text2Video-ForkyEdition/assets/4928832/112c9564-d52b-4472-99ad-970b75f66476"></video></td>
</tr>
</tbody>
</table>

### 橫式 16:9

<table>
<thead>
<tr>
<th align="center">▶️《生命的意義是什麼》</th>
<th align="center">▶️《為什麼要運動》</th>
</tr>
</thead>
<tbody>
<tr>
<td align="center"><video src="https://github.com/terryuuang/Text2Video-ForkyEdition/assets/4928832/346ebb15-c55f-47a9-a653-114f08bb8073"></video></td>
<td align="center"><video src="https://github.com/terryuuang/Text2Video-ForkyEdition/assets/4928832/271f2fae-8283-44a0-8aa0-0ed8f9a6fa87"></video></td>
</tr>
</tbody>
</table>

## 介面一覽 🖥

![WebUI](docs/webui-v13.png)

## 配置要求 📦

- CPU **4 核**以上、記憶體 **4 GB** 以上，顯卡非必須
- Windows 10 以上、macOS 11 以上或 Linux
- Python 3.10～3.12（本專案開發環境為 3.12）

## 快速開始 🚀

### Google Colab

免去本機環境設置，點擊直接在 Google Colab 中體驗：

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/terryuuang/Text2Video-ForkyEdition/blob/main/docs/MoneyPrinterTurbo.ipynb)

### Windows 一鍵安裝

在 PowerShell 中執行：

```powershell
iwr -useb https://raw.githubusercontent.com/terryuuang/Text2Video-ForkyEdition/main/install_text2video.ps1 | iex
```

### 手動安裝

> - 儘量不要使用**中文路徑**，避免出現無法預料的問題
> - 請確保網路正常；使用 VPN 時請開啟**全域流量**模式

```shell
git clone https://github.com/terryuuang/Text2Video-ForkyEdition.git
cd Text2Video-ForkyEdition
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

設定檔：將 `config.example.toml` 複製為 `config.toml`（首次啟動也會自動建立），
或直接啟動後在 WebUI 的「基本設定」裡設定，兩邊會同步寫回。

### 啟動 Web 介面 🌐

```shell
sh webui.sh        # Windows 雙擊 webui.bat
```

### 啟動 API 服務 🚀

```shell
python main.py
```

啟動後開啟 http://127.0.0.1:8080/docs 即可線上瀏覽與偵錯 API 文件。

### 命令列模式 ⌨️

不用開 WebUI，一行指令直接產片：

```shell
python cli.py --video-subject "金錢的作用" --voice "zh-TW-HsiaoChenNeural-Female" --aspect 9:16
```

常見選項：

| 選項 | 說明 |
|---|---|
| `--video-subject` | 影片主題（必填，除非給 `--video-script-file`） |
| `--video-script` / `--video-script-file` | 直接給腳本文字／腳本檔 |
| `--terms` | 搜尋關鍵字（逗號分隔，跳過 LLM） |
| `--language` | 腳本語言，例如 `zh-TW`／`en-US` |
| `--voice` / `--voice-rate` / `--voice-volume` | 語音與語音設定 |
| `--aspect` | 輸出比例：`9:16`／`16:9`／`1:1` |
| `--clip-duration` | 片段長度（秒） |
| `--concat-mode` | 拼接模式：`sequential`／`random` |
| `--count` | 產幾部影片 |
| `--source` / `--material` | 素材來源：`pexels`／`pixabay`／`local`（`--material` 可重複） |
| `--bgm` / `--bgm-volume` | 背景音樂 |
| `--no-subtitle` | 不產生字幕 |
| `--stop-at` | 只跑到某階段就停（除錯用） |
| `--threads` | 編碼執行緒數 |

完整說明：`python cli.py --help`。

## 語音合成 🗣

- **Azure TTS V1（免費）**：免 API Key，內建 300+ 種語言聲音，清單見 [docs/voice-list.txt](docs/voice-list.txt)
- **Azure TTS V2（付費）**：需 Azure 語音服務 API Key，多語言聲音更自然
- **SiliconFlow**：需 API Key，提供 CosyVoice2 系列聲音

## 字幕產生 📜

- **edge**（預設）：直接用 TTS 的時間戳，速度快、不需模型
- **whisper**：本地轉寫，較準確但需下載約 3GB 模型（HuggingFace `whisper-large-v3`，
  解壓後整份放入 `models/whisper-large-v3/`；國內可用鏡像站 `HF_ENDPOINT=https://hf-mirror.com`）

在 `config.toml` 的 `subtitle_provider` 切換。edge 產出對不齊時會自動降級到 whisper。

## 背景音樂 🎵

放在 `resource/songs/` 目錄下，可自行替換；WebUI 亦可上傳或指定自訂路徑。

## 字幕字型 🅰

放在 `resource/fonts/` 目錄下（內含標楷體／黑體等），也可放入自己的 `.ttf`／`.ttc`。

## 執行測試 🧪

```shell
python -m unittest discover -s test/services     # 全部測試（不需網路，約 20 秒）
MPT_TEST_NETWORK=1 python -m unittest discover -s test/services   # 連網版（實測 Edge TTS）
python test/bench_combine.py                     # 合併效能基準（新舊版對照）
python test/bench_render.py                      # 端到端後製基準：兩趟 vs 單趟融合（新舊版對照）
```

> 兩個基準腳本會載入**改造前的舊版 video.py** 做對照，需要另裝 moviepy
> （`pip install moviepy`）；runtime 本身已不需要 moviepy。

每個修過的錯誤都有對應的**屬性測試**（hypothesis），回歸即紅；
系統層級的隱含不變量與證明／反例記錄在 **[docs/INVARIANTS.md](docs/INVARIANTS.md)**。

## 常見問題 🤔

### ❓RuntimeError: No ffmpeg exe could be found

ffmpeg 通常會被自動下載並偵測到。若環境異常導致失敗，可自行由
https://www.gyan.dev/ffmpeg/builds/ 下載後指定路徑：

```toml
[app]
# 依實際路徑設定；Windows 路徑分隔符為 \\
ffmpeg_path = "C:\\Users\\you\\Downloads\\ffmpeg.exe"
```

### ❓OSError: [Errno 24] Too many open files

系統開啟檔案數上限過低所致，調高即可：

```shell
ulimit -n 10240
```

### ❓Edge TTS 合成失敗（403）

免費語音走 Microsoft 端點，偶爾會因區網／系統時間異常回 403；
請確認系統時間正確，或改用 Azure V2／SiliconFlow 語音。

## 更新記錄 📝

### v1.3.0（本 Fork 重寫）

**效能**
- 影片合併改用 ffmpeg：逐段單次編碼＋**stream-copy 無損串接**，取代「每加一段就重編全部」的 O(n²) 串接，60 秒成片實測 **16.3 倍快**；轉場（淡入淡出／滑動）也全部改由 ffmpeg 濾鏡完成
- 最終渲染（字幕＋語音＋BGM）改為**單趟 ffmpeg**：字幕先用 Pillow 精確繪製成圖片，再以 `overlay`＋時間窗燒錄，音訊在同程序內完成音量／迴圈／淡出／混音；關閉字幕時影片軌直接 **stream copy 零重編碼**（60 秒成片＋25 條字幕＋BGM：moviepy 合成 220s → 20.7s）
- **合并＋渲染再熔成一趟**（`render_video`，任務預設走這路、失敗自動退回兩趟）：片段直接從來源編譯進過濾圖，省掉整份中間檔與第二次全片重編。端到端後製實測 **28.5 倍快**（657.3s → 23.0s，含像素忠實性驗證，`python test/bench_render.py` 可重現）
- **moviepy 完全退出 runtime**：所有時長／解析度探查改 ffprobe、圖片轉 Ken-Burns 短片改 ffmpeg `zoompan`，少一個大依賴、少一整層 Python 影格管線
- 素材搜尋與下載**並行化**（搜尋 5 並行、下載 4 並行）
- 移除逐片段多餘的 `gc.collect()`；編碼統一 `veryfast`

**錯誤修復（全部附上屬性測試）**
- 任務出錯永遠卡在「處理中」→ 現在保證標記為失敗（含「素材短於片段長度會整批丟棄」的連鎖錯誤）
- 預設參數直達 `combine_videos` 時崩潰：pydantic **不驗證預設值**，`video_concat_mode` 預設是純字串 `"random"`，舊程式对它取 `.value` 必擲 AttributeError（屬性測試釘住「列舉或字串都得收」）
- Whisper 降級鏈的 SRT 驗證用 moviepy 的 tuple 解包，把**剛寫好的正確字幕檔当失敗刪掉**（`test_create_subtitle_from_fake_track` 釘住）
- 對純音訊檔用 `VideoFileClip` 探時長，mp3 直接報「無法讀取第一影格」→ 統一 ffprobe
- 轉場選「None」時 API 請求直接 500
- SiliconFlow 重試路徑 `time` 未 import，第二次重試必炸
- SiliconFlow 字幕時間軸永遠抓 10 秒（moviepy 1.x import 路徑失效）
- `/stream`、`/download` 路徑穿越可讀到任意檔案（含 API Key）
- 缺 Key 錯誤訊息洩漏整份設定檔（所有金鑰）；pixabay Key 出現在日誌 URL
- 上傳背景音樂檔名處理錯誤；WebUI 日誌視窗每次生成累積一份 sink
- `SubtitleRequest.subtitle_enabled` 型別錯誤等

**架構與套件**
- 刪除 g4f、dashscope 等未使用依賴；全數升級至最新穩定版
- Azure 語音清單外部化為 `resource/voices/azure-voices.txt`，`voice.py` 由 1,578 行精簡至約 450 行
- LLM 供應商改為設定表驅動，`llm.py` 由 424 行精簡至約 240 行
- 自訂 SubtitleTrack 抽象，同時相容 edge-tts 6.x／7.x
- ImageMagick、moviepy 依賴全數移除（渲染管線純 ffmpeg＋Pillow；基準腳本比對舊版時才需要 moviepy）
- Redis 改為**選用的**：預設記憶體模式不再需要 `redis` 套件（import 改為延後並附上友善錯誤訊息）

**介面**
- 極簡化三欄式介面、去除冗餘說明文字、轉場收進摺疊區
- 新增方形 1:1 輸出

### 基於原專案

本專案基於 [harry0703/MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) v1.2.6。

## 意見回饋 📢

歡迎提交 [issue](https://github.com/terryuuang/Text2Video-ForkyEdition/issues)
或 [pull request](https://github.com/terryuuang/Text2Video-ForkyEdition/pulls)。

## 授權條款 📝

點擊查看 [`LICENSE`](LICENSE) 檔案
