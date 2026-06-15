"""
run_batch.py — Evaluation harness execution script for Seargin CoE challenge.
Iterates over a directory of firefighter sessions, runs the hybrid compliance pipeline,
saves predictions to a JSONL file, and automatically triggers reference evaluation.

Usage:
     python scripts/run_batch.py --input_dir dataset/train/sessions --output_file predictions.jsonl --labels_file dataset/train/labels.jsonl
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import logging
from pathlib import Path
from dotenv import load_dotenv

sys.path.append(str(Path(__file__).resolve().parents[1]))

from backend.models import FirefighterSession, ReviewResult
from backend.aggregator import analyze_single_session

load_dotenv()

MAX_CONCURRENT_WORKERS = int(os.getenv("MAX_CONCURRENT_WORKERS", 4))

logging.getLogger("httpx").setLevel(logging.WARNING)


async def _wrapped_worker(queue: asyncio.Queue, output_records: list, lock: asyncio.Lock):
    """
    Independent asynchronous worker thread. Consumes session files from the queue,
    orchestrates pipeline evaluation and appends records in a thread-safe manner.
    """
    while not queue.empty():
        file_path, filename = await queue.get()
        try:
            with open(file_path, "r", encoding="utf-8") as in_f:
                raw_data = json.load(in_f)

            session_model = FirefighterSession(**raw_data)

            # Викликаємо наш гібридний оркестратор
            review_result: ReviewResult = await analyze_single_session(session_model)

            jsonl_dict = review_result.model_dump(mode="json")

            async with lock:
                print(f"    Processed {session_model.session_id:15} -> [{review_result.verdict.value}]")
                output_records.append(jsonl_dict)

        except Exception as e:
            async with lock:
                print(f"    [FAIL] Error processing file {filename}: {str(e)}")
        finally:
            queue.task_done()


async def process_batch(input_dir: Path, output_file: Path):
    """
    Orchestrates the batch pipeline via a concurrent worker matrix.
    Elimitates static sequential delays, shifting rate-limiting entirely to the core.
    """
    session_files = sorted([f for f in os.listdir(input_dir) if f.endswith(".json")])

    if not session_files:
        print(f"[-] ERROR: No JSON session files found in directory: {input_dir}")
        sys.exit(1)

    print(f"[*] Found {len(session_files)} session files in '{input_dir}'. Launching Concurrent CoE Pipeline...")
    print(f"[*] Dispatching via {MAX_CONCURRENT_WORKERS} parallel async workers. Scaling via core TokenBucket.")
    print("-" * 60)

    queue = asyncio.Queue()
    for filename in session_files:
        await queue.put((input_dir / filename, filename))

    output_records = []
    console_lock = asyncio.Lock()

    workers = [
        asyncio.create_task(_wrapped_worker(queue, output_records, console_lock))
        for _ in range(MAX_CONCURRENT_WORKERS)
    ]

    await queue.join()

    for worker in workers:
        worker.cancel()

    print("-" * 60)
    with open(output_file, "w", encoding="utf-8") as out_f:
        for record in output_records:
            out_f.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"[+] Success! Generated predictions file: {output_file} ({len(output_records)} records saved).\n")


def run_eval_script(preds_path: Path, labels_path: Path):
    """Triggers the external evaluation script via a clean system subprocess wrapper."""
    eval_script = Path(__file__).resolve().parents[1] / "dataset" / "eval.py"

    if not eval_script.exists():
        eval_script = Path("dataset/eval.py")

    if not eval_script.exists():
        print(f"[-] WARNING: eval.py reference script not found at expected path. Skipping metrics printout.")
        return

    print("=" * 60)
    print("RUNNING REFERENCE EVALUATION HARNESS")
    print("=" * 60)

    cmd = [
        sys.executable,
        str(eval_script),
        "--predictions", str(preds_path),
        "--labels", str(labels_path)
    ]

    result = subprocess.run(cmd, capture_output=False, text=True)
    if result.returncode != 0:
        print(f"[-] Evaluation script exited with error code {result.returncode}")


def main():
    parser = argparse.ArgumentParser(description="Seargin SAP Firefighter Batch Processing & Evaluation Harness")
    parser.add_argument("--input_dir", required=True, help="Path to directory containing individual session JSON files")
    parser.add_argument("--output_file", default="predictions.jsonl", help="Path to save output predictions.jsonl file")
    parser.add_argument("--labels_file", default=None,
                        help="Optional path to true gold labels.jsonl. If supplied, auto-triggers metrics display.")

    args = parser.parse_args()

    input_path = Path(args.input_dir)
    output_path = Path(args.output_file)

    asyncio.run(process_batch(input_path, output_path))

    if args.labels_file:
        labels_path = Path(args.labels_file)
        if labels_path.exists():
            run_eval_script(output_path, labels_path)
        else:
            print(f"[-] ERROR: Supplied labels file does not exist: {labels_path}")


if __name__ == "__main__":
    main()
