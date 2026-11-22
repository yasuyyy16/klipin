import { useEffect, useRef, useState, type RefObject } from "react";
import Hls from "hls.js";
import { streamLivePlaylistUrl } from "../api/streams";
import { Button } from "./Button";

interface LivePlayerProps {
  streamId: number;
  isRecording: boolean;
  recordedMs: number;
  videoRef: RefObject<HTMLVideoElement>;
  onTimeChange?: (currentMs: number) => void;
}

/** Player 16:9 near-live berbasis hls.js untuk playlist segmen lokal (FR-003). */
export function LivePlayer({
  streamId,
  isRecording,
  recordedMs,
  videoRef,
  onTimeChange,
}: LivePlayerProps) {
  const hlsRef = useRef<Hls | null>(null);
  const [ready, setReady] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const hasSegments = recordedMs > 0;

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !isRecording || !hasSegments) {
      return;
    }

    const url = streamLivePlaylistUrl(streamId);
    let retryTimer: number | undefined;
    let disposed = false;

    if (Hls.isSupported()) {
      const hls = new Hls({
        enableWorker: true,
        lowLatencyMode: false,
        liveSyncDurationCount: 1,
        liveMaxLatencyDurationCount: 3,
        manifestLoadingTimeOut: 10_000,
        manifestLoadingMaxRetry: 10,
        levelLoadingTimeOut: 10_000,
      });
      hlsRef.current = hls;
      hls.loadSource(url);
      hls.attachMedia(video);

      hls.on(Hls.Events.MANIFEST_PARSED, () => {
        if (disposed) return;
        setReady(true);
        setLoadError(null);
        video.play().catch(() => {
          /* autoplay diblokir browser; pengguna tetap bisa tekan putar */
        });
      });

      hls.on(Hls.Events.ERROR, (_ev, data) => {
        if (disposed || !data.fatal) return;
        if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
          retryTimer = window.setTimeout(() => {
            if (!disposed) hls.startLoad();
          }, 2000);
        } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
          hls.recoverMediaError();
        } else {
          setLoadError("Player live mengalami gangguan. Coba muat ulang.");
        }
      });

      return () => {
        disposed = true;
        window.clearTimeout(retryTimer);
        hls.destroy();
        hlsRef.current = null;
      };
    }

    if (video.canPlayType("application/vnd.apple.mpegurl")) {
      video.src = url;
      const onMeta = () => {
        if (disposed) return;
        setReady(true);
        setLoadError(null);
        video.play().catch(() => {});
      };
      video.addEventListener("loadedmetadata", onMeta);
      return () => {
        disposed = true;
        video.removeEventListener("loadedmetadata", onMeta);
        video.removeAttribute("src");
        video.load();
      };
    }

    return () => {
      disposed = true;
    };
  }, [streamId, isRecording, hasSegments, reloadKey, videoRef]);

  const jumpToLive = () => {
    const video = videoRef.current;
    if (!video) return;
    const syncPos = hlsRef.current?.liveSyncPosition;
    if (syncPos != null && Number.isFinite(syncPos) && syncPos > 0) {
      video.currentTime = syncPos;
    } else if (video.seekable.length > 0) {
      const end = video.seekable.end(video.seekable.length - 1);
      video.currentTime = Math.max(0, end - 1);
    }
    video.play().catch(() => {});
  };

  if (!isRecording) {
    return (
      <div className="flex aspect-video w-full flex-col items-center justify-center gap-3 rounded-card border border-border bg-surface px-6 text-center">
        <p className="text-base font-medium">Rekaman live tidak aktif.</p>
        <p className="text-sm text-muted">
          Segmen sementara digabung menjadi video penuh setelah rekaman berhenti.
        </p>
        <a
          href={`#/streams/${streamId}`}
          className="inline-flex min-h-9 items-center rounded-input bg-primary-fill px-4 py-2 text-sm font-medium text-white hover:brightness-110"
        >
          Lihat hasil di Review Klip
        </a>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="relative aspect-video w-full overflow-hidden rounded-card border border-border bg-black">
        <video
          ref={videoRef}
          controls
          muted
          playsInline
          onTimeUpdate={(e) => {
            onTimeChange?.(Math.round(e.currentTarget.currentTime * 1000));
          }}
          className="h-full w-full object-contain"
        />
        {(!hasSegments || !ready) && !loadError && (
          <div
            role="status"
            className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-bg/85 px-4 text-center"
          >
            <span className="h-3 w-3 animate-pulse rounded-full bg-live" aria-hidden="true" />
            <p className="font-medium text-text">Menunggu segmen pertama…</p>
            <p className="text-xs text-muted">
              Player near-live otomatis mulai begitu segmen pertama tersimpan (biasanya 10-20 detik).
            </p>
          </div>
        )}
        {loadError && (
          <div
            role="alert"
            className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-bg/90 px-4 text-center"
          >
            <p className="text-danger">{loadError}</p>
            <Button
              onClick={() => {
                setLoadError(null);
                setReady(false);
                setReloadKey((k) => k + 1);
              }}
            >
              Muat ulang player
            </Button>
          </div>
        )}
      </div>

      {hasSegments && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
          <span>Tekan <kbd className="rounded-input bg-surface-2 px-1.5 py-0.5 font-mono text-text">Spasi</kbd> untuk putar/jeda, <kbd className="rounded-input bg-surface-2 px-1.5 py-0.5 font-mono text-text">M</kbd> untuk klip cepat.</span>
          <Button className="text-xs" onClick={jumpToLive}>
            Ke ujung live
          </Button>
        </div>
      )}
    </div>
  );
}
