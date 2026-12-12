"""Token OAuth Akun Unggah: satu JSON per akun di keyring OS, tidak pernah di DB atau log.

Tanpa fallback `.env` (keputusan #91): Klipin hanya Windows, Credential Manager selalu ada.
"""

import json
from typing import Any

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from klipin.publishing.base import PublisherError, TokenStore
from klipin.secrets import SERVICE, keyring_available


class TokenStoreUnavailable(Exception):
    pass


def keyring_ref(platform: str, external_account_id: str) -> str:
    return f"klipin/{platform}/{external_account_id}"


def save_tokens(ref: str, tokens: dict[str, Any]) -> None:
    if not keyring_available():
        raise TokenStoreUnavailable("Keyring OS tidak tersedia, token tidak bisa disimpan.")
    keyring.set_password(SERVICE, ref, json.dumps(tokens, separators=(",", ":")))


def load_tokens(ref: str) -> dict[str, Any] | None:
    if not keyring_available():
        return None
    try:
        raw = keyring.get_password(SERVICE, ref)
    except KeyringError:
        return None
    return json.loads(raw) if raw else None


def store(ref: str) -> TokenStore:
    def save(tokens: dict[str, Any]) -> None:
        try:
            save_tokens(ref, tokens)
        except (TokenStoreUnavailable, KeyringError) as exc:
            raise PublisherError("Keyring OS tidak tersedia, token tidak bisa disimpan.") from exc

    return TokenStore(load=lambda: load_tokens(ref), save=save)


def delete_tokens(ref: str) -> None:
    if not keyring_available():
        return
    try:
        keyring.delete_password(SERVICE, ref)
    except PasswordDeleteError:
        pass
