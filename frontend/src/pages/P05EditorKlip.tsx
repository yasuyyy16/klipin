import { useEffect } from "react";
import { useClipDetail } from "../api/clips";
import { navigate } from "../router";
import { LAST_CLIP_KEY } from "./Pintasan";

export default function P05EditorKlip({ params }: { params: Record<string, string> }) {
  const clipId = Number(params.id);
  const validId = Number.isFinite(clipId) && clipId > 0 ? clipId : null;
  const clipQuery = useClipDetail(validId);

  useEffect(() => {
    const clip = clipQuery.data;
    if (clip) {
      localStorage.setItem(LAST_CLIP_KEY, String(clip.id));
      navigate(`/streams/${clip.source_stream_id}/editor?clip=${clip.id}&tab=layout`);
    }
  }, [clipQuery.data]);

  if (clipQuery.isLoading) {
    return <p className="mx-auto max-w-7xl px-6 py-10 text-muted">Membuka editor klip…</p>;
  }
  if (validId === null || clipQuery.isError || !clipQuery.data) {
    return (
      <div className="mx-auto max-w-7xl space-y-3 px-6 py-10">
        <p className="text-danger">Klip tidak ditemukan atau gagal dimuat.</p>
        <a href="#/streams" className="text-text underline">
          Kembali ke Stream
        </a>
      </div>
    );
  }
  return <p className="mx-auto max-w-7xl px-6 py-10 text-muted">Mengalihkan ke Review &amp; Editor…</p>;
}
