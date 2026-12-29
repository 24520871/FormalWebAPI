"""Batch benchmark Qwen3.5-9B trên Modal, tối ưu credit.

  modal run modal_bench.py::setup                                     # tải model bằng CPU, chạy 1 lần
  modal run modal_bench.py --problems p.jsonl --run a100 --limit 20 --samples 4   # đo thử
  modal run --detach modal_bench.py --problems p.jsonl --run a100 --samples 8     # chạy thật
  modal volume get fv-bench-results a100/outputs.jsonl a100.jsonl     # tải kết quả về

  modal deploy modal_bench.py                                         # server cho harness/ (class Server ở cuối file)
  modal app stop fv-bench                                             # tắt server

p.jsonl: mỗi dòng {"id": "...", "prompt": "...", "system": "..."}   (system không bắt buộc)
Chạy lại cùng --run sẽ tự bỏ qua các mẫu đã xong.
"""

import json
import secrets
import subprocess
import time
from pathlib import Path

import modal

MODEL = "Qwen/Qwen3.5-9B"
VLLM_VERSION = "0.21.0"
TRANSFORMERS_VERSION = "5.8.1"

# USD/giây, lấy từ modal.com/pricing ngày 2026-12-29
GPU_PRICE = {
    "A10": 0.000275,
    "L40S": 0.000553,
    "A100-40GB": 0.000608,
    "A100-80GB": 0.000747,
}
CPU_CORES = 2
MEMORY_MIB = 16384
HOST_PRICE = CPU_CORES * 0.0000131 + MEMORY_MIB / 1024 * 0.00000222

HF_DIR = "/root/.cache/huggingface"
VLLM_DIR = "/root/.cache/vllm"
RESULTS = "/results"
SAVE_EVERY = 60  # giây

app = modal.App("fv-bench")
hf_vol = modal.Volume.from_name("fv-bench-hf-cache", create_if_missing=True)
vllm_vol = modal.Volume.from_name("fv-bench-vllm-cache", create_if_missing=True)
results_vol = modal.Volume.from_name("fv-bench-results", create_if_missing=True)

download_image = modal.Image.debian_slim(python_version="3.12").uv_pip_install(
    "huggingface_hub"
)
vllm_image = (
    modal.Image.from_registry("nvidia/cuda:12.9.0-devel-ubuntu22.04", add_python="3.12")
    .entrypoint([])
    .uv_pip_install(
        f"vllm=={VLLM_VERSION}", f"transformers=={TRANSFORMERS_VERSION}"
    )
    # Model đã nằm trong Volume, chặn tải lại khi đang trả tiền GPU
    .env({"HF_HUB_OFFLINE": "1"})
)


@app.function(
    image=download_image,
    volumes={HF_DIR: hf_vol, RESULTS: results_vol},
    timeout=3600,
)
def setup(revision: str = "main"):
    """Tải model bằng container CPU và ghim commit để tái lập."""
    from huggingface_hub import HfApi, snapshot_download

    sha = HfApi().model_info(MODEL, revision=revision).sha
    snapshot_download(MODEL, revision=sha)
    hf_vol.commit()
    Path(RESULTS, "model_revision.txt").write_text(sha)
    results_vol.commit()
    print(f"Đã tải {MODEL} @ {sha}")


def read_jsonl(path: Path) -> list[dict]:
    """Đọc JSONL, bỏ qua dòng cuối bị ghi dở khi container chết."""
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").split("\n"):
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


def lock_config(path: Path, config: dict) -> None:
    """Không cho trộn hai cấu hình khác nhau trong cùng một run."""
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        diff = [k for k in config if old.get(k) != config[k]]
        if diff:
            raise ValueError(f"Run này đã chạy với cấu hình khác ở {diff}. Đổi tên --run.")
    else:
        path.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")


def drain(engine, meta: dict, out_path: Path, commit) -> tuple[int, int, int]:
    """Chạy engine tới hết. Xong mẫu nào ghi mẫu đó, commit Volume định kỳ."""
    done = tokens = truncated = 0
    last_save = time.time()
    # Bắt đầu bằng dòng trống để không dính vào dòng ghi dở của lần trước
    with out_path.open("a", encoding="utf-8") as f:
        f.write("\n")
        while engine.has_unfinished_requests():
            for out in engine.step():
                if not out.finished:
                    continue
                c = out.outputs[0]
                n = len(c.token_ids)
                row = meta[out.request_id] | {
                    "output": c.text,
                    "finish_reason": c.finish_reason,
                    "output_tokens": n,
                }
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                done += 1
                tokens += n
                truncated += c.finish_reason == "length"
            if time.time() - last_save > SAVE_EVERY:
                f.flush()
                commit()
                last_save = time.time()
                print(f"  {done}/{len(meta)} mẫu, {tokens:,} token")
    commit()
    return done, tokens, truncated


@app.function(
    image=vllm_image,
    gpu="A100-40GB",
    cpu=CPU_CORES,
    memory=MEMORY_MIB,
    volumes={HF_DIR: hf_vol, VLLM_DIR: vllm_vol, RESULTS: results_vol},
    timeout=3600,
    scaledown_window=2,  # tắt GPU gần như ngay khi xong
    max_containers=1,
    retries=0,  # lỗi thì dừng, không tự đốt thêm credit
)
def generate(
    problems: list[dict],
    run: str,
    gpu: str,
    samples: int,
    max_tokens: int,
    thinking: bool,
    seed: int,
):
    t0 = time.time()
    results_vol.reload()
    rev_file = Path(RESULTS, "model_revision.txt")
    if not rev_file.exists():
        raise RuntimeError("Chưa có model. Chạy: modal run modal_bench.py::setup")
    revision = rev_file.read_text().strip()

    run_dir = Path(RESULTS, run)
    run_dir.mkdir(parents=True, exist_ok=True)
    sampling = (
        # Model card: thinking, precise coding
        dict(temperature=0.6, top_p=0.95, top_k=20)
        if thinking
        # Model card: non-thinking, nhưng bỏ presence_penalty vì code/proof cần lặp token
        else dict(temperature=0.7, top_p=0.8, top_k=20)
    )
    lock_config(
        run_dir / "config.json",
        {
            "model": MODEL,
            "revision": revision,
            "vllm": VLLM_VERSION,
            "transformers": TRANSFORMERS_VERSION,
            "dtype": "bfloat16",
            "gpu": gpu,
            "max_tokens": max_tokens,
            "thinking": thinking,
            "seed": seed,
            **sampling,
        },
    )

    out_path = run_dir / "outputs.jsonl"
    finished = {(r["id"], r["sample"]) for r in read_jsonl(out_path)}
    todo = [
        (p, s)
        for p in problems
        for s in range(samples)
        if (p["id"], s) not in finished
    ]
    if not todo:
        print("Không còn mẫu nào cần chạy.")
        return
    print(f"Bỏ qua {len(finished)} mẫu đã xong, còn {len(todo)}.")

    from transformers import AutoTokenizer
    from vllm import LLM, SamplingParams
    from vllm.sampling_params import RequestOutputKind

    # Tokenize trước để đặt context vừa đủ
    tok = AutoTokenizer.from_pretrained(MODEL, revision=revision)
    ids = {}
    for p in problems:
        msgs = [{"role": "system", "content": p["system"]}] if p.get("system") else []
        msgs.append({"role": "user", "content": p["prompt"]})
        text = tok.apply_chat_template(
            msgs, tokenize=False, add_generation_prompt=True, enable_thinking=thinking
        )
        ids[p["id"]] = tok.encode(text, add_special_tokens=False)
    max_len = max(len(v) for v in ids.values()) + max_tokens + 8

    llm = LLM(
        MODEL,
        revision=revision,
        dtype="bfloat16",
        language_model_only=True,  # bỏ vision encoder, thêm chỗ cho KV cache
        max_model_len=max_len,
        gpu_memory_utilization=0.93,
        max_num_seqs=256,
        seed=seed,
    )
    vllm_vol.commit()
    load_s = time.time() - t0

    meta = {}
    for i, (p, s) in enumerate(todo):
        rid = str(i)
        meta[rid] = {"id": p["id"], "sample": s, "prompt_tokens": len(ids[p["id"]])}
        llm.llm_engine.add_request(
            rid,
            {"prompt_token_ids": ids[p["id"]]},
            SamplingParams(
                max_tokens=max_tokens,
                seed=seed + s,
                output_kind=RequestOutputKind.FINAL_ONLY,
                **sampling,
            ),
        )

    t1 = time.time()
    done, tokens, truncated = drain(llm.llm_engine, meta, out_path, results_vol.commit)
    gen_s = time.time() - t1

    price = GPU_PRICE[gpu] + HOST_PRICE
    gen_cost = gen_s * price
    print(
        f"\n=== {run} | {gpu} ===\n"
        f"Load:       {load_s:.0f}s (${load_s * price:.3f})\n"
        f"Sinh:       {gen_s:.0f}s (${gen_cost:.3f}), {tokens / gen_s:,.0f} token/s\n"
        f"Giá:        ${gen_cost / max(tokens, 1) * 1e6:.3f} / 1M token output\n"
        f"Trung bình: {tokens / max(done, 1):,.0f} token/mẫu, ${gen_cost / max(done, 1):.5f}/mẫu\n"
        f"Bị cắt:     {truncated}/{done} mẫu"
    )


@app.server(
    image=vllm_image,
    gpu="A100-40GB",
    cpu=CPU_CORES,
    memory=MEMORY_MIB,
    volumes={HF_DIR: hf_vol, VLLM_DIR: vllm_vol, RESULTS: results_vol},
    port=8000,
    startup_timeout=1200,
    scaledown_window=300,  # phải dài hơn thời gian harness chấm Lean giữa hai lần gọi model
    max_containers=1,
)
class Server:
    """API kiểu OpenAI cho harness/ (translate, verify, repeat): cần gọi model nhiều vòng nên không chạy batch được.

    Modal chặn request không có proxy token (Authorization: Bearer wk-....ws-...).
    """

    @modal.enter()
    def start(self):
        rev_file = Path(RESULTS, "model_revision.txt")
        if not rev_file.exists():
            raise RuntimeError("Chưa có model. Chạy: modal run modal_bench.py::setup")
        # vLLM mặc định seed=0: mỗi lần bật lại server sẽ sinh lại đúng chuỗi cũ, các lần chạy không còn độc lập
        cmd = [
            "vllm", "serve", MODEL,
            "--revision", rev_file.read_text().strip(),
            "--served-model-name", MODEL,
            "--host", "0.0.0.0", "--port", "8000",
            "--dtype", "bfloat16",
            "--language-model-only",
            "--max-model-len", "32768",
            "--gpu-memory-utilization", "0.93",
            "--seed", str(secrets.randbelow(2**31)),
            # Tắt suy luận ở server: vLLM bỏ qua reasoning_effort của request với model này
            "--default-chat-template-kwargs", json.dumps({"enable_thinking": False}),
        ]
        print(*cmd)
        self.process = subprocess.Popen(cmd)

    @modal.exit()
    def stop(self):
        self.process.terminate()


@app.local_entrypoint()
def main(
    problems: str,
    run: str,
    gpu: str = "A100-40GB",
    samples: int = 1,
    limit: int = 0,
    max_tokens: int = 8192,
    thinking: bool = True,
    seed: int = 0,
    max_minutes: int = 60,
):
    # Kiểm tra mọi thứ ở máy mình trước khi thuê GPU
    if gpu not in GPU_PRICE:
        raise SystemExit(f"--gpu phải là một trong {list(GPU_PRICE)}")
    if not run or "/" in run or run.startswith("."):
        raise SystemExit("--run phải là tên thư mục đơn giản, ví dụ: main")
    lines = Path(problems).read_text(encoding="utf-8").split("\n")
    rows = [json.loads(line) for line in lines if line.strip()]
    bad = [i for i, r in enumerate(rows, 1) if not r.get("id") or not r.get("prompt")]
    if not rows or bad:
        raise SystemExit(f"File rỗng, hoặc thiếu id/prompt ở bài thứ {bad[:10]}")
    if len({r["id"] for r in rows}) != len(rows):
        raise SystemExit("Có id bị trùng")
    if limit:
        rows = rows[:limit]

    cap = max_minutes * 60 * (GPU_PRICE[gpu] + HOST_PRICE)
    print(f"{len(rows)} bài x {samples} mẫu trên {gpu}. Tối đa {max_minutes} phút, khoảng ${cap:.2f}.")
    generate.with_options(gpu=gpu, timeout=max_minutes * 60).remote(
        rows, run, gpu, samples, max_tokens, thinking, seed
    )
    print(f"Tải về: modal volume get fv-bench-results {run}/outputs.jsonl {run}.jsonl")