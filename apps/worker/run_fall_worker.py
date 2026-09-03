import argparse
from datetime import timedelta
from pathlib import Path

from wbgt_worker.runner import FallWorker, WorkerConfig


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run local fall inference against one RTSP source")
    parser.add_argument("--stream-url", required=True, help="RTSP URL or local replay file")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, default=Path("./var"))
    parser.add_argument("--camera", default="camera-01")
    parser.add_argument(
        "--fall-class-id",
        type=int,
        required=True,
        help="Fall class validated for the exact model checkpoint",
    )
    parser.add_argument("--evidence-count", type=int, default=3)
    parser.add_argument("--evidence-duration-seconds", type=float, default=1.0)
    parser.add_argument("--occlusion-tolerance-seconds", type=float, default=1.0)
    parser.add_argument("--track-expiry-seconds", type=float, default=5.0)
    parser.add_argument("--cooldown-seconds", type=int, default=30)
    parser.add_argument("--stale-after-seconds", type=float, default=5.0)
    parser.add_argument("--evidence-buffer-frames", type=int, default=90)
    parser.add_argument("--confidence", type=float, default=0.7)
    parser.add_argument("--replay", action="store_true", help="Stop at video-file EOF")
    return parser.parse_args()


def main() -> None:
    arguments = parse_arguments()
    config = WorkerConfig(
        source=arguments.stream_url,
        model=arguments.model,
        data_dir=arguments.data_dir,
        camera=arguments.camera,
        fall_class_id=arguments.fall_class_id,
        confidence=arguments.confidence,
        evidence_count=arguments.evidence_count,
        evidence_duration=timedelta(seconds=arguments.evidence_duration_seconds),
        occlusion_tolerance=timedelta(seconds=arguments.occlusion_tolerance_seconds),
        track_expiry=timedelta(seconds=arguments.track_expiry_seconds),
        cooldown=timedelta(seconds=arguments.cooldown_seconds),
        stale_after=timedelta(seconds=arguments.stale_after_seconds),
        evidence_buffer_frames=arguments.evidence_buffer_frames,
        replay=arguments.replay,
    )
    FallWorker(config).run()


if __name__ == "__main__":
    main()
