"""Build a CTranslate2 int8 Whisper model for Krio (Sierra Leone) from Hugging Face.

Run on a machine with fast network access (GitHub Actions). Downloads the fp32
fine-tuned checkpoint, converts it to CTranslate2 int8, copies the tokenizer
files faster-whisper needs, then uploads the result to the public model repo.

Usage:
    HF_TOKEN=... python tools/build_ct2_krio.py

Environment:
    KRIO_CT2_SOURCE  source model id (default MosesJoshuaCoker/best_for_now)
    KRIO_CT2_TARGET  destination model id (default epicnellson/krio-whisper-small-ct2-int8)
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SOURCE = os.environ.get("KRIO_CT2_SOURCE", "MosesJoshuaCoker/best_for_now")
TARGET = os.environ.get("KRIO_CT2_TARGET", "epicnellson/krio-whisper-small-ct2-int8")
OUTPUT = Path("ct2_out")

DOWNLOAD_PATTERNS = [
    "config.json",
    "generation_config.json",
    "model.safetensors",
    "preprocessor_config.json",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
]

EXTRA_FILES = [
    "generation_config.json",
    "preprocessor_config.json",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
]


def convert(snapshot: str) -> Path:
    from ctranslate2.converters import TransformersConverter

    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)

    print(f"Converting {snapshot} -> {OUTPUT} (int8)", flush=True)
    converter = TransformersConverter(snapshot, low_cpu_mem_usage=False)
    converter.convert(str(OUTPUT), quantization="int8", force=True)

    for name in EXTRA_FILES:
        src = Path(snapshot) / name
        if src.is_file() and not (OUTPUT / name).exists():
            shutil.copy2(src, OUTPUT / name)

    files = sorted(p for p in OUTPUT.iterdir() if p.is_file())
    if not (OUTPUT / "model.bin").is_file():
        raise SystemExit("conversion did not produce model.bin")
    total = sum(p.stat().st_size for p in files)
    print(f"Artifacts ({total / 1e6:.1f} MB total):", flush=True)
    for path in files:
        print(f"  {path.name}: {path.stat().st_size} bytes", flush=True)
    return OUTPUT


def verify() -> None:
    from faster_whisper import WhisperModel

    print("Verifying the uploaded model loads with faster-whisper", flush=True)
    model = WhisperModel(TARGET, device="cpu", compute_type="int8")
    print(f"faster-whisper loaded {TARGET} OK (compute_type=int8)", flush=True)
    del model


def upload(token: str) -> None:
    from huggingface_hub import HfApi

    api = HfApi(token=token)
    api.create_repo(TARGET, repo_type="model", exist_ok=True, private=False)
    api.upload_folder(
        folder_path=str(OUTPUT),
        repo_id=TARGET,
        repo_type="model",
        commit_message="Add CTranslate2 int8 build of MosesJoshuaCoker/best_for_now",
    )
    print(f"Uploaded to https://huggingface.co/{TARGET}", flush=True)


def main() -> int:
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        print("HF_TOKEN is required", file=sys.stderr)
        return 1

    from huggingface_hub import snapshot_download

    snapshot = snapshot_download(SOURCE, token=token, allow_patterns=DOWNLOAD_PATTERNS)
    print(f"Snapshot at {snapshot}", flush=True)

    convert(snapshot)
    upload(token)
    verify()
    print("DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
