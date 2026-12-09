#!/usr/bin/env python3
"""Gemini Interactions API 共享客户端（零依赖，仅使用 Python 标准库）。

本模块被 gemini-image / gemini-video / gemini-music 三个技能的脚本复用，
放在插件根目录的 `shared/` 下作为单一副本。三个能力共用同一套端点、鉴权、
解析与任务调度逻辑，拆成三份副本会带来版本漂移风险，因此刻意不做物理复制。

覆盖能力：
- Interactions API 调用（图像 / 视频 / 音乐共用 `v1beta/interactions` 端点）；
- Files API 的可续传上传、状态轮询与下载；
- 统一的 steps / content 解析，兼容 inline base64 与 URI 两种交付方式；
- 后台任务（job）机制：把长耗时的生成请求放到子进程执行，父进程只轮询结果文件，
  避免单次脚本调用被宿主超时打断。
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Iterator

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"
API_REVISION = "2026-05-20"
INTERACTIONS_PATH = "/v1beta/interactions"
FILES_PATH = "/v1beta/files"

# API Key 按顺序读取，先命中即用；两者都没有时直接报错，不做任何猜测。
API_KEY_ENV_NAMES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
BASE_URL_ENV_NAME = "GEMINI_BASE_URL"
TIMEOUT_ENV_NAME = "GEMINI_REQUEST_TIMEOUT"

DEFAULT_TIMEOUT_SECONDS = 300
# 父进程等待后台任务完成的上限。留出余量给宿主单次脚本调用的时间限制。
DEFAULT_WAIT_SECONDS = 50
POLL_INTERVAL_SECONDS = 2
# 等待期间向 stderr 输出进度的间隔（秒）。stderr 不会被宿主当成脚本结果解析，
# 但会实时显示在终端卡片上，这是技能脚本唯一能驱动宿主进度显示的通道。
PROGRESS_REPORT_INTERVAL = 10
PROGRESS_FILENAME = "progress.json"
# 瞬时连接故障的退避间隔（秒），逐次拉长以避免重试风暴。
RETRY_BACKOFF_SECONDS = (3, 8, 20)
DEFAULT_MAX_RETRIES = 3

EXTENSION_BY_MIME = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/svg+xml": ".svg",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/mov": ".mov",
    "video/quicktime": ".mov",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/flac": ".flac",
    "audio/ogg": ".ogg",
}


class GeminiError(RuntimeError):
    """表示 Gemini API 调用或本地文件处理失败。"""

    # 连接层面的瞬时故障（TLS 被掐断、读响应体中断）值得重试，业务错误则不该重试。
    retryable = False


class GeminiHttpError(GeminiError):
    """服务端返回了 HTTP 错误状态码。"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status

    @property
    def retryable(self) -> bool:
        """限流与网关类状态码可以重试，参数错误一类的不能。"""
        return self.status in (408, 429, 500, 502, 503, 504)


def env_first(names: tuple[str, ...]) -> str | None:
    """按顺序读取环境变量，返回首个非空值。"""
    for name in names:
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip()
    return None


def read_api_key(explicit: str | None = None) -> str:
    """读取 API Key。缺失时抛出可读错误，绝不把密钥写进日志或返回值。"""
    if explicit and explicit.strip():
        return explicit.strip()
    value = env_first(API_KEY_ENV_NAMES)
    if not value:
        raise GeminiError(
            "缺少 API Key：请设置环境变量 "
            + " 或 ".join(API_KEY_ENV_NAMES)
            + "（也可用 --api-key 临时传入，但不要写进脚本或仓库）。"
        )
    return value


def read_base_url(explicit: str | None = None) -> str:
    """读取服务地址，默认使用官方 generativelanguage 域名。"""
    if explicit and explicit.strip():
        return explicit.strip().rstrip("/")
    value = os.environ.get(BASE_URL_ENV_NAME)
    if value and value.strip():
        return value.strip().rstrip("/")
    return DEFAULT_BASE_URL


def read_timeout(explicit: int | None = None, default: int = DEFAULT_TIMEOUT_SECONDS) -> int:
    """读取请求超时秒数。"""
    if explicit is not None:
        if explicit <= 0:
            raise GeminiError("--timeout 必须大于 0")
        return explicit
    raw = os.environ.get(TIMEOUT_ENV_NAME)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise GeminiError(f"{TIMEOUT_ENV_NAME} 必须是整数秒数") from exc
    if value <= 0:
        raise GeminiError(f"{TIMEOUT_ENV_NAME} 必须大于 0")
    return value


def default_output_dir() -> str:
    """默认缓存目录：Looma 用户目录下的临时媒体区。"""
    looma_home = os.environ.get("LOOMA_HOME")
    if looma_home:
        return str(Path(looma_home).expanduser() / "temp" / "gemini-media")
    return str(Path.home() / ".looma" / "temp" / "gemini-media")


def default_attachment_dir() -> str:
    """会话附件目录：宿主会把这里的文件作为附件挂载到聊天窗口。"""
    looma_home = os.environ.get("LOOMA_HOME")
    if looma_home:
        return str(Path(looma_home).expanduser() / "assets" / "attachments")
    return str(Path.home() / ".looma" / "assets" / "attachments")


def deliver_to_attachments(
    media_files: list[dict[str, Any]],
    prefix: str,
    attachment_dir: str | None = None,
) -> list[str]:
    """把产物复制到会话附件目录，返回可用于 Markdown 挂载的路径列表。

    产物只落在临时目录里，用户在聊天窗口是拿不到原始文件的（带 Alpha 通道的 PNG
    尤其如此，预览渲染会丢掉透明信息）。显式复制一份到附件目录并给出 Markdown 引用，
    才能让用户真正下载到交付物。宿主虽有时会自动挂载，但并不可靠，这一步是兜底。
    """
    if not media_files:
        return []
    target_dir = Path(attachment_dir or default_attachment_dir())
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return []

    delivered: list[str] = []
    for index, item in enumerate(media_files, start=1):
        source = Path(item.get("path") or "")
        if not source.is_file():
            continue
        suffix = source.suffix or ".bin"
        target = target_dir / f"{prefix}-{index}{suffix}"
        try:
            shutil.copy2(source, target)
        except OSError:
            continue
        item["attachment_path"] = str(target)
        delivered.append(str(target))
    return delivered


def guess_mime_type(path: Path) -> str:
    """按扩展名推断 MIME 类型，未知类型直接报错而不是猜测。"""
    suffix = path.suffix.lower()
    mapping = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".svg": "image/svg+xml",
        ".heic": "image/heic",
        ".heif": "image/heif",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/mov",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
    }
    if suffix not in mapping:
        raise GeminiError(f"不支持的文件类型：{suffix or path.name}")
    return mapping[suffix]


def encode_file_base64(path_text: str) -> tuple[str, str]:
    """读取本地文件，返回 (base64 文本, MIME 类型)。"""
    path = Path(path_text).expanduser()
    if not path.is_file():
        raise GeminiError(f"文件不存在：{path_text}")
    mime_type = guess_mime_type(path)
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return encoded, mime_type


def decode_base64_media(value: str) -> bytes:
    """解码 base64 内容，兼容带 data: 前缀的形式。"""
    text = value.strip()
    if text.startswith("data:"):
        text = text.split(",", 1)[1]
    padding = (-len(text)) % 4
    if padding:
        text += "=" * padding
    try:
        return base64.b64decode(text)
    except Exception as exc:  # noqa: BLE001 - 统一转成可读错误
        raise GeminiError(f"base64 解码失败：{exc}") from exc


def extension_for(mime_type: str | None, fallback: str = ".bin") -> str:
    """按 MIME 类型推断文件扩展名。"""
    mime = (mime_type or "").split(";")[0].strip().lower()
    return EXTENSION_BY_MIME.get(mime, fallback)


def build_headers(api_key: str) -> dict[str, str]:
    """构造 Interactions API 请求头。"""
    return {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
        "Api-Revision": API_REVISION,
        "User-Agent": "looma-gemini-media-studio/1.0",
    }


def _request_json(
    url: str,
    headers: dict[str, str],
    method: str,
    payload: dict[str, Any] | None,
    timeout: int,
    max_retries: int = 0,
) -> dict[str, Any]:
    """发送 JSON 请求并解析响应，HTTP 错误统一转成 GeminiError。

    密集新建连接时，服务端边缘节点偶尔会在 TLS 握手阶段直接重置连接（表现为
    SSLEOFError / RemoteDisconnected），请求本身完全合法。这类故障是可重试的瞬时
    错误，因此按指数退避重试若干次，避免整单任务因为一次连接抖动就失败。
    """
    attempt = 0
    while True:
        try:
            return _request_json_once(url, headers, method, payload, timeout)
        except GeminiError as exc:
            if not exc.retryable or attempt >= max_retries:
                raise
            delay = RETRY_BACKOFF_SECONDS[min(attempt, len(RETRY_BACKOFF_SECONDS) - 1)]
            attempt += 1
            time.sleep(delay)


def _request_json_once(
    url: str,
    headers: dict[str, str],
    method: str,
    payload: dict[str, Any] | None,
    timeout: int,
) -> dict[str, Any]:
    """真正发起一次 JSON 请求。"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = read_body(response).decode("utf-8", errors="replace")
            return json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise GeminiHttpError(exc.code, f"Gemini API 返回 HTTP {exc.code}：{body[:1500]}") from exc
    except urllib.error.URLError as exc:
        error = GeminiError(f"Gemini API 请求失败：{exc}")
        error.retryable = True
        raise error from exc
    except json.JSONDecodeError as exc:
        error = GeminiError(
            f"Gemini API 返回非 JSON 内容（可能被截断）：{exc}，已收到 {len(body)} 字符"
        )
        error.retryable = True
        raise error from exc


def read_body(response: Any) -> bytes:
    """分块读取响应体，并对服务端提前断链做容错。

    图层分解这类请求的响应体可达十几 MB（多张 PNG 的 base64 加思考签名）。此时服务端
    可能在发完数据后直接关闭连接而不发送 TLS close_notify，Python 的 ssl 模块会抛
    UNEXPECTED_EOF_WHILE_READING，而 curl 对同样的情况是宽容的。这里按块累积字节，
    遇到提前断开就停下并把已收到的内容交回上层——只要 JSON 完整，丢掉的就只是尾部
    的空字节。
    """
    chunks: list[bytes] = []
    try:
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            chunks.append(chunk)
    except (OSError, http.client.IncompleteRead):
        # ssl.SSLEOFError 与 ConnectionError 都是 OSError 的子类，这里一并吞掉。
        pass
    return b"".join(chunks)


def interactions_create(
    payload: dict[str, Any],
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> dict[str, Any]:
    """调用 Interactions API，返回原始响应字典。"""
    key = read_api_key(api_key)
    root = read_base_url(base_url)
    url = root + INTERACTIONS_PATH
    return _request_json(
        url, build_headers(key), "POST", payload, read_timeout(timeout), max_retries=max_retries
    )


def interactions_get(
    interaction_id: str,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> dict[str, Any]:
    """查询单个 interaction 的当前状态与结果。"""
    key = read_api_key(api_key)
    root = read_base_url(base_url)
    url = root + INTERACTIONS_PATH + "/" + urllib.parse.quote(interaction_id, safe="")
    return _request_json(
        url, build_headers(key), "GET", None, read_timeout(timeout), max_retries=max_retries
    )


# 后台交互的终态。completed 之外的状态都需要按失败处理并把原因报给用户。
TERMINAL_STATUSES = ("completed", "failed", "cancelled", "requires_action")


def _describe_interaction_errors(info: dict[str, Any]) -> str:
    """从后台交互的响应里提取可读的错误信息。"""
    errors = info.get("errors")
    if isinstance(errors, list) and errors:
        parts = []
        for item in errors:
            if isinstance(item, dict):
                parts.append(
                    str(item.get("message") or item.get("code") or item.get("status") or item)
                )
            else:
                parts.append(str(item))
        return "；".join(parts)
    return "未返回具体错误信息"


def wait_interaction(
    interaction_id: str,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
    poll_interval: int = 5,
    max_wait: int | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    on_stage: Any = None,
) -> dict[str, Any]:
    """轮询后台交互直到进入终态，返回最终响应。"""
    budget = max_wait if max_wait is not None else read_timeout(timeout)
    deadline = time.monotonic() + budget
    started = time.monotonic()
    last_status = "unknown"
    while True:
        info = interactions_get(
            interaction_id,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
        )
        status = info.get("status")
        last_status = status or "unknown"
        if status == "completed":
            return info
        if status in ("failed", "cancelled"):
            raise GeminiError(f"后台任务 {status}：{_describe_interaction_errors(info)}")
        if status == "requires_action":
            raise GeminiError("后台任务需要客户端交互确认，本插件暂不支持该场景")
        if on_stage:
            on_stage(f"服务端生成中（已等待 {int(time.monotonic() - started)} 秒）")
        if time.monotonic() >= deadline:
            raise GeminiError(
                f"后台任务等待超时（当前状态 {last_status}），interaction_id={interaction_id}，"
                f"可稍后用 --job-id 继续查询"
            )
        time.sleep(poll_interval)


def run_interaction(
    payload: dict[str, Any],
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
    background: bool = False,
    poll_interval: int = 5,
    max_retries: int = DEFAULT_MAX_RETRIES,
    on_stage: Any = None,
) -> dict[str, Any]:
    """执行一次交互。

    background=False 时走普通非流式调用；生成时间较长（例如图层分解、完整歌曲）时，
    非流式请求会超出标准 HTTP 连接限制而被服务端掐断，必须改用 background=True
    把任务放到服务端异步执行，再轮询取回结果。
    """
    if not background:
        if on_stage:
            on_stage("请求生成中")
        return interactions_create(
            payload,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
        )

    background_payload = {**payload, "background": True}
    created = interactions_create(
        background_payload,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        max_retries=max_retries,
    )
    interaction_id = created.get("id")
    if not interaction_id:
        raise GeminiError("后台模式未返回 interaction id，无法轮询结果")
    if on_stage:
        on_stage("已提交服务端，等待开始生成")
    return wait_interaction(
        interaction_id,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        poll_interval=poll_interval,
        max_retries=max_retries,
        on_stage=on_stage,
    )


def iter_content_blocks(response: Any, only_model_output: bool = True) -> Iterator[dict[str, Any]]:
    """遍历响应中的 content 块。"""
    if not isinstance(response, dict):
        return
    steps = response.get("steps")
    if not isinstance(steps, list):
        return
    for step in steps:
        if not isinstance(step, dict):
            continue
        if only_model_output and step.get("type") not in (None, "model_output"):
            continue
        content = step.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict):
                yield block


def collect_blocks(response: Any, kinds: tuple[str, ...]) -> list[dict[str, Any]]:
    """收集指定类型的 content 块；model_output 里没命中时回退到全部 steps。"""
    blocks = list(iter_content_blocks(response, only_model_output=True))
    if not blocks:
        blocks = list(iter_content_blocks(response, only_model_output=False))
    return [block for block in blocks if block.get("type") in kinds]


def extract_text(response: Any) -> str:
    """拼接响应中的文本块（歌词、结构说明、模型说明等）。"""
    parts: list[str] = []
    for block in collect_blocks(response, ("text",)):
        value = block.get("text")
        if isinstance(value, str) and value.strip():
            parts.append(value.strip())
    return "\n\n".join(parts)


# 这些类型的 content 块里可能携带整幅媒体的 base64，落盘时需要剥掉。
MEDIA_BLOCK_TYPES = ("image", "video", "audio")
# 思考步骤会带一段 base64 形态的签名，体积比图片本身还大，一并剥掉。
THOUGHT_BLOCK_TYPES = ("thought",)


def _describe_omitted_data(value: str) -> str:
    """把 base64 数据替换成一行长度说明，保留排查所需的元信息。"""
    text = value.strip()
    if text.startswith("data:"):
        text = text.split(",", 1)[1]
    padding = len(text) - len(text.rstrip("="))
    # 按 base64 长度反推字节数，避免为了算长度把整段数据再解码一遍。
    size = max(0, (len(text) * 3) // 4 - padding)
    return f"<已省略 base64 数据，原始 {size} 字节>"


def _describe_omitted_signature(value: str) -> str:
    """把思考签名替换成一行长度说明。"""
    return f"<已省略思考签名，原始 {len(value)} 字符>"


def strip_bulk_payloads(node: Any) -> Any:
    """递归剥掉大体积载荷，保留其余结构与元信息。

    处理两类载荷：
    - image / video / audio 块里的 `data`（整幅媒体的 base64）；
    - thought 步骤里的 `signature`（思考签名，体积常常比媒体本身还大）。

    只针对这两类已知字段生效，避免误伤正文里的普通 data 字段。
    """
    if isinstance(node, dict):
        result: dict[str, Any] = {}
        is_thought = node.get("type") in THOUGHT_BLOCK_TYPES
        for key, value in node.items():
            if (
                key == "data"
                and node.get("type") in MEDIA_BLOCK_TYPES
                and isinstance(value, str)
            ):
                result[key] = _describe_omitted_data(value)
            elif (
                key in ("signature", "thought_signature")
                and is_thought
                and isinstance(value, str)
            ):
                result[key] = _describe_omitted_signature(value)
            else:
                result[key] = strip_bulk_payloads(value)
        return result
    if isinstance(node, list):
        return [strip_bulk_payloads(item) for item in node]
    return node


def dump_response(output_dir: Path, response: Any) -> str:
    """保存响应元信息到磁盘，剥掉 base64 媒体数据与思考签名。

    一次 1K 生图的原始响应就有 3.8MB（媒体 base64 + 思考签名），8K 会到十几 MB，
    全量落盘纯属浪费磁盘；排查问题时真正需要的是 mime_type、步骤结构、token 用量与
    交互 ID，这些都完整保留。
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"response-{timestamp()}.json"
    path.write_text(
        json.dumps(strip_bulk_payloads(response), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(path.resolve())


def download_uri(
    uri: str,
    target: Path,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
) -> Path:
    """从 Files API 的 URI 下载媒体文件。密钥放在请求头，不拼进 URL。"""
    parsed = urllib.parse.urlparse(uri)
    query = dict(urllib.parse.parse_qsl(parsed.query))
    query.pop("key", None)
    query.setdefault("alt", "media")
    url = urllib.parse.urlunparse(parsed._replace(query=urllib.parse.urlencode(query)))

    headers = {"User-Agent": "Mozilla/5.0"}
    if api_key:
        headers["x-goog-api-key"] = api_key
    request = urllib.request.Request(url, headers=headers, method="GET")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(request, timeout=read_timeout(timeout)) as response:
            target.write_bytes(read_body(response))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise GeminiError(f"下载媒体失败 HTTP {exc.code}：{body[:800]}") from exc
    except urllib.error.URLError as exc:
        raise GeminiError(f"下载媒体失败：{exc}") from exc
    return target


def save_media(
    response: Any,
    output_dir: Path,
    stem: str,
    kinds: tuple[str, ...],
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
) -> list[dict[str, Any]]:
    """把响应中的媒体块落盘，返回文件清单。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []
    for index, block in enumerate(collect_blocks(response, kinds), start=1):
        mime_type = block.get("mime_type") or ""
        suffix = extension_for(mime_type)
        target = (output_dir / f"{stem}-{index}{suffix}").resolve()
        data = block.get("data")
        uri = block.get("uri")
        if isinstance(data, str) and data:
            target.write_bytes(decode_base64_media(data))
            source = "inline"
        elif isinstance(uri, str) and uri:
            download_uri(uri, target, api_key=api_key, base_url=base_url, timeout=timeout)
            source = "uri"
        else:
            continue
        saved.append(
            {
                "kind": block.get("type"),
                "mime_type": mime_type,
                "path": str(target),
                "source": source,
            }
        )
    return saved


def upload_file(
    path_text: str,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
) -> dict[str, Any]:
    """通过 Files API 的可续传协议上传本地文件，返回 file 描述。"""
    key = read_api_key(api_key)
    root = read_base_url(base_url)
    path = Path(path_text).expanduser()
    if not path.is_file():
        raise GeminiError(f"文件不存在：{path_text}")

    data = path.read_bytes()
    mime_type = guess_mime_type(path)
    start_url = root + "/upload" + FILES_PATH

    start_headers = {
        "x-goog-api-key": key,
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(len(data)),
        "X-Goog-Upload-Header-Content-Type": mime_type,
        "Content-Type": "application/json",
        "User-Agent": "looma-gemini-media-studio/1.0",
    }
    start_request = urllib.request.Request(start_url, headers=start_headers, method="POST", data=b"{}")
    try:
        with urllib.request.urlopen(start_request, timeout=read_timeout(timeout)) as response:
            upload_url = response.headers.get("X-Goog-Upload-URL")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise GeminiError(f"上传初始化失败 HTTP {exc.code}：{body[:800]}") from exc
    except urllib.error.URLError as exc:
        raise GeminiError(f"上传初始化失败：{exc}") from exc

    if not upload_url:
        raise GeminiError("Files API 未返回 X-Goog-Upload-URL，无法继续上传")

    upload_headers = {
        "x-goog-api-key": key,
        "X-Goog-Upload-Command": "upload, finalize",
        "X-Goog-Upload-Offset": "0",
        "Content-Length": str(len(data)),
        "Content-Type": mime_type,
        "User-Agent": "looma-gemini-media-studio/1.0",
    }
    upload_request = urllib.request.Request(upload_url, headers=upload_headers, method="POST", data=data)
    try:
        with urllib.request.urlopen(upload_request, timeout=read_timeout(timeout)) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise GeminiError(f"上传失败 HTTP {exc.code}：{body[:800]}") from exc
    except urllib.error.URLError as exc:
        raise GeminiError(f"上传失败：{exc}") from exc

    file_info = payload.get("file", payload)
    if not isinstance(file_info, dict):
        raise GeminiError("Files API 返回结构异常，无法解析 file 字段")
    return file_info


def get_file(
    name: str,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> dict[str, Any]:
    """查询 Files API 中某个文件的当前状态。"""
    key = read_api_key(api_key)
    root = read_base_url(base_url)
    url = root + FILES_PATH + "/" + urllib.parse.quote(name, safe="/")
    return _request_json(
        url, build_headers(key), "GET", None, read_timeout(timeout), max_retries=max_retries
    )


def wait_file_active(
    name: str,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout: int | None = None,
    max_wait: int = 300,
) -> dict[str, Any]:
    """轮询文件状态直到 ACTIVE；FAILED 时立即报错。"""
    deadline = time.monotonic() + max_wait
    while True:
        info = get_file(name, api_key=api_key, base_url=base_url, timeout=timeout)
        state = info.get("state")
        if isinstance(state, dict):
            state = state.get("name")
        if state == "ACTIVE":
            return info
        if state == "FAILED":
            raise GeminiError(f"文件处理失败：{name}")
        if time.monotonic() >= deadline:
            raise GeminiError(f"文件处理超时：{name}（当前状态 {state}）")
        time.sleep(POLL_INTERVAL_SECONDS)


def timestamp() -> str:
    """生成用于文件名前缀的时间戳。"""
    return time.strftime("%Y%m%d-%H%M%S")


def new_job_id() -> str:
    """生成后台任务 ID。"""
    return f"job-{timestamp()}-{uuid.uuid4().hex[:8]}"


def job_dir_for(output_dir: Path, job_id: str) -> Path:
    """返回后台任务目录。"""
    return (output_dir / "jobs" / job_id).resolve()


def write_job_request(job_dir: Path, request: dict[str, Any]) -> Path:
    """把请求参数写入任务目录，供后台子进程读取。"""
    job_dir.mkdir(parents=True, exist_ok=True)
    path = job_dir / "request.json"
    path.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_job_result(job_dir: Path, result: dict[str, Any]) -> Path:
    """写入任务结果，供父进程或后续轮询读取。"""
    job_dir.mkdir(parents=True, exist_ok=True)
    path = job_dir / "result.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def read_job_result(job_dir: Path) -> dict[str, Any] | None:
    """读取任务结果；尚未完成时返回 None。"""
    path = job_dir / "result.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def write_progress(job_dir: Path, stage: str, extra: dict[str, Any] | None = None) -> None:
    """把当前阶段写进任务目录，供父进程与后续轮询读取。

    字段命名与宿主进度协议对齐：`task_status` 是状态机取值，`task_progress` 只在
    能给出真实百分比时才填，排队与生成中一律留空，避免界面显示假百分比。
    """
    job_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {"stage": stage, "updated_at": time.time()}
    payload.setdefault("task_status", "IN_PROGRESS")
    payload.setdefault("task_progress", None)
    if extra:
        payload.update(extra)
    try:
        (job_dir / PROGRESS_FILENAME).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass


def read_progress(job_dir: Path) -> dict[str, Any]:
    """读取任务当前阶段；没有记录时返回空字典。"""
    path = job_dir / PROGRESS_FILENAME
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def emit_progress(report: dict[str, Any]) -> None:
    """向 stdout 输出单行 JSON 进度事件。

    宿主通过 command_output_delta 读取命令输出里的单行 JSON，据此驱动**命令卡片**的
    进度显示。所以进度必须打到 stdout 且必须是单行 JSON；最终结果仍然用缩进 JSON
    输出，两者靠"单行 vs 多行"区分。

    注意这与 Looma 原生的「正在生成图片」点阵卡片无关——点阵属于 Codex 内置
    `image_gen` 工具，宿主只有在会话里出现 `image_generation_call` item 时才渲染它，
    技能脚本无法自己产生该 item。
    """
    print(json.dumps(report, ensure_ascii=False), flush=True)


def build_progress_report(
    progress: dict[str, Any],
    model: str | None = None,
    size: str | None = None,
    task_id: str | None = None,
    stage: str | None = None,
) -> dict[str, Any]:
    """把任务目录里的阶段记录转成宿主进度协议要求的格式。"""
    return {
        "provider": "gemini",
        "model": model or progress.get("model"),
        "task_id": task_id or progress.get("task_id"),
        "task_status": progress.get("task_status", "IN_PROGRESS"),
        # 只有真实百分比才透传，其余一律为空，避免界面出现"排队中 0%"之类的假值。
        "task_progress": progress.get("task_progress"),
        "size": size or progress.get("size"),
        "stage": stage or progress.get("stage"),
        "session_delivery_status": progress.get("session_delivery_status", "waiting_task"),
    }


def spawn_worker(script_path: Path, job_dir: Path, extra_env: dict[str, str] | None = None) -> int:
    """在后台启动执行脚本的子进程，返回进程 PID。

    `extra_env` 用于把命令行传入的 API Key 透传给子进程，避免把密钥写进任务目录里的
    请求文件。未提供时子进程直接继承当前环境。
    """
    job_dir.mkdir(parents=True, exist_ok=True)
    log_path = job_dir / "worker.log"
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = (
            subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
        )
    else:
        kwargs["start_new_session"] = True

    child_env = dict(os.environ)
    if extra_env:
        child_env.update({k: v for k, v in extra_env.items() if v})

    with open(log_path, "ab") as log_file:
        process = subprocess.Popen(
            [sys.executable, str(script_path), "--_worker", "--job-dir", str(job_dir)],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=child_env,
            **kwargs,
        )
    return process.pid


def wait_job(
    job_dir: Path,
    wait_seconds: int,
    model: str | None = None,
    size: str | None = None,
    task_id: str | None = None,
) -> dict[str, Any] | None:
    """在给定时间内轮询任务结果，超时返回 None。

    等待期间把当前阶段与已用时长输出到 stderr，宿主会实时显示在终端卡片上。
    """
    deadline = time.monotonic() + wait_seconds
    started = deadline - wait_seconds
    last_report = 0.0
    while True:
        result = read_job_result(job_dir)
        if result is not None:
            return result
        now = time.monotonic()
        if now - last_report >= PROGRESS_REPORT_INTERVAL:
            last_report = now
            progress = read_progress(job_dir)
            stage = progress.get("stage") or "等待后台进程启动"
            print(
                f"[gemini] {stage}… 已等待 {int(now - started)} 秒",
                file=sys.stderr,
                flush=True,
            )
            # 同一份进度同时按宿主协议发到 stdout，驱动命令卡片的进度显示。
            emit_progress(
                build_progress_report(
                    progress,
                    model=model,
                    size=size,
                    task_id=task_id,
                    stage=f"{stage}（已等待 {int(now - started)} 秒）",
                )
            )
        if now >= deadline:
            return None
        time.sleep(POLL_INTERVAL_SECONDS)


def build_delivery_result(result: dict[str, Any], media_key: str) -> dict[str, Any]:
    """补充会话回传字段，提醒 Agent 必须把产物发回当前会话。"""
    media_files = result.get("media_files") or []
    paths = [item.get("path") for item in media_files if item.get("path")]
    prefix = result.get("skill") or "gemini-media"
    attachment_paths = deliver_to_attachments(media_files, prefix)
    result["media_paths"] = paths
    result[media_key] = paths
    result["attachment_paths"] = attachment_paths
    result["session_delivery_required"] = True
    result["session_delivery_hint"] = (
        "生成成功后必须把 attachment_paths 中的文件主动发送到当前会话，禁止只回复本地路径。"
        "逐个用 Markdown 图片语法引用，例如 ![生成结果](C:/Users/you/.looma/assets/attachments/xxx.png)，"
        "这样用户才能下载到带 Alpha 通道的原始文件。"
    )
    if paths:
        result["session_delivery_status"] = "pending_agent_send"
    elif result.get("status") == "failed":
        result["session_delivery_status"] = "not_applicable_failed"
    else:
        result["session_delivery_status"] = "no_media"
    result.setdefault("task_status", "SUCCESS" if paths else "FAILURE")
    result.setdefault("task_progress", None)
    return result


def extract_size(request: dict[str, Any]) -> str | None:
    """从请求体里取出目标比例，供宿主进度占位按正确尺寸渲染。"""
    payload = request.get("payload") or {}
    response_format = payload.get("response_format") or {}
    return response_format.get("aspect_ratio") or response_format.get("size")


def add_common_arguments(parser: Any) -> None:
    """给各技能脚本的 argparse 追加通用参数。"""
    parser.add_argument("--api-key", default=None, help="API Key，默认读取 GEMINI_API_KEY")
    parser.add_argument("--base-url", default=None, help="服务地址，默认读取 GEMINI_BASE_URL")
    parser.add_argument("--timeout", type=int, default=None, help="单次请求超时秒数，默认 300")
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_MAX_RETRIES,
        help="瞬时连接故障的重试次数，默认 3",
    )
    parser.add_argument("--output-dir", default=default_output_dir(), help="产物缓存目录")
    parser.add_argument(
        "--wait-seconds",
        type=int,
        default=DEFAULT_WAIT_SECONDS,
        help="等待后台任务完成的上限秒数，默认 50；超时后用 --job-id 继续轮询",
    )
    parser.add_argument("--no-wait", action="store_true", help="提交后立即返回 job_id，不等待结果")
    parser.add_argument("--job-id", default=None, help="查询已有后台任务，不重新提交")


def print_json(value: Any) -> None:
    """统一以 JSON 输出，便于 Agent 解析。"""
    print(json.dumps(value, ensure_ascii=False, indent=2))


def run_cli(
    script_path: Path,
    output_dir: Path,
    args: Any,
    build_request: Any,
    execute: Any,
    media_key: str,
    child_env: dict[str, str] | None = None,
) -> int:
    """统一的后台任务调度流程。

    `build_request(args)` 返回请求参数；`execute(request, output_dir)` 执行真实调用并
    返回结果字典。两者都由各技能脚本提供，差异只体现在参数与产物类型上。
    """
    if args.job_id:
        job_dir = job_dir_for(output_dir, args.job_id)
        result = read_job_result(job_dir)
        if result is None:
            progress = read_progress(job_dir)
            stage = progress.get("stage") or "生成中"
            emit_progress(build_progress_report(progress, stage=stage, task_id=args.job_id))
            print_json(
                {
                    "provider": "gemini",
                    "status": "running",
                    "job_id": args.job_id,
                    "job_dir": str(job_dir),
                    "stage": stage,
                    "message": "任务仍在生成中，请稍后用同一个 --job-id 继续查询。",
                }
            )
            return 0
        print_json(build_delivery_result(result, media_key))
        return 0 if result.get("status") != "failed" else 1

    request = build_request(args)
    job_id = new_job_id()
    job_dir = job_dir_for(output_dir, job_id)
    write_job_request(job_dir, request)

    pid = spawn_worker(script_path, job_dir, extra_env=child_env)
    model = (request.get("payload") or {}).get("model")
    size = extract_size(request)
    # 提交确认后立刻发一条排队态，让宿主第一时间按目标比例渲染占位动效。
    client_progress = {"task_status": "QUEUED", "task_progress": None, "size": size, "stage": "已提交"}
    write_progress(job_dir, "已提交", {**client_progress, "task_id": job_id})
    emit_progress(build_progress_report(client_progress, model=model, size=size, task_id=job_id))
    print(
        f"[gemini] 已提交 {model} 到后台任务 {job_id}，开始生成…",
        file=sys.stderr,
        flush=True,
    )
    pending = {
        "provider": "gemini",
        "status": "running",
        "job_id": job_id,
        "job_dir": str(job_dir),
        "worker_pid": pid,
        "model": model,
        "stage": "已提交",
        "message": "任务已提交到后台，等待生成结果。",
    }

    if args.no_wait:
        pending["message"] = "任务已提交到后台。用同一个 --job-id 轮询获取结果。"
        print_json(pending)
        return 0

    result = wait_job(
        job_dir,
        max(1, args.wait_seconds),
        model=model,
        size=size,
        task_id=job_id,
    )
    if result is None:
        pending["message"] = (
            f"任务仍在生成中（通常需要数分钟）。用同一个 --job-id 继续查询："
            f"python scripts/{script_path.name} --job-id {job_id}"
        )
        print_json(pending)
        return 0

    print_json(build_delivery_result(result, media_key))
    return 0 if result.get("status") != "failed" else 1
