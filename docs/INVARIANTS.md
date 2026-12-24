# 系統不變量（Invariants）

每個不變量都附**證明**或**反例**。凡是能自動檢驗的，都已經寫成
`test/services/test_properties.py` 中的屬性測試（Property-based test），
回歸即紅。

記號：`ticks` = Edge TTS 使用的 100 奈秒時間單位。

---

## I1. 任務終止性（Task Termination）

> 對任意 `task.start(task_id, params)` 的呼叫，任務最終必然進入
> `COMPLETE` 或 `FAILED` 其中一個**終態**；不存在永遠停在
> `PROCESSING` 的任務。

**反例（修復前）**：本機素材全部短於 `max_clip_duration` 時，舊版
`combine_videos` 規劃出 **0 個子片段**、合併階段靜默不產檔，
執行緒後續對不存在的檔案取 duration 時拋出例外，而 `start()` 沒有
例外防護 → 狀態永遠停留在 `PROCESSING`（UI 轉圈到天涯海角）。

**證明（修復後）**：`start()` 主體包在 `try/except` 中，任何逃逸的
例外都會 `update_task(state=FAILED)`；其餘每個提前返回路徑都顯式寫入
終態（`COMPLETE`／`FAILED`）。狀態機 `(PROCESSING → COMPLETE | FAILED)`
是單調且封閉的：一旦離開 `PROCESSING` 就不會再回去，且離開只發生在
函數返回或例外兩個出口，兩者都被覆蓋。∎

**測試**：`TestTaskFailureState`（正常失敗路徑與注入例外兩種）。

---

## I2. 片段覆蓋性（Clip Coverage）

> 只要存在至少一個可用片段，`combine_videos` 輸出的影片時間
> ≥ 音訊時間（誤差 1 格以內）。

**反例（修復前）**：條件 `clip_duration - start_time >= max_clip_duration`
會丟掉「所有短於 `max_clip_duration` 的來源」以及每個較長來源的
**最後一段尾巴**。全部來源為 1~2 秒、`max_clip_duration=5` 時，
子片段集合 = ∅，輸出檔不存在。

**證明（修復後）**：規劃迴圈改為 `while start_time < clip_duration:
end = min(start + max, duration)`，每個片段都被切成 ⌈duration/max⌉ 段，
無條件保留 → 只要輸入非空，`processed_clips ≠ ∅`。若總長度仍小於
音訊，迴圈以 `itertools.cycle` 重複片段直到覆蓋，故輸出
duration ≥ audio_duration。規劃上每段 ≤ `max_clip_duration`，故也
不會超切。∎

**測試**：`test_short_sources_still_combine`、`test_output_covers_audio_and_is_fast`。

---

## I3. 路徑安全（Path Confinement）

> `GET /stream/{file_path}` 與 `/download/{file_path}` 只可能存取
> `storage/tasks/` **內部**的檔案；任何以 `..`、絕對路徑或編碼跳脫
> 構造的路徑都得到 404/422。

**反例（修復前）**：`os.path.join(task_dir, file_path)` 直接拼接，
`GET /stream/../config.toml` 直接把含所有 API key 的設定檔洩漏出去。

**證明（修復後）**：`_safe_task_file()` 先 `os.path.realpath(join(root, p))`
再要求 `os.path.commonpath([root, resolved]) == root`。realpath 已解析
`..`、符號連結與多餘斜線；realpath 是冪等的，因此對 `resolved` 再取一次
不會移動它，`commonpath` 條件即等價於 `resolved ∈ subtree(root)`。
不滿足即拋 404，不存取檔案。∎

**測試**：`TestPathTraversal`（含 URL 編碼變體與合法檔案仍可讀）。

---

## I4. 憑證不外洩（Credential Confinement in Errors）

> 任何因「缺少某組 API key」而拋出的錯誤訊息，不得包含**其他**設定值
> （尤其是已設定的金鑰）。

**反例（修復前）**：`get_api_key` 的例外訊息直接嵌入
`str(config.app)` 整個設定字典 → 只要 pexels 沒設 key，日誌與 HTTP 回應
就把 OpenAI、Gemini、SiliconFlow… 所有金鑰一次洩漏。
`material.py` 的舊版也把整串含 pixabay key 的 URL 打进日誌。

**證明（修復後）**：新例外訊息僅含被查詢的 `cfg_key` 字串；日誌只輸出
遮蔽後的請求資訊。例外訊息内容由建構時的字面組成，與 config 值域
正交，故不可能含其他金鑰。∎

**測試**：`TestNoKeyLeak`（塞入 SUPERSECRET 假金鑰後檢查訊息）。

---

## I5. 語速轉換正確性（Rate Conversion）

> `convert_rate_to_percent(r)` 對 `r ∈ [0.25, 4]` 恒等於
> `sign(round((r−1)·100))` 加百分號的 Edge TTS 格式字串，且對 `r`
> 單調不減。

**證明**：函數即為該定義的直接實作；`round` 為單調函數，`+`/`-` 前綴
保留符號，故轉換後語義與輸入一致。∎

**測試**：`TestConvertRate`（hypothesis 隨機 `r` 驗證格式與數值）。

---

## I6. 斷句完整性（Sentence Splitting）

> `split_string_by_punctuations(s)` 的輸出滿足：
> 1. 無空字串；
> 2. 每個輸出字元都來自 `s`（不造字）；
> 3. 結果中殘留的標點**只可能是**「兩側皆為數字的小數點」。

**反例（說明為何 3 必須存在）**：腳本 `手續費為2.5%` 若把 `2.5` 的點
當句點斷開，字幕會斷成 `手續費為2` / `5%` 兩行 —— 這是原上游特別用
`previous_char.isdigit() and next_char.isdigit()` 守住的邊界（數字永遠
不會被刪除，故小數點在輸出的兩側仍是原數字）。∎

**測試**：`TestSplitByPunctuation`（隨機字串 + `2.5%` 反例釘住）。

---

## I7. 時序單調性（Timeline Monotonicity）

> 任何 `SubtitleTrack` 的 items 依時間單調、不重疊（合成器提供的
> word-boundary 本來如此；比例切分的 `_make_track_from_audio` 以
> `current += span` 構造）。總時長 = 音訊實際 duration。

**反例（修復前）**：舊版 `_make_submaker_from_audio` 走
`from moviepy.editor import AudioFileClip` —— moviepy 2.x 已無此模組，
例外被吞掉後**永遠回退 10 秒**，SiliconFlow 語音的字幕時間軸與實際
音訊完全脫鉤（4 秒的語音配 10 秒的字幕）。

**證明（修復後）**：以 `AudioFileClip(audio).duration` 直接取得真實
時長，依字數比例分配 `span`，累加構造保證單調；捨入誤差 < 1 tick。∎

**測試**：`TestSubmakerFromAudio`（真實 4 秒 ffmpeg 音訊驗證誤差 < 0.6s
與 offsets 單調）。

---

## I8. 無損合併前提（Lossless Concat Preconditions）

> `concat_clips()` 以 `-c copy` 串接的前提是：所有輸入擁有相同的
> 解析度／fps／編碼器／timebase。管線中恒成立，因為送進合併的
> 一律是 `_encode_clip_ffmpeg` 以**同一組參數**產出的 temp-clip。

**反例（為何必須先正規化）**：把 24fps 與 30fps、或不同 profile 的
兩段 MP4 直接 `-c copy` 串接，容器時間戳會錯亂 —— 播放器進度條跳動、
音畫不同步。stream copy 本身不做任何校正，垃圾進垃圾出。∎

**測試**：`test_concat_clips_stream_copy`（同參數串接後總時長正確）。

---

## I9. 字幕原子性（Subtitle Atomicity）

> `create_subtitle` 寫出的 SRT 檔存在 ⟺ 腳本的**每一行**都成功與語音
> 時間軸對齊；部分對齊時**不留檔案**，讓上層無縫降級到 Whisper。

**證明**：僅在 `len(sub_items) == len(script_lines)` 時寫檔；moviepy
驗读失敗時主動 `os.remove`。因此「檔案存在」與「完全對齊」等價，
呼叫端（`task.generate_subtitle`）以檔案存在與否決定是否 fallback，
決策恒正確。∎

---

## I10. 輸出解析度不變量（Aspect Resolution）

> `VideoAspect.to_resolution()` 對 `9:16 / 16:9 / 1:1` 恒返回
> 「最短邊 = 1080 且寬高比 = 標籤值」的整數解析度。

**證明**：以 `SHORT_EDGE=1080` 按比例放大後向下取偶；1:1 時兩邊皆
1080、16:9 為 1920×1080、9:16 為 1080×1920，比值恰等。∎

**測試**：`TestAspectResolution`。

---

## I11. 快取目錄輪換不越界（API Key Rotation）

> `get_api_key` 在多把金鑰間輪換，返回値恒 ∈ 金鑰集合，異常時亦退回
> 集合內某元素（索引先取模）。

**測試**：`TestNoKeyLeak.test_rotation_stays_in_range`。

---

## 未證明、但已被測試釘住的性質

- wrap_text：每行寬 ≤ max_width，除非該行是不可再切的單一詞/字
  （CJK 無空格時的理論下界）。見 `TestWrapText`。
- SRT 時間戳格式恒為 `HH:MM:SS,mmm` 且各欄位在進位範圍內
  （`TestSrtFormat`）。

---

## I12. 渲染時間軸忠實性（Render Timeline Fidelity）

> `generate_video` 輸出的每一幀 t，字幕可見 ⟺ t ∈ 該字幕的 SRT 時間窗
> [start, end]；視窗之外畫面不含任何字幕像素。

**證明**：每個字幕被渲染成一張獨立 PNG，以單一 `overlay` 節點疊加，
並以 `enable='between(t,s,e)'` 閘控。ffmpeg 的 overlay 在 enable 為偽時
逐幘原樣放行主輸入（像素不變），為真時以固定座標合成 —— 無緩衝、
無位移、無跨視窗殘影。故「可見集合 = ⋃[sᵢ,eᵢ]」精確成立。∎

**測試**：`TestGenerateVideo.test_render_with_subtitles`
（視窗內白像素 > 500、視窗間 < 50 的雙向檢驗）。

## I13. 輸出位元流不變量（Render Output Bitstream）

> 1. 關閉字幕時，`generate_video` 的影片軌與輸入**逐包相同**
>    （stream copy，零重編碼、零世代損耗）。
> 2. 任何分支的輸出時長 = 影片時長（音訊不足以無聲填充、有餘截斷）。

**證明**：分支 1 直接 `-c:v copy` 且不挂任何影片濾鏡，copy 模式不解碼
不重編，包內容逐位元組透傳。分支 2：所有音訊濾鏡鏈以
`apad=whole_dur=D`（或有限長的 `amix duration=longest`）收尾，
D = 主影片時長，故音訊流有限且止於 D；影片流本身就是 D。∎

**反例（修復前踩過的坑）**：若音訊用無限 `apad` 而不加
`whole_dur`、再依賴 `-shortest` 收尾，ffmpeg 過濾圖會無限緩衝並報
`No space left on device` —— 「有限流」不是當然大腦預設，必須構造。∎

**測試**：`test_render_without_subtitles_is_stream_copy`（封包數恆等）。

## I14. 融合渲染等價性（Fused ≡ Two-Pass）

> 相同輸入（素材、音訊、字幕、參數、亂數種子）下，
> `render_video` 單趟融合的影格序列、字幕時窗與輸出時長，等於
> `combine_videos` + `generate_video` 兩趟結果（差異僅於編碼器 nondeterminism
> 的像素容差內）。

**證明**：兩條路徑共用同一組原語 ——
`_plan_segments`/`_select_segments_covering_audio` 在同一 RNG 狀態下給出
相同的片段清單；`_ffmpeg_vf` 給出逐段相同的 scale/pad/fade 濾鏡鏈，兩趟版
「逐段編檔＋concat demuxer 無損串接」與融合版「過濾圖內 concat filter」
都是按同序拼接同一影格序列；字幕與音訊由位元相同的
`_cue_overlay_chain`/`_audio_chain` 產生。故輸出僅在編碼器層不同。∎

**反例**：若融合版在 concat filter 前省略逐段 `fps=`/`format=` 正規化，
25fps 與 30fps 來源的時間戳會混在同一條串接流上造成影格漂移 —— 這正是
`_ffmpeg_vf` 一律以 `fps,format=yuv420p` 收尾、再進 concat 的原因。∎

**測試**：`TestFusedRender`（輸出解析度／時長／字幕時窗雙向檢驗）＋
`python test/bench_render.py` 的像素忠實性列（兩趟 vs 融合同點白像素數）。

## I15. 靜態圖／影片判定（Still vs Video）

**宣稱**：`preprocess_video` 餵進拼接管線的「影片」都有真實影格序列；
靜態圖一律先轉成 `clip_duration` 長的 zoompan 片段。

**反例（舊不變量的破滅）**：直覺不變量「ffprobe 探測成功 ⇒ 這是影片」是錯的。
image2 demuxer 把 JPEG 報成 1 影格、25fps、duration=0.04s 的「影片」，
舊程式碼據此放行，靜態圖在成片裡只閃一幀（PNG 因 duration=N/A 走例外路徑，
測試資源恰好全是 PNG，所以測試全綠卻漏掉真實 JPEG）。

**修正後的不變量**：`get_video_media_info` 成功且 duration > 0.5s ⇒ 真影片；
否則（探測失敗或 ≤0.5s）能經 PIL 解碼者一律視為靜態圖轉 zoompan。0.5s 遠大於
任何單影格回報（≤0.04s at ≤125fps）、又小於任何合理素材片段。∎

**測試**：`test_preprocess_video_jpeg_probe_004s_becomes_full_clip`
（隨機噪點 JPEG 先斷言 0.04s 探測形狀，再斷言產出 ≈clip_duration 的片段）。
