#!/usr/bin/env python3
"""Gemini Omni 1.2 Flash 视频生成与编辑脚本。

覆盖文生视频、图生视频、首尾帧插值、主体参考、多轮有状态编辑、上传视频编辑与
视频扩展。调用 Gemini Interactions API（`v1beta/interactions`）。

视频素材走 Files API 上传后以 URI 传入；图片素材直接内联 base64。

用法示例：
    python scripts/generate_video.py --prompt "纸飞机飞过图书馆的连续跟拍镜头" --duration 8s
    python scripts/generate_video.py --prompt "把这个手绘改成实拍" --image sketch.png --task image_to_video
    python scripts/generate_video.py --prompt "把镜子做成液态涟漪" --video clip.mp4
    python scripts/generate_video.py --job-id job-20260909-101010-abcdef12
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

DEFAULT_MODEL = "gemini-omni-1.2-flash"

SUPPORTED_ASPECT_RATIOS = ("16:9", "9:16")
SUPPORTED_RESOLUTIONS = ("360p", "720p", "1080p", "4k")
SUPPORTED_TASKS = ("text_to_video", "image_to_video", "reference_to_video", "edit", "extend")

# 限制来自 Gemini API 文档的 "Limitations" 一节。
MIN_DURATION_SECONDS = 3
MAX_DURATION_SECONDS = 15
DEFAULT_DURATION_SECONDS = 10
MAX_INTERPOLATION_SECONDS = 10
MAX_REFERENCE_IMAGES = 6
MAX_REFERENCE_VIDEOS_SHORT = 3
MAX_REFERENCE_VIDEOS_LONG = 1
REFERENCE_VIDEO_MAX_SECONDS = 3


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Gemini Omni 1.2 Flash 视频生成与编辑")
    parser.add_argument("--prompt", help="视频描述、编辑指令或扩展指令")
    parser.add_argument("--image", action="append", default=[], help="参考图本地路径，可重复传入")
    parser.add_argument("--first-image", default=None, help="首帧图片路径（首尾帧插值用）")
    parser.add_argument("--last-image", default=None, help="尾帧图片路径（首尾帧插值用）")
    parser.add_argument("--video", action="append", default=[], help="参考视频或待编辑视频本地路径")
    parser.add_argument("--aspect-ratio", choices=SUPPORTED_ASPECT_RATIOS, help="输出宽高比，默认 16:9")
    parser.add_argument("--resolution", choices=SUPPORTED_RESOLUTIONS, help="输出分辨率，默认 720p")
    parser.add_argument("--duration", default=None, help="时长秒数，3 到 15，默认 10")
    parser.add_argument("--delivery", choices=["inline", "uri"], help="视频交付方式，uri 用于大于 4MB 的文件")
    parser.add_argument("--task", choices=SUPPORTED_TASKS, help="强制指定生成模式，提示词无法命中时再使用")
    parser.add_argument("--previous-interaction-id", default=None, help="多轮编辑的上一轮 interaction id")
    parser.add_argument("--no-store", action="store_true", help="不落库，可加快同步返回，但不能与 --delivery uri 同用")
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


def parse_duration(value: str | None) -> int | None:
    """把 --duration 解析成秒数，兼容 "10" 与 "10s" 两种写法。"""
    if value is None:
        return None
    text = value.strip().lower()
    if text.endswith("s"):
        text = text[:-1]
    try:
        return int(text)
    except ValueError as exc:
        raise client.GeminiError(f"--duration 必须是整数秒数，收到：{value}") from exc


def build_request(args: argparse.Namespace) -> dict[str, Any]:
    """校验参数并生成任务描述（真正的请求体在后台子进程中组装）。"""
    if not args.prompt:
        raise client.GeminiError("缺少 --prompt")

    duration = parse_duration(args.duration)
    if duration is not None:
        if duration < MIN_DURATION_SECONDS or duration > MAX_DURATION_SECONDS:
            raise client.GeminiError(
                f"--duration 必须在 {MIN_DURATION_SECONDS} 到 {MAX_DURATION_SECONDS} 秒之间"
            )

    uses_interpolation = bool(args.first_image or args.last_image)
    if uses_interpolation:
        if not (args.first_image and args.last_image):
            raise client.GeminiError("首尾帧插值必须同时提供 --first-image 与 --last-image")
        if duration is not None and duration > MAX_INTERPOLATION_SECONDS:
            raise client.GeminiError(
                f"首尾帧插值最长 {MAX_INTERPOLATION_SECONDS} 秒，超过会返回 400 参数错误"
            )

    reference_images = list(args.image or [])
    if args.first_image:
        reference_images.append(args.first_image)
    if args.last_image:
        reference_images.append(args.last_image)
    if len(reference_images) > MAX_REFERENCE_IMAGES:
        raise client.GeminiError(
            f"参考图最多 {MAX_REFERENCE_IMAGES} 张，当前传入 {len(reference_images)} 张"
        )

    video_paths = list(args.video or [])
    limit = MAX_REFERENCE_VIDEOS_LONG if (duration or DEFAULT_DURATION_SECONDS) > 10 else MAX_REFERENCE_VIDEOS_SHORT
    if len(video_paths) > limit:
        raise client.GeminiError(
            f"{duration or DEFAULT_DURATION_SECONDS} 秒的视频最多支持 {limit} 个参考视频，"
            f"当前传入 {len(video_paths)} 个"
        )

    if args.no_store and args.delivery == "uri":
        raise client.GeminiError("--no-store 与 --delivery uri 不能同时使用，服务托管 URI 需要落库")
    if args.no_store and args.server_async:
        raise client.GeminiError("--no-store 与 --server-async 不能同时使用，服务端异步模式要求落库")

    return {
        "prompt": args.prompt,
        "model": args.model,
        "image_paths": reference_images,
        "first_image": args.first_image,
        "last_image": args.last_image,
        "video_paths": video_paths,
        "aspect_ratio": args.aspect_ratio,
        "resolution": args.resolution,
        "duration": duration,
        "delivery": args.delivery,
        "task": args.task,
        "previous_interaction_id": args.previous_interaction_id,
        "no_store": args.no_store,
        "background": args.server_async,
        "timeout": client.read_timeout(args.timeout),
        "max_retries": args.max_retries,
    }


def build_payload(request: dict[str, Any]) -> dict[str, Any]:
    """组装 Interactions API 请求体；视频素材在此阶段完成上传。"""
    input_items: list[dict[str, Any]] = []

    first_image = request.get("first_image")
    last_image = request.get("last_image")
    if first_image:
        data, mime_type = client.encode_file_base64(first_image)
        input_items.append({"type": "image", "mime_type": mime_type, "data": data})
    if last_image:
        data, mime_type = client.encode_file_base64(last_image)
        input_items.append({"type": "image", "mime_type": mime_type, "data": data})

    for path_text in request.get("image_paths") or []:
        if path_text in (first_image, last_image):
            continue
        data, mime_type = client.encode_file_base64(path_text)
        input_items.append({"type": "image", "mime_type": mime_type, "data": data})

    for path_text in request.get("video_paths") or []:
        # 视频体积大，按官方建议先走 Files API 上传，再以 URI 引用。
        file_info = client.upload_file(path_text, timeout=request.get("timeout"))
        uri = file_info.get("uri")
        if not uri:
            raise client.GeminiError(f"视频上传后未返回 uri：{path_text}")
        client.wait_file_active(file_info.get("name") or uri, timeout=request.get("timeout"))
        input_items.append({"type": "video", "uri": uri})

    if request.get("prompt"):
        input_items.append({"type": "text", "text": request["prompt"]})

    response_format: dict[str, Any] = {"type": "video"}
    if request.get("aspect_ratio"):
        response_format["aspect_ratio"] = request["aspect_ratio"]
    if request.get("resolution"):
        response_format["resolution"] = request["resolution"]
    if request.get("duration"):
        response_format["duration"] = f"{request['duration']}s"
    if request.get("delivery") == "uri":
        response_format["delivery"] = "uri"

    payload: dict[str, Any] = {
        "model": request["model"],
        "input": input_items,
        "response_format": response_format,
    }
    if request.get("task"):
        payload["generation_config"] = {"video_config": {"task": request["task"]}}
    if request.get("previous_interaction_id"):
        payload["previous_interaction_id"] = request["previous_interaction_id"]
    if request.get("no_store"):
        payload["store"] = False
    return payload


def execute(request: dict[str, Any], output_dir: Path) -> dict[str, Any]:
    """执行真实的 API 调用并把视频落盘。"""
    model_name = request.get("model")
    target_size = request.get("aspect_ratio")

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

    if request.get("video_paths"):
        stage("上传视频素材")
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
        ("video",),
        timeout=timeout,
    )

    text = client.extract_text(response)
    return {
        "provider": "gemini",
        "skill": "gemini-video",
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
    return "响应中没有媒体产物，请检查提示词、时长与素材组合"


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
            "skill": "gemini-video",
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
        "video_paths",
        child_env=child_env,
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except client.GeminiError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1) from exc
