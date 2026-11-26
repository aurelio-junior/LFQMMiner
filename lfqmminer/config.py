"""Configurações e pastas do programa.

Pastas (Windows):
  %APPDATA%\\LFQMMiner\\               configurações, chaves, cache da IA
  Documentos\\LFQMMiner\\Resultados\\   planilhas geradas (uma pasta por extração)

As chaves de API ficam cifradas com a proteção de dados do próprio Windows
(DPAPI): só o mesmo usuário, no mesmo computador, consegue ler. Em outros
sistemas ficam num arquivo com permissão só do dono.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP = "LFQMMiner"
VERSION = "1.0.0"


def data_dir() -> Path:
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / APP
    d.mkdir(parents=True, exist_ok=True)
    return d


def default_output_dir() -> Path:
    docs = Path.home() / "Documents"
    if not docs.exists():
        docs = Path.home() / "Documentos" if (Path.home() / "Documentos").exists() else Path.home()
    d = docs / APP / "Resultados"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Settings:
    order: list[str] = field(default_factory=lambda: ["nvidia", "mistral", "openrouter", "github"])
    models: dict[str, str] = field(default_factory=dict)  # vazio = escolha automática
    output_dir: str = ""
    crossref: bool = True
    crossref_email: str = ""
    use_ai: bool = True
    ocr_scanned_pages: bool = True
    include_non_isolated_sheet: bool = True
    workers: int = 2

    @classmethod
    def load(cls) -> "Settings":
        p = data_dir() / "configuracoes.json"
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            s = cls()
            for k, v in raw.items():
                if hasattr(s, k):
                    setattr(s, k, v)
            return s
        except Exception:
            return cls()

    def save(self) -> None:
        p = data_dir() / "configuracoes.json"
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    @property
    def out(self) -> Path:
        d = Path(self.output_dir) if self.output_dir else default_output_dir()
        d.mkdir(parents=True, exist_ok=True)
        return d


# ---------------------------------------------------------------------------
# Chaves (cifradas)
# ---------------------------------------------------------------------------

def _dpapi(data: bytes, encrypt: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = BLOB()
    crypt32 = ctypes.windll.crypt32
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out))
    if not ok:
        raise OSError("DPAPI falhou")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _protect(text: str) -> str:
    raw = text.encode("utf-8")
    if sys.platform.startswith("win"):
        try:
            return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode()
        except Exception:
            pass
    return "plain:" + base64.b64encode(raw).decode()


def _unprotect(text: str) -> str:
    kind, _, b64 = text.partition(":")
    raw = base64.b64decode(b64.encode())
    if kind == "dpapi":
        return _dpapi(raw, False).decode("utf-8")
    return raw.decode("utf-8")


def load_keys() -> dict[str, str]:
    p = data_dir() / "chaves.json"
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return {k: _unprotect(v) for k, v in raw.items() if v}
    except Exception:
        return {}


def save_keys(keys: dict[str, str]) -> None:
    p = data_dir() / "chaves.json"
    current = load_keys()
    current.update({k: v.strip() for k, v in keys.items() if v is not None})
    data = {k: _protect(v) for k, v in current.items() if v}
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def masked(key: str) -> str:
    if not key:
        return ""
    return key[:4] + "…" + key[-4:] if len(key) > 10 else "…"
