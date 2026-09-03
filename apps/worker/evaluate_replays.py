import argparse
import json
from dataclasses import asdict
from pathlib import Path

from wbgt_worker.evaluation import evaluate_replays, load_manifest

from wbgt_pilot.event_store import EventStore


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate persisted replay events against hashed human ground truth"
    )
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    arguments = parser.parse_args()
    store = EventStore(arguments.data_dir)
    try:
        metrics = evaluate_replays(load_manifest(arguments.manifest), store)
    finally:
        store.close()
    print(json.dumps(asdict(metrics), indent=2, sort_keys=True))
    if metrics.decision != "pass":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
