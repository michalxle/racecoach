"""Tokeny stanowisk do podglądu w panelu: szyfrowane kluczem trzymanym poza bazą danych.

Agent loguje się nadal przez skrót tokenu (``stations.token_hash``) – odszyfrowanie nie jest potrzebne
do uwierzytelnienia. Kopia tokenu do podglądu jest szyfrowana AES-256-GCM kluczem z pliku
``station-tokens.key`` w folderze danych centrali (tworzony przy pierwszym użyciu, prawa tylko dla
właściciela tam, gdzie system na to pozwala). Identyfikator stanowiska jest danymi uwierzytelnionymi,
więc zaszyfrowanego tokenu nie da się przepiąć do innego stanowiska.

Kompromis: sama kopia bazy nie ujawnia tokenów, ale kto ma bazę i plik klucza (np. pełną kopię folderu
danych albo dostęp do konta, na którym działa centrala), może je odczytać. Instruktor zalogowany w panelu
widzi tokeny – każdy podgląd jest zapisywany w dzienniku zdarzeń.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_FILE = "station-tokens.key"


class TokenVault:
    def __init__(self, data_dir):
        self.path = Path(data_dir) / KEY_FILE
        self._key = None

    def key(self):
        if self._key is None:
            if self.path.exists():
                self._key = base64.b64decode(self.path.read_text(encoding="ascii").strip())
            else:
                key = AESGCM.generate_key(bit_length=256)
                self.path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="ascii") as f:
                    f.write(base64.b64encode(key).decode("ascii"))
                self._key = key
            if len(self._key) != 32:
                raise RuntimeError("Uszkodzony plik klucza tokenów stanowisk")
        return self._key

    def encrypt(self, station_id, token):
        nonce = os.urandom(12)
        sealed = AESGCM(self.key()).encrypt(nonce, token.encode("utf-8"), station_id.encode("utf-8"))
        return base64.b64encode(nonce + sealed).decode("ascii")

    def decrypt(self, station_id, value):
        raw = base64.b64decode(value)
        return AESGCM(self.key()).decrypt(raw[:12], raw[12:], station_id.encode("utf-8")).decode("utf-8")
