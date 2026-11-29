import { useCallback, useEffect, useRef, useState } from "react";
import type { EditState } from "./ops";

export interface EditDraft extends EditState {
  clipId: number;
}

const SAVE_DELAY_MS = 500;
const HISTORY_LIMIT = 100;
/** perubahan beruntun dari slider digabung jadi satu langkah Urungkan */
const COALESCE_MS = 800;

interface History {
  undo: EditState[];
  redo: EditState[];
}

const EMPTY: History = { undo: [], redo: [] };

const signature = (s: EditState) =>
  JSON.stringify([
    s.segments, s.sourceVolumePct, s.layers.map((l) => ({ ...l, asset: l.asset.id, id: 0 })), s.texts,
  ]);

const snapshot = (s: EditState): EditState => ({
  segments: s.segments, layers: s.layers, sourceVolumePct: s.sourceVolumePct, texts: s.texts,
});

/**
 * Keadaan editor per Klip: pratinjau berubah seketika, penyimpanan ditunda sebentar dan
 * dikirim berurutan, plus riwayat Urungkan/Ulangi. Setelah tersimpan, draf dibuang sehingga
 * data server menjadi sumber kebenaran lagi.
 */
export function useClipEdit(
  server: EditDraft | null,
  /** panggil `done` setelah data server terbaru terpasang, termasuk saat dicoba ulang */
  save: (draft: EditDraft, done: () => void) => Promise<boolean>,
) {
  const [draft, setDraft] = useState<EditDraft | null>(null);
  const [histories, setHistories] = useState<Record<number, History>>({});
  const state = draft && server && draft.clipId === server.clipId ? draft : server;

  const current = useRef<EditDraft | null>(state);
  const dragBase = useRef<EditDraft | null>(null);
  const pending = useRef<EditDraft | null>(null);
  const chain = useRef<Promise<boolean>>(Promise.resolve(true));
  const timer = useRef<number | undefined>(undefined);
  const lastPush = useRef(0);
  const saveRef = useRef(save);

  useEffect(() => {
    current.current = state;
    saveRef.current = save;
  });

  /** Kirim perubahan tertunda; hasilnya false bila penyimpanan terakhir gagal. */
  const flush = useCallback((): Promise<boolean> => {
    window.clearTimeout(timer.current);
    const next = pending.current;
    pending.current = null;
    if (next) {
      chain.current = chain.current.then(() =>
        saveRef.current(next, () => setDraft((latest) => (latest === next ? null : latest))),
      );
    }
    return chain.current;
  }, []);

  const schedule = useCallback(
    (next: EditDraft) => {
      if (pending.current && pending.current.clipId !== next.clipId) void flush();
      pending.current = next;
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => void flush(), SAVE_DELAY_MS);
    },
    [flush],
  );

  useEffect(() => () => void flush(), [flush]);

  const show = useCallback((next: EditDraft) => {
    current.current = next;
    setDraft(next);
  }, []);

  const update = useCallback(
    (next: EditState, commit = true, coalesce = false) => {
      const before = current.current;
      if (!before) return;
      const value: EditDraft = { ...snapshot(next), clipId: before.clipId };
      if (!commit) {
        if (dragBase.current?.clipId !== before.clipId) dragBase.current = before;
        show(value);
        return;
      }
      const base = dragBase.current?.clipId === before.clipId ? dragBase.current : before;
      dragBase.current = null;
      if (signature(base) === signature(value)) {
        show(base);
        return;
      }
      show(value);
      const merge = coalesce && Date.now() - lastPush.current < COALESCE_MS;
      lastPush.current = coalesce ? Date.now() : 0;
      setHistories((all) => {
        const history = all[value.clipId] ?? EMPTY;
        const undo = merge && history.undo.length > 0
          ? history.undo
          : [...history.undo, snapshot(base)].slice(-HISTORY_LIMIT);
        return { ...all, [value.clipId]: { undo, redo: [] } };
      });
      schedule(value);
    },
    [schedule, show],
  );

  const cancelDrag = useCallback(() => {
    if (dragBase.current) show(dragBase.current);
    dragBase.current = null;
  }, [show]);

  const history = (server && histories[server.clipId]) || EMPTY;

  const step = useCallback(
    (direction: "undo" | "redo") => {
      const now = current.current;
      if (!now) return;
      const entry = history[direction][history[direction].length - 1];
      if (!entry) return;
      const value: EditDraft = { ...entry, clipId: now.clipId };
      const other = direction === "undo" ? "redo" : "undo";
      lastPush.current = 0;
      setHistories((all) => ({
        ...all,
        [now.clipId]: {
          ...history,
          [direction]: history[direction].slice(0, -1),
          [other]: [...history[other], snapshot(now)],
        } as History,
      }));
      show(value);
      schedule(value);
    },
    [history, schedule, show],
  );

  /** Data server diganti dari luar editor (mis. Layout Tersimpan): buang draf & riwayat Klip itu. */
  const reset = useCallback((clipId: number) => {
    // simpan otomatis yang tertunda membawa draf lama: jangan sampai menimpa data baru
    if (pending.current?.clipId === clipId) {
      window.clearTimeout(timer.current);
      pending.current = null;
    }
    dragBase.current = null;
    setDraft((latest) => (latest?.clipId === clipId ? null : latest));
    setHistories((all) => {
      const rest = { ...all };
      delete rest[clipId];
      return rest;
    });
  }, []);

  const undo = useCallback(() => step("undo"), [step]);
  const redo = useCallback(() => step("redo"), [step]);

  return {
    state, update, cancelDrag, flush, reset, undo, redo,
    canUndo: history.undo.length > 0,
    canRedo: history.redo.length > 0,
  };
}
