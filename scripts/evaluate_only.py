"""
evaluate_only.py — Standalone validation harness script for Seargin CoE challenge.
Purely computes and formats performance metrics (F1, Recall, Precision) from
an existing predictions.jsonl file against official gold labels, bypassing the LLM layer.

Usage:
    python scripts/evaluate_only.py --predictions train_predictions.jsonl --labels dataset/train/labels.jsonl
"""

import argparse
import sys
from pathlib import Path
import subprocess


def run_standalone_evaluation(preds_path: Path, labels_path: Path):
    """
    Invokes the official reference evaluation script as a subprocess.
    Validates file existence before allocation to prevent system crashes.
    """
    eval_script = Path(__file__).resolve().parents[1] / "dataset" / "eval.py"

    if not eval_script.exists():
        eval_script = Path("dataset/eval.py")

    if not eval_script.exists():
        print(f"[-] CRITICAL ERROR: Reference harness validation script 'eval.py' not found.")
        print(f"    Looked at: {eval_script.resolve()}")
        sys.exit(1)

    if not preds_path.exists():
        print(f"[-] CRITICAL ERROR: Target predictions file missing: {preds_path}")
        sys.exit(1)

    if not labels_path.exists():
        print(f"[-] CRITICAL ERROR: Reference gold labels file missing: {labels_path}")
        sys.exit(1)

    print("=" * 70)
    print("🚀 DISPATCHING STANDALONE COMPLIANCE METRICS HARNESS")
    print(f"   Predictions Set: {preds_path.name}")
    print(f"   Gold Labels Set: {labels_path.name}")
    print("=" * 70)

    cmd = [
        sys.executable,
        str(eval_script),
        "--predictions", str(preds_path),
        "--labels", str(labels_path)
    ]

    result = subprocess.run(cmd, capture_output=False, text=True)

    if result.returncode == 0:
        print("\n[+] Evaluation pipeline completed successfully.")
    else:
        print(f"\n[-] Evaluation execution terminated with error code: {result.returncode}")


def main():
    parser = argparse.ArgumentParser(
        description="Standalone Compliance Metrics Evaluation Harness (Bypass Generation Model)"
    )
    parser.add_argument(
        "--predictions",
        default="predictions.jsonl",
        help="Path to the pre-generated predictions.jsonl file"
    )
    parser.add_argument(
        "--labels",
        required=True,
        help="Path to the true validation or train gold labels.jsonl file"
    )

    args = parser.parse_args()

    preds_path = Path(args.predictions)
    labels_path = Path(args.labels)

    run_standalone_evaluation(preds_path, labels_path)


if __name__ == "__main__":
    main()