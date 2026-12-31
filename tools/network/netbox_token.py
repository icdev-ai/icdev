# CUI // SP-CTI
"""Encrypt the NetBox API token before it is stored (ndx-sec-01).

Uses the platform CUI key when one is configured. Without one, a random key is
kept in an owner-only file beside the data, so a copy of the database alone
does not reveal the token.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from icdev.core.paths import repo_root

from tools.security.cui_crypto import decrypt_cui, encrypt_cui

KEY_FILE = repo_root(__file__) / "data" / ".netbox_token.key"
_CUI_TAG = "[CUI_ENCRYPTED]"
_FILE_TAG = "[NB_KEYFILE]"


def _file_fernet() -> Fernet:
    if not KEY_FILE.exists():
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=KEY_FILE.parent)  # created 0600
        with os.fdopen(fd, "wb") as fh:
            fh.write(Fernet.generate_key())
        try:
            os.link(tmp, KEY_FILE)  # fails, keeping theirs, if another process won
        except FileExistsError:
            pass
        finally:
            os.unlink(tmp)
    return Fernet(KEY_FILE.read_bytes())


def is_sealed(stored: str) -> bool:
    return stored.startswith((_CUI_TAG, _FILE_TAG))


def seal(token: str) -> str:
    """Return the form of ``token`` that may be written to the database."""
    sealed = encrypt_cui(token)
    if sealed.startswith(_CUI_TAG):
        return sealed
    return _FILE_TAG + _file_fernet().encrypt(token.encode("utf-8")).decode("ascii")


def unseal(stored: str) -> str:
    """Return the token behind ``stored``; a pre-encryption row is returned as is.

    Raises ValueError when the key that sealed it is no longer available.
    """
    if not is_sealed(stored):
        return stored
    try:
        if stored.startswith(_FILE_TAG):
            return _file_fernet().decrypt(stored[len(_FILE_TAG):].encode("ascii")).decode("utf-8")
        plain = decrypt_cui(stored)
    except (InvalidToken, ValueError) as exc:
        plain, cause = stored, exc
    else:
        cause = None
    if plain == stored:  # decrypt_cui hands the ciphertext back when it has no key
        raise ValueError("The stored NetBox token cannot be decrypted. Enter it again.") from cause
    return plain
