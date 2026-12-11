# video-processor

Command-line tool to transcribe and summarize video or audio files using Whisper and Claude Opus  4. Use under Linux/WSL. 

See `readme_rmh.md` for full specifications and design.

## Installation

```bash
# Recommended: use a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install latest release from PyPI (if it were on PyPI which it isn't)
pip install video-processor

# (or, install from this source tree for development / upgrade to latest local changes)
pip install -U .
```

## Releases

This repo uses two different notions of "release":

- Source release (what I do here): commit and push to `origin/main`. No packaging or uploads required.
- PyPI release (not used): build a distribution and upload to PyPI. This requires credentials (e.g., via `twine`).

If you are not publishing to PyPI, you do not need `python -m build` or `twine`.

## Prerequisites

- `yt-dlp` must be installed and on your PATH if you plan to use `--youtube`.
  ```bash
  python -m pip install 'yt-dlp[default]'
  ```

  Note: As of Debian 12, the package version is years out of date. So symlink to the dev venv
  ```bash
  ln -s /mnt/c/q/arc/projects/video-processor/.venv/bin/yt-dlp /home/user/bin/yt-dlp
  ```

  Upgrade `yt-dlp` and its matching JavaScript challenge solver together.
  ```bash
  source .venv/bin/activate
  python -m pip install --upgrade 'yt-dlp[default]'
  ```

- **Browser cookies (Chrome by default)**:
  Video and subtitle downloads use Chrome cookies first. If the default run
  fails with `Video unavailable` or `Requested format is not available`,
  video-processor retries once without cookies.
  After a successful anonymous video download, subtitle retrieval also uses no cookies.
  Explicit `--yt-cookies chrome` or `--yt-cookies firefox` uses that browser without
  an anonymous retry; `--yt-cookies ''` disables cookies from the start.
  For the Chrome setup below, install and sign in **in the same environment where
  `video-processor` runs** (i.e. WSL, not Windows Chrome).

  Install Chrome on Debian/WSL if not present:
  ```bash
  curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | sudo gpg --dearmor -o /usr/share/keyrings/google-chrome.gpg
  echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] http://dl.google.com/linux/chrome/deb/ stable main" | sudo tee /etc/apt/sources.list.d/google-chrome.list
  sudo apt update && sudo apt install -y google-chrome-stable
  ```

  Launch Chrome (WSLg handles the display on Windows 11) and sign in to YouTube:
  ```bash
  google-chrome-stable --window-size=1280,900 &
  ```

  Once signed in, the default command uses Chrome cookies with the fallback above:
  ```bash
  video-processor -y https://youtu.be/VIDEO_ID
  ```

  If you use Firefox instead, override with `--yt-cookies firefox`.

- **JavaScript runtime for yt-dlp** (required for YouTube since yt-dlp ~2026.3):
  yt-dlp needs a JS runtime to solve YouTube's n-challenges. Install **Deno** (the default):
  ```bash
  curl -fsSL https://deno.land/install.sh | sh
  ```
  Then add to `~/.bashrc`:
  ```bash
  export PATH="$HOME/.deno/bin:$PATH"
  ```
  If yt-dlp still fails after installing Deno, clear the solver script cache:
  ```bash
  yt-dlp --rm-cache-dir
  ```


- `ffmpeg` must be installed and on your PATH for Whisper transcription to decode the full audio track.
  ```bash
  # Debian/Ubuntu
  apt install ffmpeg
  ```

## Usage

### First Time 

#### Bootstrapping a default config file

Rather than manually editing both project-local and user configs, the CLI can do it all in one step:

```bash
# Copy the internal template (if needed) into ./config.toml
# then symlink it into ~/.config/video-processor/config.toml
video-processor --init-config
``` 

#### Symlink the CLI into ~/bin

Once the CLI is installed or available on your current PATH, you can install its entrypoint into
`~/bin` with one command (no venv activation required thereafter):

```bash
video-processor --symlink-cli
```

> **Tip:** if you ever need to customize or relocate the link yourself:
>
> ```bash
> mkdir -p ~/.config/video-processor
> ln -sf "$(pwd)/config.toml" ~/.config/video-processor/config.toml
> ```

### Favorite Backends and Models 

```bash
# Download YouTube, transcribe, and summarize locally (auto-saves to title-derived filename)
video-processor -w medium -b ollama -l deepseek-r1:7b  -y https://www.youtube.com/watch?v=BaETCQTnr8k

# Same but use Anthropic for Summarization
video-processor -w medium -b anthropic -l claude-opus-4-20250514     -y https://www.youtube.com/watch?v=BaETCQTnr8k
video-processor -w medium -b anthropic -l claude-sonnet-4-20250514   -y https://www.youtube.com/watch?v=BaETCQTnr8k

# YouTube with automatic Whisper fallback when no subtitles are available:
# -d downloads the video; -D enables debug output; if no SRT is found, Whisper transcribes the video
video-processor -d -D -y https://www.youtube.com/watch?v=BaETCQTnr8k

# Transcribe a local media file:
video-processor my_video.mp4

# Summarize existing transcript 
video-processor  -b openai -l o4-mini input-file.srt                  # current default model
video-processor  -b anthropic -l claude-sonnet-4-6 input-file.srt     # much better (like 2x longer) for 4x cost
video-processor  -b anthropic -l claude-opus-4-6 input-file.srt       # a bit better for 77% more cost 

# See full option list:
video-processor --help

```
### Developing Hints 
```bash
# All in project folder 
cd project_folder 

# Set env
source .venv/bin/activate

# build 
pip install -e .          # Install to be executed from dev area allowing ongoing edits 
pip install -U .          # Install to be used from anywhere by user freezing production version vs edits 

# execute modules directly (alternative to `pip install -e`)
python3 -m video_processor.cli --help
```

**NOTE:** When bumping the version, change only `pyproject.toml` and then rebuild to see the new version id.

Run the YouTube regression checks from the project directory:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

These checks cover debug output, cookie retries, MP4 preference, WebM warnings,
and subtitle fallback. Format-selection checks use local metadata with the real
yt-dlp executable and do not download media or contact YouTube. Those checks are
skipped if yt-dlp is not installed alongside the Python interpreter running them.

### Output behavior

By default, an absolute local input path saves the Markdown summary beside the input.
Relative inputs and YouTube URLs save it in the current directory. Under WSL, you
can pass an absolute Windows input path in single quotes to preserve backslashes.

```bash
# Read a Windows recording under WSL and save the summary beside it
video-processor 'C:\Users\alice\Videos\recording.mkv'
# default (no -o): auto-save to title-derived filename
video-processor -y https://youtu.be/VIDEO_ID
# -o=: print to stdout instead of saving
video-processor -o= -y https://youtu.be/VIDEO_ID
# custom filename
video-processor -o my_summary.md  -y https://youtu.be/VIDEO_ID
```

# Skip transcription — go straight to summarization:
```bash
# .srt and .txt files are auto-detected; Whisper is skipped automatically
video-processor transcript.srt
video-processor notes.txt
# Explicit flag for other extensions or to be unambiguous
video-processor -T my_transcript.log
```
**Output Artifacts**
SRT transcripts are always saved to the working directory with the same timestamp suffix as other outputs.
With `--debug`, the intermediate WAV is also saved for inspection.

For YouTube troubleshooting, `-D` also prints the Python/package location,
working directory, dependency paths and browser-cookie selection. Every yt-dlp
stage logs its exact shell-quoted command, exit code and elapsed time, with
`--verbose` enabled to show yt-dlp's version, loaded configuration, dependencies,
JavaScript runtime and extractor diagnostics. Metadata stdout stays separate
from diagnostic output. Video and subtitle logs stream to stderr; metadata logs
are shown when each lookup finishes. Subtitle failures include the original
yt-dlp error and show which fallback was attempted and which files were produced.

Capture a diagnostic run in Bash (this performs the usual download and processing):
```bash
set -o pipefail
video-processor -D -d -y 'https://www.youtube.com/watch?v=VIDEO_ID' 2>&1 | tee video-processor-debug.log
```

For `Video unavailable` or `Requested format is not available`, first check playback in your browser. To compare modes
without automatic fallback, use `--yt-cookies chrome` versus `--yt-cookies ''`.

| Cookie option | Download behavior |
| --- | --- |
| Omitted | Use Chrome first. Retry once anonymously on either availability error above. |
| `--yt-cookies chrome` (or another browser) | Use the requested browser; no anonymous retry |
| `--yt-cookies ''` | Disable cookies immediately; no cookie retry |

`--yt-cookies` takes a value; it is not a standalone switch to omit cookies.
For video and subtitle downloads, the empty string disables both cookie-file
loading and browser-cookie extraction, including settings inherited from yt-dlp
configuration files.
Authentication can change which YouTube clients yt-dlp uses, so
refreshing cookies does not necessarily resolve a failure with those clients. Metadata naming
lookups currently do not request browser cookies; the debug log identifies these
separately. yt-dlp configuration files still apply to all commands.

To isolate local yt-dlp configuration without downloading media:
```bash
yt-dlp --ignore-config --verbose --simulate -f 'bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b' 'https://www.youtube.com/watch?v=VIDEO_ID'
yt-dlp --ignore-config --verbose --simulate -f 'bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b' --cookies-from-browser chrome 'https://www.youtube.com/watch?v=VIDEO_ID'
```

Full video downloads prefer MP4: select MP4 video with M4A audio and merge with
ffmpeg, or select a combined MP4. If neither is available, download the best other
format. MP4 takes priority even when another container offers higher resolution.
When the saved fallback is WebM, a warning names the file (including without `-D`).
This is a download preference; existing files are not converted or renamed.

MP4 and WebM are containers, not resolution or quality levels. They can contain
the same video stream. The current policy prefers MP4 over resolution if those
preferences conflict; it does not select the highest resolution first and then
use MP4 only as a tie-breaker. MP4 output also does not guarantee H.264 video.

If extraction still fails, follow yt-dlp's [update instructions](https://github.com/yt-dlp/yt-dlp#update)
and [JavaScript runtime setup](https://github.com/yt-dlp/yt-dlp/wiki/EJS).

# One-off backend/host override (does not require editing config.toml):
```bash
# override LLM backend
video-processor --backend anthropic | ollama [OTHER_OPTIONS] SOURCE
# override Ollama host
video-processor --ollama-host 192.168.1.68:11434 [OTHER_OPTIONS] SOURCE

```

### If install fails under PEP   668 environments

Some systems (e.g. Debian/Ubuntu PEP   668) prevent `pip install .` in the current Python interpreter.
In that case, you can run directly from the source tree without installing the package,
but you need to install the dependencies manually:
```bash
# Install dependencies manually when `pip install .` is blocked by PEP   668
pip install openai-whisper srt click requests anthropic python-dotenv tomli 'yt-dlp[default]'
python3 -m video_processor.cli [OPTIONS] SOURCE
```

## Ollama setup

Make sure your Ollama server is running and that you have pulled your desired model:

```bash
ollama pull MODEL
ollama serve --listen 0.0.0.0:11434
```

## WSL2 GPU Setup (for Whisper GPU acceleration)

To let Whisper load models on your Windows GPU under WSL2, install NVIDIA's WSL2 CUDA driver on Windows and a matching CUDA-enabled PyTorch wheel in WSL:

**On Windows (PowerShell as Administrator):**
```powershell
wsl --update
wsl --shutdown
# Install NVIDIA CUDA on WSL driver from https://developer.nvidia.com/cuda/wsl
```

**In WSL (inside your virtualenv):**
```bash
pip install --upgrade \
  torch torchvision torchaudio \
  --index-url https://download.pytorch.org/whl/cu121
python3 - << 'EOF'
import torch
print('CUDA available:', torch.cuda.is_available(), 'CUDA version:', torch.version.cuda)
EOF
```
## WSL Access to Ollama on Windows 

```powershell 
New-NetFirewallRule -DisplayName "Allow Ollama on port 11434" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 11434
Set-NetFirewallRule -DisplayName "Allow Ollama on port 11434" -EdgeTraversalPolicy Allow
```

## Anthropic setup

To use Anthropic Cloud, first install the Anthropic SDK:
```bash
pip install anthropic>=0.3.0
```
Create a `.env` file in your project root with your API key. The CLI
first searches this project tree, then the directory you run from, and
finally falls back to `~/.env` if no project file is found:
```ini
ANTHROPIC_API_KEY=<your_anthropic_api_key_here>
```
You must set `LLM_BACKEND=anthropic` (via CLI flag or project config) to use Anthropic Cloud.

This CLI will automatically fallback to the new Anthropic Messages API for models that no longer support the legacy Completions endpoint.
```bash
video-processor [OPTIONS] SOURCE
```

## Configuration

Run `video-processor --defaults` from your working directory to see the backend,
LLM model, Whisper model and device, temperature, and token limit. It reads the
same configuration and environment as a normal run. Options such as `-b`, `-l`,
and `-w` override the reported values. `--defaults` needs no input file.

You can specify defaults in a user-wide or project-local `config.toml`. Values in the project-local file override the user-wide settings unless you utilized the symlink option. Then, they are identical. 

### User-wide configuration

There is a CLI option to symlink a `config.toml` under your XDG config directory (default `~/.config/video-processor/config.toml`):

```toml
# Default LLM backend: "ollama" or "anthropic"
backend     = "ollama"
# Ollama server host (host[:port], defaults to port 11434)
ollama_host = "192.168.1.68"

# Whisper defaults:
whisper_model = "large-v3"  # or medium or base or small 
device        = "cuda"      # or "cpu"
```

### Project-local configuration

Create `config.toml` in your project root to override the user-wide settings:

```toml
# Per-project overrides (same syntax as above)
backend     = "anthropic"
ollama_host = "localhost:11434"
```

# Known Issues
1. Specifying a new whisper model causes HuggingFace download on first run...ready delay. Afterwards, it loads from a cache.  
