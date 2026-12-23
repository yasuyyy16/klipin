// File JSON client OAuth dari Google Cloud (K-112). Jalankan: `pnpm test:unit`.
import assert from "node:assert/strict";
import { test } from "node:test";

import { readGoogleClientFile } from "../src/lib/googleClient.ts";

const installed = {
  client_id: "928-abc.apps.googleusercontent.com", project_id: "contoh", client_secret: "rahasia-uji",
  auth_uri: "https://accounts.google.com/o/oauth2/auth", redirect_uris: ["http://localhost"],
};

test("client Desktop: hanya client ID dan secret yang diambil", () => {
  assert.deepEqual(readGoogleClientFile(JSON.stringify({ installed })),
    { client_id: installed.client_id, client_secret: installed.client_secret });
});

test("file lain ditolak", () => {
  const { client_secret, ...tanpaSecret } = installed;
  for (const text of ["", "bukan json", "null", "[]", "{}", JSON.stringify({ web: installed }),
    JSON.stringify({ installed: null }), JSON.stringify({ installed: tanpaSecret }),
    JSON.stringify({ installed: { ...installed, client_id: 5 } }),
    JSON.stringify({ type: "service_account", client_id: "1", private_key: client_secret })]) {
    assert.equal(readGoogleClientFile(text), null, text);
  }
});
