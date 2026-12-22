import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  subtitleCheckKey,
  useSubtitleCheck,
  type SubtitleCheck,
  type SubtitleOverrides,
  type SubtitleSuggestion,
  type TranscriptWord,
} from "../api/clips";
import { ApiError } from "../api/client";
import { formatClock } from "../format";
import { Button } from "./ui/button";

interface Props {
  clipId: number;
  words: Map<number, TranscriptWord>;
  overrides: SubtitleOverrides;
  disabled: boolean;
  saving: boolean;
  /** kosong = video sumber sudah tidak ada */
  onListen?: (ms: number) => void;
  onAccept: (suggestion: SubtitleSuggestion) => void;
}

const join = (s: SubtitleSuggestion, key: "original" | "text") =>
  s.words.map((w) => w[key]).filter(Boolean).join(" ");

/** Saran kata salah dengar dari AI (FR-016, K-108); subtitle berubah hanya lewat Terima. */
export function SubtitleCheckPanel({ clipId, words, overrides, disabled, saving, onListen, onAccept }: Props) {
  const qc = useQueryClient();
  const check = useSubtitleCheck(clipId);
  const listRef = useRef<HTMLUListElement>(null);
  const checkRef = useRef<HTMLButtonElement>(null);
  const focusIndex = useRef<number | null>(null);

  // saran gugur bila katanya sudah berubah: diterima, diedit manual, atau keluar dari rentang klip
  const suggestions = (check.data?.suggestions ?? []).filter((s) =>
    s.words.every((w) => {
      const raw = words.get(w.word_id);
      return raw && (overrides.words[String(w.word_id)] ?? raw.word).trim() === w.original;
    }),
  );

  // tombol yang baru ditekan ikut hilang bersama sarannya, jadi fokus dipindah ke saran berikutnya
  useEffect(() => {
    if (focusIndex.current === null) return;
    const items = listRef.current?.children;
    const next = items?.length ? items[Math.min(focusIndex.current, items.length - 1)] : null;
    focusIndex.current = null;
    (next?.querySelector<HTMLButtonElement>("button:not(:disabled)") ?? checkRef.current)?.focus();
  }, [suggestions.length]);

  const reject = (s: SubtitleSuggestion) =>
    qc.setQueryData<SubtitleCheck>(subtitleCheckKey(clipId), (d) =>
      d && { ...d, suggestions: d.suggestions.filter((x) => x !== s) });

  let message = "AI mencari kata yang mungkin salah dengar. Subtitle baru berubah setelah kamu menerima sarannya.";
  if (check.isFetching) message = "Mengecek subtitle. Biasanya selesai dalam satu menit.";
  else if (suggestions.length > 0) {
    message = `${suggestions.length} saran. AI hanya membaca teksnya, jadi dengarkan dulu sebelum menerima.`;
  } else if (check.data) {
    message = check.data.found > 0 ? "Semua saran sudah diputuskan." : "AI tidak menemukan kata yang mencurigakan.";
  }

  return (
    <section
      className="space-y-2 rounded-card border border-border bg-bg p-3"
      aria-labelledby="sub-check-heading"
      aria-busy={check.isFetching}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 flex-[1_1_220px]">
          <h3 id="sub-check-heading" className="text-xs font-medium text-text">
            Cek salah dengar
          </h3>
          <p role="status" className="text-xs text-muted">{message}</p>
        </div>
        <Button
          ref={checkRef}
          variant="outline"
          disabled={disabled || saving || check.isFetching}
          onClick={() => void check.refetch()}
        >
          {check.isFetching ? "Mengecek…" : check.data ? "Cek ulang" : "Cek dengan AI"}
        </Button>
      </div>

      {check.isError && !check.isFetching && (
        <p role="alert" className="text-xs text-danger-fg">
          {check.error instanceof ApiError ? check.error.message : "Subtitle gagal dicek. Coba lagi."}
        </p>
      )}

      {suggestions.length > 0 && (
        <ul ref={listRef} className="space-y-2">
          {suggestions.map((s, i) => {
            const startMs = words.get(s.words[0].word_id)!.start_ms;
            const change = `${join(s, "original")} menjadi ${join(s, "text")}`;
            return (
              <li key={s.words[0].word_id} className="space-y-2 rounded-input border border-border bg-surface p-2">
                <div className="min-w-0 text-[13px] break-words">
                  <del className="text-muted">{join(s, "original")}</del>
                  <span className="text-muted"> menjadi </span>
                  <ins className="font-medium text-text no-underline">{join(s, "text")}</ins>
                  <p className="text-xs text-muted">
                    <span className="num">{formatClock(startMs)}</span>
                    {s.reason && ` · ${s.reason}`}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {onListen && (
                    <Button
                      variant="outline"
                      className="px-2.5"
                      aria-label={`Dengar ${formatClock(startMs)}`}
                      onClick={() => onListen(startMs)}
                    >
                      Dengar
                    </Button>
                  )}
                  <Button
                    variant="outline"
                    className="px-2.5"
                    disabled={disabled || saving}
                    aria-label={`Terima ${change}`}
                    onClick={() => {
                      focusIndex.current = i;
                      onAccept(s);
                    }}
                  >
                    Terima
                  </Button>
                  <Button
                    variant="ghost"
                    className="px-2.5"
                    disabled={disabled}
                    aria-label={`Tolak ${change}`}
                    onClick={() => {
                      focusIndex.current = i;
                      reject(s);
                    }}
                  >
                    Tolak
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
