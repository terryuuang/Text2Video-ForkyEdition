import os
import platform
import sys
from uuid import uuid4

import streamlit as st
from loguru import logger

# Make the project root importable when launched by `streamlit run webui/Main.py`.
root_dir = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
if root_dir not in sys.path:
    sys.path.append(root_dir)

from app.config import config
from app.config import init_logger
from app.models.schema import (
    MaterialInfo,
    VideoAspect,
    VideoConcatMode,
    VideoParams,
    VideoTransitionMode,
)
from app.services import llm, voice
from app.services import task as tm
from app.utils import utils

APP_NAME = "Text2Video-ForkyEdition"

st.set_page_config(
    page_title=APP_NAME,
    page_icon="🎬",
    layout="wide",
    initial_sidebar_state="auto",
    menu_items={
        "Report a bug": "https://github.com/terryuuang/Text2Video-ForkyEdition/issues",
        "About": f"# {APP_NAME}\n只需提供一個主題或關鍵字，系統就會自動產生影片腳本、素材、字幕與背景音樂，並合成高畫質短影片。\n\nhttps://github.com/terryuuang/Text2Video-ForkyEdition",
    },
)

st.markdown(
    """
    <style>
    h1 { padding-top: 0 !important; }
    [data-testid="stDeployButton"], [data-testid="stToolbarDeploy"],
    header [data-testid="stButton"] > button[kind="secondary"] { visibility: hidden; }
    [data-testid="stDeployButtonContainer"] { display: none; }
    /* Give white/black color swatches a visible edge. */
    [type="color"] + div, [data-testid="stColorPickerButtonDropdownDisplayColor"] {
        border: 1px solid rgba(120, 120, 120, 0.45) !important;
        border-radius: 6px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

font_dir = os.path.join(root_dir, "resource", "fonts")
i18n_dir = os.path.join(root_dir, "webui", "i18n")

init_logger()

for key, default in [
    ("video_subject", ""),
    ("video_script", ""),
    ("video_terms", ""),
    ("ui_language", config.ui.get("language", utils.get_system_locale())),
]:
    st.session_state.setdefault(key, default)

locales = utils.load_locales(i18n_dir)


def tr(key):
    loc = locales.get(st.session_state["ui_language"], {})
    return loc.get("Translation", {}).get(key, key)


def pick(label, options, index=0, **kwargs):
    """Render a `(display, value)` selectbox and return the selected value."""
    i = st.selectbox(
        label,
        options=range(len(options)),
        format_func=lambda x: options[x][0],
        index=index,
        **kwargs,
    )
    return options[i][1]


# ---------------------------------------------------------------- header
title_col, lang_col = st.columns([3, 1])
with title_col:
    st.title(f"{APP_NAME} v{config.project_version}")
with lang_col:
    display_languages = [
        f"{code} - {locales[code].get('Language')}" for code in locales
    ]
    selected_language = st.selectbox(
        "Language",
        options=display_languages,
        index=max(
            0,
            next(
                (
                    i
                    for i, code in enumerate(locales)
                    if code == st.session_state.get("ui_language", "")
                ),
                0,
            ),
        ),
        key="top_language_selector",
        label_visibility="collapsed",
    )
    if selected_language:
        st.session_state["ui_language"] = selected_language.split(" - ")[0].strip()
        config.ui["language"] = st.session_state["ui_language"]

support_locales = ["zh-CN", "zh-TW", "en-US", "de-DE", "fr-FR", "vi-VN", "th-TH"]

# ------------------------------------------------------- basic settings
if not config.app.get("hide_config", False):
    with st.expander(tr("Basic Settings"), expanded=False):
        cfg_cols = st.columns(4)

        with cfg_cols[0]:
            config.app["hide_config"] = st.checkbox(
                tr("Hide Basic Settings"), value=config.app.get("hide_config", False)
            )
            config.ui["hide_log"] = st.checkbox(
                tr("Hide Log"), value=config.ui.get("hide_log", False)
            )

        with cfg_cols[1]:
            st.write(tr("LLM Settings"))
            llm_providers = [
                "RAP",
                "OpenAI",
                "Gemini",
                "DeepSeek",
                "Qwen",
                "Azure",
                "Ollama",
                "OneAPI",
            ]
            saved_provider = config.app.get("llm_provider", "rap").title()
            llm_provider = st.selectbox(
                tr("LLM Provider"),
                options=llm_providers,
                index=llm_providers.index(saved_provider)
                if saved_provider in llm_providers
                else 0,
            ).lower()
            config.app["llm_provider"] = llm_provider

            api_key = st.text_input(
                tr("API Key"),
                value=config.app.get(f"{llm_provider}_api_key", ""),
                type="password",
            )
            base_url = st.text_input(
                tr("Base Url"), value=config.app.get(f"{llm_provider}_base_url", "")
            )
            model_name = st.text_input(
                tr("Model Name"),
                value=config.app.get(f"{llm_provider}_model_name", ""),
                key=f"{llm_provider}_model_name_input",
            )
            if api_key:
                config.app[f"{llm_provider}_api_key"] = api_key
            if base_url:
                config.app[f"{llm_provider}_base_url"] = base_url
            if model_name:
                config.app[f"{llm_provider}_model_name"] = model_name
            if llm_provider == "azure":
                config.app["azure_api_version"] = st.text_input(
                    "API Version",
                    value=config.app.get("azure_api_version", "2024-02-15-preview"),
                )
            if llm_provider == "ollama":
                st.caption(
                    "Ollama：API Key 可隨意填寫；Base Url 通常為 http://localhost:11434/v1；"
                    "模型名稱以 `ollama list` 查詢。"
                )

        with cfg_cols[2]:
            st.write(tr("Video Source Settings"))

            def key_list(cfg_key):
                keys = config.app.get(cfg_key, [])
                return ", ".join([keys] if isinstance(keys, str) else keys)

            def save_keys(cfg_key, value):
                value = value.replace(" ", "")
                if value:
                    config.app[cfg_key] = value.split(",")

            save_keys(
                "pexels_api_keys",
                st.text_input(
                    tr("Pexels API Key"),
                    value=key_list("pexels_api_keys"),
                    type="password",
                ),
            )
            save_keys(
                "pixabay_api_keys",
                st.text_input(
                    tr("Pixabay API Key"),
                    value=key_list("pixabay_api_keys"),
                    type="password",
                ),
            )

        with cfg_cols[3]:
            st.write(tr("Voice Settings"))
            tts_servers = [
                ("Azure TTS V1", "azure-tts-v1"),
                ("Azure TTS V2", "azure-tts-v2"),
                ("SiliconFlow TTS", "siliconflow"),
            ]
            saved_tts_server = config.ui.get("tts_server", "azure-tts-v1")
            selected_tts_server = pick(
                tr("TTS Servers"),
                tts_servers,
                index=max(0, next((i for i, (_, v) in enumerate(tts_servers) if v == saved_tts_server), 0)),
            )
            config.ui["tts_server"] = selected_tts_server

            if selected_tts_server == "azure-tts-v2":
                config.azure["speech_region"] = st.text_input(
                    tr("Speech Region"), value=config.azure.get("speech_region", "")
                )
                config.azure["speech_key"] = st.text_input(
                    tr("Speech Key"),
                    value=config.azure.get("speech_key", ""),
                    type="password",
                    key="azure_speech_key_input",
                )
            elif selected_tts_server == "siliconflow":
                config.siliconflow["api_key"] = st.text_input(
                    tr("SiliconFlow API Key"),
                    value=config.siliconflow.get("api_key", ""),
                    type="password",
                    key="siliconflow_api_key_input",
                )

params = VideoParams(video_subject="")
uploaded_files = []

# ------------------------------------------------------------- panels
left_panel, middle_panel, right_panel = st.columns(3)

with left_panel:
    with st.container(border=True):
        st.write(tr("Video Script Settings"))
        params.video_subject = st.text_input(
            tr("Video Subject"), value=st.session_state["video_subject"]
        ).strip()

        video_languages = [(tr("Auto Detect"), "")] + [(c, c) for c in support_locales]
        params.video_language = pick(tr("Script Language"), video_languages)

        custom_script_prompt = st.text_area(
            tr("Custom Script Prompt"),
            value="",
            height=100,
            placeholder="Enter your custom prompt here. Leave it blank to use the default prompt.",
        )

        if st.button(tr("Generate Video Script and Keywords"), use_container_width=True):
            with st.spinner(tr("Generating Video Script and Keywords")):
                script = llm.generate_script(
                    video_subject=params.video_subject,
                    language=params.video_language,
                    custom_prompt=custom_script_prompt.strip() or None,
                )
                terms = llm.generate_terms(params.video_subject, script)
                if "Error: " in script:
                    st.error(tr(script))
                elif "Error: " in terms:
                    st.error(tr(terms))
                else:
                    st.session_state["video_script"] = script
                    st.session_state["video_terms"] = ", ".join(terms)

        params.video_script = st.text_area(
            tr("Video Script"), value=st.session_state["video_script"], height=280
        )
        if st.button(tr("Generate Video Keywords"), use_container_width=True):
            if not params.video_script:
                st.error(tr("Please Enter the Video Subject"))
                st.stop()
            with st.spinner(tr("Generating Video Keywords")):
                terms = llm.generate_terms(params.video_subject, params.video_script)
                if "Error: " in terms:
                    st.error(tr(terms))
                else:
                    st.session_state["video_terms"] = ", ".join(terms)

        params.video_terms = st.text_area(
            tr("Video Keywords"), value=st.session_state["video_terms"]
        )

with middle_panel:
    with st.container(border=True):
        st.write(tr("Video Settings"))
        video_sources = [
            (tr("Pexels"), "pexels"),
            (tr("Pixabay"), "pixabay"),
            (tr("Local file"), "local"),
        ]
        saved_source = config.app.get("video_source", "pexels")
        params.video_source = pick(
            tr("Video Source"),
            video_sources,
            index=max(0, next((i for i, (_, v) in enumerate(video_sources) if v == saved_source), 0)),
        )
        config.app["video_source"] = params.video_source

        if params.video_source == "local":
            uploaded_files = st.file_uploader(
                "Upload Local Files",
                type=["mp4", "mov", "avi", "flv", "mkv", "jpg", "jpeg", "png"],
                accept_multiple_files=True,
            )

        video_concat_modes = [(tr("Sequential"), "sequential"), (tr("Random"), "random")]
        params.video_concat_mode = VideoConcatMode(
            pick(tr("Video Concat Mode"), video_concat_modes, index=1)
        )

        video_aspect_ratios = [
            (tr("Portrait"), VideoAspect.portrait.value),
            (tr("Landscape"), VideoAspect.landscape.value),
            (tr("Square"), VideoAspect.square.value),
        ]
        params.video_aspect = VideoAspect(pick(tr("Video Ratio"), video_aspect_ratios))

        params.video_clip_duration = st.selectbox(
            tr("Clip Duration"), options=[2, 3, 4, 5, 6, 7, 8, 9, 10], index=3
        )
        params.video_count = st.selectbox(
            tr("Number of Videos Generated Simultaneously"),
            options=[1, 2, 3, 4, 5],
            index=0,
        )

        with st.expander(tr("Transitions")):
            video_transition_modes = [
                (tr("None"), VideoTransitionMode.none.value),
                (tr("Shuffle"), VideoTransitionMode.shuffle.value),
                (tr("FadeIn"), VideoTransitionMode.fade_in.value),
                (tr("FadeOut"), VideoTransitionMode.fade_out.value),
                (tr("SlideIn"), VideoTransitionMode.slide_in.value),
                (tr("SlideOut"), VideoTransitionMode.slide_out.value),
            ]
            params.video_transition_mode = VideoTransitionMode(
                pick(tr("Video Transition Mode"), video_transition_modes, label_visibility="collapsed")
            )

    with st.container(border=True):
        st.write(tr("Audio Settings"))

        # Voice list depends on the TTS server picked in Basic Settings.
        if config.ui.get("tts_server") == "siliconflow":
            filtered_voices = voice.get_siliconflow_voices()
        else:
            all_voices = voice.get_all_azure_voices(filter_locals=None)
            want_v2 = config.ui.get("tts_server") == "azure-tts-v2"
            filtered_voices = [v for v in all_voices if ("V2" in v) == want_v2]

        voice_options = [
            (v.replace("Female", tr("Female")).replace("Male", tr("Male")).replace("Neural", ""), v)
            for v in filtered_voices
        ]

        if voice_options:
            saved_voice_name = config.ui.get("voice_name", "")
            saved_voice_index = next(
                (i for i, (_, v) in enumerate(voice_options) if v == saved_voice_name),
                # default to the first voice matching the UI language
                next((i for i, (_, v) in enumerate(voice_options)
                      if v.lower().startswith(st.session_state["ui_language"].lower())), 0),
            )
            voice_name = pick(tr("Speech Synthesis"), voice_options, index=saved_voice_index)
            params.voice_name = voice_name
            config.ui["voice_name"] = voice_name

            if st.button(tr("Play Voice")):
                play_content = params.video_subject or params.video_script or tr("Voice Example")
                with st.spinner(tr("Synthesizing Voice")):
                    temp_dir = utils.storage_dir("temp", create=True)
                    audio_file = os.path.join(temp_dir, f"tmp-voice-{uuid4()}.mp3")

                    def _tts(text):
                        return voice.tts(
                            text=text,
                            voice_name=voice_name,
                            voice_rate=params.voice_rate,
                            voice_file=audio_file,
                            voice_volume=params.voice_volume,
                        )

                    sub_maker = _tts(play_content)
                    if not sub_maker:
                        # Fall back to simple English content in case the
                        # original text is unsupported by this voice.
                        sub_maker = _tts(
                            "This is a example voice. if you hear this, the voice synthesis failed with the original content."
                        )
                    if sub_maker and os.path.exists(audio_file):
                        st.audio(audio_file, format="audio/mp3")
                        os.remove(audio_file)
        else:
            st.warning(tr("No voices available for the selected TTS server. Please select another server."))
            params.voice_name = ""
            config.ui["voice_name"] = ""

        params.voice_volume = st.selectbox(
            tr("Speech Volume"),
            options=[0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 3.0, 4.0, 5.0],
            index=2,
        )
        params.voice_rate = st.selectbox(
            tr("Speech Rate"),
            options=[0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.5, 1.8, 2.0],
            index=2,
        )

        bgm_options = [
            (tr("No Background Music"), ""),
            (tr("Random Background Music"), "random"),
            (tr("Custom Background Music"), "custom"),
        ]
        params.bgm_type = pick(tr("Background Music"), bgm_options, index=1)
        if params.bgm_type == "custom":
            custom_bgm_file = st.text_input(tr("Custom Background Music File"))
            if custom_bgm_file and os.path.exists(custom_bgm_file):
                params.bgm_file = custom_bgm_file
        params.bgm_volume = st.selectbox(
            tr("Background Music Volume"),
            options=[round(x * 0.1, 1) for x in range(11)],
            index=2,
        )

with right_panel:
    with st.container(border=True):
        st.write(tr("Subtitle Settings"))
        params.subtitle_enabled = st.checkbox(tr("Enable Subtitles"), value=True)

        font_names = sorted(
            f
            for f in (os.listdir(font_dir) if os.path.isdir(font_dir) else [])
            if f.endswith((".ttf", ".ttc"))
        )
        saved_font_name = config.ui.get("font_name", "STHeitiMedium.ttc")
        params.font_name = st.selectbox(
            tr("Font"),
            font_names,
            index=font_names.index(saved_font_name) if saved_font_name in font_names else 0,
        )
        config.ui["font_name"] = params.font_name

        subtitle_positions = [
            (tr("Top"), "top"),
            (tr("Center"), "center"),
            (tr("Bottom"), "bottom"),
            (tr("Custom"), "custom"),
        ]
        params.subtitle_position = pick(tr("Position"), subtitle_positions, index=2)

        if params.subtitle_position == "custom":
            custom_position = st.text_input(
                tr("Custom Position (% from top)"), value="70.0"
            )
            try:
                params.custom_position = float(custom_position)
                if not 0 <= params.custom_position <= 100:
                    st.error(tr("Please enter a value between 0 and 100"))
            except ValueError:
                st.error(tr("Please enter a valid number"))

        color_cols = st.columns([0.3, 0.25, 0.2, 0.25])
        with color_cols[0]:
            params.text_fore_color = st.color_picker(
                tr("Font Color"), config.ui.get("text_fore_color", "#FFFFFF")
            )
            config.ui["text_fore_color"] = params.text_fore_color
        with color_cols[1]:
            params.font_size = st.slider(
                tr("Font Size"), 30, 100, config.ui.get("font_size", 60)
            )
            config.ui["font_size"] = params.font_size
        with color_cols[2]:
            params.stroke_color = st.color_picker(tr("Stroke Color"), "#000000")
        with color_cols[3]:
            params.stroke_width = st.slider(tr("Stroke Width"), 0.0, 10.0, 1.5)

# ------------------------------------------------------------- generate
start_button = st.button(tr("Generate Video"), use_container_width=True, type="primary")
if start_button:
    config.save_config()
    task_id = str(uuid4())
    if not params.video_subject and not params.video_script:
        st.error(tr("Video Script and Subject Cannot Both Be Empty"))
        st.stop()

    if params.video_source not in ["pexels", "pixabay", "local"]:
        st.error(tr("Please Select a Valid Video Source"))
        st.stop()

    if params.video_source == "pexels" and not config.app.get("pexels_api_keys", ""):
        st.error(tr("Please Enter the Pexels API Key"))
        st.stop()

    if params.video_source == "pixabay" and not config.app.get("pixabay_api_keys", ""):
        st.error(tr("Please Enter the Pixabay API Key"))
        st.stop()

    if uploaded_files:
        local_videos_dir = utils.storage_dir("local_videos", create=True)
        for file in uploaded_files:
            file_path = os.path.join(local_videos_dir, f"{file.file_id}_{file.name}")
            with open(file_path, "wb") as f:
                f.write(file.getbuffer())
            m = MaterialInfo()
            m.provider = "local"
            m.url = file_path
            if params.video_materials is None:
                params.video_materials = []
            params.video_materials.append(m)

    log_container = st.empty()
    log_records = []

    def log_received(msg):
        if config.ui.get("hide_log", False):
            return
        with log_container:
            log_records.append(msg)
            st.code("\n".join(log_records))

    # Remove this run's sink when done, otherwise sinks pile up on every rerun.
    sink_id = logger.add(log_received)
    try:
        st.toast(tr("Generating Video"))
        logger.info(tr("Start Generating Video"))
        logger.info(utils.to_json(params))

        result = tm.start(task_id=task_id, params=params)
        if not result or "videos" not in result:
            st.error(tr("Video Generation Failed"))
            st.stop()

        st.success(tr("Video Generation Completed"))
        video_files = result.get("videos", [])
        if video_files:
            player_cols = st.columns(len(video_files) * 2 + 1)
            for i, url in enumerate(video_files):
                player_cols[i * 2 + 1].video(url)

        # Reveal the task folder on Windows / macOS after a short delay.
        try:
            task_path = os.path.join(root_dir, "storage", "tasks", task_id)
            system = platform.system()
            if os.path.exists(task_path):
                opener = "start" if system == "Windows" else ("open" if system == "Darwin" else None)
                if opener:
                    os.system(f'{opener} "{task_path}"')
        except Exception as e:
            logger.error(e)
        logger.info(tr("Video Generation Completed"))
    finally:
        logger.remove(sink_id)

config.save_config()
