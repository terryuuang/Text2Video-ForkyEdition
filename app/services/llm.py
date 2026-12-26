import json
import re
from typing import List

from loguru import logger
from openai import AzureOpenAI, OpenAI

from app.config import config

_max_retries = 5

# OpenAI-compatible LLM providers: provider -> default base_url / model.
# Adding a provider here is all it takes to support it; credentials go in
# config.toml as `<provider>_api_key` (and optionally `<provider>_base_url`,
# `<provider>_model_name`).
OPENAI_COMPAT_PROVIDERS = {
# Taiwan NCHC RAP portal (OpenAI-compatible).
    "rap": {
        "base_url": "https://portal.genai.nchc.org.tw/api/v1",
        "model_name": "Llama-4-Maverick-17B-128E-Instruct-FP8",
    },
    "openai": {"base_url": "https://api.openai.com/v1", "model_name": "gpt-4.1-mini"},
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model_name": "gemini-2.0-flash",
    },
    "deepseek": {"base_url": "https://api.deepseek.com", "model_name": "deepseek-chat"},
    "qwen": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model_name": "qwen-plus",
    },
    "oneapi": {"base_url": "", "model_name": ""},
    "ollama": {
        "base_url": "http://localhost:11434/v1",
        "model_name": "qwen:7b",
        # Any non-empty string works as the Ollama API key.
        "api_key": "ollama",
    },
}


def _generate_response(prompt: str) -> str:
    """Send a single user prompt to the configured LLM and return the text.

    Errors are returned as an "Error: ..." string instead of raising.
    """
    try:
        llm_provider = config.app.get("llm_provider", "openai").lower().strip()
        logger.info(f"llm provider: {llm_provider}")

        api_key = config.app.get(f"{llm_provider}_api_key", "")
        model_name = config.app.get(f"{llm_provider}_model_name", "")
        base_url = config.app.get(f"{llm_provider}_base_url", "")

        if llm_provider in OPENAI_COMPAT_PROVIDERS:
            defaults = OPENAI_COMPAT_PROVIDERS[llm_provider]
            base_url = base_url or defaults["base_url"]
            model_name = model_name or defaults["model_name"]
            api_key = api_key or defaults.get("api_key", "")
        elif llm_provider == "azure":
            base_url = base_url or config.app.get("azure_base_url", "")
        else:
            raise ValueError(
                f"unknown llm provider: {llm_provider}, supported: "
                f"{', '.join(list(OPENAI_COMPAT_PROVIDERS) + ['azure'])}"
            )

        if llm_provider != "ollama" and not api_key:
            raise ValueError(
                f"{llm_provider}: api_key is not set, please set it in the config.toml file."
            )
        if not model_name:
            raise ValueError(
                f"{llm_provider}: model_name is not set, please set it in the config.toml file."
            )
        if not base_url:
            raise ValueError(
                f"{llm_provider}: base_url is not set, please set it in the config.toml file."
            )

        if llm_provider == "azure":
            client = AzureOpenAI(
                api_key=api_key,
                api_version=config.app.get("azure_api_version", "2024-02-15-preview"),
                azure_endpoint=base_url,
            )
        else:
            client = OpenAI(api_key=api_key, base_url=base_url)

        response = client.chat.completions.create(
            model=model_name, messages=[{"role": "user", "content": prompt}]
        )
        if not getattr(response, "choices", None):
            raise Exception(
                f'[{llm_provider}] returned an invalid response: "{response}", please check your network '
                f"connection and try again."
            )
        return response.choices[0].message.content
    except Exception as e:
        return f"Error: {str(e)}"


def generate_script(
    video_subject: str,
    language: str = "",
    paragraph_number: int = 1,
    custom_prompt: str = None,
) -> str:
    """Generate the narration script for a video subject.

    `custom_prompt` replaces the built-in prompt template when given; the
    placeholders {video_subject}, {paragraph_number} and {language} are
    substituted either way.
    """
    if custom_prompt:
        prompt = custom_prompt.replace("{video_subject}", video_subject).replace(
            "{paragraph_number}", str(paragraph_number)
        )
        prompt = prompt.replace("{language}", language or "")
    else:
        prompt = f"""
# Role: Video Script Generator

## Goals:
Generate a script for a video, depending on the subject of the video.

## Constrains:
1. the script is to be returned as a string with the specified number of paragraphs.
2. do not under any circumstance reference this prompt in your response.
3. get straight to the point, don't start with unnecessary things like, "welcome to this video".
4. you must not include any type of markdown or formatting in the script, never use a title.
5. only return the raw content of the script.
6. do not include "voiceover", "narrator" or similar indicators of what should be spoken at the beginning of each paragraph or line.
7. you must not mention the prompt, or anything about the script itself. also, never talk about the amount of paragraphs or lines. just write the script.
8. respond in the same language as the video subject.

# Initialization:
- video subject: {video_subject}
- number of paragraphs: {paragraph_number}
""".strip()
        if language:
            prompt += f"\n- language: {language}"

    final_script = ""
    logger.info(f"subject: {video_subject}")

    def format_response(response):
        # Strip markdown noise some models add despite the instructions.
        response = response.replace("*", "").replace("#", "")
        response = re.sub(r"\[.*\]", "", response)
        response = re.sub(r"\(.*\)", "", response)
        return "\n\n".join(response.split("\n\n"))

    last_error = ""
    for i in range(_max_retries):
        try:
            response = _generate_response(prompt=prompt)
            # `_generate_response` reports failures as an "Error: ..." string
            # instead of raising. They must not count as a script: previously
            # the first error string broke out of this loop immediately, so
            # `_max_retries` never applied to real (transient) failures.
            if not response:
                logger.error("llm returned an empty response")
            elif response.startswith("Error: "):
                last_error = response
                logger.error(f"llm request failed: {response}")
            else:
                candidate = format_response(response)
                # A quota-exhausted page from a free-tier provider is not a script.
                if "當日額度已消耗完" in candidate:
                    last_error = f"Error: {candidate}"
                    logger.error(f"llm quota exhausted: {candidate}")
                elif candidate:
                    final_script = candidate
                    break
                else:
                    logger.error("llm returned an empty response")
        except Exception as e:
            last_error = f"Error: {e}"
            logger.error(f"failed to generate script: {e}")

        if i < _max_retries - 1:
            logger.warning(f"failed to generate video script, trying again... {i + 1}")

    if not final_script and last_error:
        # Preserve the "Error: " prefix contract: task._start() fails the task
        # when the returned script contains it.
        final_script = last_error

    if "Error: " in final_script:
        logger.error(f"failed to generate video script: {final_script}")
    else:
        logger.success(f"completed: \n{final_script}")
    return final_script.strip()


def generate_terms(video_subject: str, video_script: str, amount: int = 5) -> List[str]:
    """Generate `amount` English stock-video search terms for a subject/script."""
    prompt = f"""
# Role: Video Search Terms Generator

## Goals:
Generate {amount} search terms for stock videos, depending on the subject of a video.

## Constrains:
1. the search terms are to be returned as a json-array of strings.
2. each search term should consist of 1-3 words, always add the main subject of the video.
3. you must only return the json-array of strings. you must not return anything else. you must not return the script.
4. the search terms must be related to the subject of the video.
5. reply with english search terms only.

## Output Example:
["search term 1", "search term 2", "search term 3","search term 4","search term 5"]

## Context:
### Video Subject
{video_subject}

### Video Script
{video_script}

Please note that you must use English for generating video search terms; Chinese is not accepted.
""".strip()

    logger.info(f"subject: {video_subject}")

    search_terms = []
    response = ""
    last_error = ""
    for i in range(_max_retries):
        try:
            response = _generate_response(prompt)
            if response.startswith("Error: "):
                # Retry transient LLM failures; the first error must not be
                # returned as-is (see generate_script for the same contract).
                last_error = response
                logger.error(f"failed to generate video terms: {response}")
                response = ""
            parsed = json.loads(response) if response else None
            if isinstance(parsed, list) and all(isinstance(t, str) for t in parsed):
                search_terms = parsed
            else:
                logger.error("response is not a list of strings.")
        except Exception as e:
            logger.warning(f"failed to generate video terms: {str(e)}")
            if response:
                # Recover a JSON array embedded in surrounding prose.
                match = re.search(r"\[.*]", response)
                if match:
                    try:
                        search_terms = json.loads(match.group())
                    except Exception:
                        pass

        if search_terms:
            break
        if i < _max_retries - 1:
            logger.warning(f"failed to generate video terms, trying again... {i + 1}")

    if not search_terms and last_error:
        # Keep the "Error: " string contract relied on by webui/Main.py.
        # task.generate_terms now fails the task explicitly when it receives
        # a string instead of a list (an error string used to be iterated
        # per-character as search terms downstream).
        return last_error

    logger.success(f"completed: \n{search_terms}")
    return search_terms
