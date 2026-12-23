export interface GoogleClient {
  client_id: string;
  client_secret: string;
}

/** Isi file "Download JSON" Google Cloud; `null` bila bukan client jenis Desktop app. */
export function readGoogleClientFile(text: string): GoogleClient | null {
  try {
    const { client_id, client_secret } = JSON.parse(text).installed;
    return typeof client_id === "string" && typeof client_secret === "string" ? { client_id, client_secret } : null;
  } catch {
    return null;
  }
}
