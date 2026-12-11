"""
cli.py

Command-line interface for video-processor.
"""
import click
import os
import sys
import subprocess
import re
import shutil
import glob
import tempfile
import shlex
from pathlib import Path
from datetime import datetime
import importlib.resources as pkg_resources
from .config import DEVICE, MODEL, TOKEN_LIMIT, WHISPER_MODEL
from .yt_dlp_runner import get_metadata, log_environment, run_yt_dlp, failure_message

try:
    from importlib.metadata import version
    _pkg_version = version("video-processor")
except Exception:
    _pkg_version = "dev"

# Global timestamp for consistent naming across all artifacts
_global_timestamp = None

def get_global_timestamp() -> str:
    """Get the global timestamp for this execution (set once at start)"""
    global _global_timestamp
    if _global_timestamp is None:
        _global_timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return _global_timestamp

def version_banner() -> str:
    return f"Video Processor {_pkg_version} {get_global_timestamp()}"

def is_youtube_availability_error(message: str) -> bool:
    return "Video unavailable" in message or "Requested format is not available" in message

def show_version(ctx, param, value):
    if value and not ctx.resilient_parsing:
        click.echo(version_banner())
        ctx.exit()

def slugify_filename_component(text: str) -> str:
    """
    Slugify text for safe use in filenames.
    Based on filerenamer approach: replace problematic chars with safe alternatives.
    """
    if not text:
        return ""
    
    # Replace common problematic characters with safe alternatives
    replacements = {
        '/': '-',
        '\\': '-',
        ':': '-',
        '*': '-',
        '?': '-',
        '"': '-',
        "'": '-',
        '’': '-',
        '<': '-',
        '>': '-',
        '|': '-',
        ' ': '-',
        '\t': '-',
        '\n': '-',
        '\r': '-',
    }
    
    result = text
    for old_char, new_char in replacements.items():
        result = result.replace(old_char, new_char)
    
    # Remove any remaining non-printable characters
    result = ''.join(char for char in result if char.isprintable())
    
    # Collapse multiple consecutive hyphens into single hyphens
    while '--' in result:
        result = result.replace('--', '-')
    
    # Remove leading/trailing hyphens
    result = result.strip('-')
    
    return result

def generate_timestamp_suffix(backend: str, model: str) -> str:
    """Generate timestamp suffix using global timestamp: _backend_model_yyyymmdd-hhmmss"""
    timestamp = get_global_timestamp()
    # Slugify backend and model names for safe filename use
    safe_backend = slugify_filename_component(backend)
    safe_model = slugify_filename_component(model)
    return f"_{safe_backend}_{safe_model}_{timestamp}"

def translate_local_source(source: str) -> str:
    """Translate absolute Windows paths for a CLI running under WSL."""
    if os.name == "nt":
        return source

    if not (re.match(r"^[A-Za-z]:[/\\]", source) or source.startswith("\\\\")):
        if re.match(r"^[A-Za-z]:[^/\\]", source) and not os.path.exists(source):
            raise click.BadParameter(
                "Use an absolute Windows path in single quotes or a WSL path. "
                "Bash removes unquoted backslashes.",
                param_hint="SOURCE",
            )
        return source

    click.echo(f".. Translating Windows source {source!r} with wslpath")
    try:
        result = subprocess.run(
            ["wslpath", "-u", source.replace("/", "\\")],
            capture_output=True, text=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = (getattr(exc, "stderr", None) or str(exc)).strip()
        raise click.ClickException(f"Could not translate Windows source {source!r} with wslpath. {detail}") from exc

    translated = result.stdout.rstrip("\n")
    if not os.path.isabs(translated):
        raise click.ClickException(f"wslpath did not return an absolute path for Windows source {source!r}.")
    click.echo(f".. Translated Windows source to {translated!r}")
    return translated

def strip_media_creation_time(path: Path, debug: bool = False) -> None:
    """Remux media to remove embedded creation timestamps that Explorer may prefer over file mtime."""
    if path.suffix.lower() not in {".mp4", ".m4a", ".mov"}:
        return
    if shutil.which("ffmpeg") is None:
        if debug:
            click.echo(f"__ Skipping metadata strip for {path.name}: ffmpeg not found", err=True)
        return

    temp_file = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=str(path.parent),
            prefix=f".{path.stem}.",
            suffix=path.suffix,
            delete=False,
        ) as tmp:
            temp_file = Path(tmp.name)

        cmd = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostats",
            "-y", "-i", str(path),
            "-map", "0", "-c", "copy",
            "-map_metadata", "-1",
            "-movflags", "use_metadata_tags",
            str(temp_file),
        ]
        if debug:
            click.echo(f"__ Stripping embedded creation_time from {path.name}", err=True)
        try:
            subprocess.run(
                cmd,
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            msg = (exc.stderr or exc.stdout or "").strip()
            if debug and msg:
                click.echo(msg, err=True)
            raise RuntimeError(
                f"Error stripping embedded creation_time for {path.name}: {msg or exc}"
            ) from exc
        os.replace(temp_file, path)
    finally:
        if temp_file and temp_file.exists():
            temp_file.unlink()

# Custom command class to include version header in help output
class VersionedHelpCommand(click.Command):
    def format_help(self, ctx, formatter):
        formatter.write_text(f"{ctx.info_name} {_pkg_version}")
        formatter.write_text("")
        super().format_help(ctx, formatter)
        # Example invocations
        formatter.write_text("")
        formatter.write_text("Examples:")
        formatter.write_text(
            "  video-processor -w medium -b ollama -l deepseek-r1:7b -d -y https://www.youtube.com/watch?v=VIDEO"
        )
        formatter.write_text(
            "  video-processor -w medium -b anthropic -l claude-opus-4-20250514 -d -y https://www.youtube.com/watch?v=VIDEO"
        )
        formatter.write_text(
            "  video-processor -w medium -b openai -l o4-mini-2025-04-16 -d -y https://www.youtube.com/watch?v=VIDEO"
        )


@click.command(cls=VersionedHelpCommand)
@click.option("--version", "-V", is_flag=True, is_eager=True, expose_value=False,
              callback=show_version, help="Show the version and exit.")
@click.option("--defaults", is_flag=True, help="Show effective model and processing settings and exit.")
@click.argument("source", type=str, required=False)
@click.option(
    "-y", "--youtube", is_flag=True,
    help="Treat SOURCE as a YouTube URL and download captions via yt-dlp."
)
@click.option(
    "-d", "--download-video", is_flag=True,
    help="Also download the full YouTube video via yt-dlp."
)
@click.option(
    "-D", "--debug",
    is_flag=True,
    help="Show runtime paths, exact commands, verbose yt-dlp logs, stage timings and failures."
)
@click.option(
    "-w", "--whisper-model",
    default=WHISPER_MODEL, show_default=True,
    help="Whisper model to use for transcription."
)
@click.option(
    "-l", "--llm-model",
    default=MODEL, show_default=True,
    help="LLM model to use for summarization via Ollama."
)
@click.option(
    "-t", "--temperature",
    default=0.0, show_default=True,
    help="Temperature for LLM chat completion."
)
@click.option(
    "--token-limit",
    default=TOKEN_LIMIT, show_default=True, type=int,
    help="Maximum OUTPUT tokens for LLM response generation."
)
@click.option(
    "-b", "--backend",
    type=click.Choice(['ollama', 'anthropic', 'openai']),
    help="One-off override for LLM backend (ollama, anthropic, or openai)."
)
@click.option(
    "--ollama-host",
    default=None, metavar="HOST[:PORT]",
    help="One-off override for Ollama server host (overrides config file and env)."
)
@click.option(
    "--yt-cookies",
    default="chrome", metavar="BROWSER", show_default=True,
    help="Use Chrome cookies by default and retry once without cookies if the video or requested format is unavailable. An explicit BROWSER disables the retry. Pass an empty string to disable cookies."
)
@click.option(
    "--init-config",
    is_flag=True,
    help="Bootstrap project-local config.toml (copy template if missing) and symlink it into XDG config area, then exit."
)
@click.option(
    "--symlink-cli",
    is_flag=True,
    help="Symlink the installed video-processor entrypoint into $HOME/bin and exit."
)
@click.option(
    "-T", "--transcript",
    is_flag=True,
    help="Treat SOURCE as a pre-existing transcript; skip Whisper. Auto-detected for .srt and .txt files."
)
@click.option(
    "-o", "--output",
    default=None, metavar="FILE",
    help="Write the summary to FILE. With an absolute local SOURCE, the default is beside SOURCE. "
         "Otherwise the default is the current folder. Use -o= to print to stdout."
)
def main(
    youtube: bool,
    download_video: bool,
    whisper_model: str,
    llm_model: str,
    temperature: float,
    token_limit: int,
    backend: str,
    ollama_host: str,
    yt_cookies: str,
    init_config: bool,
    symlink_cli: bool,
    transcript: bool,
    output: str,
    debug: bool,
    source: str = None,
    defaults: bool = False,
):
    """
    Transcribe and summarize a video/audio SOURCE (file path or YouTube URL) in Markdown.
    """
    from .config import BACKEND as CONFIG_BACKEND

    backend_used = backend or CONFIG_BACKEND
    if defaults:
        click.echo(
            f"Backend = {backend_used}\n"
            f"LLM model = {llm_model}\n"
            f"Whisper model = {whisper_model}\n"
            f"Whisper device = {DEVICE}\n"
            f"Temperature = {temperature}\n"
            f"Token limit = {token_limit}"
        )
        return

    click.echo(f"== {version_banner()} ==")
    
    # Log the command line execution
    command_line = shlex.join(sys.argv)
    click.echo(f".. Executing {command_line}")

    # Bootstrap project-local config and symlink into user XDG config area
    if init_config:
        local_cfg = Path.cwd() / 'config.toml'
        if not local_cfg.exists():
            data = pkg_resources.read_text('video_processor', 'config_template.toml')
            local_cfg.write_text(data, encoding='utf-8')
            click.echo(f"Copied template to {local_cfg}")
        else:
            click.echo(f"Local config already exists at {local_cfg}, skipping template copy")

        xdg_dir = Path(os.getenv('XDG_CONFIG_HOME', Path.home() / '.config')) / 'video-processor'
        xdg_file = xdg_dir / 'config.toml'
        xdg_dir.mkdir(parents=True, exist_ok=True)
        if xdg_file.exists() or xdg_file.is_symlink():
            xdg_file.unlink()
        os.symlink(local_cfg, xdg_file)
        click.echo(f"Symlinked {xdg_file} → {local_cfg}")
        return

    # Symlink the CLI entrypoint into ~/bin and exit
    if symlink_cli:
        # Locate the installed script
        script = shutil.which("video-processor")
        if not script:
            raise click.ClickException(
                "Cannot find 'video-processor' executable in PATH; is it installed?"
            )
        dest_dir = Path.home() / 'bin'
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / 'video-processor'
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        os.symlink(script, dest)
        click.echo(f"Symlinked {script} → {dest}")
        return

    # SOURCE argument becomes required for normal operation
    if source is None:
        raise click.UsageError("Missing argument 'SOURCE'.")

    local_source = transcript or not youtube
    if local_source:
        source = translate_local_source(source)

    if backend:
        os.environ['LLM_BACKEND'] = backend

    # Determine if source is a pre-existing transcript (flag or auto-detected extension)
    source_ext = os.path.splitext(source)[1].lower() if source else ""
    is_transcript = transcript or (not youtube and source_ext in (".srt", ".txt"))

    if is_transcript:
        if debug:
            click.echo(f"__ Transcript mode: reading {source} directly (skipping Whisper)", err=True)
        with open(source, "r", encoding="utf-8") as f:
            raw_text = f.read()
        if source_ext == ".srt":
            click.echo(f".. Reading SRT transcript: {source}")
            srt_text = raw_text
        else:
            # Plain text or unknown extension: pass directly to LLM, skipping SRT parsing
            click.echo(f".. Reading plain-text transcript: {source}")
            srt_text = None  # handled below
    elif youtube:
        allow_anonymous_retry = (
            click.get_current_context().get_parameter_source("yt_cookies")
            == click.core.ParameterSource.DEFAULT
        )
        if debug:
            log_environment(yt_cookies)
            click.echo(f"__ Anonymous retry for unavailable video or format: {'enabled' if allow_anonymous_retry else 'disabled (explicit cookie option)'}", err=True)
        if download_video:
            click.echo(f".. Downloading full video for {source}")
            # sanitize title for output basename (slugify like for SRT)
            title = get_metadata(source, "title", debug=debug)
            # Add timestamp suffix to video files
            timestamp_suffix = generate_timestamp_suffix(backend_used, llm_model)
            if title:
                # Use proper filename cleaning function
                slug = slugify_filename_component(title)
                out_template = f"{slug}{timestamp_suffix}.%(ext)s"
            else:
                # Fallback to video ID if title extraction fails
                out_template = f"%(id)s{timestamp_suffix}.%(ext)s"
            cmd_vid = []
            # Prefer MP4 video with M4A audio (or combined MP4), then other formats.
            cmd_vid += [
                "--no-mtime", "--no-continue", "-f",
                "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b",
            ]
            if yt_cookies:
                cmd_vid += ["--cookies-from-browser", yt_cookies]
            else:
                cmd_vid += ["--no-cookies", "--no-cookies-from-browser"]
            cmd_vid += ["-o", out_template, source]
            try:
                result = run_yt_dlp(cmd_vid, stage="video download", debug=debug)
                if (result.returncode and yt_cookies and allow_anonymous_retry
                        and is_youtube_availability_error(result.stderr or "")):
                    click.echo(f".. {failure_message('Video download with browser cookies', result)}", err=True)
                    click.echo(".. Retrying video download once without cookies", err=True)
                    anonymous_cmd = cmd_vid.copy()
                    cookie_index = anonymous_cmd.index("--cookies-from-browser")
                    anonymous_cmd[cookie_index:cookie_index + 2] = ["--no-cookies", "--no-cookies-from-browser"]
                    result = run_yt_dlp(anonymous_cmd, stage="video download (anonymous retry)", debug=debug)
                    if not result.returncode:
                        yt_cookies = ""
                        click.echo(".. Anonymous video download succeeded; using no cookies for subtitles", err=True)
                if result.returncode:
                    raise RuntimeError(failure_message("Video download", result))
                if title:
                    slug = slugify_filename_component(title)
                    base_pattern = f"{slug}{timestamp_suffix}.*"
                else:
                    try:
                        video_id = get_metadata(source, "id", debug=debug)
                        base_pattern = f"{video_id or '*'}{timestamp_suffix}.*"
                    except Exception:
                        base_pattern = f"*{timestamp_suffix}.*"
                downloaded_video_file = None
                for video_file in glob.glob(base_pattern):
                    if os.path.isfile(video_file):
                        strip_media_creation_time(Path(video_file), debug=debug)
                        downloaded_video_file = video_file
                if downloaded_video_file and Path(downloaded_video_file).suffix.lower() == ".webm":
                    click.echo(
                        f"Warning: No suitable MP4 video/audio combination was available; "
                        f"saved WebM instead: {downloaded_video_file}",
                        err=True,
                    )
            except Exception as e:
                raise click.ClickException(f"Error downloading video: {e}")
        click.echo(f".. Seeking subtitles for {source}")
        from .downloader import download_srt
        try:
            try:
                srt_text = download_srt(source, debug=debug, backend=backend_used, model=llm_model, yt_cookies=yt_cookies)
            except RuntimeError as err:
                if not (yt_cookies and allow_anonymous_retry and is_youtube_availability_error(str(err))):
                    raise
                click.echo(f".. Subtitle retrieval with browser cookies failed: {err}", err=True)
                click.echo(".. Retrying subtitle retrieval once without cookies", err=True)
                srt_text = download_srt(source, debug=debug, backend=backend_used, model=llm_model, yt_cookies="")
        except RuntimeError as err:
            if debug:
                click.echo(f"__ Subtitle retrieval failed: {err}", err=True)
            if not download_video or not downloaded_video_file:
                raise click.ClickException(str(err))
            click.echo(f".. Subtitle retrieval unsuccessful; falling back to Whisper transcription", err=True)
            from .converter import transcribe_to_srt
            srt_text = transcribe_to_srt(downloaded_video_file, whisper_model, debug=debug, backend=backend_used, model=llm_model)
    else:
        from .converter import transcribe_to_srt

        srt_text = transcribe_to_srt(source, whisper_model, debug=debug, backend=backend_used, model=llm_model)

    from .srt_parser import srt_to_timestamped_lines
    from .llm_client import load_template, chat

    # CLI override for Ollama host: normalize and override config/env and llm_client
    if ollama_host:
        _raw = ollama_host
        if not _raw.startswith(("http://", "https://")):
            _hp = _raw
            if ":" not in _hp:
                _hp = f"{_hp}:11434"
            _raw = "http://" + _hp
        os.environ["OLLAMA_URL"] = _raw
        from . import llm_client as _lc
        _lc.OLLAMA_URL = _raw
        click.echo(f".. Overriding Ollama URL to {_raw}")

    if is_transcript and source_ext != ".srt":
        # Plain text: use as-is, no SRT parsing
        timestamped = raw_text
    else:
        timestamped = srt_to_timestamped_lines(srt_text)
    template = load_template("transcribe.tpl")
    prompt = template.replace("{{ transcript }}", timestamped)
    # Track if any errors occurred during processing
    has_errors = False
    
    try:
        click.echo(f".. Sending prompt to LLM backend ({backend_used}), model={llm_model}, temp={temperature}, max_tokens={token_limit}")
        md, was_truncated = chat(prompt, model=llm_model, temperature=temperature, debug=debug, max_tokens=token_limit)
        if was_truncated:
            has_errors = True
        click.echo(f".. Received result from LLM (length={len(md)} chars)")
    except Exception as e:
        # Provide a clearer error if the Ollama server returns HTTP errors or is unreachable
        import requests

        if isinstance(e, requests.exceptions.HTTPError):
            resp = e.response
            # Attempt to parse structured Ollama error JSON
            try:
                body = resp.json()
                info = body.get('error', {})
                err_msg = info.get('message', '').strip()
            except Exception:
                body = resp.text
                info = {}
                err_msg = str(body).strip()
            # Debug output for LLM HTTP errors
            if debug:
                click.echo(f"[debug] LLM error response [{resp.status_code}]: {body}", err=True)
            # Detect missing-model error (legacy and new formats)
            if info.get('type') == 'not_found_error' or ('model' in err_msg and 'not found' in err_msg):
                model_name = llm_model
                if backend == 'anthropic':
                    raise click.ClickException(
                        f"Model '{model_name}' not found on Anthropic Cloud."
                        " Please use a valid Anthropic model name, e.g. claude-2, claude-2.1, claude-2-instant, or claude-3."
                    )
                elif backend == 'openai':
                    raise click.ClickException(
                        f"Model '{model_name}' not found on OpenAI."
                        " Please use a valid OpenAI model name, e.g. gpt-4, gpt-4-turbo, gpt-3.5-turbo, o4-mini-2025-04-16."
                    )
                raise click.ClickException(
                    f"Model '{model_name}' not found on Ollama server."
                    f"\nPlease pull it first: `ollama pull {model_name}`"
                )
            msg = f"HTTP {resp.status_code} {resp.reason}: {err_msg}"
        else:
            msg = str(e)
        # Special-case missing Anthropic SDK or API key
        if 'Anthropic SDK is not installed' in msg:
            raise click.ClickException(
                "Anthropic SDK is not installed; please install with:\n"
                "  pip install anthropic>=0.3.0"
            )
        if 'ANTHROPIC_API_KEY is not set' in msg:
            raise click.ClickException(
                "ANTHROPIC_API_KEY is not set; please export your Anthropic API key, e.g.:\n"
                "  export ANTHROPIC_API_KEY=your_api_key_here"
            )
        if 'OPENAI_API_KEY is not set' in msg:
            raise click.ClickException(
                "OPENAI_API_KEY is not set; please export your OpenAI API key, e.g.:\n"
                "  export OPENAI_API_KEY=your_api_key_here"
            )
        raise click.ClickException(
            f"Error during chat completion: {msg}\n"
            "Ensure your LLM backend is configured correctly (check LLM_BACKEND, OLLAMA_URL, ANTHROPIC_API_KEY, OPENAI_API_KEY)."
        )
    # Handle output: -o= prints to stdout; omitting -o auto-saves to file; -o FILE saves to named file
    if output in ("", "="):
        click.echo(md)
    else:
        if output is None:
            # Auto-generate filename from video title
            title = None if local_source else get_metadata(source, "title", debug=debug)
            title = title or os.path.splitext(os.path.basename(source))[0]
            # Use proper filename cleaning function
            slug = slugify_filename_component(title)
            # Add timestamp suffix to MD files
            timestamp_suffix = generate_timestamp_suffix(backend_used, llm_model)
            filename = slug + timestamp_suffix + ".md"
            if local_source and os.path.isabs(source):
                filename = os.path.join(os.path.dirname(source), filename)
        else:
            # Add timestamp suffix to custom output filename
            base_name = os.path.splitext(output)[0]
            ext = os.path.splitext(output)[1] or ".md"
            timestamp_suffix = generate_timestamp_suffix(backend_used, llm_model)
            filename = base_name + timestamp_suffix + ext
        # Write summary to file, warning if overwriting
        existed = os.path.exists(filename)
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(md)
        if existed:
            click.echo(f".. Summarization overwritten to {filename}")
        else:
            click.echo(f".. Summarization written to {filename}")
    
    # Exit with non-zero code if any errors occurred during processing
    if has_errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
