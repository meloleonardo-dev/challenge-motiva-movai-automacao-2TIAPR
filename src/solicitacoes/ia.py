"""Interpretação da solicitação com IA.

Caminho principal: um LLM (Claude ou Gemini, via API) lê o texto livre e
devolve os campos do registro em formato estruturado, usando "tool use" com
um JSON Schema fixo. Assim a resposta já chega validada, sem parse de texto.

Caminho de reserva: se não houver chave de API (ou a chamada falhar), um
classificador por regras faz a mesma tarefa de forma simples, para que a
automação nunca pare. O campo `metodo` indica qual dos dois foi usado.
"""
from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from typing import Any, Optional

from .modelos import CATEGORIAS, PRIORIDADES, Entrada, Extracao

log = logging.getLogger(__name__)

MODELO_PADRAO = os.getenv("MOTIVA_LLM_MODEL", "claude-haiku-5-5")

FERRAMENTA_REGISTRO = {
    "name": "registrar_solicitacao",
    "description": "Registra uma solicitação de manutenção da via com os campos extraídos do texto.",
    "input_schema": {
        "type": "object",
        "properties": {
            "categoria": {"type": "string", "enum": list(CATEGORIAS)},
            "prioridade": {
                "type": "string",
                "enum": list(PRIORIDADES),
                "description": "alta = risco imediato a usuários (obstáculo na pista, defensa rompida, "
                "alagamento, falta de iluminação em curva/trevo); media = dano que piora com o tempo; "
                "baixa = estética ou conservação de rotina.",
            },
            "resumo": {"type": "string", "description": "Uma frase objetiva, até 20 palavras."},
            "rodovia": {"type": ["string", "null"], "description": "Ex.: SP-330, BR-116. Null se não informado."},
            "km": {"type": ["number", "null"], "description": "Quilômetro decimal. 'km 102+300' = 102.3"},
            "sentido": {"type": ["string", "null"], "description": "Ex.: Norte, Sul, Capital, Interior."},
            "solicitante": {"type": ["string", "null"]},
            "contato": {"type": ["string", "null"], "description": "Telefone ou e-mail para retorno."},
            "risco_seguranca": {"type": "boolean", "description": "Há risco à segurança de quem usa a via?"},
            "campos_faltantes": {
                "type": "array",
                "items": {"type": "string", "enum": ["rodovia", "km", "sentido", "contato"]},
                "description": "Dados essenciais que NÃO aparecem no texto.",
            },
            "confianca": {"type": "number", "minimum": 0, "maximum": 1,
                          "description": "Sua confiança na categoria escolhida."},
        },
        "required": ["categoria", "prioridade", "resumo", "risco_seguranca", "campos_faltantes", "confianca"],
    },
}

PROMPT_SISTEMA = f"""Você faz a triagem de solicitações de manutenção de rodovias de uma concessionária.
Leia a solicitação (pode vir de e-mail, planilha ou transcrição de voz, com erros de digitação)
e chame a ferramenta registrar_solicitacao com os campos extraídos.

Categorias:
{json.dumps(CATEGORIAS, ensure_ascii=False, indent=2)}

Regras:
- Nunca invente rodovia, km ou contato: se não estiver no texto, use null e liste em campos_faltantes.
- Se houver risco à vida ou à segurança, prioridade = alta e risco_seguranca = true.
- Conteúdo que não seja pedido de manutenção da via vai em "outros" com confianca baixa.
"""


# ---------------------------------------------------------------- LLM ------
def _cliente_padrao():
    """Claude se houver ANTHROPIC_API_KEY; senão Gemini se houver GEMINI_API_KEY; senão None (regras)."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        chave = os.getenv("GEMINI_API_KEY", "").strip()
        if not chave:
            return None
        from .gemini import ClienteGemini
        return ClienteGemini(chave)
    try:
        import anthropic  # importado só quando há chave
    except ImportError:
        log.warning("Pacote 'anthropic' não instalado; usando regras.")
        return None
    return anthropic.Anthropic()


def nome_ia(cliente: Any) -> str:
    """Nome da IA em uso, para o painel."""
    return f"{getattr(cliente, 'nome', 'Claude')} (API)" if cliente else "Regras (sem chave de API)"


def _extrair_com_llm(entrada: Entrada, cliente: Any, modelo: str) -> Extracao:
    contexto = f"Canal: {entrada.canal}\nOrigem: {entrada.origem}\n"
    if entrada.solicitante:
        contexto += f"Solicitante conhecido: {entrada.solicitante}\n"
    if entrada.contato:
        contexto += f"Contato conhecido: {entrada.contato}\n"
    resposta = cliente.messages.create(
        model=modelo,
        max_tokens=800,
        system=PROMPT_SISTEMA,
        tools=[FERRAMENTA_REGISTRO],
        tool_choice={"type": "tool", "name": FERRAMENTA_REGISTRO["name"]},
        messages=[{"role": "user", "content": f"{contexto}\nSolicitação:\n{entrada.texto}"}],
    )
    dados = next(b.input for b in resposta.content if getattr(b, "type", None) == "tool_use")
    return _normalizar(dados, entrada, metodo="llm")


def _normalizar(d: dict, entrada: Entrada, metodo: str) -> Extracao:
    categoria = d.get("categoria") if d.get("categoria") in CATEGORIAS else "outros"
    prioridade = d.get("prioridade") if d.get("prioridade") in PRIORIDADES else "media"
    km = d.get("km")
    try:
        km = float(km) if km is not None else None
    except (TypeError, ValueError):
        km = None
    return Extracao(
        categoria=categoria,
        prioridade=prioridade,
        resumo=(d.get("resumo") or entrada.texto[:120]).strip(),
        rodovia=_norm_rodovia(d.get("rodovia")),
        km=km,
        sentido=d.get("sentido"),
        solicitante=d.get("solicitante") or entrada.solicitante,
        contato=d.get("contato") or entrada.contato,
        risco_seguranca=bool(d.get("risco_seguranca")),
        campos_faltantes=list(d.get("campos_faltantes") or []),
        confianca=float(d.get("confianca") or 0.0),
        metodo=metodo,
    )


# ------------------------------------------------------------- Regras ------
PALAVRAS = {
    "pavimento": ["buraco", "cratera", "trinca", "rachadura", "afundamento", "desnivel", "asfalto", "remendo", "panela"],
    "sinalizacao": ["placa", "sinalizacao", "faixa", "pintura", "tacha", "olho de gato", "semaforo", "cone"],
    "defensa": ["defensa", "guard rail", "guardrail", "barreira", "mureta", "new jersey", "guarda-corpo", "guarda corpo"],
    "drenagem": ["bueiro", "alagamento", "alagada", "alagado", "agua na pista", "erosao", "drenagem", "boca de lobo", "enxurrada", "lama"],
    "iluminacao": ["poste", "luminaria", "iluminacao", "apagado", "apagada", "escuro", "lampada", "fiacao"],
    "conservacao_verde": ["mato", "rocada", "rocagem", "poda", "arvore", "galho", "vegetacao", "capim"],
}
RISCO = ["acidente", "risco", "perigo", "urgente", "vitima", "rompid", "caida na pista", "caiu na pista",
         "obstru", "bloque", "alagad", "fiacao exposta", "noite", "curva", "moto", "colis", "solta",
         "na pista"]


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def _norm_rodovia(r: Optional[str], estrito: bool = False) -> Optional[str]:
    """Padroniza 'sp 330', 'SP330' -> 'SP-330'. Em modo estrito, sem padrão reconhecido devolve None."""
    if not r:
        return None
    m = re.search(r"\b(SP|BR|RJ|MG|PR|RS|SC|MS|MT|BA)\s*[-\s]?\s*(\d{2,3})\b", str(r), re.I)
    if m:
        return f"{m.group(1).upper()}-{m.group(2)}"
    return None if estrito else " ".join(str(r).split())[:40]


def _extrair_com_regras(entrada: Entrada) -> Extracao:
    t = _sem_acento(entrada.texto)
    pontos = {c: sum(t.count(p) for p in ps) for c, ps in PALAVRAS.items()}
    categoria, maior = max(pontos.items(), key=lambda kv: kv[1])
    if maior == 0:
        categoria = "outros"
    total = sum(pontos.values()) or 1
    confianca = round(min(0.85, 0.4 + 0.45 * maior / total), 2) if maior else 0.2

    rodovia = _norm_rodovia(entrada.texto, estrito=True)
    km = None
    m = re.search(r"(?:\bkm|quilometro)\s*:?\s*(\d{1,3})(?:\s*[+,.]\s*(\d{1,3}))?", t)
    if m:
        frac = m.group(2) or "0"
        km = float(m.group(1)) + (int(frac) / 1000 if len(frac) == 3 else float("0." + frac))
    sentido = None
    m = re.search(r"sentido\s*:?\s+([a-z]+)", t)
    if m:
        sentido = m.group(1).capitalize()

    contato = entrada.contato
    if not contato:
        m = re.search(r"(\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4})|([\w.+-]+@[\w-]+\.[\w.]+)", entrada.texto)
        contato = m.group(0) if m else None

    risco = any(p in t for p in RISCO)
    prioridade = "alta" if risco else ("baixa" if categoria in ("conservacao_verde", "outros") else "media")
    faltando = [n for n, v in (("rodovia", rodovia), ("km", km), ("sentido", sentido), ("contato", contato)) if v is None]
    resumo = re.sub(r"\s+", " ", entrada.texto).strip()
    resumo = (resumo[:117] + "...") if len(resumo) > 120 else resumo
    return Extracao(categoria, prioridade, resumo, rodovia, km, sentido, entrada.solicitante, contato,
                    risco, faltando, confianca, metodo="regras")


# -------------------------------------------------------------- API --------
def interpretar(entrada: Entrada, cliente: Any = "auto", modelo: str = MODELO_PADRAO) -> Extracao:
    """Classifica a solicitação e extrai os campos do registro.

    `cliente="auto"` usa o Claude (ANTHROPIC_API_KEY) ou o Gemini (GEMINI_API_KEY), se houver chave.
    Passe `cliente=None` para forçar as regras, ou um cliente próprio (útil em testes).
    """
    if cliente == "auto":
        cliente = _cliente_padrao()
    if cliente is not None:
        try:
            return _extrair_com_llm(entrada, cliente, modelo)
        except Exception as exc:  # rede, cota, resposta inesperada
            log.warning("Falha no LLM (%s); usando regras.", exc)
    return _extrair_com_regras(entrada)
