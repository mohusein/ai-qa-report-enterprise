# Audio Chunker

A standalone extraction of `ingestion/Audio_Chunker.py` from AI QA Report,
based on revision `32bfc84` of `origin/main`.
Copy this entire folder into another project, or install it as a Python package.
It has no QA application imports, database connection, AI provider, or Python
runtime dependencies. FFmpeg is an external requirement.

## Install

Requires Python 3.10+ and FFmpeg. Put `ffmpeg` on your PATH, set `FFMPEG_BINARY`
to its executable path, or pass `ffmpeg_path` explicitly. FFprobe is not required.
Supported input formats depend on your FFmpeg build.

From this folder:

```sh
python -m pip install .
```

Alternatively, install a supplied wheel with `python -m pip install path/to/file.whl`.
The distribution is named `qa-audio-chunker`; the Python import is `audio_chunker`.

## Python interface

```python
from audio_chunker import AudioChunker

chunker = AudioChunker(chunk_minutes=5)
chunks = chunker.chunk_file("recording.mp3", "chunks")
for path in chunks:
    print(path)
```

`chunk_file(audio_path, output_dir)` returns an ordered `list[pathlib.Path]` of
absolute paths. Every invocation makes its own `audio-chunks-*` subdirectory
inside `output_dir`, so retries and concurrent runs do not overwrite each other.
The input file stays unchanged. Successful outputs remain until you remove them.
For temporary processing, give it a temporary parent directory:

```python
from tempfile import TemporaryDirectory
from audio_chunker import AudioChunker

with TemporaryDirectory() as output_dir:
    for path in AudioChunker().chunk_file("recording.mp3", output_dir):
        process_audio(path)  # Replace with your own processing function.
```

Constructor: `AudioChunker(chunk_minutes=5, ffmpeg_path=None)`.
`Audio_Chunker` remains an alias for migrating callers using the original name.
Executable selection is explicit argument, then `FFMPEG_BINARY`, then PATH.
The extraction removes the original application's bundled-FFmpeg folder search;
use an explicit path if FFmpeg is stored alongside your project.

## Command line

```sh
audio-chunker recording.mp3 chunks --chunk-minutes 5
python -m audio_chunker recording.mp3 chunks --chunk-minutes 5
```

Both print a JSON array of chunk paths to stdout, ordered for playback. Errors
go to stderr and return exit code 1; invalid CLI arguments return exit code 2.
Use `--ffmpeg "path/to/ffmpeg"` to select a particular executable.

## Processing contract

```mermaid
flowchart LR
    A[Audio file + target minutes] --> B[FFmpeg: first audio stream]
    B --> C[Isolated output folder]
    C --> D[Ordered stereo PCM WAV chunks]
```

- Output: WAV, signed 16-bit PCM, 16,000 Hz, two channels, timestamps reset.
- Selects only the first audio stream; video and subtitle streams are discarded.
- Mono is converted to stereo; more than two channels are downmixed by FFmpeg.
- Duration is a target. FFmpeg splits on packet boundaries, so chunk lengths can
  vary slightly, and the last chunk is usually shorter. There is no overlap.
- This splits by time. It does not detect silence, preserve sentence boundaries,
  transcribe speech, assign speakers, or grade recordings.
- Invalid durations raise `ValueError`; missing/empty inputs or a missing FFmpeg
  raise `FileNotFoundError`. FFmpeg failures or unusable outputs raise `RuntimeError`.
  Other filesystem/process errors can raise `OSError`.
- Failure or interruption removes only that run's output folder. The parent and
  other runs remain. Forced process termination cannot guarantee cleanup.
- FFmpeg runs synchronously until completion; there is no built-in timeout.

## Verify or build independently

From this folder, install the package and run:

```sh
python -m unittest discover -s tests -v
python -m pip wheel --no-deps --wheel-dir dist .
```

Tests create synthetic audio in temporary directories. Integration tests require
FFmpeg on PATH (or `FFMPEG_BINARY`) and otherwise report skips. They verify audio
format, channel separation, ordering, duration coverage, concurrent isolation,
failure cleanup, and CLI behavior without recordings or network access.

The QA app still uses its existing module. This folder can be moved and tested
independently before any application integration is considered.
