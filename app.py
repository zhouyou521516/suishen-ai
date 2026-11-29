from __future__ import annotations

import base64
import copy
import hashlib
import importlib.util
import json
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
DATA_DIR = BASE_DIR / "data"
AUDIO_DIR = DATA_DIR / "audio"
DEBUG_AUDIO_DIR = DATA_DIR / "debug" / "audio"
TMP_DIR = DATA_DIR / "tmp"
SESSIONS_DIR = DATA_DIR / "sessions"
CONFIG_PATH = BASE_DIR / "config.local.json"
TOOLS_DIR = BASE_DIR / "tools"

HOST = os.environ.get("SUISHEN_HOST", "127.0.0.1")
PORT = int(os.environ.get("SUISHEN_PORT", "8766"))
MAX_BODY_BYTES = 18 * 1024 * 1024
ASR_ENGINES = {"auto", "whisper", "sapi"}
ASR_BACKENDS = {"auto", "faster", "cli"}
ASR_QUALITIES = {"fast", "balanced", "accurate"}
TTS_ENGINES = {"auto", "browser", "windows"}

DEFAULT_ASR_PROMPT = (
    "中文语音识别。保留中文、英文和代码术语，不要擅自翻译。"
    "常见词：Bun、Node.js、npm、pnpm、Python、API、ADB、HTTP、HTTPS、"
    "JSON、WebSocket、SQL、Docker、Git、GitHub、TypeScript、JavaScript、"
    "随身 AI、AI、OpenAI、Whisper、FFmpeg、TTS、ASR、SDK、CLI。"
)

DEFAULT_ASR_HOTWORDS = [
    "随身 AI",
    "Bun",
    "Node.js",
    "npm",
    "pnpm",
    "Python",
    "API",
    "ADB",
    "HTTP",
    "HTTPS",
    "JSON",
    "WebSocket",
    "SQL",
    "Docker",
    "Git",
    "GitHub",
    "TypeScript",
    "JavaScript",
    "AI",
    "OpenAI",
    "Whisper",
    "FFmpeg",
    "TTS",
    "ASR",
    "SDK",
    "CLI",
]

# Only normalize unambiguous Latin technical spellings. Custom replacements can
# be added in config.local.json without changing the application code.
SAFE_ASR_REPLACEMENTS = {
    "b u n": "Bun",
    "随身被按": "随身 AI",
    "随身被捱": "随身 AI",
    "随身被爱": "随身 AI",
    "随身被碍": "随身 AI",
    "随身被艾": "随身 AI",
    "随身被安": "随身 AI",
    "随身爱": "随身 AI",
    "node js": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "java script": "JavaScript",
    "typescript": "TypeScript",
    "type script": "TypeScript",
    "open ai": "OpenAI",
    "openai": "OpenAI",
    "git hub": "GitHub",
    "github": "GitHub",
    "web socket": "WebSocket",
    "websocket": "WebSocket",
    "faster whisper": "faster-whisper",
}

DEFAULT_CONFIG: dict[str, Any] = {
    "provider": {
        "baseUrl": "https://opencode.ai/inference/go/openai/v1",
        "apiKey": "",
        "model": "glm-5.3-flash",
        "visionModel": "glm-5.3-flash",
        "extraHeaders": {},
        "maxTokens": 1800,
        "temperature": 0.35,
        "timeoutSeconds": 120,
    },
    "speech": {
        "asrEngine": "auto",
        "asrBackend": "auto",
        "asrQuality": "balanced",
        "asrPrompt": DEFAULT_ASR_PROMPT,
        "asrHotwords": DEFAULT_ASR_HOTWORDS,
        "asrReplacements": {},
        "asrModel": "",
        "fasterWhisperModel": "",
        "whisperRuntimeDir": "",
        "whisperCli": "",
        "whisperThreads": 0,
        "recognizerCulture": "zh-CN",
        "ttsEngine": "auto",
        "ttsVoice": "Microsoft Yaoyao",
        "ttsRate": 1,
        "saveDebugAudio": False,
    },
    "assistant": {
        "maxHistory": 16,
        "autoListen": True,
        "voiceBargeIn": True,
        "visionPolicy": "smart",
        "maxImageBytes": 7 * 1024 * 1024,
    },
    "apiTools": [],
}

MODE_GUIDANCE = {
    "chat": (
        "当前是日常聊天模式。回答自然、直接、有温度，默认用中文。"
        "除非用户要求，不要长篇铺陈。"
    ),
    "vision": (
        "当前是看画面模式。只把图像里确实可见的内容当作事实。"
        "如果画面模糊、被遮挡或无法判断，要明确说不确定。"
        "先说结论，再补充关键依据。"
    ),
    "pro": (
        "当前是专业问答模式。先给可执行的结论，再给依据、步骤、风险和适用条件。"
        "区分事实、推断与建议。缺少关键信息时先指出缺口。"
        "不要编造来源、数据或已经执行过的操作。"
    ),
}

_config_lock = threading.RLock()
_config_cache: dict[str, Any] | None = None
_sessions_lock = threading.RLock()
_sessions_cache: dict[str, dict[str, Any]] = {}
_speech_lock = threading.RLock()
_asr_lock = threading.RLock()
_asr_assets_lock = threading.RLock()
_faster_whisper_model: Any = None
_faster_whisper_key = ""


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def ensure_dirs() -> None:
    for directory in (DATA_DIR, AUDIO_DIR, DEBUG_AUDIO_DIR, TMP_DIR, SESSIONS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temp, path)


def path_within(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, ValueError):
        return False


def get_config() -> dict[str, Any]:
    global _config_cache
    with _config_lock:
        if _config_cache is not None:
            return copy.deepcopy(_config_cache)
        if CONFIG_PATH.exists():
            try:
                raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError("config root must be an object")
                _config_cache = deep_merge(DEFAULT_CONFIG, raw)
            except Exception as exc:
                print(f"[config] cannot read config.local.json: {exc}", file=sys.stderr)
                _config_cache = copy.deepcopy(DEFAULT_CONFIG)
        else:
            _config_cache = copy.deepcopy(DEFAULT_CONFIG)
            atomic_write_json(CONFIG_PATH, _config_cache)
        return copy.deepcopy(_config_cache)


def save_config(value: dict[str, Any]) -> dict[str, Any]:
    global _config_cache
    merged = deep_merge(DEFAULT_CONFIG, value)
    with _config_lock:
        atomic_write_json(CONFIG_PATH, merged)
        _config_cache = merged
    return copy.deepcopy(merged)


def _resolve_config_path(value: Any) -> Path | None:
    text = str(value or "").strip()
    if not text:
        return None
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _first_existing(paths: list[Path]) -> Path | None:
    for path in paths:
        if path.is_file():
            return path
    return None


def find_ffmpeg() -> Path | None:
    candidates = [
        BASE_DIR / "ffmpeg" / "ffmpeg.exe",
        BASE_DIR / "bin" / "ffmpeg.exe",
    ]
    found = _first_existing(candidates)
    if found:
        return found
    system = shutil.which("ffmpeg")
    return Path(system) if system else None


def find_whisper(cfg: dict[str, Any] | None = None) -> tuple[Path | None, Path | None]:
    speech = (cfg or {}).get("speech") or {}
    configured_cli = _resolve_config_path(speech.get("whisperCli"))
    configured_model = _resolve_config_path(speech.get("asrModel"))
    cli_candidates = [
        configured_cli,
        BASE_DIR / "tools" / "whisper" / "whisper-cli.exe",
        BASE_DIR / "bin" / "whisper" / "whisper-cli.exe",
    ]
    cli = _first_existing([path for path in cli_candidates if path is not None])
    if cli is None:
        return None, None

    model_candidates = [
        configured_model,
        BASE_DIR / "models" / "ggml-small-q5_1.bin",
        cli.parent.parent / "models" / "ggml-small-q5_1.bin",
        cli.parent / "ggml-small-q5_1.bin",
    ]
    model = _first_existing([path for path in model_candidates if path is not None])
    return cli, model


def _is_ascii_path(path: Path) -> bool:
    try:
        return str(path).isascii()
    except Exception:
        return False


def whisper_runtime_dir(cfg: dict[str, Any] | None = None) -> Path:
    speech = (cfg or {}).get("speech") or {}
    configured = _resolve_config_path(speech.get("whisperRuntimeDir"))
    env_value = _resolve_config_path(os.environ.get("SUISHEN_ASR_RUNTIME"))
    candidates = [
        configured,
        env_value,
        BASE_DIR / "runtime",
    ]
    for candidate in candidates:
        if candidate is not None and _is_ascii_path(candidate):
            return candidate
    return BASE_DIR / "runtime" / "asr"


def find_faster_whisper_model(cfg: dict[str, Any] | None = None) -> str | None:
    speech = (cfg or {}).get("speech") or {}
    configured = _resolve_config_path(speech.get("fasterWhisperModel"))
    candidates = [
        configured,
        _resolve_config_path(os.environ.get("SUISHEN_FASTER_WHISPER_MODEL")),
        BASE_DIR / "models" / "faster-whisper-small",
        whisper_runtime_dir(cfg) / "models" / "faster-whisper-small",
    ]
    for candidate in candidates:
        if candidate is None:
            continue
        if (candidate / "model.bin").is_file() and (candidate / "tokenizer.json").is_file():
            return str(candidate)
    if faster_whisper_installed():
        return "small"
    return None


def faster_whisper_installed() -> bool:
    try:
        return importlib.util.find_spec("faster_whisper") is not None
    except (ImportError, ValueError):
        return False


def _ensure_ascii_file(source: Path, target: Path) -> Path:
    if not target.is_file() or target.stat().st_size != source.stat().st_size:
        with _asr_assets_lock:
            if not target.is_file() or target.stat().st_size != source.stat().st_size:
                target.parent.mkdir(parents=True, exist_ok=True)
                temp = target.with_name(target.name + f".{uuid.uuid4().hex}.tmp")
                try:
                    shutil.copy2(source, temp)
                    os.replace(temp, target)
                finally:
                    temp.unlink(missing_ok=True)
    return target


def speech_capabilities(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    speech = (cfg or {}).get("speech") or {}
    requested = str(speech.get("asrEngine", "auto"))
    if requested not in ASR_ENGINES:
        requested = "auto"
    backend = str(speech.get("asrBackend", "auto"))
    if backend not in ASR_BACKENDS:
        backend = "auto"
    cli, model = find_whisper(cfg)
    faster_model = find_faster_whisper_model(cfg)
    faster_package_ready = faster_whisper_installed()
    faster_ready = faster_model is not None and faster_package_ready
    cli_ready = bool(cli and model)
    whisper_ready = faster_ready or cli_ready
    if requested == "sapi":
        active = "sapi"
        active_backend = "sapi"
    elif requested == "whisper":
        active = "whisper" if whisper_ready else "unavailable"
        active_backend = (
            "faster-whisper"
            if faster_ready and backend in {"auto", "faster"}
            else "whisper-cli"
            if cli_ready
            else ""
        )
    else:
        active = "whisper" if whisper_ready else "sapi"
        active_backend = (
            "faster-whisper"
            if faster_ready and backend in {"auto", "faster"}
            else "whisper-cli"
            if cli_ready
            else "sapi"
        )
    return {
        "requested": requested,
        "backend": backend,
        "active": active,
        "activeBackend": active_backend,
        "whisperAvailable": whisper_ready,
        "fasterWhisperAvailable": faster_ready,
        "fasterWhisperInstalled": faster_package_ready,
        "fasterWhisperModel": str(faster_model) if faster_model else "",
        "whisperCli": str(cli) if cli else "",
        "whisperModel": (
            Path(faster_model).name
            if faster_ready and backend in {"auto", "faster"}
            else model.name
            if model
            else ""
        ),
        "runtimeDir": str(whisper_runtime_dir(cfg)),
        "ffmpegAvailable": bool(find_ffmpeg()),
    }


def public_settings(cfg: dict[str, Any]) -> dict[str, Any]:
    provider = cfg["provider"]
    speech = speech_capabilities(cfg)
    return {
        "baseUrl": provider.get("baseUrl", ""),
        "model": provider.get("model", ""),
        "visionModel": provider.get("visionModel", ""),
        "extraHeaderKeys": sorted((provider.get("extraHeaders") or {}).keys()),
        "apiKeyConfigured": bool(provider.get("apiKey")),
        "asrEngine": cfg["speech"].get("asrEngine", "auto"),
        "asrBackend": cfg["speech"].get("asrBackend", "auto"),
        "asrModel": cfg["speech"].get("asrModel", ""),
        "fasterWhisperModel": cfg["speech"].get("fasterWhisperModel", ""),
        "asrActive": speech["active"],
        "asrActiveBackend": speech["activeBackend"],
        "fasterWhisperAvailable": speech["fasterWhisperAvailable"],
        "fasterWhisperInstalled": speech["fasterWhisperInstalled"],
        "asrQuality": cfg["speech"].get("asrQuality", "balanced"),
        "ttsEngine": cfg["speech"].get("ttsEngine", "auto"),
        "ttsVoice": cfg["speech"].get("ttsVoice", ""),
        "ttsRate": cfg["speech"].get("ttsRate", 1),
        "saveDebugAudio": bool(cfg["speech"].get("saveDebugAudio", False)),
        "recognizerCulture": cfg["speech"].get("recognizerCulture", "zh-CN"),
        "autoListen": cfg["assistant"].get("autoListen", True),
        "voiceBargeIn": cfg["assistant"].get("voiceBargeIn", True),
        "visionPolicy": cfg["assistant"].get("visionPolicy", "smart"),
        "toolCount": len([x for x in cfg.get("apiTools", []) if x.get("enabled", True)]),
    }


def validate_session_id(value: Any) -> str:
    session_id = str(value or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", session_id):
        raise ApiError("无效的会话标识")
    return session_id


def session_path(session_id: str) -> Path:
    return SESSIONS_DIR / f"{session_id}.json"


def load_session(session_id: str) -> dict[str, Any]:
    with _sessions_lock:
        cached = _sessions_cache.get(session_id)
        if cached is not None:
            return copy.deepcopy(cached)
        path = session_path(session_id)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("messages"), list):
                    _sessions_cache[session_id] = data
                    return copy.deepcopy(data)
            except Exception:
                pass
        empty = {"sessionId": session_id, "updatedAt": time.time(), "messages": []}
        _sessions_cache[session_id] = empty
        return copy.deepcopy(empty)


def save_session(session_id: str, data: dict[str, Any]) -> None:
    data["updatedAt"] = time.time()
    with _sessions_lock:
        _sessions_cache[session_id] = copy.deepcopy(data)
        atomic_write_json(session_path(session_id), data)


def reset_session(session_id: str) -> None:
    with _sessions_lock:
        _sessions_cache.pop(session_id, None)
        try:
            session_path(session_id).unlink(missing_ok=True)
        except OSError:
            pass


def history_for_model(data: dict[str, Any], limit: int) -> list[dict[str, str]]:
    messages = []
    for item in data.get("messages", [])[-limit:]:
        role = item.get("role")
        content = item.get("content")
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            messages.append({"role": role, "content": content})
    return messages


def system_prompt(mode: str) -> str:
    now = datetime.now(timezone(timedelta(hours=8)))
    guidance = MODE_GUIDANCE.get(mode, MODE_GUIDANCE["chat"])
    return (
        "你是“随身 AI”，一个通过手机摄像头、麦克风和扬声器与用户交流的实时助手。"
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M:%S %Z')}。"
        f"{guidance}"
        "回答默认使用简体中文。语音回答应适合直接朗读，避免复杂表格和不必要的符号。"
        "默认先给结论，控制在 2 到 4 个短段落；用户要求详细说明时再展开。"
        "当问题依赖白名单工具才能获得的实时、本地或业务数据时，主动调用合适的工具，"
        "不要编造工具结果；不需要工具时直接回答。不要把“准备调用”说成“已经调用”。"
    )


def provider_endpoint(base_url: str, suffix: str) -> str:
    base = str(base_url or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise ApiError("模型接口地址必须以 http:// 或 https:// 开头")
    if base.endswith(suffix):
        return base
    return base + suffix


def http_json(
    url: str,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 120,
    method: str = "POST",
) -> Any:
    body = None
    request_headers = {
        "Accept": "application/json",
        "User-Agent": "SuishenAI/1.0",
    }
    if headers:
        request_headers.update({str(k): str(v) for k, v in headers.items()})
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json; charset=utf-8")
    request = urllib.request.Request(url, data=body, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")
        except Exception:
            pass
        try:
            parsed = json.loads(detail)
            message = parsed.get("error", {}).get("message") or parsed.get("message") or detail
        except Exception:
            message = detail or f"HTTP {exc.code}"
        raise ApiError(f"上游接口返回 {exc.code}: {str(message)[:600]}", 502) from exc
    except urllib.error.URLError as exc:
        raise ApiError(f"无法连接上游接口: {exc.reason}", 502) from exc
    except TimeoutError as exc:
        raise ApiError("上游接口请求超时", 504) from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise ApiError(f"上游接口返回了非 JSON 内容: {raw[:240]!r}", 502) from exc


def normalize_message_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(parts).strip()
    return ""


def tool_specs(cfg: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    specs = []
    by_name: dict[str, dict[str, Any]] = {}
    for item in cfg.get("apiTools", []):
        if not isinstance(item, dict) or item.get("enabled", True) is False:
            continue
        name = str(item.get("name", "")).strip()
        description = str(item.get("description", "")).strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name) or not description:
            continue
        parameters = item.get("parameters") or {"type": "object", "properties": {}}
        specs.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": parameters,
                },
            }
        )
        by_name[name] = item
    return specs, by_name


_placeholder = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def render_template(value: Any, arguments: dict[str, Any]) -> Any:
    if isinstance(value, str):
        return _placeholder.sub(
            lambda match: str(arguments.get(match.group(1), "")),
            value,
        )
    if isinstance(value, list):
        return [render_template(item, arguments) for item in value]
    if isinstance(value, dict):
        return {key: render_template(item, arguments) for key, item in value.items()}
    return value


def execute_api_tool(tool: dict[str, Any], arguments: dict[str, Any]) -> str:
    request_def = tool.get("request") or {}
    method = str(request_def.get("method", "GET")).upper()
    if method not in {"GET", "POST"}:
        return json.dumps({"ok": False, "error": "只允许 GET 或 POST"}, ensure_ascii=False)
    url = render_template(str(request_def.get("url", "")), arguments)
    if not url.startswith(("http://", "https://")):
        return json.dumps({"ok": False, "error": "工具 URL 无效"}, ensure_ascii=False)
    query = render_template(request_def.get("query") or {}, arguments)
    if query:
        separator = "&" if "?" in url else "?"
        url += separator + urllib.parse.urlencode(query, doseq=True)
    headers = render_template(request_def.get("headers") or {}, arguments)
    headers = {str(k): str(v) for k, v in headers.items()}
    body = render_template(request_def.get("body"), arguments)
    timeout = min(30, max(1, int(request_def.get("timeoutSeconds", 8))))
    try:
        result = http_json(
            url,
            payload=body if method == "POST" else None,
            headers=headers,
            timeout=timeout,
            method=method,
        )
        text = json.dumps(result, ensure_ascii=False)
        return text[:12000]
    except ApiError as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


def build_provider_headers(
    api_key: str,
    base_url: str,
    extra_headers: dict[str, Any],
) -> dict[str, str]:
    headers = {str(key): str(value) for key, value in extra_headers.items()}
    host = (urllib.parse.urlparse(base_url).hostname or "").lower()
    if host == "opencode.ai" or host.endswith(".opencode.ai"):
        if not any(key.lower() == "x-opencode-session" for key in headers):
            digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
            session_id = uuid.uuid5(uuid.NAMESPACE_URL, f"suishen-ai/opencode/{digest}")
            headers["x-opencode-session"] = str(session_id)
    headers["Authorization"] = f"Bearer {api_key}"
    return headers


def call_chat_model(
    cfg: dict[str, Any],
    model: str,
    messages: list[dict[str, Any]],
    max_tokens: int | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    provider = cfg["provider"]
    api_key = str(provider.get("apiKey", "")).strip()
    if not api_key:
        raise ApiError("还没有配置模型 API Key", 503)
    base_url = str(provider.get("baseUrl", ""))
    endpoint = provider_endpoint(base_url, "/chat/completions")
    headers = build_provider_headers(api_key, base_url, provider.get("extraHeaders") or {})
    specs, tools_by_name = tool_specs(cfg)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": max(64, int(max_tokens or provider.get("maxTokens", 1800))),
        "temperature": float(provider.get("temperature", 0.35)),
        "stream": False,
    }
    if specs:
        payload["tools"] = specs
        payload["tool_choice"] = "auto"

    events: list[dict[str, Any]] = []
    for _ in range(3):
        response = http_json(
            endpoint,
            payload=payload,
            headers=headers,
            timeout=float(provider.get("timeoutSeconds", 120)),
        )
        choices = response.get("choices") or []
        if not choices:
            raise ApiError("模型没有返回 choices", 502)
        message = choices[0].get("message") or {}
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            return message, events

        assistant_message: dict[str, Any] = {
            "role": "assistant",
            "content": message.get("content") or "",
            "tool_calls": tool_calls,
        }
        messages.append(assistant_message)
        for call in tool_calls:
            function = call.get("function") or {}
            name = str(function.get("name", ""))
            raw_arguments = function.get("arguments") or "{}"
            try:
                arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
                if not isinstance(arguments, dict):
                    arguments = {}
            except Exception:
                arguments = {}
            tool = tools_by_name.get(name)
            if tool is None:
                result = json.dumps({"ok": False, "error": f"未知工具 {name}"}, ensure_ascii=False)
            else:
                result = execute_api_tool(tool, arguments)
            events.append({"name": name, "arguments": arguments, "ok": not result.startswith('{"ok": false')})
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.get("id", ""),
                    "content": result,
                }
            )
    raise ApiError("模型连续多次请求工具，已停止", 502)


def run_powershell_script(script_name: str, arguments: list[str], timeout: float = 90) -> str:
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        raise ApiError("找不到 Windows PowerShell，无法使用本地语音能力", 503)
    script = TOOLS_DIR / script_name
    if not script.exists():
        raise ApiError(f"缺少语音脚本 {script_name}", 503)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    command = [
        powershell,
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        *arguments,
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=timeout,
            creationflags=creationflags,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ApiError("本地语音处理超时", 504) from exc
    stdout = result.stdout.decode("utf-8", "replace").strip()
    stderr = result.stderr.decode("utf-8", "replace").strip()
    if result.returncode != 0:
        raise ApiError((stderr or stdout or "本地语音处理失败")[:800], 500)
    return stdout


def _clean_whisper_text(raw: str) -> str:
    lines: list[str] = []
    for line in (raw or "").replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = re.sub(r"^\s*\[[^\]]+\]\s*", "", line).strip()
        line = re.sub(r"\s+", " ", line)
        if not line:
            continue
        if re.search(r"(字幕|subtitle|www\.|https?://|请不吝点赞|明镜与点点)", line, re.I):
            continue
        line = re.sub(r"([，。！？,.!?])\1+", r"\1", line)
        if not lines or line != lines[-1]:
            lines.append(line)
    text = "\n".join(lines).strip()
    return text if re.search(r"[\w\u4e00-\u9fff]", text) else ""


def _asr_hotwords_text(cfg: dict[str, Any]) -> str:
    speech = cfg.get("speech") or {}
    value = speech.get("asrHotwords", DEFAULT_ASR_HOTWORDS)
    if isinstance(value, str):
        words = re.split(r"[,，;；\n]+", value)
    elif isinstance(value, list):
        words = [str(item) for item in value]
    else:
        words = []
    clean: list[str] = []
    seen: set[str] = set()
    for word in words:
        word = re.sub(r"\s+", " ", word).strip()
        if not word or len(word) > 48 or word.casefold() in seen:
            continue
        seen.add(word.casefold())
        clean.append(word)
    return ", ".join(clean[:80])


def _apply_asr_corrections(text: str, cfg: dict[str, Any] | None = None) -> str:
    value = (text or "").strip()
    if not value:
        return value

    # Speech models commonly split short English abbreviations into letters.
    for abbreviation in ("API", "ADB", "HTTP", "HTTPS", "JSON", "SQL", "TTS", "ASR", "SDK", "CLI"):
        separated = r"[\s.-]*".join(abbreviation)
        value = re.sub(
            rf"(?<![A-Za-z0-9]){separated}(?![A-Za-z0-9])",
            abbreviation,
            value,
            flags=re.IGNORECASE,
        )

    replacements = dict(SAFE_ASR_REPLACEMENTS)
    custom = ((cfg or {}).get("speech") or {}).get("asrReplacements")
    if isinstance(custom, dict):
        for source, target in custom.items():
            source = str(source or "").strip()
            target = str(target or "").strip()
            if source and target and len(source) <= 64 and len(target) <= 64:
                replacements[source] = target

    for source, target in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        if re.fullmatch(r"[A-Za-z0-9 ._+\-/]+", source):
            value = re.sub(
                rf"(?<![A-Za-z0-9]){re.escape(source)}(?![A-Za-z0-9])",
                target,
                value,
                flags=re.IGNORECASE,
            )
        else:
            value = value.replace(source, target)
    value = re.sub(r"随身\s*AI(?=[\u4e00-\u9fff])", "随身 AI ", value)
    return re.sub(r"[ \t]+", " ", value).strip()


def _prepare_whisper_wav(wav_path: Path, runtime_dir: Path) -> tuple[Path, bool]:
    input_dir = runtime_dir / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    prepared = input_dir / f"{uuid.uuid4().hex}.asr.wav"
    try:
        with wave.open(str(wav_path), "rb") as handle:
            if (
                handle.getnchannels() == 1
                and handle.getsampwidth() == 2
                and handle.getframerate() == 16000
            ):
                shutil.copyfile(wav_path, prepared)
                return prepared, False
    except (OSError, wave.Error):
        pass
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        shutil.copyfile(wav_path, prepared)
        return prepared, False
    command = [
        str(ffmpeg),
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(wav_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-af",
        "highpass=f=70,lowpass=f=7800,loudnorm=I=-18:TP=-1.5:LRA=11",
        "-c:a",
        "pcm_s16le",
        str(prepared),
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=90,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        if result.returncode == 0 and prepared.is_file() and prepared.stat().st_size > 1024:
            return prepared, True
    except (OSError, subprocess.TimeoutExpired):
        pass
    prepared.unlink(missing_ok=True)
    shutil.copyfile(wav_path, prepared)
    return prepared, False


def _get_faster_whisper_model(cfg: dict[str, Any]) -> Any:
    global _faster_whisper_model, _faster_whisper_key
    model_dir = find_faster_whisper_model(cfg)
    if model_dir is None:
        raise ApiError("没有找到 faster-whisper 模型", 503)
    threads = int(cfg["speech"].get("whisperThreads", 0) or 0)
    if threads <= 0:
        threads = max(4, min(12, os.cpu_count() or 4))
    key = f"{model_dir}|{threads}"
    with _asr_lock:
        if _faster_whisper_model is not None and _faster_whisper_key == key:
            return _faster_whisper_model
        try:
            from faster_whisper import WhisperModel
        except Exception as exc:
            raise ApiError(f"faster-whisper 未安装: {exc}", 503) from exc
        try:
            model = WhisperModel(
                str(model_dir),
                device="cpu",
                compute_type="int8",
                cpu_threads=threads,
                num_workers=1,
            )
        except Exception as exc:
            raise ApiError(f"faster-whisper 模型加载失败: {exc}", 503) from exc
        _faster_whisper_model = model
        _faster_whisper_key = key
        return model


def _recognize_faster_whisper(wav_path: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    model_dir = find_faster_whisper_model(cfg)
    if model_dir is None:
        raise ApiError("没有找到 faster-whisper 模型", 503)
    model = _get_faster_whisper_model(cfg)
    prepared, cleaned = _prepare_whisper_wav(wav_path, whisper_runtime_dir(cfg))
    speech = cfg.get("speech") or {}
    quality = str(speech.get("asrQuality", "balanced"))
    if quality not in ASR_QUALITIES:
        quality = "balanced"
    beam_size = {"fast": 1, "balanced": 3, "accurate": 5}[quality]
    initial_prompt = str(speech.get("asrPrompt") or DEFAULT_ASR_PROMPT).strip()[:1200]
    hotwords = _asr_hotwords_text(cfg)
    transcribe_options: dict[str, Any] = {
        "language": "zh",
        "beam_size": beam_size,
        "temperature": 0.0,
        "vad_filter": quality != "fast",
        "vad_parameters": {"min_silence_duration_ms": 280, "speech_pad_ms": 120},
        "condition_on_previous_text": False,
        "without_timestamps": True,
        "initial_prompt": initial_prompt or None,
        "no_speech_threshold": 0.6,
        "log_prob_threshold": -1.0,
        "compression_ratio_threshold": 2.4,
    }
    if hotwords:
        transcribe_options["hotwords"] = hotwords
    try:
        with _asr_lock:
            segments, info = model.transcribe(str(prepared), **transcribe_options)
            segment_list = list(segments)
    except Exception as exc:
        raise ApiError(f"faster-whisper 识别失败: {exc}", 500) from exc
    finally:
        prepared.unlink(missing_ok=True)
    text = "".join(segment.text for segment in segment_list).strip()
    text = _clean_whisper_text(text)
    text = _apply_asr_corrections(text, cfg)
    if not text:
        raise ApiError("没有识别到语音", 422)
    probabilities = [
        math.exp(min(0.0, float(segment.avg_logprob)))
        for segment in segment_list
        if getattr(segment, "avg_logprob", None) is not None
    ]
    confidence = round(sum(probabilities) / len(probabilities), 3) if probabilities else None
    return {
        "ok": True,
        "text": text,
        "confidence": confidence,
        "engine": "whisper",
        "backend": "faster-whisper",
        "model": Path(model_dir).name,
        "language": getattr(info, "language", "zh"),
        "preprocessed": cleaned,
    }


def _recognize_whisper(wav_path: Path, cfg: dict[str, Any]) -> dict[str, Any]:
    cli, model = find_whisper(cfg)
    if not cli or not model:
        raise ApiError("Whisper 没有找到 whisper-cli.exe 或中文模型", 503)
    runtime_dir = whisper_runtime_dir(cfg)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    safe_model = (
        model
        if _is_ascii_path(model)
        else _ensure_ascii_file(model, runtime_dir / "models" / model.name)
    )
    prepared, cleaned = _prepare_whisper_wav(wav_path, runtime_dir)
    output_dir = runtime_dir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_base = output_dir / f"{uuid.uuid4().hex}.whisper"
    threads = int(cfg["speech"].get("whisperThreads", 0) or 0)
    if threads <= 0:
        threads = max(4, min(12, os.cpu_count() or 4))
    command = [
        str(cli),
        "-m",
        str(safe_model),
        "-f",
        str(prepared),
        "-l",
        "zh",
        "-t",
        str(threads),
        "-mc",
        "0",
        "-sns",
        "-nt",
        "--prompt",
        str(cfg["speech"].get("asrPrompt") or DEFAULT_ASR_PROMPT)[:1200],
        "-otxt",
        "-of",
        str(output_base),
        "--no-prints",
    ]
    result = None
    try:
        result = subprocess.run(
            command,
            cwd=str(runtime_dir),
            capture_output=True,
            timeout=180,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        Path(str(output_base) + ".txt").unlink(missing_ok=True)
        raise ApiError(f"Whisper 执行失败: {exc}", 504) from exc
    finally:
        prepared.unlink(missing_ok=True)
    text_path = Path(str(output_base) + ".txt")
    raw = text_path.read_text(encoding="utf-8", errors="replace") if text_path.exists() else ""
    text_path.unlink(missing_ok=True)
    text = _clean_whisper_text(raw)
    text = _apply_asr_corrections(text, cfg)
    if result.returncode != 0 or not text:
        detail = result.stderr.decode("utf-8", "replace").strip()[-500:]
        raise ApiError(detail or "Whisper 没有识别到语音", 422)
    return {
        "ok": True,
        "text": text,
        "confidence": None,
        "engine": "whisper",
        "backend": "whisper-cli",
        "model": safe_model.name,
        "preprocessed": cleaned,
    }


def _recognize_sapi(wav_path: Path, culture: str) -> dict[str, Any]:
    with _speech_lock:
        output = run_powershell_script(
            "recognize.ps1",
            ["-Path", str(wav_path), "-Culture", culture],
            timeout=60,
        )
    try:
        data = json.loads(output)
    except Exception as exc:
        raise ApiError(f"语音识别脚本返回异常: {output[:400]}", 500) from exc
    if not data.get("ok"):
        raise ApiError(data.get("error") or "没有识别到语音", 422)
    return {**data, "engine": "sapi"}


def recognize_wav(
    wav_path: Path,
    culture: str,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    try:
        with wave.open(str(wav_path), "rb") as handle:
            if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                raise ApiError("语音识别只接受 16-bit 单声道 WAV")
    except wave.Error as exc:
        raise ApiError(f"WAV 文件无效: {exc}") from exc
    active_cfg = cfg or get_config()
    requested = str(active_cfg["speech"].get("asrEngine", "auto"))
    if requested not in ASR_ENGINES:
        requested = "auto"
    backend = str(active_cfg["speech"].get("asrBackend", "auto"))
    if backend not in ASR_BACKENDS:
        backend = "auto"
    if requested in {"auto", "whisper"}:
        if backend in {"auto", "faster"} and find_faster_whisper_model(active_cfg):
            try:
                return _recognize_faster_whisper(wav_path, active_cfg)
            except ApiError as exc:
                print(f"[asr] faster-whisper failed: {exc}", file=sys.stderr)
                if backend == "faster":
                    raise
        if backend in {"auto", "cli"}:
            try:
                return _recognize_whisper(wav_path, active_cfg)
            except ApiError as exc:
                if requested == "whisper" and backend == "cli":
                    raise
                if requested == "whisper" and backend == "auto":
                    raise
                print(f"[asr] Whisper fallback: {exc}", file=sys.stderr)
    return _recognize_sapi(wav_path, culture)


def warm_up_asr(cfg: dict[str, Any] | None = None) -> None:
    active_cfg = cfg or get_config()
    if str(active_cfg["speech"].get("asrEngine", "auto")) == "sapi":
        return
    if str(active_cfg["speech"].get("asrBackend", "auto")) == "cli":
        return
    if not find_faster_whisper_model(active_cfg):
        return
    try:
        started = time.time()
        _get_faster_whisper_model(active_cfg)
        print(f"[asr] faster-whisper ready in {time.time() - started:.1f}s", file=sys.stderr)
    except Exception as exc:
        print(f"[asr] warmup failed: {exc}", file=sys.stderr)


def safe_tts_text(text: str) -> str:
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"[#*_>`~|]", " ", text)
    text = re.sub(r"\[(.*?)\]\((.*?)\)", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:4500]


def wav_is_usable(path: Path, minimum_seconds: float = 0.08) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 1024:
            return False
        with wave.open(str(path), "rb") as handle:
            if handle.getnframes() <= 0 or handle.getframerate() <= 0:
                return False
            return handle.getnframes() / handle.getframerate() >= minimum_seconds
    except (OSError, wave.Error):
        return False


def synthesize_speech(text: str, cfg: dict[str, Any]) -> dict[str, Any]:
    clean = safe_tts_text(text)
    if not clean:
        raise ApiError("没有可朗读的文本")
    voice = str(cfg["speech"].get("ttsVoice", "Microsoft Yaoyao"))
    if not re.fullmatch(r"[A-Za-z0-9 ._()\-]{1,120}", voice):
        voice = "Microsoft Yaoyao"
    rate = max(-10, min(10, int(cfg["speech"].get("ttsRate", 1))))
    digest = hashlib.sha256(f"{voice}|{rate}|{clean}".encode("utf-8")).hexdigest()[:32]
    wav_path = AUDIO_DIR / f"{digest}.wav"
    if wav_is_usable(wav_path):
        return {"url": f"/audio/{wav_path.name}", "cached": True, "chars": len(clean)}
    wav_path.unlink(missing_ok=True)

    text_path = TMP_DIR / f"{uuid.uuid4().hex}.txt"
    text_path.write_text(clean, encoding="utf-8")
    try:
        with _speech_lock:
            output = run_powershell_script(
                "synthesize.ps1",
                [
                    "-TextPath",
                    str(text_path),
                    "-OutPath",
                    str(wav_path),
                    "-Voice",
                    voice,
                    "-Rate",
                    str(rate),
                ],
                timeout=120,
            )
        try:
            result = json.loads(output)
        except Exception:
            result = {}
        if not wav_is_usable(wav_path):
            wav_path.unlink(missing_ok=True)
            raise ApiError(result.get("error") or "语音合成没有生成有效文件", 500)
        return {
            "url": f"/audio/{wav_path.name}",
            "cached": False,
            "chars": len(clean),
            "voice": result.get("voice", voice),
        }
    finally:
        try:
            text_path.unlink(missing_ok=True)
        except OSError:
            pass


def validate_image_data_url(value: Any, max_bytes: int) -> str | None:
    if not value:
        return None
    if not isinstance(value, str):
        raise ApiError("图片格式无效")
    match = re.match(r"^data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=\r\n]+)$", value)
    if not match:
        raise ApiError("图片必须是 JPEG、PNG 或 WebP data URL")
    encoded = match.group(2)
    if len(encoded) > int(max_bytes * 1.5):
        raise ApiError("图片太大，请降低画质后重试", 413)
    try:
        raw = base64.b64decode(encoded, validate=False)
    except Exception as exc:
        raise ApiError("图片 base64 无效") from exc
    if len(raw) > max_bytes:
        raise ApiError("图片太大，请降低画质后重试", 413)
    return f"data:{match.group(1)};base64,{encoded}"


def build_user_message(text: str, image_data_url: str | None) -> Any:
    if not image_data_url:
        return text
    return [
        {"type": "text", "text": text},
        {"type": "image_url", "image_url": {"url": image_data_url}},
    ]


def handle_chat(body: dict[str, Any]) -> dict[str, Any]:
    cfg = get_config()
    session_id = validate_session_id(body.get("sessionId"))
    text = str(body.get("text") or "").strip()
    mode = str(body.get("mode") or "chat")
    if mode not in MODE_GUIDANCE:
        mode = "chat"
    image = validate_image_data_url(
        body.get("image"),
        int(cfg["assistant"].get("maxImageBytes", 7 * 1024 * 1024)),
    )
    if not text and not image:
        raise ApiError("消息不能为空")
    if len(text) > 12000:
        raise ApiError("消息过长")

    session_data = load_session(session_id)
    history = history_for_model(
        session_data,
        int(cfg["assistant"].get("maxHistory", 16)),
    )
    user_text = text or "请看看当前画面，并告诉我最值得注意的内容。"
    system_content = system_prompt(mode)
    voice_mode = bool(body.get("voice"))
    if voice_mode:
        system_content += (
            "这是语音对话：除非用户明确要求详细说明，只用 1 到 2 句短句回答，"
            "总字数尽量不超过 70 个汉字，先给结论；"
            "不要朗读列表、表格、代码块或逐条步骤。"
        )
    messages: list[dict[str, Any]] = [{"role": "system", "content": system_content}]
    messages.extend(history)
    messages.append({"role": "user", "content": build_user_message(user_text, image)})

    provider = cfg["provider"]
    model = str(provider.get("visionModel") if image else provider.get("model"))
    started = time.time()
    message, tool_events = call_chat_model(
        cfg,
        model,
        messages,
        max_tokens=500 if voice_mode else None,
    )
    answer = normalize_message_content(message.get("content"))
    if not answer:
        raise ApiError("模型返回了空回答", 502)

    now = time.time()
    session_data["messages"].append(
        {
            "role": "user",
            "content": user_text,
            "mode": mode,
            "hasImage": bool(image),
            "createdAt": now,
        }
    )
    session_data["messages"].append(
        {
            "role": "assistant",
            "content": answer,
            "mode": mode,
            "model": model,
            "createdAt": time.time(),
        }
    )
    save_session(session_id, session_data)
    return {
        "answer": answer,
        "model": model,
        "mode": mode,
        "usedVision": bool(image),
        "latencyMs": int((time.time() - started) * 1000),
        "toolEvents": tool_events,
    }


def update_settings(body: dict[str, Any]) -> dict[str, Any]:
    cfg = get_config()
    provider = cfg["provider"]
    if "baseUrl" in body:
        base_url = str(body.get("baseUrl") or "").strip()
        if base_url and not base_url.startswith(("http://", "https://")):
            raise ApiError("接口地址必须以 http:// 或 https:// 开头")
        provider["baseUrl"] = base_url
    if body.get("apiKey"):
        provider["apiKey"] = str(body["apiKey"]).strip()
    if body.get("clearApiKey"):
        provider["apiKey"] = ""
    if "model" in body:
        provider["model"] = str(body.get("model") or "").strip()
    if "visionModel" in body:
        provider["visionModel"] = str(body.get("visionModel") or "").strip()
    if body.get("clearExtraHeaders"):
        provider["extraHeaders"] = {}
    elif "extraHeaders" in body:
        headers = body.get("extraHeaders") or {}
        if not isinstance(headers, dict):
            raise ApiError("额外请求头必须是对象")
        cleaned_headers = {
            str(key): str(value)
            for key, value in headers.items()
            if str(key).strip() and value is not None
        }
        if cleaned_headers:
            provider["extraHeaders"] = cleaned_headers
    if "asrEngine" in body:
        asr_engine = str(body.get("asrEngine") or "auto").strip()
        if asr_engine not in ASR_ENGINES:
            raise ApiError("语音识别引擎必须是 auto、whisper 或 sapi")
        cfg["speech"]["asrEngine"] = asr_engine
    if "asrBackend" in body:
        asr_backend = str(body.get("asrBackend") or "auto").strip()
        if asr_backend not in ASR_BACKENDS:
            raise ApiError("识别后端必须是 auto、faster 或 cli")
        cfg["speech"]["asrBackend"] = asr_backend
    if "asrQuality" in body:
        asr_quality = str(body.get("asrQuality") or "balanced").strip()
        if asr_quality not in ASR_QUALITIES:
            raise ApiError("识别质量必须是 fast、balanced 或 accurate")
        cfg["speech"]["asrQuality"] = asr_quality
    if "asrPrompt" in body:
        cfg["speech"]["asrPrompt"] = str(body.get("asrPrompt") or "").strip()[:1200]
    if "asrHotwords" in body:
        hotwords = body.get("asrHotwords") or []
        if not isinstance(hotwords, (list, str)):
            raise ApiError("识别热词必须是数组或逗号分隔文本")
        cfg["speech"]["asrHotwords"] = hotwords
    if "asrReplacements" in body:
        replacements = body.get("asrReplacements") or {}
        if not isinstance(replacements, dict):
            raise ApiError("识别纠错表必须是对象")
        cfg["speech"]["asrReplacements"] = {
            str(source): str(target)
            for source, target in replacements.items()
            if str(source).strip() and str(target).strip()
        }
    if "asrModel" in body:
        cfg["speech"]["asrModel"] = str(body.get("asrModel") or "").strip()
    if "fasterWhisperModel" in body:
        cfg["speech"]["fasterWhisperModel"] = str(body.get("fasterWhisperModel") or "").strip()
    if "ttsEngine" in body:
        tts_engine = str(body.get("ttsEngine") or "auto").strip()
        if tts_engine not in TTS_ENGINES:
            raise ApiError("朗读方式必须是 auto、browser 或 windows")
        cfg["speech"]["ttsEngine"] = tts_engine
    if "ttsVoice" in body:
        cfg["speech"]["ttsVoice"] = str(body.get("ttsVoice") or "Microsoft Yaoyao").strip()
    if "ttsRate" in body:
        cfg["speech"]["ttsRate"] = max(-10, min(10, int(body.get("ttsRate", 1))))
    if "saveDebugAudio" in body:
        cfg["speech"]["saveDebugAudio"] = bool(body.get("saveDebugAudio"))
    if "autoListen" in body:
        cfg["assistant"]["autoListen"] = bool(body.get("autoListen"))
    if "voiceBargeIn" in body:
        cfg["assistant"]["voiceBargeIn"] = bool(body.get("voiceBargeIn"))
    if "visionPolicy" in body:
        vision_policy = str(body.get("visionPolicy") or "smart").strip()
        if vision_policy not in {"smart", "always", "off"}:
            raise ApiError("画面策略必须是 smart、always 或 off")
        cfg["assistant"]["visionPolicy"] = vision_policy
    saved = save_config(cfg)
    return public_settings(saved)


class SuishenHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SuishenAI/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("SUISHEN_QUIET") != "1":
            print(f"[http] {self.address_string()} {fmt % args}", file=sys.stderr)

    def send_json(self, status: int, value: Any) -> None:
        raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.security_headers()
        self.end_headers()
        self.wfile.write(raw)

    def send_error_json(self, status: int, message: str) -> None:
        self.send_json(status, {"ok": False, "error": message})

    def security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(self), microphone=(self)")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
            "script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; "
            "worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'",
        )

    def _read_request_body(self) -> bytes:
        if self._request_body is not None:
            return self._request_body
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ApiError("Content-Length 无效") from exc
        if length < 0:
            raise ApiError("Content-Length 无效")
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            raise ApiError("请求体太大", 413)
        self._request_body = self.rfile.read(length) if length else b""
        return self._request_body

    def read_json(self) -> dict[str, Any]:
        raw = self._read_request_body()
        if not raw:
            raise ApiError("请求体为空")
        try:
            value = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ApiError("请求必须是 UTF-8 JSON") from exc
        if not isinstance(value, dict):
            raise ApiError("JSON 根节点必须是对象")
        return value

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/health":
                cfg = get_config()
                speech = speech_capabilities(cfg)
                self.send_json(
                    200,
                    {
                        "ok": True,
                        "service": "suishen-ai",
                        "configured": bool(cfg["provider"].get("apiKey")),
                        "textModel": cfg["provider"].get("model"),
                        "visionModel": cfg["provider"].get("visionModel"),
                        "localSpeech": True,
                        "speechEngine": speech["active"],
                        "speechBackend": speech["activeBackend"],
                        "speechModel": speech["whisperModel"],
                        "whisperAvailable": speech["whisperAvailable"],
                        "fasterWhisperAvailable": speech["fasterWhisperAvailable"],
                        "fasterWhisperInstalled": speech["fasterWhisperInstalled"],
                        "asrQuality": cfg["speech"].get("asrQuality", "balanced"),
                        "ffmpegAvailable": speech["ffmpegAvailable"],
                        "ttsVoice": cfg["speech"].get("ttsVoice"),
                    },
                )
                return
            if path == "/api/settings":
                self.send_json(200, {"ok": True, "settings": public_settings(get_config())})
                return
            if path == "/api/session":
                query = urllib.parse.parse_qs(parsed.query)
                session_id = validate_session_id((query.get("sessionId") or [""])[0])
                self.send_json(200, {"ok": True, "session": load_session(session_id)})
                return
            if path.startswith("/audio/"):
                name = Path(path).name
                if not re.fullmatch(r"[a-f0-9]{32}\.wav", name):
                    self.send_error_json(404, "音频不存在")
                    return
                target = (AUDIO_DIR / name).resolve()
                if not path_within(target, AUDIO_DIR) or not target.exists():
                    self.send_error_json(404, "音频不存在")
                    return
                raw = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "private, max-age=3600")
                self.security_headers()
                self.end_headers()
                self.wfile.write(raw)
                return
            self.serve_static(path)
        except ApiError as exc:
            self.send_error_json(exc.status, str(exc))
        except Exception as exc:
            print(f"[error] GET {path}: {exc}", file=sys.stderr)
            self.send_error_json(500, "服务器内部错误")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        self._request_body = None
        try:
            self._read_request_body()
            if path == "/api/settings":
                self.send_json(200, {"ok": True, "settings": update_settings(self.read_json())})
                return
            if path == "/api/chat":
                self.send_json(200, {"ok": True, **handle_chat(self.read_json())})
                return
            if path == "/api/reset":
                body = self.read_json()
                reset_session(validate_session_id(body.get("sessionId")))
                self.send_json(200, {"ok": True})
                return
            if path == "/api/recognize":
                body = self.read_json()
                encoded = str(body.get("audio") or "")
                if not encoded:
                    raise ApiError("缺少音频")
                try:
                    raw = base64.b64decode(encoded, validate=False)
                except Exception as exc:
                    raise ApiError("音频 base64 无效") from exc
                if len(raw) > 8 * 1024 * 1024:
                    raise ApiError("音频太大", 413)
                temp_path = TMP_DIR / f"{uuid.uuid4().hex}.wav"
                temp_path.write_bytes(raw)
                debug_audio = ""
                try:
                    started = time.time()
                    cfg = get_config()
                    if cfg["speech"].get("saveDebugAudio"):
                        DEBUG_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
                        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                        debug_path = DEBUG_AUDIO_DIR / f"input-{stamp}-{uuid.uuid4().hex[:6]}.wav"
                        shutil.copyfile(temp_path, debug_path)
                        debug_audio = debug_path.name
                    result = recognize_wav(
                        temp_path,
                        str(cfg["speech"].get("recognizerCulture", "zh-CN")),
                        cfg,
                    )
                    print(
                        f"[asr] {result.get('backend') or result.get('engine')} "
                        f"{int((time.time() - started) * 1000)}ms "
                        f"{str(result.get('text', ''))[:80]}",
                        file=sys.stderr,
                    )
                finally:
                    try:
                        temp_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                self.send_json(
                    200,
                    {
                        "ok": True,
                        "text": result.get("text", ""),
                        "confidence": result.get("confidence"),
                        "engine": result.get("engine", "sapi"),
                        "model": result.get("model", ""),
                        "debugAudio": debug_audio,
                        "latencyMs": int((time.time() - started) * 1000),
                    },
                )
                return
            if path == "/api/tts":
                body = self.read_json()
                text = str(body.get("text") or "").strip()
                if not text:
                    raise ApiError("缺少朗读文本")
                started = time.time()
                result = synthesize_speech(text, get_config())
                self.send_json(200, {"ok": True, **result, "latencyMs": int((time.time() - started) * 1000)})
                return
            if path == "/api/test-model":
                cfg = get_config()
                started = time.time()
                message, _ = call_chat_model(
                    cfg,
                    str(cfg["provider"].get("model")),
                    [
                        {"role": "system", "content": "只回答“连接正常”。"},
                        {"role": "user", "content": "测试连接"},
                    ],
                )
                self.send_json(
                    200,
                    {
                        "ok": True,
                        "answer": normalize_message_content(message.get("content"))[:200],
                        "latencyMs": int((time.time() - started) * 1000),
                    },
                )
                return
            self.send_error_json(404, "接口不存在")
        except ApiError as exc:
            self.send_error_json(exc.status, str(exc))
        except Exception as exc:
            print(f"[error] POST {path}: {exc}", file=sys.stderr)
            self.send_error_json(500, "服务器内部错误")

    def serve_static(self, path: str) -> None:
        if path in {"", "/"}:
            relative = "index.html"
        else:
            relative = path.lstrip("/")
        candidate = (WEB_DIR / relative).resolve()
        web_root = WEB_DIR.resolve()
        if not path_within(candidate, web_root):
            self.send_error_json(403, "禁止访问")
            return
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.exists() or not candidate.is_file():
            self.send_error_json(404, "文件不存在")
            return
        raw = candidate.read_bytes()
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if candidate.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        elif candidate.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif candidate.suffix in {".html", ".webmanifest", ".svg"}:
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        if candidate.name in {"sw.js", "index.html"} or candidate.suffix in {".css", ".js"}:
            self.send_header("Cache-Control", "no-cache")
        else:
            self.send_header("Cache-Control", "public, max-age=3600")
        self.security_headers()
        self.end_headers()
        self.wfile.write(raw)


class SuishenHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(self, request: Any, client_address: Any) -> None:
        error = sys.exc_info()[1]
        if isinstance(error, ConnectionResetError):
            return
        super().handle_error(request, client_address)


def local_addresses() -> list[str]:
    addresses = set()
    try:
        import socket

        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(item[4][0])
    except Exception:
        pass
    return sorted(address for address in addresses if not address.startswith("127."))


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ensure_dirs()
    cfg = get_config()
    if not CONFIG_PATH.exists():
        atomic_write_json(CONFIG_PATH, cfg)
    runtime_tmp = whisper_runtime_dir(cfg) / "tmp"
    runtime_tmp.mkdir(parents=True, exist_ok=True)
    os.environ["TEMP"] = str(runtime_tmp)
    os.environ["TMP"] = str(runtime_tmp)
    os.environ["HF_HOME"] = str(whisper_runtime_dir(cfg) / "hf")
    server = SuishenHTTPServer((HOST, PORT), SuishenHandler)
    print("正在加载语音模型（首次启动约 20 秒）...")
    warm_up_asr(cfg)
    print("随身 AI 已启动")
    print(f"电脑访问: http://127.0.0.1:{PORT}/")
    if HOST == "0.0.0.0":
        for address in local_addresses():
            print(f"局域网访问: http://{address}:{PORT}/")
    print("手机 USB 访问: 先执行 adb reverse tcp:8766 tcp:8766，再打开 http://127.0.0.1:8766/")
    print("手机 Wi-Fi 访问: 双击 连接手机-WiFi.bat，通过 Android 无线调试连接")
    print(f"模型配置: {'已配置' if cfg['provider'].get('apiKey') else '未配置，可在页面右上角设置'}")
    speech = speech_capabilities(cfg)
    print(f"语音识别: {speech['active']} / {speech['whisperModel'] or 'Windows SAPI'}")
    if speech["activeBackend"]:
        print(f"识别后端: {speech['activeBackend']}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
