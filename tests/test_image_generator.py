"""验证 ZZAI 生图插件，不访问网络或读取真实凭据。"""

import base64
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch


SCRIPTS = Path(__file__).resolve().parents[1] / "plugins/image-generator/scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    import generate_image as generator
    import zzai_client as zzai


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0L1 1"/></svg>'


class PayloadTests(unittest.TestCase):
    def payload(self, *args):
        return generator.build_payload(generator.parse_args(["gpt-image", "--prompt", "红色星形", *args]))

    def test_transparent_uses_top_level_fields(self):
        for output_format in ("png", "webp"):
            with self.subTest(output_format=output_format):
                self.assertEqual(
                    self.payload("--output-format", output_format, "--background", "transparent", "--resolution", "1k"),
                    {"model": "zhenzhen-image-g-v2.6-sunburst", "prompt": "红色星形", "output_format": output_format,
                     "background": "transparent", "resolution": "1k", "n": 1},
                )

    def test_gif_uses_frame_size_and_timing(self):
        payload = self.payload("--output-format", "gif", "--size", "768x512", "--frame-count", "4", "--frame-duration-ms", "120")
        self.assertEqual((payload["size"], payload["frame_count"], payload["frame_duration_ms"]), ("768x512", 4, 120))
        self.assertNotIn("svg", payload)
        self.assertEqual(self.payload("--output-format", "gif", "--size", "auto")["frame_count"], 9)
        self.assertEqual(self.payload("--output-format", "gif", "--size", "1536x512", "--frame-count", "4")["size"], "1536x512")

    def test_svg_sets_required_nested_model(self):
        payload = self.payload("--output-format", "svg", "--size", "16:9", "--svg-reasoning-effort", "low")
        self.assertEqual(payload["svg"], {"model": "gpt-5.4-mini", "reasoning": {"effort": "low"}})
        self.assertNotIn("frame_count", payload)

    def test_invalid_combinations_fail_before_upload_or_submit(self):
        client = Mock()
        for args in (
            ("--output-format", "jpeg", "--background", "transparent"),
            ("--output-format", "gif", "--size", "1:1"),
            ("--output-format", "gif", "--size", "1024x1024", "--frame-count", "4"),
            ("--output-format", "gif", "--frame-duration-ms", "25"),
            ("--output-format", "gif", "--frame-count", "17"),
            ("--output-format", "svg", "--size", "512x512"),
            ("--output-format", "svg", "--image", "local.png"),
            ("--output-format", "svg", "--n", "2"),
            ("--image", "data:image/png;base64,AAAA"),
            ("--size", "0x1024"),
            ("--frame-count", "4"),
            ("--output-compression", "0"),
            ("--mask-url", "https://example.test/mask.png"),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                generator.run(generator.parse_args(["gpt-image", "--prompt", "红色星形", *args]), client)
        self.assertEqual(client.mock_calls, [])


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.client = zzai.ZzaiClient("test-secret", 30)

    def test_upload_and_submit_use_distinct_endpoints_and_keep_reference_order(self):
        opener = Mock()
        self.client.api_opener = opener
        opener.open.side_effect = [
            io.BytesIO(b'{"url":"https://files.example.test/reference.png"}'),
            io.BytesIO(b'{"id":"task_example","status":"queued"}'),
        ]
        with tempfile.TemporaryDirectory() as directory:
            reference = Path(directory) / "参考图.png"
            reference.write_bytes(PNG)
            args = generator.parse_args([
                "gpt-image", "--prompt", "编辑", "--image", "https://example.test/original.webp",
                "--image", str(reference), "--no-wait",
            ])
            result = generator.run(args, self.client)
        upload, submit = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual(upload.full_url, zzai.BASE_URL + "/v1/files/upload")
        self.assertEqual(upload.get_method(), "POST")
        self.assertEqual(upload.get_header("User-agent"), zzai.USER_AGENT)
        self.assertIn("multipart/form-data; boundary=", upload.get_header("Content-type"))
        self.assertIn(b'name="file";', upload.data)
        self.assertIn(PNG, upload.data)
        self.assertEqual(submit.full_url, zzai.BASE_URL + zzai.GENERATION_PATH)
        self.assertEqual(submit.get_header("Authorization"), "Bearer test-secret")
        self.assertEqual(submit.get_header("User-agent"), zzai.USER_AGENT)
        payload = json.loads(submit.data)
        self.assertEqual(payload["images"], ["https://example.test/original.webp", "https://files.example.test/reference.png"])
        self.assertNotIn("size", payload)
        self.assertNotIn("response_format", payload)
        self.assertEqual(result["task_id"], "task_example")
        self.assertEqual(result["session_delivery_status"], "waiting_task")

    def test_query_wait_reuses_id_and_download_does_not_send_credentials(self):
        opener = Mock()
        self.client.api_opener = opener
        opener.open.side_effect = [
            io.BytesIO(b'{"data":{"status":"submitted"}}'),
            io.BytesIO(b'{"data":{"status":"IN_PROGRESS"}}'),
            io.BytesIO(b'{"data":{"status":"SUCCESS","result_url":"https://files.example.test/download"}}'),
        ]
        with patch.object(zzai.time, "sleep") as sleep:
            task = self.client.wait("task_repeat", 5)
        self.assertEqual(sleep.call_count, 2)
        for call in opener.open.call_args_list:
            request = call.args[0]
            self.assertEqual(request.full_url, zzai.BASE_URL + zzai.GENERATION_PATH + "/task_repeat")
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(request.get_header("User-agent"), zzai.USER_AGENT)
        response = Mock()
        response.geturl.return_value = task["result_url"]
        response.read.return_value = PNG
        with patch.object(zzai.urllib.request, "urlopen") as download:
            download.return_value.__enter__.return_value = response
            self.assertEqual(self.client.download(task["result_url"]), PNG)
        download.assert_called_once()
        request = download.call_args.args[0]
        self.assertEqual(request.full_url, task["result_url"])
        self.assertEqual(request.get_header("User-agent"), zzai.USER_AGENT)
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(download.call_args.kwargs, {"timeout": 30})

    def test_wait_streams_deduplicated_progress_updates_with_size(self):
        opener = Mock()
        self.client.api_opener = opener
        opener.open.side_effect = [
            io.BytesIO(b'{"id":"task_stream"}'),
            io.BytesIO(b'{"data":{"status":"QUEUED"}}'),
            io.BytesIO(b'{"data":{"status":"IN_PROGRESS","progress":35}}'),
            io.BytesIO(b'{"data":{"status":"IN_PROGRESS","progress":35}}'),
            io.BytesIO(b'{"data":{"status":"IN_PROGRESS","progress":80}}'),
            io.BytesIO(b'{"data":{"status":"SUCCESS","result_url":"https://files.example.test/out.png"}}'),
        ]
        streamed = []
        with tempfile.TemporaryDirectory() as directory, patch.object(zzai.time, "sleep"):
            response = Mock()
            response.geturl.return_value = "https://files.example.test/out.png"
            response.read.return_value = PNG
            with patch.object(zzai.urllib.request, "urlopen") as download:
                download.return_value.__enter__.return_value = response
                args = generator.parse_args(["gpt-image", "--prompt", "夜色海报", "--size", "3:4", "--output-dir", directory])
                final = generator.run(args, self.client, on_progress=streamed.append)
        # 相同的 QUEUED 与重复的 35% 进度应被去重，只流式上报状态/进度跃迁与下载前 SUCCESS。
        self.assertEqual(
            [(item["task_status"], item["task_progress"], item["size"]) for item in streamed],
            [
                ("QUEUED", None, "3:4"),
                ("IN_PROGRESS", 35, "3:4"),
                ("IN_PROGRESS", 80, "3:4"),
                ("SUCCESS", None, "3:4"),
            ],
        )
        self.assertEqual(final["task_status"], "SUCCESS")
        self.assertEqual(final["size"], "3:4")
        self.assertEqual(len(final["absolute_image_paths"]), 1)

    def test_queued_placeholder_progress_normalizes_for_streaming_and_zero_is_stripped(self):
        opener = Mock()
        self.client.api_opener = opener
        opener.open.side_effect = [
            io.BytesIO(b'{"id":"task_sunburst"}'),
            io.BytesIO(b'{"data":{"status":"NOT_START","progress":"0%"}}'),
            io.BytesIO(b'{"data":{"status":"QUEUED","progress":"10%"}}'),
            io.BytesIO(b'{"data":{"status":"QUEUED","progress":"10%"}}'),
            io.BytesIO(b'{"data":{"status":"SUCCESS","progress":"100%","result_url":"https://files.example.test/out.png"}}'),
        ]
        streamed = []
        with tempfile.TemporaryDirectory() as directory, patch.object(zzai.time, "sleep"):
            response = Mock()
            response.geturl.return_value = "https://files.example.test/out.png"
            response.read.return_value = PNG
            with patch.object(zzai.urllib.request, "urlopen") as download:
                download.return_value.__enter__.return_value = response
                args = generator.parse_args(["gpt-image", "--prompt", "山林剧照", "--size", "16:9", "--output-dir", directory])
                final = generator.run(args, self.client, on_progress=streamed.append)
        # 排队态 0% 不透传；ZZAI 的 QUEUED + "10%" 归一为无假百分比的 IN_PROGRESS 并去重；下载前标为 downloading。
        self.assertEqual(
            [(item["task_status"], item["task_progress"], item["size"], item["session_delivery_status"]) for item in streamed],
            [
                ("QUEUED", None, "16:9", "waiting_task"),
                ("NOT_START", None, "16:9", "waiting_task"),
                ("IN_PROGRESS", None, "16:9", "waiting_task"),
                ("SUCCESS", "100%", "16:9", "downloading"),
            ],
        )
        self.assertEqual(final["session_delivery_status"], "pending_agent_send")
        self.assertEqual(final["task_progress"], "100%")

    def test_failed_or_uncertain_submission_is_not_retried(self):
        opener = Mock()
        self.client.api_opener = opener
        opener.open.side_effect = urllib.error.HTTPError(
            zzai.BASE_URL, 503, "Unavailable", {}, io.BytesIO(b'test-secret https://example.test/signed'),
        )
        args = generator.parse_args(["gpt-image", "--prompt", "星形", "--no-wait"])
        with self.assertRaisesRegex(RuntimeError, "提交未确认") as error:
            generator.run(args, self.client)
        opener.open.assert_called_once()
        self.assertNotIn("test-secret", str(error.exception))
        self.assertNotIn("https://", str(error.exception))


class DeliveryTests(unittest.TestCase):
    def test_download_keeps_exact_bytes_and_uses_sniffed_suffix(self):
        for raw, suffix in ((PNG, ".png"), (GIF, ".gif"), (SVG, ".svg")):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as directory:
                url = "https://files.example.test/signed.png?query=fake"
                client = Mock()
                client.query.return_value = {"status": "SUCCESS", "result_url": url, "usage": {"amount": 0.1}}
                client.download.return_value = raw
                args = generator.parse_args(["gpt-image", "--task-id", "task_download", "--output-dir", directory])
                report = generator.run(args, client)
                client.submit.assert_not_called()
                client.download.assert_called_once_with(url)
                self.assertEqual(report["session_delivery_status"], "pending_agent_send")
                self.assertTrue(report["session_delivery_required"])
                self.assertEqual(report["absolute_image_paths"], report["image_paths"])
                self.assertEqual(report["usage"], {"amount": 0.1})
                path = Path(report["image_paths"][0])
                self.assertTrue(path.is_absolute())
                self.assertEqual(path.suffix, suffix)
                self.assertEqual(path.read_bytes(), raw)

    def test_batch_uses_ordered_unique_links(self):
        urls = ["https://example.test/one", "https://example.test/two"]
        task = {"result_url": urls[0], "data": {"content": {"image_urls": urls}}}
        self.assertEqual(zzai.result_urls(task), urls)

    def test_pending_and_failed_tasks_do_not_download(self):
        client = Mock()
        client.redact.side_effect = str
        args = generator.parse_args(["gpt-image", "--task-id", "task_existing"])
        for state, delivery in (("IN_PROGRESS", "waiting_task"), ("FAILURE", "not_applicable_failed")):
            client.query.return_value = {"status": state, "fail_reason": "上游拒绝" if state == "FAILURE" else None}
            report = generator.run(args, client)
            self.assertEqual(report["session_delivery_status"], delivery)
            self.assertEqual(report["image_paths"], [])
        client.download.assert_not_called()

    def test_missing_invalid_and_mismatched_results_are_not_delivered(self):
        client = Mock()
        client.redact.side_effect = str
        with tempfile.TemporaryDirectory() as directory:
            args = generator.parse_args(["gpt-image", "--task-id", "task_failed", "--output-format", "gif", "--output-dir", directory])
            for url, raw in ((None, b""), ("https://example.test/file", b"<html/>"), ("https://example.test/file", PNG)):
                with self.subTest(raw=raw[:8]):
                    client.query.return_value = {"status": "SUCCESS", "result_url": url}
                    client.download.return_value = raw
                    report = generator.run(args, client)
                    self.assertEqual(report["session_delivery_status"], "no_images")
                    self.assertEqual(report["absolute_image_paths"], [])
                    self.assertTrue(report["download_errors"])
            self.assertFalse(list(Path(directory).iterdir()))

    def test_svg_with_active_content_is_rejected(self):
        for markup in (b"<svg onload='run()'/>", b"<svg><script>run()</script></svg>", b"<!DOCTYPE svg><svg/>"):
            with self.subTest(markup=markup), self.assertRaises(ValueError):
                zzai.detect_format(markup)


class NanoBananaTests(unittest.TestCase):
    def setUp(self):
        self.client = zzai.ZzaiClient("test-secret", 30)
        self.client.api_opener = Mock()

    def submit_payload(self, *args):
        self.client.api_opener.open.return_value = io.BytesIO(b'{"id":"task_nano","status":"queued"}')
        report = generator.run(generator.parse_args([*args, "--no-wait"]), self.client)
        payload = json.loads(self.client.api_opener.open.call_args.args[0].data)
        self.assertEqual(report["model"], payload["model"])
        return payload

    def test_standard_request_uses_top_level_options_and_keeps_fourteen_references(self):
        urls = [f"https://example.test/reference{index}.png" for index in range(14)]
        references = [value for url in urls for value in ("--image", url)]
        payload = self.submit_payload(
            "nano-banana", "--prompt", "  合成海报  ", "--aspect-ratio", "1:8", "--resolution", "8k", *references,
        )
        self.assertEqual(payload, {
            "model": "zhenzhen-image-nb-3", "prompt": "合成海报", "aspect_ratio": "1:8", "resolution": "8K", "images": urls,
        })

    def test_standard_text_to_image_preserves_provider_defaults(self):
        self.assertEqual(self.submit_payload("nano-banana", "--prompt", "咖啡海报"), {
            "model": "zhenzhen-image-nb-3", "prompt": "咖啡海报",
        })

    def test_layer_request_keeps_options_in_metadata_and_allows_no_prompt(self):
        url = "https://example.test/poster.png"
        payload = self.submit_payload(
            "nano-banana-layers", "--image", url, "--layer", "背景", "--layer", "人物", "--layer", "标题",
            "--num-layers", "3", "--resolution", "4k", "--aspect-ratio", "auto", "--seed", "0",
        )
        self.assertEqual(payload, {
            "model": "zhenzhen-image-nb-3-layer-decomposition", "images": [url], "seed": 0,
            "metadata": {"layers": ["背景", "人物", "标题"], "num_layers": 3, "resolution": "4K", "aspect_ratio": "auto"},
        })

    def test_nano_validation_does_not_contact_provider(self):
        url = "https://example.test/poster.png"
        for args in (
            ["nano-banana", "--prompt", "   "],
            ["nano-banana", "--prompt", "很" * 10001],
            ["nano-banana", "--prompt", "封面", "--image", "http://example.test/poster.png"],
            ["nano-banana", "--prompt", "封面", *(["--image", url] * 15)],
            ["nano-banana-layers"],
            ["nano-banana-layers", "--image", url, "--image", url],
            ["nano-banana-layers", "--image", url, "--num-layers", "4", "--layer", "背景", "--layer", "人物", "--layer", "标题"],
        ):
            with self.subTest(skill=args[0], options=args[1::2]), self.assertRaises(ValueError):
                generator.run(generator.parse_args(args), self.client)
        self.client.api_opener.open.assert_not_called()

    def test_nano_queue_is_not_reclassified_as_gpt_execution(self):
        self.client.api_opener.open.return_value = io.BytesIO(b'{"data":{"status":"QUEUED","progress":"10%"}}')
        args = generator.parse_args(["nano-banana", "--task-id", "task_nano"])
        report = generator.run(args, self.client)
        self.assertEqual(report["task_status"], "QUEUED")
        self.assertEqual(self.client.api_opener.open.call_args.args[0].get_method(), "GET")

    def test_standard_delivers_only_one_original_with_actual_suffix(self):
        client = Mock()
        urls = ["https://example.test/first", "https://example.test/second"]
        client.query.return_value = {"status": "SUCCESS", "data": {"content": {"image_urls": urls}}}
        client.download.return_value = b"\xff\xd8\xffjpeg"
        with tempfile.TemporaryDirectory() as directory:
            args = generator.parse_args(["nano-banana", "--task-id", "task_one", "--output-dir", directory])
            report = generator.run(args, client)
            self.assertEqual([Path(path).suffix for path in report["image_paths"]], [".jpg"])
        client.download.assert_called_once_with(urls[0])

    def test_layer_delivery_keeps_all_six_slots_even_when_links_repeat(self):
        client = Mock()
        urls = [f"https://example.test/layer{index}?token=hidden" for index in range(5)]
        urls.append(urls[-1])
        raw_layers = [PNG + bytes([index]) for index in range(6)]
        client.query.return_value = {"status": "SUCCESS", "data": {"content": {"image_urls": urls}}}
        client.download.side_effect = raw_layers
        with tempfile.TemporaryDirectory() as directory:
            args = generator.parse_args(["nano-banana-layers", "--task-id", "task_six", "--output-dir", directory])
            report = generator.run(args, client)
            paths = [Path(path) for path in report["absolute_image_paths"]]
            self.assertEqual([path.read_bytes() for path in paths], raw_layers)
            self.assertEqual([path.name.split("-")[2] for path in paths], [str(index) for index in range(1, 7)])
            self.assertEqual([path.suffix for path in paths], [".png"] * 6)
        self.assertEqual([call.args[0] for call in client.download.call_args_list], urls)
        self.assertNotIn("token=hidden", json.dumps(report))
        self.assertEqual(report["download_errors"], [])

    def test_layer_delivery_fills_from_zindex_and_reports_original_failed_indexes(self):
        background = "https://example.test/background"
        foreground = "https://example.test/foreground"
        invalid = "https://example.test/invalid"
        client = Mock()
        client.redact.side_effect = str
        client.submit.return_value = "task_partial"
        client.wait.return_value = {"status": "SUCCESS", "result_url": foreground, "data": {"content": {
            "image_url": background, "image_urls": [None, None, invalid],
            "layers": [{"zindex": 4, "url": foreground}, {"zindex": 0, "url": background}],
        }}}
        client.download.side_effect = [PNG, GIF, PNG]
        with tempfile.TemporaryDirectory() as directory:
            args = generator.parse_args([
                "nano-banana-layers", "--image", background, "--num-layers", "6", "--output-dir", directory,
            ])
            report = generator.run(args, client)
            self.assertEqual([Path(path).name.split("-")[2] for path in report["image_paths"]], ["1", "5"])
        self.assertEqual([error["index"] for error in report["download_errors"]], [2, 3, 4, 6])
        self.assertIn("实际返回 gif", report["download_errors"][1]["error"])
        self.assertEqual(report["session_delivery_status"], "pending_agent_send")
        client.wait.assert_called_once_with("task_partial", 3)

    def test_oversize_results_stay_on_disk_but_out_of_attachment_paths(self):
        client = Mock()
        client.query.return_value = {"status": "SUCCESS", "result_url": "https://example.test/big"}
        client.download.return_value = PNG + b"kept-original"
        with tempfile.TemporaryDirectory() as directory, patch.object(zzai, "MAX_SESSION_IMAGE_BYTES", len(PNG)):
            args = generator.parse_args(["nano-banana", "--task-id", "task_big", "--output-dir", directory])
            report = generator.run(args, client)
            self.assertEqual(report["session_delivery_status"], "local_only")
            self.assertEqual(report["absolute_image_paths"], [])
            self.assertEqual(report["image_paths"], [])
            self.assertEqual(report["download_errors"], [])
            self.assertEqual(Path(report["local_only_images"][0]["path"]).read_bytes(), client.download.return_value)


if __name__ == "__main__":
    unittest.main()
