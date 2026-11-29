import base64
import importlib.util
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("suishen_app", ROOT / "app.py")
APP = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(APP)


class ConfigTests(unittest.TestCase):
    def test_deep_merge_keeps_defaults(self):
        result = APP.deep_merge(
            {"provider": {"model": "a", "maxTokens": 10}, "assistant": {"autoListen": True}},
            {"provider": {"model": "b"}},
        )
        self.assertEqual(result["provider"]["model"], "b")
        self.assertEqual(result["provider"]["maxTokens"], 10)
        self.assertTrue(result["assistant"]["autoListen"])

    def test_public_settings_does_not_expose_key(self):
        settings = APP.public_settings(
            APP.deep_merge(
                APP.DEFAULT_CONFIG,
                {"provider": {"apiKey": "secret-value"}},
            )
        )
        self.assertTrue(settings["apiKeyConfigured"])
        self.assertNotIn("secret-value", str(settings))

    def test_public_settings_does_not_expose_extra_header_values(self):
        settings = APP.public_settings(
            APP.deep_merge(
                APP.DEFAULT_CONFIG,
                {"provider": {"extraHeaders": {"x-private-session": "secret-header"}}},
            )
        )
        self.assertIn("x-private-session", settings["extraHeaderKeys"])
        self.assertNotIn("secret-header", str(settings))

    def test_missing_local_model_falls_back_to_downloadable_small_model(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(APP, "BASE_DIR", root), patch.object(
                APP, "whisper_runtime_dir", return_value=root / "runtime"
            ), patch.object(APP, "faster_whisper_installed", return_value=True):
                self.assertEqual(APP.find_faster_whisper_model(APP.DEFAULT_CONFIG), "small")

    def test_opencode_session_header_is_generated_from_api_key(self):
        headers = APP.build_provider_headers(
            "test-api-key",
            "https://opencode.ai/inference/go/openai/v1",
            {},
        )
        self.assertEqual(headers["Authorization"], "Bearer test-api-key")
        uuid.UUID(headers["x-opencode-session"])

    def test_empty_extra_headers_do_not_clear_saved_headers(self):
        cfg = APP.deep_merge(
            APP.DEFAULT_CONFIG,
            {"provider": {"extraHeaders": {"x-custom": "value"}}},
        )
        with patch.object(APP, "get_config", return_value=cfg), patch.object(
            APP, "save_config", side_effect=lambda value: value
        ):
            settings = APP.update_settings({"extraHeaders": {}})
        self.assertIn("x-custom", settings["extraHeaderKeys"])


class ToolTests(unittest.TestCase):
    def test_render_template(self):
        value = {
            "url": "https://example.test/{city}",
            "query": {"q": "{query}"},
            "nested": ["{city}", "{missing}"],
        }
        rendered = APP.render_template(value, {"city": "上海", "query": "天气"})
        self.assertEqual(rendered["url"], "https://example.test/上海")
        self.assertEqual(rendered["query"]["q"], "天气")
        self.assertEqual(rendered["nested"], ["上海", ""])

    def test_tool_specs_skip_disabled(self):
        specs, tools = APP.tool_specs(
            {
                "apiTools": [
                    {"name": "a", "description": "A"},
                    {"name": "b", "description": "B", "enabled": False},
                ]
            }
        )
        self.assertEqual([item["function"]["name"] for item in specs], ["a"])
        self.assertIn("a", tools)
        self.assertNotIn("b", tools)

    def test_tool_result_is_sent_back_to_model(self):
        cfg = APP.deep_merge(
            APP.DEFAULT_CONFIG,
            {
                "provider": {"apiKey": "test-key"},
                "apiTools": [
                    {
                        "name": "get_weather",
                        "description": "查询天气",
                        "parameters": {
                            "type": "object",
                            "properties": {"city": {"type": "string"}},
                        },
                        "request": {"url": "https://example.test/weather"},
                    }
                ],
            },
        )
        tool_call_response = {
            "choices": [
                {
                    "message": {
                        "content": "",
                        "tool_calls": [
                            {
                                "id": "call-1",
                                "type": "function",
                                "function": {
                                    "name": "get_weather",
                                    "arguments": json.dumps({"city": "上海"}),
                                },
                            }
                        ],
                    }
                }
            ]
        }
        final_response = {
            "choices": [{"message": {"content": "上海现在多云。"}}]
        }
        with patch.object(
            APP,
            "http_json",
            side_effect=[tool_call_response, final_response],
        ) as mock_http, patch.object(
            APP,
            "execute_api_tool",
            return_value='{"ok": true, "weather": "cloudy"}',
        ) as mock_tool:
            message, events = APP.call_chat_model(
                cfg,
                "test-model",
                [{"role": "user", "content": "上海天气怎么样？"}],
            )

        self.assertEqual(message["content"], "上海现在多云。")
        self.assertEqual(events[0]["name"], "get_weather")
        self.assertTrue(events[0]["ok"])
        self.assertEqual(mock_http.call_count, 2)
        mock_tool.assert_called_once()


class ImageTests(unittest.TestCase):
    def test_small_png_data_url(self):
        raw = base64.b64encode(
            bytes.fromhex(
                "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                "0000000d49444154789c6360f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
            )
        ).decode("ascii")
        result = APP.validate_image_data_url(f"data:image/png;base64,{raw}", 1024)
        self.assertTrue(result.startswith("data:image/png;base64,"))

    def test_plain_url_is_rejected(self):
        with self.assertRaises(APP.ApiError):
            APP.validate_image_data_url("https://example.test/image.png", 1024)


class RecognitionTests(unittest.TestCase):
    def test_faster_whisper_result_handles_string_model_path(self):
        class Segment:
            text = "你好"
            avg_logprob = -0.1

        class Info:
            language = "zh"

        class Model:
            def transcribe(self, path, **kwargs):
                return iter([Segment()]), Info()

        cfg = APP.deep_merge(
            APP.DEFAULT_CONFIG,
            {"speech": {"fasterWhisperModel": "faster-whisper-small"}},
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "input.wav"
            prepared = root / "prepared.wav"
            input_path.write_bytes(b"input")
            prepared.write_bytes(b"prepared")
            with patch.object(
                APP,
                "find_faster_whisper_model",
                return_value=str(root / "faster-whisper-small"),
            ), patch.object(
                APP, "_get_faster_whisper_model", return_value=Model()
            ), patch.object(
                APP, "_prepare_whisper_wav", return_value=(prepared, False)
            ):
                result = APP._recognize_faster_whisper(input_path, cfg)

        self.assertEqual(result["text"], "你好")
        self.assertEqual(result["model"], "faster-whisper-small")


class TextTests(unittest.TestCase):
    def test_tts_cleanup(self):
        cleaned = APP.safe_tts_text("## 标题\n**重点** [链接](https://example.test)\n```code```")
        self.assertNotIn("**", cleaned)
        self.assertNotIn("```", cleaned)
        self.assertIn("链接", cleaned)

    def test_path_within(self):
        self.assertTrue(APP.path_within(ROOT / "web" / "app.js", ROOT / "web"))
        self.assertFalse(APP.path_within(ROOT / "web2" / "app.js", ROOT / "web"))

    def test_clean_whisper_text_removes_timestamps(self):
        raw = "[00:00:00.000 --> 00:00:03.000] hello\n[00:00:03.000 --> 00:00:06.000] world"
        self.assertEqual(APP._clean_whisper_text(raw), "hello\nworld")

    def test_technical_speech_corrections_stay_conservative(self):
        raw = "请用 A P I 和 node js 调一下 B U N，再检查 Git Hub。"
        cleaned = APP._apply_asr_corrections(raw, APP.DEFAULT_CONFIG)
        self.assertIn("API", cleaned)
        self.assertIn("Node.js", cleaned)
        self.assertIn("Bun", cleaned)
        self.assertIn("GitHub", cleaned)
        self.assertIn("请用", cleaned)

    def test_custom_speech_replacements(self):
        cfg = APP.deep_merge(
            APP.DEFAULT_CONFIG,
            {"speech": {"asrReplacements": {"随身接口": "随身 API"}}},
        )
        self.assertEqual(
            APP._apply_asr_corrections("打开随身接口", cfg),
            "打开随身 API",
        )

    def test_product_name_correction_does_not_rewrite_plain_chinese(self):
        cfg = APP.DEFAULT_CONFIG
        self.assertEqual(
            APP._apply_asr_corrections("打开随身被按语音", cfg),
            "打开随身 AI 语音",
        )
        self.assertEqual(
            APP._apply_asr_corrections("随身被捱最终版测试", cfg),
            "随身 AI 最终版测试",
        )
        self.assertEqual(
            APP._apply_asr_corrections("这个按钮被按下了", cfg),
            "这个按钮被按下了",
        )

    def test_asr_hotwords_are_deduplicated(self):
        cfg = APP.deep_merge(
            APP.DEFAULT_CONFIG,
            {"speech": {"asrHotwords": ["Bun", "bun", "API", "", "Node.js"]}},
        )
        self.assertEqual(APP._asr_hotwords_text(cfg), "Bun, API, Node.js")

    def test_public_settings_reports_asr_mode(self):
        settings = APP.public_settings(APP.DEFAULT_CONFIG)
        self.assertEqual(settings["asrEngine"], "auto")
        self.assertIn(settings["asrActive"], {"whisper", "sapi", "unavailable"})

    def test_header_only_wav_is_not_reusable(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "empty.wav"
            path.write_bytes(b"RIFF" + b"\0" * 42)
            self.assertFalse(APP.wav_is_usable(path))


if __name__ == "__main__":
    unittest.main()
