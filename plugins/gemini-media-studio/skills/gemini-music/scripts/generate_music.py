#!/usr/bin/env python3
"""Gemini Lyria 3.5 音乐生成脚本。

支持文生音乐、图生音乐（最多 10 张参考图）、自定义歌词、纯器乐与多语言歌词。
调用 Gemini Interactions API（`v1beta/interactions`），产物为 MP3 或 WAV 音频，
歌词与曲式说明以文本块一并返回。

用法示例：
    python scripts/generate_music.py --prompt "一段轻快的 lo-fi 器乐"
    python scripts/generate_music.py --prompt "根据这张黄昏照片写一段氛围音乐" --image dusk.jpg
    python scripts/generate_music.py --prompt "一段 2 分钟的史诗管弦乐" --format wav
    python scripts/generate_music.py --job-id job-20260909-101010-abcdef12
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# 共享客户端位于插件根目录的 shared/ 下，逐级向上查找以适配不同安装路径。
for _parent in Path(__file__).resolve().parents:
    if (_parent / "shared" / "_gemini_client.py").is_file():
        sys.path.insert(0, str(_parent / "shared"))
        break
else:
    raise SystemExit("找不到插件共享模块 shared/_gemini_client.py，请确认插件目录完整")

import _gemini_client as client  # noqa: E402 - 需要先完成 sys.path 调整

DEFAULT_MODEL = "lyria-3.5"
SUPPORTED_MODELS = ("lyria-3.5", "lyria-3-clip-preview")
SUPPORTED_FORMATS = ("mp3", "wav")

# Lyria 3.5 的多模态输入最多接受 10 张图片。
MAX_REFERENCE_IMAGES = 10


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gemini Lyria 3.5 音乐生成")
    parser.add_argument("--prompt", help="音乐描述、歌词或结构指令")
    parser.add_argument(
        "--image",
        action="append",
        default=[],
        help="参考图本地路径，可重复传入，最多 10 张",
    )
    parser.add_argument("--format", choices=SUPPORTED_FORMATS, default="mp3", help="输出音频格式")
    parser.add_argument(
        "--server-async",
        action="store_true",
        help="服务端异步模式：任务在服务端异步执行并轮询取回，避免长任务被 HTTP 连接限制掐断",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"模型名称，默认 {DEFAULT_MODEL}")
    client.add_common_arguments(parser)
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--job-dir", default=None, help=argparse.SUPPRESS)
    return parser.parse_args()


def build_request(args: argparse.Namespace) -> dict[str, Any]:
    """校验参数并生成任务描述（真正的请求体在后台子进程中组装）。"""
    if not args.prompt:
        raise client.GeminiError("缺少 --prompt")
    if len(args.image) > MAX_REFERENCE_IMAGES:
        raise client.GeminiError(
            f"参考图最多 {MAX_REFERENCE_IMAGES} 张，当前传入 {len(args.image)} 张"
        )

    return {
        "prompt": args.prompt,
        "model": args.model,
        "image_paths": list(args.image or []),
        "format": args.format,
        "background": args.server_async,
        "timeout": client.read_timeout(args.timeout),
        "max_retries": args.max_retries,
    }


def build_payload(request: dict[str, Any]) -> dict[str, Any]:
    """组装 Interactions API 请求体。"""
    input_items: list[dict[str, Any]] = []
    for path_text in request.get("image_paths") or []:
        data, mime_type = client.encode_file_base64(path_text)
        input_items.append({"type": "image", "mime_type": mime_type, "data": data})
    if request.get("prompt"):
        input_items.append({"type": "text", "text": request["prompt"]})

    response_format: dict[str, Any] = {"type": "audio"}
    if request.get("format") == "wav":
        # 默认输出即 MP3，只有显式请求时才声明 WAV。
        response_format["mime_type"] = "audio/wav"

    return {
        "model": request["model"],
        "input": input_items,
        "response_format": response_format,
    }


def execute(request: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """执行真实的 API 调用并把音频落盘。"""
    model_name = request.get("model")

    def stage(name: str) -> None:
        client.write_progress(output_dir, name, {"model": model_name})

    def stage_now(name: str, status: str, **extra: Any) -> None:
        client.write_progress(
            output_dir, name, {"task_status": status, "model": model_name, **extra}
        )

    payload = build_payload(request)
    timeout = request.get("timeout")
    stage("请求生成中")
    response = client.run_interaction(
        payload,
        timeout=timeout,
        background=request.get("background", False),
        max_retries=request.get("max_retries", client.DEFAULT_MAX_RETRIES),
        on_stage=stage,
    )

    stage_now("保存产物", "SUCCESS", session_delivery_status="downloading")
    media_dir = output_dir / "media"
    media_files = client.save_media(
        response,
        media_dir,
        client.timestamp(),
        ("audio",),
        timeout=timeout,
    )

    text = client.extract_text(response)
    return {
        "provider": "gemini",
        "skill": "gemini-music",
        "status": "ready" if media_files else "failed",
        "task_status": "SUCCESS" if media_files else "FAILURE",
        "task_progress": None,
        "size": None,
        "model": payload.get("model"),
        "interaction_id": response.get("id"),
        "media_files": media_files,
        "text": text,
        "error": None if media_files else _no_media_error(text),
        "response_path": client.dump_response(output_dir, response),
    }


def _no_media_error(text: str) -> str:
    """没有媒体产物时给出可解释的错误，而不是笼统的失败。"""
    if text:
        return "响应中没有媒体产物，仅返回文本：" + text[:200]
    return "响应中没有媒体产物，请检查提示词与模型名称"


def run_worker(job_dir: Path) -> int:
    """后台子进程入口：读取请求、执行调用、写入结果。"""
    request_path = job_dir / "request.json"
    request = json.loads(request_path.read_text(encoding="utf-8"))
    client.write_progress(job_dir, "准备请求", {"task_status": "QUEUED"})
    # 请求文件已读入内存，把落盘版本替换成剥离 base64 的精简版，避免大素材撑爆磁盘。
    request_path.write_text(
        json.dumps(client.strip_bulk_payloads(request), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    try:
        result = execute(request, job_dir)
    except Exception as exc:  # noqa: BLE001 - 后台进程必须把失败写回结果文件
        client.write_progress(job_dir, "失败", {"task_status": "FAILURE"})
        result = {
            "provider": "gemini",
            "skill": "gemini-music",
            "status": "failed",
            "task_status": "FAILURE",
            "error": str(exc),
            "media_files": [],
        }
    client.write_job_result(job_dir, result)
    return 0 if result.get("status") != "failed" else 1


def main() -> int:
    args = parse_args()
    script_path = Path(__file__).resolve()
    output_dir = Path(args.output_dir).expanduser()

    if args._worker:
        if not args.job_dir:
            raise client.GeminiError("后台模式缺少 --job-dir")
        return run_worker(Path(args.job_dir).expanduser())

    child_env = {"GEMINI_API_KEY": args.api_key} if args.api_key else None
    return client.run_cli(
        script_path,
        output_dir,
        args,
        build_request,
        execute,
        "audio_paths",
        child_env=child_env,
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except client.GeminiError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
