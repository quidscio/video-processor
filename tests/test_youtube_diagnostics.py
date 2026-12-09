import contextlib
import io
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from click import Abort
from click.testing import CliRunner

from video_processor.cli import main
from video_processor.downloader import download_srt
from video_processor.yt_dlp_runner import get_metadata, run_yt_dlp


class YoutubeDiagnosticsTests(unittest.TestCase):
    def test_webm_download_warns_without_debug_but_mp4_does_not(self):
        for extension in ("webm", "mp4"):
            def download(args, **kwargs):
                template = args[args.index("-o") + 1]
                Path(template.replace("%(ext)s", extension)).touch()
                return subprocess.CompletedProcess([], 0, "", "")

            with self.subTest(extension=extension), CliRunner().isolated_filesystem(), \
                 patch("video_processor.cli.get_metadata", return_value="Title"), \
                 patch("video_processor.cli.run_yt_dlp", side_effect=download), \
                 patch("video_processor.cli.strip_media_creation_time"), \
                 patch("video_processor.downloader.download_srt", side_effect=Abort()):
                result = CliRunner().invoke(main, ["-d", "-y", "https://example.com"])
                if extension == "webm":
                    self.assertIn("Warning: No suitable MP4 video/audio combination was available", result.output)
                    self.assertIn("saved WebM instead: Title", result.output)
                else:
                    self.assertNotIn("Warning:", result.output)

    def test_default_video_retries_anonymously_and_reuses_working_mode(self):
        success = subprocess.CompletedProcess([], 0, "", "")
        for error in ("Video unavailable", "Requested format is not available. Use --list-formats for a list of available formats"):
            unavailable = subprocess.CompletedProcess([], 1, "", f"ERROR: [youtube] id: {error}")
            with self.subTest(error=error), \
                 patch("video_processor.cli.get_metadata", return_value="Title"), \
                 patch("video_processor.cli.run_yt_dlp", side_effect=[unavailable, success]) as run, \
                 patch("video_processor.cli.glob.glob", return_value=[]), \
                 patch("video_processor.downloader.download_srt", side_effect=RuntimeError("test stop")) as subtitles:
                result = CliRunner().invoke(main, ["-d", "-y", "https://example.com"])
                self.assertIn("--cookies-from-browser", run.call_args_list[0].args[0])
                retry_args = run.call_args_list[1].args[0]
                self.assertNotIn("--cookies-from-browser", retry_args)
                self.assertIn("--no-cookies", retry_args)
                self.assertIn("--no-cookies-from-browser", retry_args)
                self.assertEqual(subtitles.call_args.kwargs["yt_cookies"], "")
                self.assertIn("Retrying video download once without cookies", result.output)
                self.assertIn("Anonymous video download succeeded", result.output)

    def test_video_retry_is_limited_to_default_cookies_and_availability_errors(self):
        cases = (
            ([], "Video unavailable", 2),
            ([], "Requested format is not available", 2),
            ([], "HTTP Error 429", 1),
            (["--yt-cookies", "chrome"], "Video unavailable", 1),
            (["--yt-cookies", ""], "Video unavailable", 1),
            (["--yt-cookies", "chrome"], "Requested format is not available", 1),
            (["--yt-cookies", ""], "Requested format is not available", 1),
        )
        for options, error, count in cases:
            with self.subTest(options=options, error=error), \
                 patch("video_processor.cli.get_metadata", return_value="Title"), \
                 patch("video_processor.cli.run_yt_dlp", return_value=subprocess.CompletedProcess([], 1, "", "ERROR: " + error)) as run:
                result = CliRunner().invoke(main, ["-d", *options, "-y", "https://example.com"])
                self.assertEqual(result.exit_code, 1)
                self.assertEqual(run.call_count, count)
                self.assertIn(error, result.output)

    def test_successful_cookie_video_does_not_retry(self):
        with patch("video_processor.cli.get_metadata", return_value="Title"), \
             patch("video_processor.cli.run_yt_dlp", return_value=subprocess.CompletedProcess([], 0, "", "")) as run, \
             patch("video_processor.cli.glob.glob", return_value=[]), \
             patch("video_processor.downloader.download_srt", side_effect=RuntimeError("test stop")) as subtitles:
            CliRunner().invoke(main, ["-d", "-y", "https://example.com"])
        self.assertEqual(run.call_count, 1)
        self.assertEqual(subtitles.call_args.kwargs["yt_cookies"], "chrome")

    def test_subtitle_retry_is_limited_to_default_cookie_availability_errors(self):
        cases = (
            ([], "Video unavailable", ["chrome", ""]),
            ([], "Requested format is not available", ["chrome", ""]),
            ([], "No English subtitles", ["chrome"]),
            (["--yt-cookies", "chrome"], "Video unavailable", ["chrome"]),
            (["--yt-cookies", ""], "Video unavailable", [""]),
            (["--yt-cookies", "chrome"], "Requested format is not available", ["chrome"]),
            (["--yt-cookies", ""], "Requested format is not available", [""]),
        )
        for options, error, modes in cases:
            with self.subTest(options=options, error=error), \
                 patch("video_processor.downloader.download_srt", side_effect=RuntimeError(error)) as subtitles:
                result = CliRunner().invoke(main, [*options, "-y", "https://example.com"])
                self.assertEqual(result.exit_code, 1)
                self.assertEqual([call.kwargs["yt_cookies"] for call in subtitles.call_args_list], modes)

    def test_browser_cookies_default_to_chrome_with_explicit_overrides(self):
        cases = (([], "chrome"), (["--yt-cookies", ""], ""), (["--yt-cookies", "chrome"], "chrome"))
        failed = subprocess.CompletedProcess([], 1, "", "ERROR: test stop")
        for options, expected in cases:
            for download_video in (False, True):
                with self.subTest(options=options, download_video=download_video), \
                     patch("video_processor.cli.get_metadata", return_value="Title"), \
                     patch("video_processor.cli.run_yt_dlp", return_value=failed) as run, \
                     patch("video_processor.downloader.download_srt", side_effect=RuntimeError("test stop")) as subtitles:
                    result = CliRunner().invoke(main, [
                        *(["-d"] if download_video else []), *options, "-y", "https://example.com",
                    ])
                    self.assertEqual(result.exit_code, 1)
                    if download_video:
                        args = run.call_args.args[0]
                        if expected:
                            self.assertEqual(args[args.index("--cookies-from-browser") + 1], expected)
                        else:
                            self.assertNotIn("--cookies-from-browser", args)
                    else:
                        self.assertEqual(subtitles.call_args.kwargs["yt_cookies"], expected)

    def test_cli_format_handles_separate_and_combined_streams_offline(self):
        executable = Path(sys.executable).parent / "yt-dlp"
        if not executable.exists():
            self.skipTest("yt-dlp not installed alongside Python")
        # Capture the application's actual selector, stopping before any download.
        failed = subprocess.CompletedProcess([], 1, "", "ERROR: test stop")
        with patch("video_processor.cli.get_metadata", return_value="Title"), \
             patch("video_processor.cli.run_yt_dlp", return_value=failed) as run:
            CliRunner().invoke(main, ["-d", "--yt-cookies", "", "-y", "https://example.com"])
        args = run.call_args.args[0]
        selector = args[args.index("-f") + 1]
        self.assertNotIn("--cookies-from-browser", args)
        separate = [
            {"format_id": "audio", "url": "https://example.com/audio.m4a", "ext": "m4a", "vcodec": "none", "acodec": "aac"},
            {"format_id": "video", "url": "https://example.com/video.mp4", "ext": "mp4", "vcodec": "h264", "acodec": "none", "height": 1080},
        ]
        combined = [{"format_id": "combined", "url": "https://example.com/combined.mp4", "ext": "mp4", "vcodec": "h264", "acodec": "aac"}]
        webm = [
            {"format_id": "webm_audio", "url": "https://example.com/audio.webm", "ext": "webm", "vcodec": "none", "acodec": "opus"},
            {"format_id": "webm_video", "url": "https://example.com/video.webm", "ext": "webm", "vcodec": "vp9", "acodec": "none", "height": 2160},
        ]
        combined_webm = [{"format_id": "webm_combined", "url": "https://example.com/combined.webm", "ext": "webm", "vcodec": "vp9", "acodec": "opus"}]
        cases = (
            (separate, "video+audio|mp4"),
            (combined, "combined|mp4"),
            (separate + webm, "video+audio|mp4"),
            (combined + webm, "combined|mp4"),
            (webm, "webm_video+webm_audio|webm"),
            (combined_webm, "webm_combined|webm"),
        )
        with tempfile.TemporaryDirectory() as directory:
            info_path = Path(directory) / "video.info.json"
            for formats, expected in cases:
                with self.subTest(expected=expected):
                    info_path.write_text(json.dumps({
                        "id": "test", "title": "Test", "extractor": "generic",
                        "webpage_url": "https://example.com/video", "formats": formats,
                    }), encoding="utf-8")
                    with patch("video_processor.yt_dlp_runner.shutil.which", return_value=str(executable)):
                        result = run_yt_dlp([
                            "--ignore-config", "--load-info-json", str(info_path),
                            "--simulate", "--print", "%(format_id)s|%(ext)s", "-f", selector,
                        ], stage="offline format selection", metadata=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), expected)

    def test_real_yt_dlp_metadata_stdout_stays_clean_offline(self):
        executable = Path(sys.executable).parent / "yt-dlp"
        if not executable.exists():
            self.skipTest("yt-dlp not installed alongside Python")
        with tempfile.TemporaryDirectory() as directory:
            info_path = Path(directory) / "video.info.json"
            info_path.write_text(json.dumps({
                "id": "test", "title": "Title & punctuation", "extractor": "generic",
                "webpage_url": "https://example.com/video",
                "formats": [{"url": "https://example.com/video.mp4", "format_id": "test", "ext": "mp4"}],
            }), encoding="utf-8")
            with patch("video_processor.yt_dlp_runner.shutil.which", return_value=str(executable)), \
                 contextlib.redirect_stderr(io.StringIO()):
                result = run_yt_dlp([
                    "--ignore-config", "--load-info-json", str(info_path), "--get-title",
                ], stage="offline metadata", debug=True, metadata=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "Title & punctuation")
        self.assertIn("[debug]", result.stderr)

    def test_download_streams_both_outputs_and_retains_failure(self):
        real_popen = subprocess.Popen
        commands = []

        def launch(cmd, **kwargs):
            commands.append(cmd)
            return real_popen([
                sys.executable, "-c",
                "import sys; print('progress', flush=True); "
                "print('ERROR: Video unavailable', file=sys.stderr); sys.exit(1)",
            ], **kwargs)

        output = io.StringIO()
        with patch("video_processor.yt_dlp_runner.shutil.which", return_value="/tools/yt-dlp"), \
             patch("video_processor.yt_dlp_runner.subprocess.Popen", side_effect=launch), \
             contextlib.redirect_stderr(output):
            result = run_yt_dlp(["-o", "Title & name.%(ext)s", "https://example.com/?v=id&x=1"], stage="video download", debug=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("ERROR: Video unavailable", result.stderr)
        self.assertIn("progress", output.getvalue())
        self.assertIn("exit=1, elapsed=", output.getvalue())
        logged_command = output.getvalue().splitlines()[0].split(": ", 1)[1]
        self.assertEqual(shlex.split(logged_command), commands[0])
        self.assertIn("--verbose", commands[0])
        self.assertNotIn("--no-warnings", commands[0])

    def test_metadata_diagnostics_do_not_pollute_title(self):
        result = subprocess.CompletedProcess([], 0, "The title\n", "[debug] runtime details\n")
        output = io.StringIO()
        with patch("video_processor.yt_dlp_runner.shutil.which", return_value="/tools/yt-dlp"), \
             patch("video_processor.yt_dlp_runner.subprocess.run", return_value=result) as run, \
             contextlib.redirect_stderr(output):
            title = get_metadata("https://example.com", "title", debug=True)
        self.assertEqual(title, "The title")
        self.assertIn("runtime details", output.getvalue())
        self.assertIn("without browser cookies", output.getvalue())
        self.assertIn("-q", run.call_args.args[0])
        self.assertIn("--verbose", run.call_args.args[0])

    def test_quiet_metadata_failure_keeps_fallback_and_silence(self):
        result = subprocess.CompletedProcess([], 1, "", "ERROR: Video unavailable\n")
        output = io.StringIO()
        with patch("video_processor.yt_dlp_runner.shutil.which", return_value="/tools/yt-dlp"), \
             patch("video_processor.yt_dlp_runner.subprocess.run", return_value=result) as run, \
             contextlib.redirect_stderr(output):
            self.assertIsNone(get_metadata("https://example.com", "title"))
        self.assertEqual(output.getvalue(), "")
        self.assertIn("-q", run.call_args.args[0])
        self.assertNotIn("--verbose", run.call_args.args[0])

    def test_subtitle_failure_explains_both_attempts_and_cleans_up(self):
        result = subprocess.CompletedProcess([], 1, "", "ERROR: Video unavailable\n")
        with tempfile.TemporaryDirectory() as parent:
            output_dir = Path(parent) / "captions"
            output_dir.mkdir()
            with patch("video_processor.downloader.shutil.which", return_value="yt-dlp"), \
                 patch("video_processor.downloader.tempfile.mkdtemp", return_value=str(output_dir)), \
                 patch("video_processor.downloader.get_metadata", return_value=None), \
                 patch("video_processor.downloader.run_yt_dlp", return_value=result) as run:
                with self.assertRaises(RuntimeError) as error:
                    download_srt("https://example.com", yt_cookies="chrome")
            self.assertFalse(output_dir.exists())
        self.assertIn("creator subtitles failed (yt-dlp exit 1)", str(error.exception))
        self.assertIn("auto subtitles failed (yt-dlp exit 1)", str(error.exception))
        self.assertIn("Video unavailable", str(error.exception))
        self.assertEqual(run.call_count, 2)

    def test_auto_subtitles_with_nonzero_exit_are_still_used(self):
        stages = []

        def extract(args, **kwargs):
            stages.append(kwargs["stage"])
            if "--write-auto-sub" in args:
                target = Path(args[args.index("-o") + 1]).parent / "id.en.srt"
                target.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n", encoding="utf-8")
            return subprocess.CompletedProcess([], 1, "", "ERROR: partial failure\n")

        with CliRunner().isolated_filesystem(), \
             patch("video_processor.downloader.shutil.which", return_value="yt-dlp"), \
             patch("video_processor.downloader.get_metadata", return_value="Title"), \
             patch("video_processor.downloader.run_yt_dlp", side_effect=extract), \
             contextlib.redirect_stderr(io.StringIO()):
            transcript = download_srt("https://example.com", debug=True)
            self.assertIn("Hello", transcript)
            self.assertEqual(len(list(Path.cwd().glob("*.srt"))), 1)
        self.assertEqual(stages, ["creator subtitles", "auto subtitles"])

    def test_cli_video_failure_includes_original_error_before_caption_stage(self):
        failed = subprocess.CompletedProcess([], 1, "", "ERROR: [youtube] id: Video unavailable\n")
        with patch("video_processor.cli.get_metadata", return_value="Title"), \
             patch("video_processor.cli.run_yt_dlp", return_value=failed):
            result = CliRunner().invoke(main, ["-d", "-y", "https://example.com"])
        self.assertEqual(result.exit_code, 1)
        self.assertIn("Video download failed (yt-dlp exit 1)", result.output)
        self.assertIn("Video unavailable", result.output)
        self.assertNotIn("Seeking subtitles", result.output)

    def test_missing_executable_has_actionable_error(self):
        with patch("video_processor.yt_dlp_runner.shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "not found in PATH"):
                run_yt_dlp([], stage="video download")


if __name__ == "__main__":
    unittest.main()
