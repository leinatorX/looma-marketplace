"""为 Looma 提交 ZZAI 图片任务、查询状态并交付生成的原文件。"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

from zzai_client import (
    MODEL, OUTPUT_SUFFIXES, ZzaiClient, is_web_url, reference_sources, save_results, validate_task_id,
)


DEFAULT_TIMEOUT_SECONDS = 600
STATIC_FORMATS = {"png", "jpeg", "webp"}
ALPHA_FORMATS = {"png", "webp"}
QUEUED_STATUSES = {"QUEUED", "NOT_START", "SUBMITTED"}
SIZES = {"auto", "1:1", "3:2", "2:3", "4:3", "3:4", "5:4", "4:5", "16:9", "9:16", "2:1", "1:2", "21:9", "9:21", "3:1", "1:3"}


def default_output_dir():
    root = os.environ.get("LOOMA_HOME")
    return (Path(root).expanduser() if root else Path.home() / ".looma") / "temp" / "image-generator"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=f"调用 ZZAI 生图模型 {MODEL}")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prompt", help="图片生成提示词")
    action.add_argument("--task-id", help="查询已有任务，只查询一次，不重新提交")
    parser.add_argument("--image", action="append", default=[], help="参考图的本地路径或公网直链，可重复传入")
    parser.add_argument("--size", help="比例、像素尺寸（如 1536x1024）或 auto；GIF 不接受比例")
    parser.add_argument("--resolution", choices=["1k", "2k", "4k"], help="静态图分辨率档位")
    parser.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--complexity", choices=["low", "medium", "high"], help="静态图复杂度")
    parser.add_argument("--output-format", choices=OUTPUT_SUFFIXES, help="输出格式，生成默认 png")
    parser.add_argument("--background", choices=["auto", "transparent", "opaque"])
    parser.add_argument("--output-compression", type=int, help="JPEG 或 WebP 的压缩值（0–100）")
    parser.add_argument("--n", type=int, default=1, help="输出数量，默认 1")
    edit = parser.add_mutually_exclusive_group()
    edit.add_argument("--mask-url", help="与首张参考图对齐的蒙版公网直链")
    edit.add_argument("--markup-url", help="与首张参考图对齐的标注图公网直链")
    parser.add_argument("--frame-count", type=int, help="GIF 帧数，默认 9")
    parser.add_argument("--frame-duration-ms", type=int, help="GIF 每帧时长，默认 200 毫秒")
    parser.add_argument("--svg-reasoning-effort", choices=["none", "minimal", "low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--output-dir", type=Path, default=default_output_dir(), help="结果文件目录")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS, help="请求与轮询超时，单位秒")
    parser.add_argument("--poll-interval", type=int, default=3, help="内置轮询间隔，单位秒")
    parser.add_argument("--no-wait", action="store_true", help="提交后立即返回任务 ID")
    parser.add_argument("--fail-on-task-failure", action="store_true", help="任务失败时使用非零退出码")
    args = parser.parse_args(argv)
    if args.poll_interval <= 0 or args.timeout <= 0:
        parser.error("--poll-interval 和 --timeout 必须大于 0")
    if args.task_id is not None and args.no_wait:
        parser.error("--task-id 已只查询一次，不需要 --no-wait")
    return args


def validate_size(size, output_format, frame_count):
    if size is None or size == "auto" or (output_format != "gif" and size in SIZES):
        return
    match = re.fullmatch(r"([0-9]{1,4})x([0-9]{1,4})", size)
    if not match:
        raise ValueError("GIF 仅接受 auto 或单帧像素尺寸" if output_format == "gif" else "无效的比例或像素尺寸")
    width, height = map(int, match.groups())
    if not (0 < width <= 3840 and 0 < height <= 3840) or width % 16 or height % 16:
        raise ValueError("尺寸宽高须为 16 的正倍数，且单边最多 3840 像素")

    def valid_canvas(canvas_width, canvas_height, minimum_area):
        return (max(canvas_width, canvas_height) <= 3840
                and minimum_area <= canvas_width * canvas_height <= 8294400
                and max(canvas_width, canvas_height) <= 3 * min(canvas_width, canvas_height))

    if output_format == "gif":
        # GIF 的尺寸指单帧，而边长、面积和比例限制针对包含空格的整张拼图。
        columns, rows = (4, 2) if frame_count <= 8 else (3, 3) if frame_count == 9 else (4, 3) if frame_count <= 12 else (4, 4)
        if not (valid_canvas(width * columns, height * rows, 1) or valid_canvas(width * rows, height * columns, 1)):
            raise ValueError("GIF 整张拼图超出限制，请缩小单帧尺寸或减少帧数")
    elif not valid_canvas(width, height, 655360):
        raise ValueError("静态图和 SVG 的自定义尺寸须在 655360–8294400 像素内，长宽比不超过 3:1")


def build_payload(args):
    prompt = args.prompt.strip()
    if not 1 <= len(prompt) <= 32000:
        raise ValueError("提示词不能为空，且最多 32000 个字符")
    output_format = args.output_format or "png"
    is_static = output_format in STATIC_FORMATS
    if not 1 <= args.n <= (4 if is_static else 1):
        raise ValueError("静态图支持 1–4 张，插件每次输出一份 GIF 或 SVG")
    edit_url = args.mask_url or args.markup_url
    if not is_static and (args.image or edit_url or args.background or args.resolution or args.complexity):
        raise ValueError("GIF 和 SVG 仅支持文生图，不使用静态图专用参数")
    if edit_url and (not args.image or not is_web_url(edit_url)):
        raise ValueError("蒙版和标注需要首张参考图，并且必须提供公网 HTTP(S) 直链")
    if args.background == "transparent" and output_format not in ALPHA_FORMATS:
        raise ValueError("透明背景只支持 PNG 或 WebP")
    if args.output_compression is not None and (
        output_format not in {"jpeg", "webp"} or not 0 <= args.output_compression <= 100
    ):
        raise ValueError("压缩值仅支持 JPEG 或 WebP，范围 0–100")

    payload = {"model": MODEL, "prompt": prompt, "output_format": output_format, "n": args.n}
    if output_format == "gif":
        frame_count = 9 if args.frame_count is None else args.frame_count
        duration = 200 if args.frame_duration_ms is None else args.frame_duration_ms
        if not 2 <= frame_count <= 16 or duration < 20 or duration % 10:
            raise ValueError("GIF 支持 2–16 帧，每帧至少 20 毫秒且须为 10 的倍数")
        payload.update(frame_count=frame_count, frame_duration_ms=duration)
    elif args.frame_count is not None or args.frame_duration_ms is not None:
        raise ValueError("帧数和帧时长只适用于 GIF")
    if output_format == "svg":
        payload["svg"] = {"model": "gpt-5.4-mini"}
        if args.svg_reasoning_effort:
            payload["svg"]["reasoning"] = {"effort": args.svg_reasoning_effort}
    elif args.svg_reasoning_effort:
        raise ValueError("--svg-reasoning-effort 只适用于 SVG")
    validate_size(args.size, output_format, payload.get("frame_count"))
    for name in ("size", "resolution", "quality", "complexity", "background", "output_compression", "mask_url", "markup_url"):
        value = getattr(args, name)
        if value is not None:
            payload[name] = value
    return payload


def parse_progress_percent(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
    elif isinstance(value, str):
        match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*%?\s*", value)
        if not match:
            return None
        numeric = float(match.group(1))
    else:
        return None
    return numeric if 0.0 <= numeric <= 100.0 else None


def normalize_task_state(task):
    status = str(task["status"]).upper()
    progress = task.get("progress")
    if status in QUEUED_STATUSES:
        percent = parse_progress_percent(progress)
        # ZZAI Sunburst 在实际生成期会长期返回 QUEUED + 静态 "10%" 直到直接 SUCCESS；
        # 排队态带非零静态百分比代表已转入上游执行，归一为无假百分比的 IN_PROGRESS 以驱动渐进动效。
        if percent is not None and 0.0 < percent < 100.0:
            return "IN_PROGRESS", None
        # 真正排队中（如 NOT_START / 0%）不透传静态占位百分比，避免界面出现“排队中 0%”。
        return status, None
    return status, progress


def delivery_report(
    task_id, task, paths=(), errors=(), *, submitted=False, downloading=False, requested_format=None, size=None
):
    status, progress = normalize_task_state(task)
    return {
        "provider": "zzai", "mode": "async_submit" if submitted else "async", "model": MODEL,
        "task_id": task_id, "task_status": status, "task_progress": progress,
        "size": size,
        "task_error": task.get("fail_reason"), "usage": task.get("usage"), "output_format": requested_format,
        "image_paths": list(paths), "absolute_image_paths": list(paths), "download_errors": list(errors),
        "session_delivery_required": True,
        "session_delivery_status": (
            "pending_agent_send" if paths else "not_applicable_failed" if status == "FAILURE"
            else "downloading" if status == "SUCCESS" and downloading
            else "no_images" if status == "SUCCESS" else "waiting_task"
        ),
    }


def run(args, client, on_progress=None):
    expected_format = args.output_format
    requested_size = args.size if args.size and args.size != "auto" else None
    last_emitted = None

    def emit(task, *, submitted=False, downloading=False):
        nonlocal last_emitted
        if on_progress is None:
            return
        status, progress = normalize_task_state(task)
        snapshot = (status, progress, downloading)
        if snapshot == last_emitted:
            return
        last_emitted = snapshot
        on_progress(delivery_report(
            task_id, task, submitted=submitted, downloading=downloading,
            requested_format=expected_format, size=requested_size,
        ))

    if args.task_id is not None:
        task_id = validate_task_id(args.task_id)
    else:
        payload = build_payload(args)
        expected_format = payload["output_format"]
        sources = reference_sources(args.image)
        if sources:
            payload["images"] = [source if isinstance(source, str) else client.upload_reference(*source) for source in sources]
        try:
            task_id = client.submit(payload)
        except (OSError, ValueError, RuntimeError) as exc:
            raise RuntimeError(f"提交未确认，请勿直接重提：{client.redact(exc)}") from None
        if args.no_wait:
            return delivery_report(
                task_id, {"status": "QUEUED"}, submitted=True, requested_format=expected_format, size=requested_size,
            )
        # 提交确认后立即流式输出排队态，让 Looma 前端第一时间按目标比例渲染占位。
        emit({"status": "QUEUED"}, submitted=True)

    try:
        if args.task_id is not None:
            task = client.query(task_id)
        elif on_progress is not None:
            task = client.wait(task_id, args.poll_interval, on_update=emit)
        else:
            task = client.wait(task_id, args.poll_interval)
        if task["status"] == "FAILURE" and task.get("fail_reason"):
            task["fail_reason"] = client.redact(task["fail_reason"])
        if task["status"] == "SUCCESS":
            # 下载大文件前先通知前端进入交付加载态，使点阵平滑推进到全幅点亮。
            emit(task, downloading=True)
            paths, errors = save_results(client, task_id, task, args.output_dir.expanduser(), expected_format)
        else:
            paths, errors = [], []
    except (OSError, ValueError, RuntimeError) as exc:
        raise RuntimeError(f"任务 {task_id}：{client.redact(exc)}；请用 --task-id 继续查询，不要重提") from None
    return delivery_report(task_id, task, paths, errors, requested_format=expected_format, size=requested_size)


def main(argv=None):
    args = parse_args(argv)
    client = ZzaiClient(os.environ.get("ZZAI_API_KEY", "").strip(), args.timeout)
    # 轮询阶段以单行 JSON 实时 flush 到 stdout，供宿主经 command_output_delta 驱动进度 UI。
    result = run(args, client, on_progress=lambda report: print(json.dumps(report, ensure_ascii=False), flush=True))
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return int(args.fail_on_task_failure and result["task_status"] == "FAILURE")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        sys.exit(1)
