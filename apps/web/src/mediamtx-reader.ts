export type MediaMtxReader = {
  close: () => void;
};

type MediaMtxReaderConfig = {
  readonly url: string;
  readonly user?: string;
  readonly pass?: string;
  readonly token?: string;
  readonly onError?: (error: string) => void;
  readonly onTrack?: (event: RTCTrackEvent) => void;
  readonly onDataChannel?: (event: RTCDataChannelEvent) => void;
};

type MediaMtxReaderConstructor = new (config: MediaMtxReaderConfig) => MediaMtxReader;

declare global {
  interface Window {
    MediaMTXWebRTCReader?: MediaMtxReaderConstructor;
  }
}

let readerScript: Promise<MediaMtxReaderConstructor> | undefined;

export function loadMediaMtxReader(): Promise<MediaMtxReaderConstructor> {
  if (window.MediaMTXWebRTCReader !== undefined) {
    return Promise.resolve(window.MediaMTXWebRTCReader);
  }
  if (readerScript !== undefined) return readerScript;

  const pendingReader = new Promise<MediaMtxReaderConstructor>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "/mediamtx-reader.js";
    script.async = true;
    script.onload = () => {
      if (window.MediaMTXWebRTCReader === undefined) {
        reject(new Error("MediaMTX reader did not initialize"));
        return;
      }
      resolve(window.MediaMTXWebRTCReader);
    };
    script.onerror = () => reject(new Error("MediaMTX reader could not be loaded"));
    document.head.append(script);
  }).catch((error: unknown) => {
    readerScript = undefined;
    throw error;
  });

  readerScript = pendingReader;
  return pendingReader;
}
