import unittest
from unittest.mock import patch

from click.testing import CliRunner

from video_processor import config
from video_processor.cli import main


class DefaultsTests(unittest.TestCase):
    def test_shows_effective_defaults_without_source(self):
        with patch("video_processor.config.BACKEND", "anthropic"):
            result = CliRunner().invoke(main, ["--defaults"])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.output.splitlines(), [
            "Backend = anthropic",
            f"LLM model = {config.MODEL}",
            f"Whisper model = {config.WHISPER_MODEL}",
            f"Whisper device = {config.DEVICE}",
            "Temperature = 0.0",
            f"Token limit = {config.TOKEN_LIMIT}",
        ])

    def test_shows_cli_overrides(self):
        result = CliRunner().invoke(main, [
            "-b", "openai", "--defaults", "-l", "example-model", "-w", "tiny",
            "--temperature", "0.25", "--token-limit", "2048",
        ])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(result.output.splitlines(), [
            "Backend = openai",
            "LLM model = example-model",
            "Whisper model = tiny",
            f"Whisper device = {config.DEVICE}",
            "Temperature = 0.25",
            "Token limit = 2048",
        ])
