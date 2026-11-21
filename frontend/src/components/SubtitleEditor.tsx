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

interface SubtitleEditorProps {
  clip: ClipDetail;
  startMs: number;
  endMs: number;
  playheadMs: number;
  styles: SubtitleStyleItem[];
  subtitles: ClipSubtitlesResponse | null;
  segments: TranscriptSegment[];
  disabled: boolean;
  translating: boolean;
  onSeek: (ms: number) => void;
  onSelectStyle: (styleId: number) => void;
  onSelectLanguage: (lang: "source" | "id") => void;
  onRetranslate: () => void;
  onChangeOverrides: (next: SubtitleOverrides) => void;
  onSaveTranslatedLines: (next: TranslatedLineItem[]) => void;
}

function emptyOverrides(): SubtitleOverrides {
  return { words: {}, line_breaks_after_word_ids: [] };
}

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
  onSeek,
  onSelectStyle,
  onSelectLanguage,
  onRetranslate,
  onChangeOverrides,
  onSaveTranslatedLines,
}: SubtitleEditorProps) {
  const overrides = clip.subtitle_overrides ?? emptyOverrides();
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

  const commitWordText = (wordId: number, nextValue: string) => {
    const cleaned = nextValue.trim();
    const raw = rawWordById.get(wordId);
    const nextWords = { ...overrides.words };
    if (!cleaned) {
      nextWords[String(wordId)] = "";
    } else if (raw && cleaned === raw.word) {
      delete nextWords[String(wordId)];
    } else {
      nextWords[String(wordId)] = cleaned;
    }
    onChangeOverrides({ words: nextWords, line_breaks_after_word_ids: overrides.line_breaks_after_word_ids });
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
    onChangeOverrides({ words: nextWords, line_breaks_after_word_ids: overrides.line_breaks_after_word_ids });
  };

  const toggleLineBreak = (wordId: number) => {
    const nextBreaks = breaksSet.has(wordId)
      ? overrides.line_breaks_after_word_ids.filter((id) => id !== wordId)
      : [...overrides.line_breaks_after_word_ids, wordId];
    onChangeOverrides({ words: overrides.words, line_breaks_after_word_ids: nextBreaks });
  };

  const resetSingleWord = (wordId: number) => {
    const nextWords = { ...overrides.words };
    delete nextWords[String(wordId)];
    const nextBreaks = overrides.line_breaks_after_word_ids.filter((id) => id !== wordId);
    onChangeOverrides({ words: nextWords, line_breaks_after_word_ids: nextBreaks });
    const raw = rawWordById.get(wordId);
    if (raw) setWordDraftText(raw.word);
  };

  const handleSubmitWord = (e: FormEvent) => {
    e.preventDefault();
    if (selectedWordId === null || disabled) return;
    commitWordText(selectedWordId, wordDraftText);
  };

  const lines = subtitles?.lines ?? [];
  const translatedLines = clip.translated_lines ?? [];

  const commitTranslatedLine = (idx: number, nextText: string) => {
    const cleaned = nextText.trim();
    if (!translatedLines[idx] || !cleaned || cleaned === translatedLines[idx].text) return;
    const next = translatedLines.map((line, i) => (i === idx ? { ...line, text: cleaned } : line));
    onSaveTranslatedLines(next);
  };

  return (
    <div className="space-y-5">
      <section className="space-y-2" aria-labelledby="sub-style-heading">
        <div className="flex items-center justify-between gap-2">
          <h2 id="sub-style-heading" className="font-medium">
            Gaya Subtitle
          </h2>
          <a href="#/settings?tab=gaya-subtitle" className="text-xs text-muted hover:text-text hover:underline">
            Kelola gaya di Pengaturan
          </a>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          {styles.map((style) => {
            const selected = style.id === clip.subtitle_style_id;
            return (
              <button
                key={style.id}
                type="button"
                disabled={disabled}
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
                  disabled={disabled || translating}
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
                  disabled={disabled || translating}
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
                <Button disabled={disabled || translating} onClick={onRetranslate}>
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
                      disabled={disabled}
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
            <Button
              disabled={disabled || !hasOverrides}
              onClick={() => {
                setSelectedWordId(null);
                onChangeOverrides(emptyOverrides());
              }}
            >
              Kembalikan ke transkrip asli
            </Button>
          </div>

          {selectedWordId !== null && (
            <form
              onSubmit={handleSubmitWord}
              className="space-y-2 rounded-card border border-primary/60 bg-bg p-3"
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
                  disabled={disabled}
                  value={wordDraftText}
                  onChange={(e) => setWordDraftText(e.target.value)}
                  className={`${inputClass} min-w-40 flex-1`}
                />
                <Button type="submit" variant="primary" disabled={disabled}>
                  Simpan kata
                </Button>
                <Button disabled={disabled} onClick={() => toggleHideWord(selectedWordId)}>
                  {selectedIsHidden ? "Tampilkan kembali" : "Sembunyikan"}
                </Button>
                <Button
                  aria-pressed={selectedHasBreak}
                  disabled={disabled}
                  onClick={() => toggleLineBreak(selectedWordId)}
                >
                  {selectedHasBreak ? "Hapus pemisah ↵" : "Pemisah baris ↵"}
                </Button>
                <Button disabled={disabled} onClick={() => resetSingleWord(selectedWordId)}>
                  Reset kata
                </Button>
              </div>
            </form>
          )}

          {lines.length === 0 ? (
            <p className="rounded-input border border-border bg-bg p-3 text-sm text-muted">
              Tidak ada kata transkrip di rentang klip ini.
            </p>
          ) : (
            <ul className="space-y-2">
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
                          disabled={disabled}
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
                    disabled={disabled}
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
  );
}
