"""
downloader.py

Download YouTube captions as SRT using yt-dlp.
"""
import os
import sys
import tempfile
import shutil
from pathlib import Path
from .yt_dlp_runner import get_metadata, run_yt_dlp, failure_message

def download_srt(url: str, debug: bool = False, backend: str = 'default', model: str = 'default', yt_cookies: str = None) -> str:
    """
    Download English subtitles for a YouTube URL, preferring creator-provided subs and
    falling back to auto-generated. Returns the SRT content as a string.
    """
    # Ensure yt-dlp is available
    if shutil.which("yt-dlp") is None:
        raise RuntimeError(
            "yt-dlp executable not found in PATH; please install yt-dlp "
            "(e.g. `pip install yt-dlp`) before using --youtube."
        )
    # Create temporary output directory (auto-cleaned below)
    output_dir = tempfile.mkdtemp(prefix="vpdl-")
    base_output = os.path.join(output_dir, "%(id)s.%(ext)s")
    
    try:
        video_id = get_metadata(url, "id", debug=debug)
        video_title = get_metadata(url, "title", debug=debug)
        failures = []
        if debug:
            print(f"__ Subtitle temporary directory: {output_dir}", file=sys.stderr)
        for stage, flag in (("creator subtitles", "--write-sub"), ("auto subtitles", "--write-auto-sub")):
            cmd = ["--no-continue"]
            if yt_cookies:
                cmd += ["--cookies-from-browser", yt_cookies]
            else:
                cmd += ["--no-cookies", "--no-cookies-from-browser"]
            cmd += [
                flag, "--skip-download",
                "--sub-lang", "en", "--convert-subs", "srt",
                "-o", base_output, url,
            ]
            result = run_yt_dlp(cmd, stage=stage, debug=debug)
            if result.returncode:
                failures.append(failure_message(stage, result))
                if debug:
                    print(f"__ {failures[-1]}", file=sys.stderr)
            files = sorted(os.listdir(output_dir))
            if debug:
                print(f"__ {stage} output files: {files!r}", file=sys.stderr)
            # A nonzero exit can still leave a usable transcript.
            if any(name.lower().endswith('.srt') for name in files):
                break
            if debug:
                print(f"__ {stage}: no SRT produced" + ("; trying auto-generated subtitles" if flag == "--write-sub" else ""), file=sys.stderr)

        # Read SRT content and report size
        for fname in os.listdir(output_dir):
            if fname.lower().endswith('.srt'):
                path = os.path.join(output_dir, fname)
                size = os.path.getsize(path)
                # human-readable size
                n = float(size)
                for unit in ('B','KiB','MiB','GiB'):
                    if n < 1024.0:
                        hr = f"{n:.2f}{unit}"
                        break
                    n /= 1024.0
                else:
                    hr = f"{n:.2f}TiB"
                print(f".. Received subtitles ({hr})", file=sys.stderr)
                
                # Read SRT content
                with open(path, encoding='utf-8') as f:
                    srt_content = f.read()
                
                # Persist SRT file with proper filename formatting
                # Use same slugification as MD files
                from .cli import slugify_filename_component
                if video_title:
                    slug = slugify_filename_component(video_title)
                elif video_id:
                    slug = slugify_filename_component(video_id)
                else:
                    slug = slugify_filename_component(Path(path).stem)
                # Add timestamp suffix to SRT files using global timestamp
                from .cli import generate_timestamp_suffix
                timestamp_suffix = generate_timestamp_suffix(backend, model)
                srt_path = Path.cwd() / f"{slug}{timestamp_suffix}.srt"
                srt_path.write_text(srt_content, encoding='utf-8')
                if debug:
                    print(f"__ Saved SRT file to {srt_path}", file=sys.stderr)
                else:
                    print(f".. Saved SRT file to {srt_path}", file=sys.stderr)
                
                return srt_content
        details = "\n" + "\n".join(failures) if failures else ""
        raise RuntimeError(
            "yt-dlp did not produce an English SRT. Try downloading (-d) the video "
            "to enable Whisper transcription." + details
        )
    finally:
        if debug:
            print(f"__ Removing subtitle temporary directory: {output_dir}", file=sys.stderr)
        shutil.rmtree(output_dir, ignore_errors=True)
