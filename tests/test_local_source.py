from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from click.testing import CliRunner

from video_processor.cli import main


class LocalSourceTests(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(self.runner.isolated_filesystem())
        self.source = Path("recordings", "sample transcript.txt")
        self.source.parent.mkdir()
        self.source.write_text("Example transcript", encoding="utf-8")
        stack.enter_context(patch("video_processor.llm_client.chat", return_value=("# Summary", False)))

    def test_absolute_local_source_saves_beside_input(self):
        result = self.runner.invoke(main, [str(self.source.absolute())])

        self.assertEqual(result.exit_code, 0, result.output)
        summary, = self.source.parent.glob("sample-transcript_*.md")
        self.assertEqual(summary.read_text(encoding="utf-8"), "# Summary")
        self.assertEqual(list(Path.cwd().glob("*.md")), [])

    def test_relative_local_source_saves_in_current_directory(self):
        result = self.runner.invoke(main, [str(self.source)])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(len(list(Path.cwd().glob("sample-transcript_*.md"))), 1)
        self.assertEqual(list(self.source.parent.glob("*.md")), [])

    def test_explicit_destination_overrides_absolute_source_directory(self):
        result = self.runner.invoke(main, ["-o", "custom.md", str(self.source.absolute())])

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(len(list(Path.cwd().glob("custom_*.md"))), 1)
        self.assertEqual(list(self.source.parent.glob("*.md")), [])

    def test_windows_path_is_translated_before_reading_and_selecting_destination(self):
        windows_source = r"C:\recordings\sample transcript.txt"
        translated = str(self.source.absolute())
        for source in (windows_source, windows_source.replace("\\", "/")):
            with self.subTest(source=source), patch("video_processor.cli.os", wraps=os) as source_os, \
                 patch("video_processor.cli.subprocess.run") as run:
                source_os.name = "posix"
                run.return_value = subprocess.CompletedProcess([], 0, f"{translated}\n", "")

                result = self.runner.invoke(main, [source])

                self.assertEqual(result.exit_code, 0, result.output)
                lines = result.output.splitlines()
                self.assertIn(f".. Translating Windows source {source!r} with wslpath", lines)
                self.assertIn(f".. Translated Windows source to {translated!r}", lines)
                run.assert_called_once_with(
                    ["wslpath", "-u", windows_source], capture_output=True, text=True, check=True,
                )
                summary, = self.source.parent.glob("sample-transcript_*.md")
                self.assertEqual(summary.read_text(encoding="utf-8"), "# Summary")
                summary.unlink()

    def test_shell_stripped_path_explains_quoting(self):
        with patch("video_processor.cli.os", wraps=os) as source_os:
            source_os.name = "posix"
            result = self.runner.invoke(main, ["C:recordingssample.txt"])

        self.assertEqual(result.exit_code, 2)
        self.assertIn("Bash removes unquoted backslashes", result.output)
