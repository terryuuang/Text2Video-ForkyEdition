<div align="center">
<h1 align="center">Text2Video-ForkyEdition</h1>

<p align="center">
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/stargazers"><img src="https://img.shields.io/github/stars/terryuuang/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="Stargazers"></a>
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/issues"><img src="https://img.shields.io/github/issues/terryuuang/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="Issues"></a>
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/network/members"><img src="https://img.shields.io/github/forks/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="Forks"></a>
  <a href="https://github.com/terryuuang/Text2Video-ForkyEdition/blob/main/LICENSE"><img src="https://img.shields.io/github/license/terryuuang/Text2Video-ForkyEdition.svg?style=for-the-badge" alt="License"></a>
</p>

只需提供一個影片 <b>主題</b> 或 <b>關鍵字</b>，就可以全自動產生影片腳本、素材、字幕與背景音樂，然後合成一個高畫質短影片。

本專案 Fork 自 <a href="https://github.com/harry0703/MoneyPrinterTurbo">harry0703/MoneyPrinterTurbo</a>，並在其基礎上做了重寫級最佳化。

</div>

## 與原專案的差異

| | 原專案 | 本 Fork |
|---|---|---|
| 程式碼行數（app + webui） | 5,937 | 4,468（-25%） |
| 端到端後製：60 秒成片＋25 條字幕＋BGM | 657.3 秒 | 23.0 秒（28.5 倍） |
| 影片合併：60 秒旁白 | 375.7 秒 | 23.0 秒（16.3 倍） |
| 渲染管線 | moviepy＋ImageMagick | 純 ffmpeg 單趟；能不重編碼處皆 stream copy |
| 素材搜尋／下載 | 依序 | 並行 |
| 測試 | 範例腳本 | 43 項；修過的錯誤全部以屬性測試釘住 |
| 憑證與路徑安全 | API Key 會印入日誌；`/stream` 可路徑穿越 | 已遮蔽、已修補 |
| 依賴 | 含 g4f、dashscope 等 | 精簡升級；移除 moviepy／ImageMagick，Redis 改為選用 |

實測數字以 `python test/bench_render.py`、`python test/bench_combine.py` 可重現
（基準腳本會載入改造前的舊版做對照，需另裝 moviepy）。

### 新增能力（對齊上游）

- **CLI 模式**：不用開 WebUI 也能產片
- **方形 1:1 輸出**：IG 限動/貼文尺寸
- **DeepSeek / 阿里雲通義千問** 等 OpenAI 相容供應商（RAP、OpenAI、Gemini、Azure、Ollama、OneAPI 一應俱全）
- **自訂腳本提示詞**：產生腳本可插入自己的 prompt

## 影片示範

腳本、語音、字幕、素材與混音全部由本專案自動生成（素材採 Wikimedia Commons CC 授權）。

下表為開頭片段循環預覽，點擊播放含語音與背景音樂的完整成片。

### 直式 9:16

<table>
<thead>
<tr>
<th align="center">《AI 會取代你嗎》</th>
<th align="center">《為什麼醫生總勸你運動》</th>
<th align="center">《極簡生活》</th>
</tr>
</thead>
<tbody>
<tr>
<td align="center"><a href="https://github.com/terryuuang/Text2Video-ForkyEdition/releases/download/v1.3-demos/ai.mp4"><img src="docs/demos/ai.webp" width="240" alt="ai 示範片段"></a></td>
<td align="center"><a href="https://github.com/terryuuang/Text2Video-ForkyEdition/releases/download/v1.3-demos/fitness.mp4"><img src="docs/demos/fitness.webp" width="240" alt="fitness 示範片段"></a></td>
<td align="center"><a href="https://github.com/terryuuang/Text2Video-ForkyEdition/releases/download/v1.3-demos/minimal.mp4"><img src="docs/demos/minimal.webp" width="240" alt="minimal 示範片段"></a></td>
</tr>
</tbody>
</table>

### 橫式 16:9

<table>
<thead>
<tr>
<th align="center">《世界的彼端》</th>
<th align="center">《金錢的邏輯》</th>
</tr>
</thead>
<tbody>
<tr>
<td align="center"><a href="https://github.com/terryuuang/Text2Video-ForkyEdition/releases/download/v1.3-demos/travel.mp4"><img src="docs/demos/travel.webp" width="340" alt="travel 示範片段"></a></td>
<td align="center"><a href="https://github.com/terryuuang/Text2Video-ForkyEdition/releases/download/v1.3-demos/money.mp4"><img src="docs/demos/money.webp" width="340" alt="money 示範片段"></a></td>
</tr>
</tbody>
</table>

## 介面一覽

![WebUI](docs/webui-v13.png)

## 配置要求

- CPU **4 核**以上、記憶體 **4 GB** 以上，顯卡非必須
- Windows 10 以上、macOS 11 以上或 Linux
- Python 3.10～3.12（本專案開發環境為 3.12）

## 快速開始

### Google Colab

免本機設置，在瀏覽器跑完整 WebUI：

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/terryuuang/Text2Video-ForkyEdition/blob/main/docs/MoneyPrinterTurbo.ipynb)

1. 執行「安裝」格，完成後重新啟動執行環境
2. 執行「啟動」格，貼上免費的 [ngrok token](https://dashboard.ngrok.com/get-started/your-authtoken)，打開印出的公開網址
3. 在 WebUI「基本設定」填入 API Key，開始生成；成片可在筆記本內直接播放，也有免 ngrok 的 CLI 模式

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
source .venv/bin/activate # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

設定檔：將 `config.example.toml` 複製為 `config.toml`（首次啟動也會自動建立），
或直接啟動後在 WebUI 的「基本設定」裡設定，兩邊會同步寫回。

### 啟動 Web 介面

```shell
sh webui.sh # Windows 雙擊 webui.bat
```

### 啟動 API 服務

```shell
python main.py
```

啟動後開啟 http://127.0.0.1:8080/docs 即可線上瀏覽與偵錯 API 文件。

### 命令列模式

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

## 語音合成

- **Azure TTS V1（免費）**：免 API Key，內建 300+ 種語言聲音，清單見 [docs/voice-list.txt](docs/voice-list.txt)
- **Azure TTS V2（付費）**：需 Azure 語音服務 API Key，多語言聲音更自然
- **SiliconFlow**：需 API Key，提供 CosyVoice2 系列聲音

## 字幕產生

- **edge**（預設）：直接用 TTS 的時間戳，速度快、不需模型
- **whisper**：本地轉寫，較準確但需下載約 3GB 模型（HuggingFace `whisper-large-v3`，
  解壓後整份放入 `models/whisper-large-v3/`；國內可用鏡像站 `HF_ENDPOINT=https://hf-mirror.com`）

在 `config.toml` 的 `subtitle_provider` 切換。edge 產出對不齊時會自動降級到 whisper。

## 背景音樂

放在 `resource/songs/` 目錄下，可自行替換；WebUI 亦可上傳或指定自訂路徑。

## 字幕字型

放在 `resource/fonts/` 目錄下（內含標楷體／黑體等），也可放入自己的 `.ttf`／`.ttc`。

## 執行測試

```shell
python -m unittest discover -s test/services # 全部測試（不需網路）
MPT_TEST_NETWORK=1 python -m unittest discover -s test/services # 連網版
python test/bench_combine.py # 合併效能基準
python test/bench_render.py # 端到端後製基準
```

修過的每個錯誤都有對應的屬性測試（hypothesis），回歸即紅；
系統不變量與證明見 **[docs/INVARIANTS.md](docs/INVARIANTS.md)**。

## 常見問題

### RuntimeError: No ffmpeg exe could be found

ffmpeg 通常會被自動下載並偵測到。若環境異常導致失敗，可自行由
https://www.gyan.dev/ffmpeg/builds/ 下載後指定路徑：

```toml
[app]
# 依實際路徑設定；Windows 路徑分隔符為 \\
ffmpeg_path = "C:\\Users\\you\\Downloads\\ffmpeg.exe"
```

### OSError: [Errno 24] Too many open files

系統開啟檔案數上限過低所致，調高即可：

```shell
ulimit -n 10240
```

### Edge TTS 合成失敗（403）

免費語音走 Microsoft 端點，偶爾會因區網／系統時間異常回 403；
請確認系統時間正確，或改用 Azure V2／SiliconFlow 語音。

## 更新記錄

### v1.3.0（本 Fork 重寫）

**效能**
- 合併、渲染、混音熔成一趟 ffmpeg（`render_video`）：無中間檔、無第二次全片重編，端到端後製 **28.5 倍快**；任務預設走此路徑，失敗自動退回兩趟
- 逐段單次編碼＋stream-copy 無損串接：合併階段 **16.3 倍快**；轉場全由 ffmpeg 濾鏡完成
- 字幕以 Pillow 預渲染成圖、按時間窗 `overlay` 燒錄；關閉字幕時影片軌零重編碼
- 素材搜尋與下載並行化；編碼統一 `veryfast`

**錯誤修復**（全部附回歸／屬性測試）
- 任務出錯永遠卡在「處理中」
- 預設參數直達 `combine_videos` 即崩潰（pydantic 不驗證預設值，`video_concat_mode` 為純字串）
- Whisper 降級鏈驗證邏輯誤刪正確的字幕檔
- 對 mp3 用 `VideoFileClip` 探時長必錯，統一改用 ffprobe
- 轉場選 None 時 API 500；SiliconFlow 重試 `time` 未 import；SiliconFlow 字幕時間軸恆 10 秒
- `/stream`、`/download` 路徑穿越；缺 Key 錯誤訊息洩漏全部金鑰；pixabay Key 出現在日誌
- 上傳 BGM 檔名處理錯誤；WebUI 日誌 sink 累積；`SubtitleRequest.subtitle_enabled` 型別錯誤
- edge-tts 7.x 預設改 SentenceBoundary，導致所有合成零字幕（現明確請求 WordBoundary，並相容兩種 chunk）
- JPEG 素材被 ffprobe 探成 0.04 秒「影片」而閃一幀（≤0.5s 一律按靜態圖做 Ken-Burns）

**架構與依賴**
- runtime 只剩 ffmpeg＋Pillow：moviepy、ImageMagick 全數移除
- 刪除 g4f、dashscope 等未使用依賴；其餘升級至最新穩定版
- Redis 改為選用（預設記憶體模式不需 `redis` 套件）
- `voice.py` 1,578 行降到約 450 行；`llm.py` 424 行降到約 240 行（供應商設定表驅動）
- SubtitleTrack 抽象同時相容 edge-tts 6.x／7.x

**介面**
- 三欄極簡化介面、去除冗餘說明文字、轉場收進摺疊區
- 新增方形 1:1 輸出

### 基於原專案

本專案基於 [harry0703/MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo) v1.2.6。

## 意見回饋

歡迎提交 [issue](https://github.com/terryuuang/Text2Video-ForkyEdition/issues)
或 [pull request](https://github.com/terryuuang/Text2Video-ForkyEdition/pulls)。

## 授權條款

點擊查看 [`LICENSE`](LICENSE) 檔案
