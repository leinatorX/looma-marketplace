#!/usr/bin/env python3
"""Gemini Nano Banana 3 生图与编辑脚本。

覆盖文生图、参考图编辑、图层分解、物体分割、直接放大、分层 SVG 与硬蒙版编辑。
调用 Gemini Interactions API（`v1beta/interactions`），产物落盘到本地缓存目录，
并输出结构化 JSON 供 Agent 回传到当前会话。

用法示例：
    python scripts/generate_image.py --prompt "一张赛博朋克城市夜景" --aspect-ratio 16:9
    python scripts/generate_image.py --prompt "把黄铜改成铜绿" --image ref.png --background transparent
    python scripts/generate_image.py --job-id job-20260909-101010-abcdef12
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

DEFAULT_MODEL = "gemini-nano-banana-3"

# Nano Banana 3 支持的宽高比，来源：Gemini API 文档的 "Aspect ratios and image size" 表。
SUPPORTED_ASPECT_RATIOS = (
    "1:1",
    "1:4",
    "1:8",
    "2:3",
    "3:2",
    "3:4",
    "4:1",
    "4:3",
    "4:5",
    "5:4",
    "8:1",
    "9:16",
    "16:9",
    "21:9",
)
SUPPORTED_IMAGE_SIZES = ("1K", "2K", "4K", "8K")
SUPPORTED_BACKGROUNDS = ("auto", "transparent", "opaque")
SUPPORTED_THINKING = ("minimal", "medium", "high")
SUPPORTED_TASKS = ("svg_layering", "upscale")

# Nano Banana 系列最多接受 14 张参考图（10 张物体 + 4 张角色）。
MAX_REFERENCE_IMAGES = 14


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gemini Nano Banana 3 生图与编辑")
    parser.add_argument("--prompt", help="图片提示词或编辑指令")
    parser.add_argument(
        "--image",
        action="append",
        default=[],
        help="参考图本地路径，可重复传入，最多 14 张",
    )
    parser.add_argument("--base-image", default=None, help="硬蒙版编辑的底图本地路径")
    parser.add_argument("--mask", default=None, help="硬蒙版编辑的二值 PNG 蒙版路径")
    parser.add_argument("--aspect-ratio", choices=SUPPORTED_ASPECT_RATIOS, help="输出宽高比")
    parser.add_argument("--image-size", choices=SUPPORTED_IMAGE_SIZES, help="输出分辨率档位")
    parser.add_argument("--mime-type", help="输出 MIME 类型，例如 image/png、image/jpeg")
    parser.add_argument("--background", choices=SUPPORTED_BACKGROUNDS, help="背景透明度策略")
    parser.add_argument("--thinking", choices=SUPPORTED_THINKING, help="思考级别")
    parser.add_argument("--task", choices=SUPPORTED_TASKS, help="特殊生成任务")
    parser.add_argument("--google-search", action="store_true", help="启用 Google 搜索接地")
    parser.add_argument(
        "--server-async",
        action="store_true",
        help="服务端异步模式：任务在服务端异步执行并轮询取回，避免长任务被 HTTP 连接限制掐断",
    )
    parser.add_argument("--previous-interaction-id", default=None, help="多轮续写的上一轮 interaction id")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"模型名称，默认 {DEFAULT_MODEL}")
    client.add_common_arguments(parser)
    # 内部参数：后台子进程使用，不对 Agent 暴露在正常用法里。
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--job-dir", default=None, help=argparse.SUPPRESS)
    return parser.parse_args()


def build_request(args: argparse.Namespace) -> dict[str, Any]:
    """把命令行参数组装成 Interactions API 请求体。"""
    if not args.prompt and args.task != "upscale":
        raise client.GeminiError("缺少 --prompt")

    reference_images = list(args.image or [])
    if args.base_image:
        reference_images.append(args.base_image)
    if len(reference_images) > MAX_REFERENCE_IMAGES:
        raise client.GeminiError(
            f"参考图最多 {MAX_REFERENCE_IMAGES} 张，当前传入 {len(reference_images)} 张"
        )

    if args.background == "transparent" and args.mime_type == "image/jpeg":
        raise client.GeminiError(
            "background=transparent 只能输出 PNG，不能同时指定 image/jpeg"
        )

    if args.task == "upscale":
        if args.prompt:
            raise client.GeminiError(
                "task=upscale 属于纯图像放大，不能带文字提示词，否则接口返回 400"
            )
        if args.aspect_ratio:
            raise client.GeminiError(
                "task=upscale 会保留原图宽高比，不能指定 aspect_ratio，否则接口返回 400"
            )
        if not reference_images and not args.previous_interaction_id:
            raise client.GeminiError("task=upscale 至少需要一张输入图或 --previous-interaction-id")

    if args.mask and not args.base_image:
        raise client.GeminiError("使用 --mask 时必须同时提供 --base-image")
    if args.mask and args.mask.lower().endswith((".jpg", ".jpeg")):
        raise client.GeminiError("硬蒙版必须是 PNG，JPEG 蒙版会被接口拒绝")

    input_items: list[dict[str, Any]] = []
    for path_text in reference_images:
        if path_text == args.base_image:
            # 底图需要打上 base_image 标注，硬蒙版编辑才能锁定编辑区域。
            data, mime_type = client.encode_file_base64(path_text)
            input_items.append(
                {
                    "type": "image",
                    "mime_type": mime_type,
                    "data": data,
                    "annotations": [{"type": "image_metadata", "reference_type": "base_image"}],
                }
            )
            continue
        data, mime_type = client.encode_file_base64(path_text)
        input_items.append({"type": "image", "mime_type": mime_type, "data": data})

    if args.mask:
        mask_data, mask_mime = client.encode_file_base64(args.mask)
        if mask_mime != "image/png":
            raise client.GeminiError("硬蒙版必须是 image/png")
        input_items.append(
            {
                "type": "image",
                "mime_type": mask_mime,
                "data": mask_data,
                "annotations": [{"type": "image_metadata", "reference_type": "mask"}],
            }
        )

    if args.prompt:
        input_items.append({"type": "text", "text": args.prompt})

    response_format: dict[str, Any] = {"type": "image"}
    if args.aspect_ratio:
        response_format["aspect_ratio"] = args.aspect_ratio
    if args.image_size:
        response_format["image_size"] = args.image_size
    if args.mime_type:
        response_format["mime_type"] = args.mime_type
    if args.background:
        response_format["background"] = args.background

    generation_config: dict[str, Any] = {}
    if args.thinking:
        generation_config["thinking_level"] = args.thinking
    if args.task:
        generation_config["image_config"] = {"task": args.task}

    payload: dict[str, Any] = {
        "model": args.model,
        "input": input_items,
        "response_format": response_format,
    }
    if generation_config:
        payload["generation_config"] = generation_config
    if args.previous_interaction_id:
        payload["previous_interaction_id"] = args.previous_interaction_id
    if args.google_search:
        payload["tools"] = [{"type": "google_search"}]
    if args.task == "svg_layering":
        # 分层 SVG 需要同时返回可编辑 SVG 与扁平 PNG 预览。
        payload["response_modalities"] = ["text", "image"]

    return {
        "payload": payload,
        "timeout": client.read_timeout(args.timeout),
        "background": args.server_async,
        "max_retries": args.max_retries,
    }


def execute(request: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """执行真实的 API 调用并把媒体落盘。"""
    payload = request["payload"]
    timeout = request.get("timeout")
    response_format = payload.get("response_format") or {}
    model_name = payload.get("model")
    target_size = response_format.get("aspect_ratio")

    def stage(name: str) -> None:
        client.write_progress(
            output_dir, name, {"model": model_name, "size": target_size}
        )

    def stage_now(name: str, status: str, **extra: Any) -> None:
        client.write_progress(
            output_dir,
            name,
            {"task_status": status, "model": model_name, "size": target_size, **extra},
        )

    if any(item.get("type") == "image" for item in payload.get("input", [])):
        stage("编码参考图")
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
        ("image",),
        timeout=timeout,
    )

    text = client.extract_text(response)
    return {
        "provider": "gemini",
        "skill": "gemini-image",
        "status": "ready" if media_files else "failed",
        "task_status": "SUCCESS" if media_files else "FAILURE",
        "task_progress": None,
        "size": (payload.get("response_format") or {}).get("aspect_ratio"),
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
    return "响应中没有媒体产物，请检查提示词与参数组合"


def run_worker(job_dir: Path) -> int:
    """后台子进程入口：读取请求、执行调用、写入结果。"""
    request_path = job_dir / "request.json"
    request = json.loads(request_path.read_text(encoding="utf-8"))
    client.write_progress(job_dir, "准备请求", {"task_status": "QUEUED"})
    # 请求文件已读入内存，把落盘版本替换成剥离 base64 的精简版，避免大图撑爆磁盘。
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
            "skill": "gemini-image",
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

    # 命令行显式传入的 Key 透传给后台子进程，避免写进任务目录里的请求文件。
    child_env = {"GEMINI_API_KEY": args.api_key} if args.api_key else None
    return client.run_cli(
        script_path,
        output_dir,
        args,
        build_request,
        execute,
        "image_paths",
        child_env=child_env,
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except client.GeminiError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
