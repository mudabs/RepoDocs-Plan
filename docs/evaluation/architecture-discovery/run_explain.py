"""Run `repodocs architecture explain` on one clean checkout and write a JSON summary for hand review (#128).

    python docs/evaluation/architecture-discovery/run_explain.py --source <clean checkout> --work <new dir> \
        --model gpt-5-mini --ai-settings limits.json

External inference needs the owner's approval and a spend cap in the settings file. Nothing in the checkout runs.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


def repodocs(root: Path, *args: str) -> tuple[int, str]:
    done = subprocess.run([sys.executable, "-m", "repodocs.cli", "--root", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    return done.returncode, done.stdout + done.stderr


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path, help="a new directory")
    parser.add_argument("--provider", default="openai")
    parser.add_argument("--model", required=True)
    parser.add_argument("--ai-settings", required=True, type=Path)
    options = parser.parse_args()
    work = options.work.resolve()
    work.mkdir(parents=True, exist_ok=False)
    root, docs = work / "project", work / "docs"
    docs.mkdir()
    for args in (["init", "-q", "-b", "main"], ["-c", "user.name=eval", "-c", "user.email=eval@example.invalid", "commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git", "-C", str(docs), *args], check=True)
    root.mkdir()
    report: dict = {"model": options.model, "source_revision": subprocess.run(["git", "-C", str(options.source), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()}
    for step in (["init", "explain-eval"], ["add", str(options.source), "--id", "eventshare"], ["add", str(docs), "--id", "docs", "--role", "destination"], ["scan"],
                 ["ai-configure", "--provider", options.provider, "--model", options.model, "--consent-external", "--consent-source-excerpts"]):
        code, out = repodocs(root, *step)
        if code != 0:
            raise SystemExit(f"{step[0]} failed: {out[-800:]}")
    config_path = root / "repodocs.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["ai"].update(json.loads(options.ai_settings.read_text(encoding="utf-8")))
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    started = time.perf_counter()
    code, out = repodocs(root, "architecture", "explain")
    report["explain"] = {"exit": code, "seconds": round(time.perf_counter() - started, 1)}
    try:
        report["explain"]["result"] = json.loads(out)
    except ValueError:
        report["explain"]["output"] = out[-1500:]
    report["generate_exit"] = repodocs(root, "generate")[0]
    stored = root / ".repodocs" / "architecture-explanations.json"
    if stored.exists():
        report["explanations"] = json.loads(stored.read_text(encoding="utf-8"))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
