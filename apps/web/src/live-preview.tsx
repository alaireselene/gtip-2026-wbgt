import { useEffect, useRef, useState } from "react";

import type { Monitoring } from "./api";
import { loadMediaMtxReader, type MediaMtxReader } from "./mediamtx-reader";

type PreviewState = "connecting" | "playing" | "reconnecting" | "unavailable";

const retryDelays = [1_000, 2_000, 4_000, 8_000] as const;

function previewStateLabel(state: PreviewState): string {
  switch (state) {
    case "connecting":
      return "Connecting to near-live preview…";
    case "playing":
      return "Near-live WebRTC preview connected.";
    case "reconnecting":
      return "Preview interrupted. Reconnecting automatically…";
    case "unavailable":
      return "Preview unavailable because camera ingest is not live.";
  }
}

export function LivePreview({
  status,
  camera,
  detection,
}: {
  readonly status: Monitoring["status"];
  readonly camera: string;
  readonly detection: "on" | "error";
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [previewState, setPreviewState] = useState<PreviewState>(
    status === "live" ? "connecting" : "unavailable",
  );

  useEffect(() => {
    const video = videoRef.current;
    if (video === null) return;

    let disposed = false;
    let reader: MediaMtxReader | undefined;
    let retryTimer: number | undefined;
    let retryAttempt = 0;

    const clearMedia = () => {
      const stream = video.srcObject;
      video.srcObject = null;
      if (stream instanceof MediaStream) {
        for (const track of stream.getTracks()) track.stop();
      }
    };

    const scheduleReconnect = () => {
      if (disposed || status !== "live") return;
      reader?.close();
      reader = undefined;
      clearMedia();
      setPreviewState("reconnecting");
      const delay = retryDelays[Math.min(retryAttempt, retryDelays.length - 1)];
      retryAttempt += 1;
      retryTimer = window.setTimeout(connect, delay);
    };

    const connect = () => {
      if (disposed || status !== "live") return;
      setPreviewState(retryAttempt === 0 ? "connecting" : "reconnecting");
      void loadMediaMtxReader()
        .then((Reader) => {
          if (disposed) return;
          let currentReader: MediaMtxReader;
          currentReader = new Reader({
            url: new URL("/api/preview/whep", window.location.origin).toString(),
            onError: () => {
              if (reader === currentReader) scheduleReconnect();
            },
            onTrack: (event) => {
              if (disposed || reader !== currentReader || event.track.kind !== "video") return;
              const stream = event.streams[0] ?? new MediaStream([event.track]);
              video.srcObject = stream;
              retryAttempt = 0;
              setPreviewState("playing");
              void video.play().catch(() => undefined);
            },
          });
          reader = currentReader;
        })
        .catch(() => scheduleReconnect());
    };

    if (status === "live") {
      connect();
    } else {
      setPreviewState("unavailable");
      clearMedia();
    }

    return () => {
      disposed = true;
      reader?.close();
      if (retryTimer !== undefined) window.clearTimeout(retryTimer);
      clearMedia();
    };
  }, [camera, status]);

  return (
    <section aria-label={`Near-live preview from ${camera}`} className="stream-frame">
      <div className="video-shell">
        <video
          aria-label={`Near-live preview from ${camera}`}
          autoPlay
          controls
          muted
          playsInline
          ref={videoRef}
        />
        <div className="stream-topbar">
          <h1>{camera}</h1>
          <p className={`stream-status ${status === "live" ? "active" : "offline"}`}>
            <span aria-hidden="true" className="status-dot" />
            {status === "live" ? "Active" : "Offline"}
          </p>
          <p className={`stream-status ${detection === "on" ? "active" : "error"}`}>
            <span aria-hidden="true" className="status-dot" />
            {detection === "on" ? "Detect on" : "Detect error"}
          </p>
        </div>
        {previewState === "playing" ? null : (
          <p className="preview-overlay" role="status">{previewStateLabel(previewState)}</p>
        )}
        <p aria-live="polite" className="sr-only">{previewStateLabel(previewState)}</p>
      </div>
    </section>
  );
}
