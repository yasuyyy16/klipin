import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { saveSettings, settingsKey, useSettings } from "@/api/settings";
import { useToast } from "@/components/Toast";
import { Button } from "@/components/ui/button";

/** Jeda/Lanjutkan antrean (keputusan #85). Job yang sedang berjalan tetap diselesaikan. */
export function QueuePauseButton({ size }: { size?: "default" | "lg" }) {
  const { data } = useSettings();
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const paused = data.queue_paused;
  return (
    <Button
      variant="outline"
      size={size}
      disabled={busy}
      aria-pressed={paused}
      onClick={async () => {
        setBusy(true);
        try {
          qc.setQueryData(settingsKey, await saveSettings({ queue_paused: !paused }));
          toast(paused ? "Antrean dilanjutkan." : "Antrean dijeda. Job yang sedang berjalan tetap selesai.", "success");
        } catch (err) {
          toast(err instanceof ApiError ? err.message : "Gagal mengubah antrean.", "error");
        } finally {
          setBusy(false);
        }
      }}
    >
      {busy ? "Menyimpan…" : paused ? "Lanjutkan antrean" : "Jeda antrean"}
    </Button>
  );
}
