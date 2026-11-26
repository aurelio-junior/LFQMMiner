"""Cliente único para IA online gratuita com modelos open source.

Provedores (todos com API no formato OpenAI /chat/completions):
  * NVIDIA build.nvidia.com  - grátis, ~40 pedidos/min, modelos abertos grandes
  * Mistral (modo grátis)    - sem cartão; só modelos de pesos abertos aqui
  * OpenRouter (:free)       - modelos ":free" (50 pedidos/dia sem compra)
  * GitHub Models            - token do GitHub; limite baixo por pedido

O roteador escolhe o primeiro provedor disponível que caiba no pedido,
respeita limites por minuto/dia, passa para o próximo em caso de limite
(429), erro ou chave inválida, e guarda respostas em cache (rodar de novo o
mesmo artigo não gasta cota).

Só modelos de PESOS ABERTOS são aceitos (filtro OPEN_WEIGHT_RE).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OPEN_WEIGHT_RE = re.compile(
    r"(llama|qwen|deepseek|mistral-small|mistral-nemo|open-mistral|mixtral|magistral-small|devstral|ministral|"
    r"gemma|glm|kimi|gpt-oss|nemotron|phi-?\d|olmo|granite|hermes|minimax|pixtral|seed-oss|internlm|ernie|"
    r"hunyuan|jamba|yi-|falcon|smollm|command-r7b|aya)",
    re.I,
)

PROVIDERS: dict[str, dict[str, Any]] = {
    "nvidia": {
        "label": "NVIDIA (build.nvidia.com)",
        "base": "https://integrate.api.nvidia.com/v1",
        "models_url": "https://integrate.api.nvidia.com/v1/models",
        "rpm": 35, "rpd": 0, "max_input_tokens": 30000,
        "prefs": [r"qwen/qwen3.*(235b|480b|next|coder).*instruct", r"deepseek-ai/deepseek-v3", r"moonshotai/kimi-k2",
                  r"openai/gpt-oss-120b", r"z-ai/glm|zai-org/glm", r"meta/llama-4-maverick", r"qwen/qwen3",
                  r"meta/llama-3\.3-70b-instruct", r"mistralai/mistral-small", r"nvidia/.*nemotron.*(49b|70b|super)"],
        "vision_prefs": [r"meta/llama-4-maverick", r"qwen/.*vl", r"google/gemma-3", r"nvidia/.*nemotron.*vl",
                         r"meta/llama-3\.2-90b-vision", r"microsoft/phi-4-multimodal"],
        "signup": "https://build.nvidia.com", "key_hint": "nvapi-...",
    },
    "mistral": {
        "label": "Mistral (modo grátis)",
        "base": "https://api.mistral.ai/v1",
        "models_url": "https://api.mistral.ai/v1/models",
        "rpm": 50, "rpd": 0, "max_input_tokens": 30000, "json_mode": True,
        "prefs": [r"^mistral-small-latest$", r"^magistral-small", r"^open-mistral-nemo", r"^ministral-8b",
                  r"^devstral-small"],
        "vision_prefs": [r"^mistral-small-latest$", r"^pixtral-12b"],
        "signup": "https://console.mistral.ai", "key_hint": "chave do console Mistral",
    },
    "openrouter": {
        "label": "OpenRouter (modelos :free)",
        "base": "https://openrouter.ai/api/v1",
        "models_url": "https://openrouter.ai/api/v1/models",
        "rpm": 16, "rpd": 45, "max_input_tokens": 30000, "free_only": True,
        "headers": {"HTTP-Referer": "https://github.com/aurelio-junior/LFQMMiner", "X-Title": "LFQMMiner"},
        "prefs": [r"deepseek/deepseek-(chat|v3).*:free", r"qwen/qwen3.*:free", r"meta-llama/llama-4.*:free",
                  r"openai/gpt-oss.*:free", r"z-ai/glm.*:free", r"moonshotai/kimi.*:free",
                  r"meta-llama/llama-3\.3-70b.*:free", r"mistralai/mistral-small.*:free", r"google/gemma-3.*:free",
                  r":free$"],
        "vision_prefs": [r"qwen/.*vl.*:free", r"meta-llama/llama-4.*:free", r"google/gemma-3.*:free",
                         r"mistralai/mistral-small-3.*:free"],
        "signup": "https://openrouter.ai/keys", "key_hint": "sk-or-...",
    },
    "github": {
        "label": "GitHub Models",
        "base": "https://models.github.ai/inference",
        "models_url": "https://models.github.ai/catalog/models",
        "rpm": 10, "rpd": 50, "max_input_tokens": 7000,
        "headers": {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"},
        "prefs": [r"deepseek/deepseek-v3", r"openai/gpt-oss-120b", r"meta/llama-4-maverick", r"meta/llama-3\.3-70b",
                  r"mistral-ai/mistral-small", r"microsoft/phi-4$", r"meta/llama-4-scout"],
        "vision_prefs": [r"meta/llama-4-maverick", r"meta/llama-4-scout", r"microsoft/phi-4-multimodal"],
        "signup": "https://github.com/settings/tokens (permissão models:read)", "key_hint": "github_pat_...",
    },
}
DEFAULT_ORDER = ["nvidia", "mistral", "openrouter", "github"]


class LLMUnavailable(Exception):
    """Nenhum provedor conseguiu responder."""


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    cached: bool = False
    seconds: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0

    @property
    def method(self) -> str:
        return f"ia:{self.provider}/{self.model}"


@dataclass
class ProviderState:
    name: str
    key: str = ""
    model: str = ""
    vision_model: str = ""
    disabled_reason: str = ""
    cooldown_until: float = 0.0
    last_calls: list[float] = field(default_factory=list)


def estimate_tokens(text: str) -> int:
    return int(len(text) / 3.3) + 20


def default_http(method: str, url: str, headers: dict, body: dict | None, timeout: float):
    """HTTP com requests (instalado com o programa)."""
    import requests

    if method == "GET":
        r = requests.get(url, headers=headers, timeout=timeout)
    else:
        r = requests.post(url, headers=headers, json=body, timeout=timeout)
    try:
        data = r.json()
    except ValueError:
        data = None
    return r.status_code, data, r.headers, r.text[:500]


class LLMRouter:
    def __init__(self, keys: dict[str, str], data_dir: Path, order: list[str] | None = None,
                 models: dict[str, str] | None = None, http=None, log=None, allow_closed_models: bool = False):
        self.http = http or default_http
        self.log = log or (lambda msg: None)
        self.order = [p for p in (order or DEFAULT_ORDER) if p in PROVIDERS]
        self.states = {p: ProviderState(p, key=(keys.get(p) or "").strip()) for p in self.order}
        for p, m in (models or {}).items():
            if p in self.states and m:
                self.states[p].model = m
        self.allow_closed = allow_closed_models
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db_lock = threading.Lock()
        self._usage_path = self.data_dir / "uso_ia.json"
        self._usage = self._load_usage()
        self._db = sqlite3.connect(str(self.data_dir / "cache_ia.sqlite"), check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS cache (k TEXT PRIMARY KEY, v TEXT, created REAL)")
        self._db.commit()
        self.calls: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    @property
    def available(self) -> list[str]:
        return [p for p in self.order if self.states[p].key and not self.states[p].disabled_reason]

    def any_available(self) -> bool:
        return bool(self.available)

    def _load_usage(self) -> dict:
        try:
            return json.loads(self._usage_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _today(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def used_today(self, p: str) -> int:
        return int(self._usage.get(self._today(), {}).get(p, 0))

    def _count(self, p: str) -> None:
        with self._lock:
            self._count_unlocked(p)

    def _count_unlocked(self, p: str) -> None:
        day = self._today()
        self._usage = {day: self._usage.get(day, {})}  # guarda só hoje
        self._usage[day][p] = self._usage[day].get(p, 0) + 1
        try:
            self._usage_path.write_text(json.dumps(self._usage), encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------------------------
    def _headers(self, p: str) -> dict:
        h = {"Authorization": f"Bearer {self.states[p].key}", "Content-Type": "application/json"}
        h.update(PROVIDERS[p].get("headers", {}))
        return h

    def list_models(self, p: str) -> list[str]:
        cfg = PROVIDERS[p]
        status, data, _, txt = self.http("GET", cfg["models_url"], self._headers(p), None, 30)
        if status in (401, 403):
            raise PermissionError(f"chave recusada ({status})")
        if status != 200 or data is None:
            raise RuntimeError(f"lista de modelos indisponível ({status}) {txt[:120]}")
        items = data.get("data", data) if isinstance(data, dict) else data
        ids = []
        for it in items or []:
            if isinstance(it, dict):
                mid = it.get("id") or it.get("name") or ""
                if cfg.get("free_only"):
                    pr = it.get("pricing") or {}
                    is_free = mid.endswith(":free") or (str(pr.get("prompt", "1")) in ("0", "0.0") and
                                                         str(pr.get("completion", "1")) in ("0", "0.0"))
                    if not is_free:
                        continue
                ids.append(mid)
            elif isinstance(it, str):
                ids.append(it)
        return ids

    def pick_model(self, p: str, vision: bool = False) -> str:
        st = self.states[p]
        if not vision and st.model:
            return st.model
        if vision and st.vision_model:
            return st.vision_model
        ids = self.list_models(p)
        if not self.allow_closed:
            ids = [m for m in ids if OPEN_WEIGHT_RE.search(m)]
        prefs = PROVIDERS[p]["vision_prefs" if vision else "prefs"]
        for pat in prefs:
            for m in ids:
                if re.search(pat, m, re.I):
                    if vision:
                        st.vision_model = m
                    else:
                        st.model = m
                    return m
        if not vision and ids:
            st.model = ids[0]
            return ids[0]
        raise RuntimeError("nenhum modelo aberto disponível")

    def test(self, p: str) -> dict:
        """Para a tela de Configurações: testa a chave e mostra o modelo."""
        st = self.states[p]
        if not st.key:
            return {"ok": False, "msg": "sem chave"}
        try:
            model = self.pick_model(p)
            r = self._post(p, model, [{"role": "user", "content": "Responda só: OK"}], 5, json_mode=False)
            return {"ok": True, "msg": f"funcionando ({r.seconds:.1f}s)", "model": model,
                    "usado_hoje": self.used_today(p)}
        except Exception as e:
            return {"ok": False, "msg": str(e)[:200]}

    # ------------------------------------------------------------------
    def _wait_slot(self, p: str) -> float:
        """Segundos até poder chamar (respeita pedidos por minuto)."""
        st = self.states[p]
        now = time.time()
        if st.cooldown_until > now:
            return st.cooldown_until - now
        rpm = PROVIDERS[p]["rpm"]
        st.last_calls = [t for t in st.last_calls if now - t < 60]
        if len(st.last_calls) >= rpm:
            return 60 - (now - st.last_calls[0]) + 0.2
        return 0.0

    def _post(self, p: str, model: str, messages: list[dict], max_tokens: int, json_mode: bool) -> LLMResponse:
        cfg = PROVIDERS[p]
        body: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0, "max_tokens": max_tokens}
        if json_mode and cfg.get("json_mode"):
            body["response_format"] = {"type": "json_object"}
        url = cfg["base"] + cfg.get("chat_path", "/chat/completions")
        t0 = time.time()
        status, data, headers, txt = self.http("POST", url, self._headers(p), body, 120)
        dt = time.time() - t0
        self._count(p)
        if status == 200 and data:
            try:
                content = data["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError):
                raise RuntimeError(f"resposta sem conteúdo: {str(data)[:150]}")
            usage = data.get("usage") or {}
            return LLMResponse(content, p, model, False, dt, int(usage.get("prompt_tokens") or 0),
                               int(usage.get("completion_tokens") or 0))
        if status in (401, 403):
            raise PermissionError(f"chave recusada ({status})")
        if status == 429:
            retry = 60.0
            try:
                retry = float((headers or {}).get("Retry-After") or 60)
            except (TypeError, ValueError):
                pass
            raise _RateLimited(retry, txt)
        if status == 404:
            raise _ModelGone(txt)
        if status == 400 and re.search(r"context|too long|token", txt, re.I):
            raise _TooLong(txt)
        raise RuntimeError(f"HTTP {status}: {txt[:200]}")

    def chat(self, messages: list[dict], *, purpose: str = "", max_tokens: int = 2500, json_mode: bool = True,
             prefer: list[str] | None = None, avoid: list[str] | None = None, vision: bool = False,
             cache: bool = True, max_wait: float = 75.0) -> LLMResponse:
        """Manda o pedido ao primeiro provedor que der. `avoid` serve para o
        revisor usar um modelo diferente do extrator quando possível."""
        key = hashlib.sha256(json.dumps([messages, max_tokens, json_mode, vision], ensure_ascii=False,
                                        sort_keys=True).encode()).hexdigest()
        if cache:
            with self._db_lock:
                row = self._db.execute("SELECT v FROM cache WHERE k=?", (key,)).fetchone()
            if row:
                v = json.loads(row[0])
                r = LLMResponse(v["text"], v["provider"], v["model"], True)
                self.calls.append({"purpose": purpose, "provider": r.provider, "model": r.model, "cached": True})
                return r
        need = estimate_tokens(json.dumps(messages, ensure_ascii=False)) + max_tokens
        order = list(self.available)
        if prefer:
            order = [p for p in prefer if p in order] + [p for p in order if p not in prefer]
        if avoid:
            order = [p for p in order if p not in avoid] + [p for p in order if p in avoid]
        errors: list[str] = []
        deadline = time.time() + max_wait
        while True:
            tried_any = False
            soonest = None
            for p in order:
                st = self.states[p]
                if st.disabled_reason:
                    continue
                cfg = PROVIDERS[p]
                if need > cfg["max_input_tokens"] + max_tokens:
                    errors.append(f"{p}: pedido grande demais")
                    continue
                if cfg["rpd"] and self.used_today(p) >= cfg["rpd"]:
                    errors.append(f"{p}: limite diário atingido")
                    continue
                with self._lock:
                    wait = self._wait_slot(p)
                    if wait <= 0:
                        st.last_calls.append(time.time())  # reserva a vaga (várias threads)
                if wait > 0:
                    soonest = wait if soonest is None else min(soonest, wait)
                    continue
                tried_any = True
                try:
                    model = self.pick_model(p, vision=vision)
                    r = self._post(p, model, messages, max_tokens, json_mode)
                except PermissionError as e:
                    st.disabled_reason = str(e)
                    errors.append(f"{p}: {e}")
                    self.log(f"IA: {cfg['label']} desativado ({e})")
                    continue
                except _RateLimited as e:
                    st.cooldown_until = time.time() + min(e.retry, 300)
                    errors.append(f"{p}: limite (aguardar {e.retry:.0f}s)")
                    continue
                except _ModelGone:
                    if vision:
                        st.vision_model = ""
                    else:
                        st.model = ""
                    errors.append(f"{p}: modelo indisponível, trocando")
                    continue
                except _TooLong:
                    errors.append(f"{p}: texto longo demais para o modelo")
                    continue
                except Exception as e:  # rede, 5xx, timeout
                    st.cooldown_until = time.time() + 20
                    errors.append(f"{p}: {type(e).__name__}: {str(e)[:120]}")
                    continue
                self.calls.append({"purpose": purpose, "provider": r.provider, "model": r.model,
                                   "seconds": round(r.seconds, 1), "cached": False})
                if cache and r.text.strip():
                    with self._db_lock:
                        self._db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)",
                                         (key, json.dumps({"text": r.text, "provider": r.provider,
                                                           "model": r.model}), time.time()))
                        self._db.commit()
                return r
            if soonest is not None and time.time() + soonest < deadline:
                time.sleep(min(soonest, 30))
                continue
            if not tried_any and soonest is None:
                break
            if time.time() >= deadline:
                break
        raise LLMUnavailable("; ".join(errors[-6:]) or "nenhum provedor de IA configurado")


class _RateLimited(Exception):
    def __init__(self, retry: float, txt: str = ""):
        super().__init__(txt)
        self.retry = retry


class _ModelGone(Exception):
    pass


class _TooLong(Exception):
    pass


def parse_json(text: str) -> Any:
    """Extrai JSON da resposta do modelo (tolera ```json, texto antes/depois,
    vírgula sobrando)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I | re.M)
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.S)
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise ValueError("resposta sem JSON")
    s = min(starts)
    opener = t[s]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_str = False
    esc = False
    end = -1
    for i in range(s, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    chunk = t[s:end] if end > 0 else t[s:]
    try:
        return json.loads(chunk)
    except json.JSONDecodeError:
        chunk2 = re.sub(r",\s*([}\]])", r"\1", chunk)
        return json.loads(chunk2)
