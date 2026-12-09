# Program Flow Summaries

## YouTube Input (`--youtube`)

Common:

1. Start CLI, set a global timestamp used for artifact suffixes, and echo the banner and command line.
2. Resolve LLM backend from CLI or config.

Unique:  

3. If `--download-video` is set, fetch the title and download media with yt-dlp. Prefer MP4 video plus M4A audio (merged by ffmpeg), then combined MP4, then the best other format. MP4 preference takes priority over resolution. Preserve the download-time file mtime and strip embedded creation timestamps from supported MP4-family containers. Video filename uses `slug + _backend_model_timestamp` and the selected extension. Warn when the saved fallback is WebM, even without debug mode.
4. Download captions via `yt-dlp`:
   - Try creator-provided subtitles, then auto-generated if needed.
   - Read the `.srt` file from a temp directory.
   - Save a copy of the SRT to the working directory with the same timestamp suffix as other outputs.
   - Accept a produced SRT even if yt-dlp exits non-zero. If retrieval fails and a video was downloaded with `-d`, transcribe that video with Whisper; otherwise report the subtitle failure.
5. Parse SRT into timestamped lines.

Common:

6. Load the prompt template and submit to the configured LLM backend.
7. With no `-o`, save Markdown to an automatically named file. With `-o FILE`, save to the specified basename plus the timestamp suffix. With `-o=`, print the summary to stdout.
8. Exit non-zero if truncation or other tracked errors occurred.

Cookie and diagnostic behavior:

- Video and caption downloads use Chrome cookies by default. On `Video unavailable` or `Requested format is not available`, retry the failed video download or subtitle retrieval once without cookies. A successful anonymous video retry also disables cookies for subsequent caption retrieval.
- Explicit `--yt-cookies BROWSER` uses that browser without the anonymous retry. Explicit `--yt-cookies ''` disables cookie-file loading and browser-cookie extraction for downloads, including inherited yt-dlp cookie settings.
- Metadata naming probes do not explicitly request browser cookies; yt-dlp configuration files still apply to those probes.
- `-D` logs runtime paths, cookie/retry choices, exact shell-quoted commands, verbose yt-dlp diagnostics, exit codes and timings. Download logs stream to stderr; metadata diagnostics are printed after each probe. Subtitle diagnostics include produced files and temporary-directory cleanup.

## Local Video/Audio Input

Common: 

1. Start CLI, set a global timestamp used for artifact suffixes, and echo the banner and command line.
2. Resolve LLM backend from CLI or config.

Unique:

3. Convert the media to mono 16kHz WAV via `ffmpeg` (temp file).
4. Run Whisper transcription on the WAV.
5. Build SRT content from Whisper segments and always save the SRT to the working directory using `slug + _backend_model_timestamp`.
6. If `--debug` is set, also save the intermediate WAV and emit detailed debug logging.
7. Parse SRT into timestamped lines.

Common:

8. Load the prompt template and submit to the configured LLM backend.
9. With no `-o`, save Markdown to an automatically named file. With `-o FILE`, save to the specified basename plus the timestamp suffix. With `-o=`, print the summary to stdout.
10. Exit non-zero if truncation or other tracked errors occurred.

## Existing Transcript Input

`--transcript` or a local `.srt`/`.txt` extension skips Whisper. SRT input is
parsed into timestamped lines; plain text is passed directly into the prompt
template. Summarization and output handling follow the same rules above.
