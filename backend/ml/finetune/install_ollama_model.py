"""Step 4: install the fine-tuned GGUF into Ollama, reusing the base model's chat template and settings.

Usage, from backend/ (Ollama must be running):
  python ml/finetune/install_ollama_model.py E:\\Downloads\\interviewai-qwen3-4b.Q4_K_M.gguf
Then set OLLAMA_MAIN_MODEL=interviewai-qwen3-4b in .env (project root) and restart the API.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.config import settings  # noqa: E402


def modelfile(base: str, gguf: Path) -> str:
    """The base model's Modelfile (template, stop tokens, parameters) with FROM pointing at the GGUF."""
    response = httpx.post(f"{settings.ollama_url}/api/show", json={"model": base}, timeout=30)
    response.raise_for_status()
    lines = response.json()["modelfile"].splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("FROM "))
    # Everything after FROM is kept verbatim: the TEMPLATE block's blank lines and '#' lines matter.
    return f"FROM {gguf.as_posix()}\n" + "\n".join(lines[start + 1:]) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("gguf", type=Path)
    parser.add_argument("--name", default="interviewai-qwen3-4b")
    parser.add_argument("--base", default="qwen3:4b", help="Ollama model whose template and settings to copy")
    parser.add_argument("--ollama", default=shutil.which("ollama") or r"E:\ollama\bin\ollama.exe")
    args = parser.parse_args()
    if not args.gguf.is_file():
        sys.exit(f"Not found: {args.gguf}")
    path = args.gguf.resolve().with_name(f"{args.name}.Modelfile")
    path.write_text(modelfile(args.base, args.gguf.resolve()), encoding="utf-8")
    print(f"Wrote {path}")
    env = {**os.environ, "OLLAMA_HOST": settings.ollama_url.removeprefix("http://").removeprefix("https://")}
    subprocess.run([args.ollama, "create", args.name, "-f", str(path)], check=True, env=env)
    print(f"\nInstalled. Set OLLAMA_MAIN_MODEL={args.name} in .env (project root), restart the API, then compare:\n"
          f"  python ml/finetune/evaluate_ollama.py --model {args.base} --limit 40\n"
          f"  python ml/finetune/evaluate_ollama.py --model {args.name} --limit 40")


if __name__ == "__main__":
    main()
