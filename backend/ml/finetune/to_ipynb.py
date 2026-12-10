"""Convert the percent-format notebook sources (``# %%`` cells) in notebooks/ to .ipynb files.

The .py files are the reviewed source; run this after editing them:  python ml/finetune/to_ipynb.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent / "notebooks"


def cells(source: str) -> list[dict]:
    result, kind, lines = [], None, []

    def flush():
        text = "\n".join(lines).strip("\n")
        if kind and text:
            if kind == "markdown":
                text = "\n".join(line[2:] if line.startswith("# ") else line.lstrip("#") for line in text.splitlines())
            body = [line + "\n" for line in text.splitlines()]
            body[-1] = body[-1].rstrip("\n")
            cell = {"cell_type": kind, "metadata": {}, "source": body}
            if kind == "code":
                cell.update(execution_count=None, outputs=[])
            result.append(cell)

    for line in source.splitlines():
        if line.startswith("# %%"):
            flush()
            kind, lines = ("markdown" if "[markdown]" in line else "code"), []
        else:
            lines.append(line)
    flush()
    return result


def main() -> None:
    for path in sorted(HERE.glob("*.py")):
        notebook = {
            "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
                         "language_info": {"name": "python"}, "accelerator": "GPU", "colab": {"gpuType": "T4"},
                         "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True, "isGpuEnabled": True,
                                    "language": "python", "sourceType": "notebook", "dataSources": []}},
            "cells": cells(path.read_text(encoding="utf-8")),
        }
        out = path.with_suffix(".ipynb")
        out.write_text(json.dumps(notebook, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(out.name, len(notebook["cells"]), "cells")


if __name__ == "__main__":
    main()
