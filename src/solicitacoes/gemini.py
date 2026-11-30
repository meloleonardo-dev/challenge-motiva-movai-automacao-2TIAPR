"""Cliente do Gemini com a mesma interface usada pelo restante do código.

`leitura.py`, `redacao.py` e `ia.py` chamam `cliente.messages.create(...)` e leem um bloco
`tool_use`. Este adaptador traduz essa chamada para a API REST do Gemini (function calling
obrigatório) e devolve a resposta no mesmo formato. Só usa a biblioteca padrão.

A chave vem de GEMINI_API_KEY e vai no cabeçalho, nunca na URL nem no log.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from types import SimpleNamespace
from typing import Any, Optional

MODELO_GEMINI = "gemini-3.5-flash-lite"
URL_BASE = "https://generativelanguage.googleapis.com/v1beta"
TENTATIVAS = {429: 2, 500: 2, 503: 4}  # 503 = modelo sobrecarregado, costuma passar em segundos


class ErroGemini(RuntimeError):
    """Falha da API. O chamador cai no caminho de reserva (regras ou modelos de texto)."""


def _esquema(s: dict) -> dict:
    """JSON Schema -> Schema do Gemini: ["string", "null"] vira string com nullable."""
    out: dict = {}
    for chave, valor in s.items():
        if chave == "type" and isinstance(valor, list):
            out["type"] = next(t for t in valor if t != "null")
            if "null" in valor:
                out["nullable"] = True
        elif chave == "properties":
            out["properties"] = {nome: _esquema(sub) for nome, sub in valor.items()}
        elif chave == "items":
            out["items"] = _esquema(valor)
        elif chave == "enum":
            out["enum"] = [v for v in valor if v is not None]
        elif chave in ("type", "description", "required", "minimum", "maximum", "nullable"):
            out[chave] = valor
    return out


def _parte(bloco: dict) -> dict:
    if bloco["type"] == "text":
        return {"text": bloco["text"]}
    fonte = bloco["source"]  # "document" (PDF) ou "image" (foto), em base64
    return {"inlineData": {"mimeType": fonte["media_type"], "data": fonte["data"]}}


class ClienteGemini:
    nome = "Gemini"

    def __init__(self, chave: str, modelo: Optional[str] = None, espera: float = 5.0):
        self._chave = chave
        self.modelo = modelo or os.getenv("MOTIVA_GEMINI_MODEL") or MODELO_GEMINI
        self._espera = espera
        self.messages = self  # permite cliente.messages.create(...)

    def create(self, *, system: str, tools: list, tool_choice: dict, messages: list,
               max_tokens: int = 1000, model: Any = None) -> SimpleNamespace:
        # `model` é o nome do modelo Claude usado no restante do código; aqui vale self.modelo.
        nome = tool_choice["name"]
        contents = []
        for m in messages:
            c = m["content"]
            blocos = [{"type": "text", "text": c}] if isinstance(c, str) else c
            contents.append({"role": "user" if m["role"] == "user" else "model",
                             "parts": [_parte(b) for b in blocos]})
        corpo = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "tools": [{"functionDeclarations": [
                {"name": t["name"], "description": t.get("description", ""),
                 "parameters": _esquema(t["input_schema"])} for t in tools]}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [nome]}},
            # folga para o raciocínio interno do modelo, que conta no limite de saída
            "generationConfig": {"maxOutputTokens": max(max_tokens, 4096), "temperature": 0},
        }
        resposta = self._enviar(corpo)
        for cand in resposta.get("candidates", []):
            for parte in cand.get("content", {}).get("parts", []):
                chamada = parte.get("functionCall")
                if chamada and chamada.get("name") == nome:
                    return SimpleNamespace(content=[SimpleNamespace(
                        type="tool_use", name=nome, input=dict(chamada.get("args") or {}))])
        raise ErroGemini("o Gemini respondeu sem chamar a ferramenta esperada")

    def _enviar(self, corpo: dict) -> dict:
        req = urllib.request.Request(
            f"{URL_BASE}/models/{self.modelo}:generateContent",
            data=json.dumps(corpo).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "x-goog-api-key": self._chave})
        for tentativa in range(1, max(TENTATIVAS.values()) + 1):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if tentativa < TENTATIVAS.get(exc.code, 1):
                    time.sleep(self._espera * tentativa)
                    continue
                try:
                    motivo = json.loads(exc.read().decode("utf-8"))["error"]["message"]
                except Exception:
                    motivo = exc.reason
                raise ErroGemini(f"HTTP {exc.code}: {str(motivo).replace(self._chave, '***')[:300]}") from None
            except (urllib.error.URLError, TimeoutError) as exc:
                raise ErroGemini(f"sem conexão com o Gemini: {exc}") from None
        raise ErroGemini("sem resposta do Gemini")
