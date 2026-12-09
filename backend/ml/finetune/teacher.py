"""Teacher drafts: a larger Qwen3 model answers the prompts in teacher_requests.jsonl (GPU).

  python ml/finetune/teacher.py                       # vLLM, falls back to Transformers
  python ml/finetune/teacher.py --engine hf
  python ml/finetune/teacher.py --engine echo --limit 5   # plumbing test without a GPU

Progress is appended to the output file after every batch; re-running continues where it stopped.
Uses only the standard library plus the chosen engine, so it runs in its own environment.
"""
import argparse
import json
import os
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
SAMPLING = dict(temperature=0.7, top_p=0.8, top_k=20, repetition_penalty=1.05)  # Qwen3 non-thinking settings


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def messages(request: dict) -> list[dict]:
    t = request["teacher"]
    return [{"role": "system", "content": t["system"]}, {"role": "user", "content": t["user"]}]


def save(path: Path, batch: list[dict], texts: list[str]) -> None:
    with open(path, "a", encoding="utf-8") as handle:
        for request, text in zip(batch, texts):
            handle.write(json.dumps({"id": request["id"], "kind": request["kind"], "output": text}, ensure_ascii=False) + "\n")


def vllm_engine(model: str):
    import torch
    from vllm import LLM, SamplingParams

    try:
        from vllm.sampling_params import StructuredOutputsParams as structured
        field = "structured_outputs"
    except ImportError:
        try:
            from vllm.sampling_params import GuidedDecodingParams as structured
            field = "guided_decoding"
        except ImportError:
            structured, field = None, None

    engine = LLM(model=model, dtype="half", max_model_len=6144, gpu_memory_utilization=0.92,
                 tensor_parallel_size=max(1, torch.cuda.device_count()))

    def params(request):
        t = request["teacher"]
        kwargs = dict(SAMPLING, max_tokens=t.get("max_tokens", 800))
        if structured and t.get("schema"):
            kwargs[field] = structured(json=t["schema"])  # JSON constrained to the task's schema
        return SamplingParams(**kwargs)

    def generate(batch):
        results = engine.chat([messages(r) for r in batch], sampling_params=[params(r) for r in batch],
                              chat_template_kwargs={"enable_thinking": False}, use_tqdm=False)
        return [res.outputs[0].text for res in results]
    return generate, 64


def hf_engine(model: str):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model)
    tok.padding_side = "left"
    net = AutoModelForCausalLM.from_pretrained(model, device_map="auto", torch_dtype=torch.float16)
    net.eval()

    def generate(batch):
        texts = [tok.apply_chat_template(messages(r), tokenize=False, add_generation_prompt=True, enable_thinking=False) for r in batch]
        enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to(net.device)
        with torch.no_grad():
            out = net.generate(**enc, max_new_tokens=max(r["teacher"].get("max_tokens", 800) for r in batch), do_sample=True,
                               temperature=SAMPLING["temperature"], top_p=SAMPLING["top_p"], top_k=SAMPLING["top_k"],
                               repetition_penalty=SAMPLING["repetition_penalty"], pad_token_id=tok.pad_token_id)
        return [tok.decode(o[enc["input_ids"].shape[1]:], skip_special_tokens=True) for o in out]
    return generate, 8


def echo_engine(_model: str):
    return (lambda batch: [json.dumps({"echo": r["id"]}) for r in batch]), 4


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--requests", type=Path, default=DATA / "teacher_requests.jsonl")
    parser.add_argument("--outputs", type=Path, default=DATA / "teacher_outputs.jsonl")
    parser.add_argument("--model", default=os.environ.get("TEACHER", "Qwen/Qwen3-14B-AWQ"))
    parser.add_argument("--hf-model", default=os.environ.get("TEACHER_HF", "unsloth/Qwen3-14B-unsloth-bnb-4bit"))
    parser.add_argument("--engine", choices=["auto", "vllm", "hf", "echo"], default="auto")
    parser.add_argument("--limit", type=int, default=0, help="draft at most this many (0 = all)")
    args = parser.parse_args()

    requests = read_jsonl(args.requests)
    if not requests:
        sys.exit(f"No requests in {args.requests}: run build_datasets.py requests first.")
    done = {row["id"] for row in read_jsonl(args.outputs)}
    todo = [r for r in requests if r["id"] not in done]
    todo.sort(key=lambda r: r["teacher"].get("max_tokens", 800))  # similar lengths batch well
    if args.limit:
        todo = todo[: args.limit]
    print(f"{len(requests)} requests, {len(done)} drafted already, {len(todo)} to draft now", flush=True)
    if not todo:
        return

    if args.engine == "echo":
        generate, batch_size = echo_engine(args.model)
    elif args.engine == "hf":
        generate, batch_size = hf_engine(args.hf_model)
    else:
        try:
            generate, batch_size = vllm_engine(args.model)
        except Exception as exc:  # vLLM not installable/usable on this GPU
            if args.engine == "vllm":
                raise
            print(f"vLLM unavailable ({type(exc).__name__}: {exc}); using Transformers (slower)", flush=True)
            generate, batch_size = hf_engine(args.hf_model)

    for start in range(0, len(todo), batch_size):
        batch = todo[start:start + batch_size]
        save(args.outputs, batch, generate(batch))
        print(f"drafted {min(start + batch_size, len(todo))}/{len(todo)}", flush=True)


if __name__ == "__main__":
    main()
