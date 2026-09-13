"""Run yt-dlp with observable stages and bounded failure diagnostics."""

from collections import deque
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time


def log_environment(yt_cookies):
    print(f"__ Python: {sys.version.split()[0]} ({sys.executable})", file=sys.stderr)
    print(f"__ Package: {Path(__file__).resolve().parent}", file=sys.stderr)
    print(f"__ Working directory: {Path.cwd()}", file=sys.stderr)
    for executable in ("yt-dlp", "ffmpeg", "ffprobe", "deno", "node"):
        print(f"__ {executable}: {shutil.which(executable) or 'not found in PATH'}", file=sys.stderr)
    print(f"__ Download browser cookies: {yt_cookies or 'disabled'}", file=sys.stderr)
    print("__ Metadata probes do not request browser cookies; yt-dlp config files still apply.", file=sys.stderr)


def failure_message(stage, result):
    lines = (result.stderr or "").splitlines()
    errors = [line.strip() for line in lines if line.startswith("ERROR:")]
    detail = "\n".join(errors or lines[-8:]).strip() or "yt-dlp produced no error details"
    return f"{stage} failed (yt-dlp exit {result.returncode}): {detail}"


def run_yt_dlp(args, *, stage, debug=False, metadata=False):
    """Keep metadata stdout separate; stream download logs and retain an error tail."""
    executable = shutil.which("yt-dlp")
    if executable is None:
        raise RuntimeError("yt-dlp executable not found in PATH; install yt-dlp before using --youtube.")
    # With --verbose, yt-dlp's quiet mode routes progress to stderr while still
    # showing diagnostics. This keeps --get-title/--get-id stdout machine-readable.
    verbosity = ["--verbose", "-q" if metadata else "--no-quiet"] if debug else ["-q", "--no-warnings"]
    cmd = [executable, *verbosity, *args]
    started = time.monotonic()
    if debug:
        print(f"__ Running {stage}: {shlex.join(cmd)}", file=sys.stderr, flush=True)
    try:
        if metadata:
            result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
            if debug:
                if result.stderr:
                    print(result.stderr, end="" if result.stderr.endswith("\n") else "\n", file=sys.stderr)
                print(f"__ {stage} stdout: {result.stdout.strip()!r}", file=sys.stderr)
        else:
            # Merge streams to preserve order without buffering an entire download log.
            tail = deque(maxlen=40)
            with subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", bufsize=1,
            ) as process:
                for line in process.stdout:
                    tail.append(line)
                    if debug:
                        print(line, end="", file=sys.stderr, flush=True)
                result = subprocess.CompletedProcess(cmd, process.wait(), stdout="", stderr="".join(tail))
    except OSError as exc:
        if debug:
            print(f"__ {stage} could not run: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise RuntimeError(f"Cannot run yt-dlp for {stage}: {exc}") from exc
    if debug:
        print(f"__ {stage}: exit={result.returncode}, elapsed={time.monotonic() - started:.2f}s", file=sys.stderr)
    return result


def get_metadata(url, field, debug=False):
    """Best-effort naming probe; a failed probe must not prevent a download."""
    stage = f"video {field} lookup (without browser cookies)"
    try:
        result = run_yt_dlp([f"--get-{field}", url], stage=stage, debug=debug, metadata=True)
    except RuntimeError as exc:
        if debug:
            print(f"__ {stage}: {exc}; using filename fallback", file=sys.stderr)
        return None
    value = result.stdout.strip()
    if debug and (result.returncode or not value):
        action = "using returned metadata" if value else "using filename fallback"
        print(f"__ {stage}: {action}", file=sys.stderr)
    return value or None
