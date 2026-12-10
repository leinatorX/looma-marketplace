"""封装 ZZAI 图片接口、任务查询和原文件下载。"""

import http.client
import json
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path


BASE_URL = "https://api.seedance.nz"
GENERATION_PATH = "/v1/image/generations"
USER_AGENT = "Looma-ImageGenerator/2.0"
REFERENCE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
}
OUTPUT_SUFFIXES = {"png": ".png", "jpeg": ".jpg", "webp": ".webp", "gif": ".gif", "svg": ".svg"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024
# Looma 会话附件的上限低于下载上限；超限原件仍保存到磁盘。
MAX_SESSION_IMAGE_BYTES = 20 * 1024 * 1024
PENDING_STATUSES = {"QUEUED", "NOT_START", "SUBMITTED", "IN_PROGRESS"}


def is_web_url(value, schemes=("http", "https")):
    if not isinstance(value, str):
        return False
    try:
        parts = urllib.parse.urlsplit(value)
        return parts.scheme in schemes and bool(parts.hostname) and parts.username is None
    except ValueError:
        return False


def reference_sources(values, *, max_references=16, schemes=("http", "https")):
    if len(values) > max_references:
        raise ValueError(f"参考图最多 {max_references} 张")
    sources = []
    for value in values:
        if is_web_url(value, schemes):
            sources.append(value)
            continue
        if value.lower().startswith("data:"):
            raise ValueError("参考图不接受 Base64 Data URL")
        if value.lower().startswith(("http:", "https:")):
            protocol = "HTTPS" if schemes == ("https",) else "HTTP(S)"
            raise ValueError(f"参考图直链必须是有效的公网 {protocol} URL")
        path = Path(value).expanduser()
        mime_type = REFERENCE_TYPES.get(path.suffix.lower())
        if not path.is_file() or not mime_type:
            raise ValueError(f"参考图必须是存在的 PNG、JPEG 或 WebP 文件：{path}")
        if not 0 < path.stat().st_size <= MAX_UPLOAD_BYTES:
            raise ValueError(f"参考图必须非空且不超过 50 MiB：{path}")
        sources.append((path, mime_type))
    return sources


def validate_task_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"task_[a-zA-Z0-9_-]{1,120}", value):
        raise ValueError("缺少有效的 ZZAI 任务 ID（task_…）")
    return value


class NoApiRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        # 不跟随鉴权请求的重定向，避免转发密钥或改变 POST 语义。
        return None


class ZzaiClient:
    def __init__(self, api_key, timeout):
        if not api_key:
            raise ValueError("缺少 ZZAI_API_KEY 环境变量")
        self.api_key = api_key
        self.timeout = timeout
        self.api_opener = urllib.request.build_opener(NoApiRedirect())

    def redact(self, message):
        # 仅保留诊断所需的短文本，不回显密钥、上传 URL 或签名参数。
        clean = str(message).replace(self.api_key, "[已隐藏]")
        return re.sub(r"https?://[^\s\"'<>]+", "[链接已隐藏]", clean)[:500]

    def request_json(self, path, *, body=None, content_type=None, timeout=None):
        # ZZAI 要求明确的客户端标识，urllib 的默认 User-Agent 会被入口拦截。
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json", "User-Agent": USER_AGENT}
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(BASE_URL + path, data=body, headers=headers)
        try:
            with self.api_opener.open(request, timeout=timeout or self.timeout) as response:
                result = json.load(response)
        except urllib.error.HTTPError as exc:
            with exc:
                detail = exc.read(4096).decode("utf-8", errors="replace")
            raise RuntimeError(f"ZZAI 返回 HTTP {exc.code}：{self.redact(detail)}") from None
        except (OSError, http.client.HTTPException) as exc:
            raise RuntimeError(f"无法连接 ZZAI：{self.redact(exc)}") from None
        except ValueError:
            raise RuntimeError("ZZAI 返回了非 JSON 响应") from None
        if not isinstance(result, dict):
            raise RuntimeError("ZZAI 返回了非对象 JSON 响应")
        return result

    def upload_reference(self, path, mime_type):
        with path.open("rb") as source:
            content = source.read(MAX_UPLOAD_BYTES + 1)
        if not 0 < len(content) <= MAX_UPLOAD_BYTES:
            raise ValueError(f"参考图必须非空且不超过 50 MiB：{path}")
        boundary = uuid.uuid4().hex
        filename = "reference" + path.suffix.lower()
        part = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("ascii")
        body = part + content + f"\r\n--{boundary}--\r\n".encode("ascii")
        result = self.request_json(
            "/v1/files/upload", body=body, content_type=f"multipart/form-data; boundary={boundary}",
        )
        url = result.get("url")
        if not is_web_url(url):
            raise RuntimeError("参考图上传响应未提供可用的 url，未提交生图任务")
        return url

    def submit(self, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        result = self.request_json(GENERATION_PATH, body=body, content_type="application/json")
        return validate_task_id(result.get("task_id") or result.get("id"))

    def query(self, task_id, timeout=None):
        result = self.request_json(f"{GENERATION_PATH}/{validate_task_id(task_id)}", timeout=timeout)
        task = result.get("data")
        if not isinstance(task, dict) or not isinstance(task.get("status"), str):
            raise RuntimeError("ZZAI 查询响应缺少 data.status")
        status = task["status"].upper()
        if status not in PENDING_STATUSES | {"SUCCESS", "FAILURE"}:
            raise RuntimeError(f"ZZAI 返回未知任务状态：{self.redact(status)}")
        return {**task, "status": status}

    def wait(self, task_id, interval, on_update=None):
        deadline = time.monotonic() + self.timeout
        last_snapshot = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("任务仍未完成，请保留任务 ID，继续查询同一个任务")
            task = self.query(task_id, timeout=remaining)
            if task["status"] not in PENDING_STATUSES:
                return task
            # 仅在状态或进度发生变化时通知上层，避免重复刷屏相同状态。
            snapshot = (task["status"], task.get("progress"))
            if on_update is not None and snapshot != last_snapshot:
                last_snapshot = snapshot
                on_update(task)
            time.sleep(max(0, min(interval, deadline - time.monotonic())))

    def download(self, url):
        if not is_web_url(url, ("https",)):
            raise ValueError("结果直链不是有效的 HTTPS URL")
        # 文件地址不是 API 鉴权地址，下载时不携带 Bearer Token。
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            if not is_web_url(response.geturl(), ("https",)):
                raise ValueError("结果重定向到了非 HTTPS 地址")
            content = response.read(MAX_DOWNLOAD_BYTES + 1)
        if len(content) > MAX_DOWNLOAD_BYTES:
            raise ValueError("结果文件超过 64 MiB")
        return content


def result_content(task):
    nested = task.get("data")
    content = nested.get("content") if isinstance(nested, dict) else None
    if not isinstance(content, dict):
        content = task.get("content")
    return content if isinstance(content, dict) else {}


def result_urls(task, limit=4):
    content = result_content(task)
    candidates = content.get("image_urls")
    candidates = candidates[:limit] if isinstance(candidates, list) else []
    return list(dict.fromkeys(
        url for url in [*candidates, task.get("result_url"), content.get("image_url")]
        if is_web_url(url, ("https",))
    ))[:limit]


def layer_result_urls(task, expected_count=None):
    content = result_content(task)
    ordered = content.get("image_urls")
    urls = list(ordered[:6]) if isinstance(ordered, list) else []
    layers = content.get("layers")
    if isinstance(layers, list):
        # 保留图层索引和缺口，不能按有效 URL 压缩列表或对相同链接去重。
        for layer in layers:
            if not isinstance(layer, dict):
                continue
            index = layer.get("zindex")
            url = layer.get("url")
            if type(index) is not int or not 0 <= index < 6 or not is_web_url(url, ("https",)):
                continue
            if index >= len(urls):
                urls.extend([None] * (index + 1 - len(urls)))
            if not is_web_url(urls[index], ("https",)):
                urls[index] = url
    count = max(expected_count or 3, len(urls))
    urls.extend([None] * (count - len(urls)))
    if not is_web_url(urls[0], ("https",)):
        urls[0] = content.get("image_url")
    return urls


def detect_format(content):
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    try:
        markup = content.decode("utf-8-sig")
        if re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", markup, re.IGNORECASE):
            raise ValueError("SVG 含不允许的文档声明")
        root = ET.fromstring(markup)
    except (UnicodeError, ET.ParseError):
        raise ValueError("服务未返回可识别的图片文件") from None
    if root.tag not in {"svg", "{http://www.w3.org/2000/svg}svg"}:
        raise ValueError("服务未返回可识别的图片文件")
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].lower() in {"script", "foreignobject"} or any(
            name.rsplit("}", 1)[-1].lower().startswith("on") for name in element.attrib
        ):
            raise ValueError("SVG 含不允许的活动内容")
    return "svg"


def save_results(client, task_id, urls, output_dir, expected_format=None):
    paths, errors, local_only_images = [], [], []
    if not urls:
        return paths, [{"error": "成功响应未提供可下载的结果直链"}], local_only_images
    output_dir.mkdir(parents=True, exist_ok=True)
    for index, url in enumerate(urls, start=1):
        try:
            if not is_web_url(url, ("https",)):
                raise ValueError("缺少有效的结果直链")
            content = client.download(url)
            actual_format = detect_format(content)
            if expected_format and expected_format != actual_format:
                raise ValueError(f"请求 {expected_format}，实际返回 {actual_format}")
            # 根据原文件内容决定后缀，不依赖带签名的 URL，也不重编码动图或透明通道。
            with tempfile.NamedTemporaryFile(
                dir=output_dir, prefix=f"image-{task_id}-{index}-", suffix=OUTPUT_SUFFIXES[actual_format],
                delete=False,
            ) as output:
                output.write(content)
            path = str(Path(output.name).resolve())
            if len(content) > MAX_SESSION_IMAGE_BYTES:
                local_only_images.append({"index": index, "path": path, "reason": "原文件超过会话附件上限 20 MiB"})
            else:
                paths.append(path)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            errors.append({"index": index, "error": client.redact(exc)})
    return paths, errors, local_only_images
