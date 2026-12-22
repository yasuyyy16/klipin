import { useMemo, useState, type FormEvent } from "react";
import type {
  ClipDetail,
  ClipSubtitlesResponse,
  SubtitleOverrides,
  TranscriptSegment,
  TranscriptWord,
  TranslatedLineItem,
} from "../api/clips";
import type { SubtitleStyleItem } from "../api/styles";
import { formatClock } from "../format";
import { Button } from "./Button";
import { inputClass } from "./Field";
import { SubtitleCheckPanel } from "./SubtitleCheckPanel";

interface SubtitleEditorProps {
  clip: ClipDetail;
  startMs: number;
  endMs: number;
  playheadMs: number;
  styles: SubtitleStyleItem[];
  subtitles: ClipSubtitlesResponse | null;
  segments: TranscriptSegment[];
  disabled: boolean;
  saving: boolean;
  translating: boolean;
  sourceDeleted?: boolean;
  transcribingClip?: boolean;
  subtitlePosition?: { xPct: number; yPct: number };
  onSeek: (ms: number) => void;
  onListen: (ms: number) => void;
  onSelectStyle: (styleId: number) => void;
  onSelectLanguage: (lang: "source" | "id") => void;
  onRetranslate: () => void;
  onChangeOverrides: (next: SubtitleOverrides) => void;
  onPositionDraft?: (pos: { xPct: number; yPct: number }) => void;
  onPositionCommit?: (pos: { xPct: number; yPct: number }) => void;
  onResetPosition?: () => void;
  onToggleEnabled?: (enabled: boolean) => void;
  onTranscribeClip?: () => void;
  onSaveTranslatedLines: (next: TranslatedLineItem[]) => void;
}

function emptyOverrides(): SubtitleOverrides {
  return { words: {}, line_breaks_after_word_ids: [] };
}

/** Di luar komponen supaya hanya jalan saat form muncul, bukan di setiap render. */
const reveal = (el: HTMLElement | null) => el?.scrollIntoView({ block: "nearest" });

function StyleThumbnail({ style }: { style: SubtitleStyleItem }) {
  const isWord = style.mode === "word_highlight";
  return (
    <div
      className="relative flex h-14 w-full items-center justify-center overflow-hidden rounded-input border border-border bg-black px-2"
      aria-hidden="true"
    >
      <div
        className="w-full truncate text-center text-xs font-bold leading-tight"
        style={{
          fontFamily: `${style.font_family}, sans-serif`,
          color: style.primary_color,
          textTransform: style.uppercase ? "uppercase" : undefined,
          textShadow:
            style.outline_width > 0
              ? `-1px -1px 0 ${style.outline_color}, 1px -1px 0 ${style.outline_color}, -1px 1px 0 ${style.outline_color}, 1px 1px 0 ${style.outline_color}`
              : undefined,
        }}
      >
        <span>Halo </span>
        <span style={{ color: isWord ? style.highlight_color : style.primary_color }}>dunia</span>
      </div>
      <div
        className="absolute inset-x-1 h-px bg-primary/45"
        style={{ top: `${style.position_pct}%` }}
      />
    </div>
  );
}

export function SubtitleEditor({
  clip,
  startMs,
  endMs,
  playheadMs,
  styles,
  subtitles,
  segments,
  disabled,
  translating,
  saving,
  sourceDeleted = false,
  transcribingClip = false,
  subtitlePosition,
  onSeek,
  onListen,
  onSelectStyle,
  onSelectLanguage,
  onRetranslate,
  onChangeOverrides,
  onPositionDraft,
  onPositionCommit,
  onResetPosition,
  onToggleEnabled,
  onTranscribeClip,
  onSaveTranslatedLines,
}: SubtitleEditorProps) {
  const overrides = clip.subtitle_overrides ?? emptyOverrides();
  const subtitlesEnabled = overrides.enabled !== false;
  const controlsDisabled = disabled || !subtitlesEnabled;
  const activeStyle = useMemo(
    () => styles.find((s) => s.id === clip.subtitle_style_id) ?? null,
    [clip.subtitle_style_id, styles],
  );
  const defaultY = activeStyle?.position_pct ?? 70;
  const posX = subtitlePosition?.xPct ?? overrides.position_x_pct ?? 50;
  const posY = subtitlePosition?.yPct ?? overrides.position_y_pct ?? defaultY;
  const hasCustomPosition =
    overrides.position_x_pct != null || overrides.position_y_pct != null;

  const withPos = (next: SubtitleOverrides): SubtitleOverrides => ({
    ...next,
    ...(overrides.enabled === false ? { enabled: false } : {}),
    ...(overrides.position_x_pct != null ? { position_x_pct: overrides.position_x_pct } : {}),
    ...(overrides.position_y_pct != null ? { position_y_pct: overrides.position_y_pct } : {}),
  });

  const breaksSet = useMemo(
    () => new Set(overrides.line_breaks_after_word_ids),
    [overrides.line_breaks_after_word_ids],
  );

  const rawWordsInRange = useMemo(() => {
    const map = new Map<number, TranscriptWord>();
    for (const seg of segments) {
      for (const w of seg.words) {
        if (w.end_ms > startMs && w.start_ms < endMs) {
          map.set(w.id, w);
        }
      }
    }
    return [...map.values()].sort((a, b) => a.start_ms - b.start_ms || a.id - b.id);
  }, [endMs, segments, startMs]);

  const rawWordById = useMemo(() => {
    const map = new Map<number, TranscriptWord>();
    for (const w of rawWordsInRange) map.set(w.id, w);
    return map;
  }, [rawWordsInRange]);

  const hiddenWords = useMemo(
    () => rawWordsInRange.filter((w) => overrides.words[String(w.id)] === ""),
    [overrides.words, rawWordsInRange],
  );

  const [selectedWordId, setSelectedWordId] = useState<number | null>(null);
  const [wordDraftText, setWordDraftText] = useState("");
  const [translatedEdits, setTranslatedEdits] = useState<Record<number, string>>({});

  const selectedRawWord = selectedWordId !== null ? rawWordById.get(selectedWordId) ?? null : null;
  const selectedKey = selectedWordId !== null ? String(selectedWordId) : "";
  const selectedOverride = selectedWordId !== null ? overrides.words[selectedKey] : undefined;
  const selectedIsHidden = selectedOverride === "";
  const selectedHasBreak = selectedWordId !== null && breaksSet.has(selectedWordId);

  const hasOverrides =
    Object.keys(overrides.words).length > 0 || overrides.line_breaks_after_word_ids.length > 0;

  const canTranslate = (clip.detected_language ?? "id") !== "id";

  const openWordEditor = (wordId: number, currentDisplayText: string) => {
    setSelectedWordId(wordId);
    const raw = rawWordById.get(wordId);
    const ov = overrides.words[String(wordId)];
    setWordDraftText(ov === "" ? (raw?.word ?? "") : currentDisplayText);
  };

  const commitWords = (changes: { word_id: number; text: string }[]) => {
    const nextWords = { ...overrides.words };
    for (const { word_id, text } of changes) {
      const cleaned = text.trim();
      if (cleaned && cleaned === rawWordById.get(word_id)?.word) {
        delete nextWords[String(word_id)];
      } else {
        nextWords[String(word_id)] = cleaned;
      }
    }
    onChangeOverrides(withPos({ words: nextWords, line_breaks_after_word_ids: overrides.line_breaks_after_word_ids }));
  };

  const toggleHideWord = (wordId: number) => {
    const key = String(wordId);
    const nextWords = { ...overrides.words };
    if (nextWords[key] === "") {
      delete nextWords[key];
      const raw = rawWordById.get(wordId);
      if (raw) setWordDraftText(raw.word);
    } else {
      nextWords[key] = "";
    }
    onChangeOverrides(withPos({ words: nextWords, line_breaks_after_word_ids: overrides.line_breaks_after_word_ids }));
  };

  const toggleLineBreak = (wordId: number) => {
    const nextBreaks = breaksSet.has(wordId)
      ? overrides.line_breaks_after_word_ids.filter((id) => id !== wordId)
      : [...overrides.line_breaks_after_word_ids, wordId];
    onChangeOverrides(withPos({ words: overrides.words, line_breaks_after_word_ids: nextBreaks }));
  };

  const resetSingleWord = (wordId: number) => {
    const nextWords = { ...overrides.words };
    delete nextWords[String(wordId)];
    const nextBreaks = overrides.line_breaks_after_word_ids.filter((id) => id !== wordId);
    onChangeOverrides(withPos({ words: nextWords, line_breaks_after_word_ids: nextBreaks }));
    const raw = rawWordById.get(wordId);
    if (raw) setWordDraftText(raw.word);
  };

  const handleSubmitWord = (e: FormEvent) => {
    e.preventDefault();
    if (selectedWordId === null || disabled) return;
    commitWords([{ word_id: selectedWordId, text: wordDraftText }]);
  };

  const lines = subtitles?.lines ?? [];
  const translatedLines = clip.translated_lines ?? [];

  const selectedInLines = lines.some((line) => line.words.some((w) => w.word_id === selectedWordId));
  // tampil di bawah baris katanya; kata yang disembunyikan tidak punya baris, jadi formnya di atas daftar
  const wordForm = selectedWordId !== null && (
    <form
      ref={reveal}
      onSubmit={handleSubmitWord}
      className="w-full space-y-2 rounded-card border border-primary/60 bg-bg p-3"
      aria-label="Edit kata terpilih"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="font-medium text-text">
          Kata asli: <code className="rounded bg-surface px-1.5 py-0.5 font-mono text-text">{selectedRawWord?.word ?? selectedWordId}</code>
          {selectedRawWord?.confidence !== null && selectedRawWord?.confidence !== undefined && (
            <span className="ml-2 text-muted">
              (confidence {Math.round(selectedRawWord.confidence * 100)}%)
            </span>
          )}
        </span>
        <button
          type="button"
          onClick={() => setSelectedWordId(null)}
          className="text-muted hover:text-text"
        >
          Tutup ✕
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="edit-word-input" className="sr-only">
          Teks kata pengganti
        </label>
        <input
          id="edit-word-input"
          type="text"
          maxLength={100}
          disabled={controlsDisabled}
          value={wordDraftText}
          onChange={(e) => setWordDraftText(e.target.value)}
          className={`${inputClass} min-w-40 flex-1`}
        />
        <Button type="submit" variant="primary" className="px-2.5" disabled={controlsDisabled}>
          Simpan kata
        </Button>
        <Button className="px-2.5" disabled={controlsDisabled} onClick={() => toggleHideWord(selectedWordId)}>
          {selectedIsHidden ? "Tampilkan kembali" : "Sembunyikan"}
        </Button>
        <Button
          className="px-2.5"
          aria-pressed={selectedHasBreak}
          disabled={controlsDisabled}
          onClick={() => toggleLineBreak(selectedWordId)}
        >
          {selectedHasBreak ? "Hapus pemisah ↵" : "Pemisah baris ↵"}
        </Button>
        <Button className="px-2.5" disabled={controlsDisabled} onClick={() => resetSingleWord(selectedWordId)}>
          Reset kata
        </Button>
      </div>
    </form>
  );

  const commitTranslatedLine = (idx: number, nextText: string) => {
    const cleaned = nextText.trim();
    if (!translatedLines[idx] || !cleaned || cleaned === translatedLines[idx].text) return;
    const next = translatedLines.map((line, i) => (i === idx ? { ...line, text: cleaned } : line));
    onSaveTranslatedLines(next);
  };

  return (
    <div className="space-y-4">
      <section
        className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-border bg-bg p-3"
        aria-labelledby="sub-enable-heading"
      >
        <div className="min-w-0">
          <h2 id="sub-enable-heading" className="text-xs font-medium text-text">
            Subtitle di video
          </h2>
          <p className="text-xs text-muted">
            {subtitlesEnabled
              ? "Subtitle tampil di pratinjau dan dibakar ke video hasil render."
              : "Tanpa subtitle: pratinjau dan hasil render bersih tanpa teks subtitle."}
          </p>
        </div>
        <div
          className="inline-flex rounded-input border border-border bg-surface p-0.5"
          role="group"
          aria-label="Status subtitle di video"
        >
          <button
            type="button"
            disabled={disabled || !onToggleEnabled}
            aria-pressed={subtitlesEnabled}
            onClick={() => onToggleEnabled?.(true)}
            className={`min-h-8 rounded px-2.5 text-xs font-medium transition ${
              subtitlesEnabled ? "bg-text text-bg" : "text-muted hover:text-text"
            }`}
          >
            Aktif
          </button>
          <button
            type="button"
            disabled={disabled || !onToggleEnabled}
            aria-pressed={!subtitlesEnabled}
            onClick={() => onToggleEnabled?.(false)}
            className={`min-h-8 rounded px-2.5 text-xs font-medium transition ${
              !subtitlesEnabled ? "bg-text text-bg" : "text-muted hover:text-text"
            }`}
          >
            Tanpa subtitle
          </button>
        </div>
      </section>

      <div className={subtitlesEnabled ? "space-y-5" : "space-y-5 opacity-60"}>
      <section className="space-y-3 rounded-card border border-border bg-bg p-3" aria-labelledby="sub-pos-heading">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 id="sub-pos-heading" className="text-xs font-medium text-text">
              Posisi Subtitle (Klip ini)
            </h2>
            <p className="text-xs text-muted">
              {hasCustomPosition
                ? `Kustom (X ${posX}%, Y ${posY}%)`
                : `Mengikuti gaya (X ${posX}%, Y ${posY}%)`}
              . Seret teks subtitle langsung di pratinjau 9:16 atau atur slider di sini.
            </p>
          </div>
          <Button
            className="min-h-8 text-xs"
            disabled={controlsDisabled || !hasCustomPosition}
            onClick={() => {
              if (onResetPosition) {
                onResetPosition();
              } else {
                onChangeOverrides({
                  words: overrides.words,
                  line_breaks_after_word_ids: overrides.line_breaks_after_word_ids,
                  ...(overrides.enabled === false ? { enabled: false } : {}),
                });
              }
            }}
          >
            Reset ke posisi gaya
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="sub-pos-x" className="text-muted">
                Posisi horizontal (X)
              </label>
              <span className="font-mono text-text tabular-nums">{posX}%</span>
            </div>
            <input
              id="sub-pos-x"
              type="range"
              min={10}
              max={90}
              step={1}
              disabled={controlsDisabled}
              value={posX}
              onChange={(e) => {
                const next = { xPct: Number(e.target.value), yPct: posY };
                onPositionDraft?.(next);
              }}
              onPointerUp={(e) => {
                const next = { xPct: Number((e.target as HTMLInputElement).value), yPct: posY };
                onPositionCommit?.(next);
              }}
              onKeyUp={(e) => {
                const next = { xPct: Number((e.target as HTMLInputElement).value), yPct: posY };
                onPositionCommit?.(next);
              }}
              className="w-full accent-primary"
            />
          </div>

          <div className="space-y-1">
            <div className="flex items-center justify-between text-xs">
              <label htmlFor="sub-pos-y" className="text-muted">
                Posisi vertikal (Y)
              </label>
              <span className="font-mono text-text tabular-nums">{posY}%</span>
            </div>
            <input
              id="sub-pos-y"
              type="range"
              min={5}
              max={95}
              step={1}
              disabled={controlsDisabled}
              value={posY}
              onChange={(e) => {
                const next = { xPct: posX, yPct: Number(e.target.value) };
                onPositionDraft?.(next);
              }}
              onPointerUp={(e) => {
                const next = { xPct: posX, yPct: Number((e.target as HTMLInputElement).value) };
                onPositionCommit?.(next);
              }}
              onKeyUp={(e) => {
                const next = { xPct: posX, yPct: Number((e.target as HTMLInputElement).value) };
                onPositionCommit?.(next);
              }}
              className="w-full accent-primary"
            />
          </div>
        </div>
      </section>

      <section className="space-y-2" aria-labelledby="sub-style-heading">
        <div className="flex items-center justify-between gap-2">
          <h2 id="sub-style-heading" className="font-medium">
            Gaya Subtitle
          </h2>
          <a href="#/settings?tab=gaya-subtitle" className="text-xs text-muted hover:text-text hover:underline">
            Kelola gaya di Pengaturan
          </a>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:max-[900px]:grid-cols-3">
          {styles.map((style) => {
            const selected = style.id === clip.subtitle_style_id;
            return (
              <button
                key={style.id}
                type="button"
                disabled={controlsDisabled}
                aria-pressed={selected}
                onClick={() => onSelectStyle(style.id)}
                className={`space-y-1.5 rounded-card border p-2 text-left transition ${
                  selected
                    ? "border-primary bg-surface-2 text-text"
                    : "border-border bg-bg text-muted hover:border-muted hover:text-text"
                }`}
              >
                <StyleThumbnail style={style} />
                <div className="min-w-0">
                  <p className="truncate text-xs font-medium text-text">{style.name}</p>
                  <p className="truncate text-xs text-muted">
                    {style.mode === "word_highlight" ? "Sorot kata" : "Kalimat"} · {style.position_pct}%
                  </p>
                </div>
              </button>
            );
          })}
        </div>
      </section>

      {canTranslate && (
        <section className="space-y-2 rounded-card border border-border bg-bg p-3" aria-labelledby="sub-lang-heading">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 id="sub-lang-heading" className="text-xs font-medium text-text">
                Bahasa Tampil
              </h2>
              <p className="text-xs text-muted">Terjemahan memakai mode kalimat.</p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-input border border-border bg-surface p-0.5" role="group" aria-label="Bahasa Tampil">
                <button
                  type="button"
                  disabled={controlsDisabled || translating}
                  aria-pressed={clip.subtitle_language === "source"}
                  onClick={() => onSelectLanguage("source")}
                  className={`min-h-8 rounded px-2.5 text-xs font-medium ${
                    clip.subtitle_language === "source"
                      ? "border border-primary bg-surface-2 text-text"
                      : "border border-transparent text-muted hover:text-text"
                  }`}
                >
                  Asli ({clip.detected_language ?? "en"})
                </button>
                <button
                  type="button"
                  disabled={controlsDisabled || translating}
                  aria-pressed={clip.subtitle_language === "id"}
                  onClick={() => onSelectLanguage("id")}
                  className={`min-h-8 rounded px-2.5 text-xs font-medium ${
                    clip.subtitle_language === "id"
                      ? "border border-primary bg-surface-2 text-text"
                      : "border border-transparent text-muted hover:text-text"
                  }`}
                >
                  {translating ? "Menerjemahkan…" : "Indonesia"}
                </button>
              </div>
              {clip.subtitle_language === "id" && (
                <Button disabled={controlsDisabled || translating} onClick={onRetranslate}>
                  Terjemahkan ulang
                </Button>
              )}
            </div>
          </div>
        </section>
      )}

      {clip.subtitle_language === "id" ? (
        <section className="space-y-2" aria-labelledby="translated-lines-heading">
          <h2 id="translated-lines-heading" className="font-medium">
            Baris Subtitle (Indonesia)
          </h2>
          {translating ? (
            <p className="text-sm text-muted">Menyiapkan terjemahan subtitle…</p>
          ) : translatedLines.length === 0 ? (
            <p className="rounded-input border border-border bg-bg p-3 text-sm text-muted">
              Belum ada baris terjemahan untuk klip ini.
            </p>
          ) : (
            <ul className="space-y-2">
              {translatedLines.map((line, idx) => {
                const draftVal = translatedEdits[idx] ?? line.text;
                return (
                  <li key={`${line.start_ms}-${idx}`} className="flex items-center gap-2 rounded-input border border-border bg-bg p-2">
                    <button
                      type="button"
                      onClick={() => onSeek(line.start_ms)}
                      className="shrink-0 rounded bg-surface px-2 py-1 font-mono text-xs text-muted hover:text-text tabular-nums"
                      title="Lompat ke waktu baris"
                    >
                      {formatClock(line.start_ms)}
                    </button>
                    <label htmlFor={`tr-line-${idx}`} className="sr-only">
                      Teks baris terjemahan {idx + 1}
                    </label>
                    <input
                      id={`tr-line-${idx}`}
                      type="text"
                      maxLength={300}
                      disabled={controlsDisabled}
                      value={draftVal}
                      onChange={(e) => setTranslatedEdits((prev) => ({ ...prev, [idx]: e.target.value }))}
                      onBlur={() => commitTranslatedLine(idx, draftVal)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          commitTranslatedLine(idx, draftVal);
                        }
                      }}
                      className={inputClass}
                    />
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      ) : (
        <section className="space-y-3" aria-labelledby="source-lines-heading">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 id="source-lines-heading" className="font-medium">
                Baris Subtitle
              </h2>
              <p className="text-xs text-muted">
                Klik kata untuk mengedit, menyembunyikan, atau menambah pemisah baris. Garis bawah kuning: confidence rendah (&lt; 0,6).
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {onTranscribeClip && !sourceDeleted && (
                <Button
                  disabled={controlsDisabled || transcribingClip}
                  onClick={onTranscribeClip}
                >
                  {transcribingClip ? "Mentranskrip…" : "Lengkapi transkrip"}
                </Button>
              )}
              <Button
                disabled={controlsDisabled || !hasOverrides}
                onClick={() => {
                  setSelectedWordId(null);
                  onChangeOverrides(withPos(emptyOverrides()));
                }}
              >
                Kembalikan ke transkrip asli
              </Button>
            </div>
          </div>

          {lines.length > 0 && (
            <SubtitleCheckPanel
              clipId={clip.id}
              words={rawWordById}
              overrides={overrides}
              disabled={controlsDisabled}
              saving={saving}
              onListen={sourceDeleted ? undefined : onListen}
              onAccept={(s) => {
                setSelectedWordId(null);
                commitWords(s.words);
              }}
            />
          )}

          {!selectedInLines && wordForm}

          {lines.length === 0 ? (
            <div className="space-y-2 rounded-input border border-border bg-bg p-3 text-sm text-muted">
              <p>Tidak ada kata transkrip di rentang klip ini.</p>
              {onTranscribeClip && !sourceDeleted && (
                <Button
                  variant="primary"
                  disabled={controlsDisabled || transcribingClip}
                  onClick={onTranscribeClip}
                >
                  {transcribingClip ? "Menjadwalkan transkripsi…" : "Transkrip klip ini"}
                </Button>
              )}
            </div>
          ) : (
            <ul className="space-y-2" aria-label="Baris subtitle">
              {lines.map((line, lineIdx) => (
                <li
                  key={`${line.start_ms}-${lineIdx}`}
                  className="flex flex-wrap items-center gap-2 rounded-input border border-border bg-bg p-2"
                >
                  <button
                    type="button"
                    onClick={() => onSeek(line.start_ms)}
                    className="shrink-0 rounded bg-surface px-2 py-1 font-mono text-xs text-muted hover:text-text tabular-nums"
                    title="Lompat ke awal baris"
                  >
                    {formatClock(line.start_ms)}
                  </button>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {line.words.map((w) => {
                      const raw = rawWordById.get(w.word_id);
                      const lowConf = raw?.confidence !== null && raw?.confidence !== undefined && raw.confidence < 0.6;
                      const edited = overrides.words[String(w.word_id)] !== undefined;
                      const isSelected = selectedWordId === w.word_id;
                      const isActive = playheadMs >= w.start_ms && playheadMs <= w.end_ms;
                      const hasBreak = breaksSet.has(w.word_id);
                      return (
                        <button
                          key={w.word_id}
                          type="button"
                          disabled={controlsDisabled}
                          onClick={() => {
                            openWordEditor(w.word_id, w.text);
                            onSeek(w.start_ms);
                          }}
                          title={lowConf ? "Confidence rendah (< 0,6)" : "Klik untuk mengedit kata"}
                          className={`rounded-input border px-2 py-1 text-xs transition ${
                            isSelected
                              ? "border-primary bg-surface-2 text-text"
                              : isActive
                                ? "border-primary/50 bg-surface text-text"
                                : "border-border bg-surface text-text hover:border-muted"
                          } ${lowConf ? "underline decoration-warning decoration-2 underline-offset-4" : ""}`}
                        >
                          <span>{w.text}</span>
                          {edited && <span className="ml-1 text-warning" aria-label="diedit">*</span>}
                          {hasBreak && <span className="ml-1 text-muted" aria-label="pemisah baris">↵</span>}
                        </button>
                      );
                    })}
                  </div>
                  {line.words.some((w) => w.word_id === selectedWordId) && wordForm}
                </li>
              ))}
            </ul>
          )}

          {hiddenWords.length > 0 && (
            <div className="space-y-1.5 rounded-input border border-border bg-bg p-2.5">
              <p className="text-xs font-medium text-muted">
                Kata disembunyikan ({hiddenWords.length}): klik untuk memulihkan.
              </p>
              <div className="flex flex-wrap gap-1.5">
                {hiddenWords.map((w) => (
                  <button
                    key={w.id}
                    type="button"
                    disabled={controlsDisabled}
                    onClick={() => toggleHideWord(w.id)}
                    className="rounded-input border border-dashed border-border bg-surface px-2 py-0.5 text-xs text-muted line-through hover:border-primary hover:text-text"
                  >
                    {w.word}
                  </button>
                ))}
              </div>
            </div>
          )}
        </section>
      )}
      </div>
    </div>
  );
}
