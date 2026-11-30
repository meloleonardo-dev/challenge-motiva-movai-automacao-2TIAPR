"""IA lendo o documento de campo (ficha de execução do serviço).

Caminho principal: a IA (Claude ou Gemini) recebe o PDF ou a foto da ficha (e, quando houver, os
campos de formulário já extraídos) e devolve os dados por *tool use*, com um JSON
Schema fixo. Funciona com formulário digital, PDF de texto, ficha escaneada e
ficha escrita à mão fotografada pelo celular.

Caminho de reserva (sem chave de API ou com a API fora): campos de formulário e
expressões regulares sobre o texto. Foto sem IA não tem leitura automática: a ficha
vai para revisão manual no CCO, em vez de ser adivinhada.
"""
from __future__ import annotations

import base64
import logging
import re
from datetime import datetime
from typing import Any, Optional

from . import ia
from .documentos import DocumentoCampo
from .modelos import SITUACOES, Entrada, FichaExecucao

log = logging.getLogger(__name__)

FERRAMENTA_FICHA = {
    "name": "registrar_execucao",
    "description": "Registra os dados lidos na ficha de execução de um serviço de manutenção da rodovia.",
    "input_schema": {
        "type": "object",
        "properties": {
            "protocolo": {"type": ["string", "null"], "description": "Formato MNT-AAAA-NNNNN. Null se não aparecer."},
            "rodovia": {"type": ["string", "null"], "description": "Ex.: SP-330"},
            "km": {"type": ["number", "null"], "description": "Quilômetro decimal. 'km 102+300' = 102.3"},
            "sentido": {"type": ["string", "null"]},
            "servico_executado": {"type": ["string", "null"], "description": "O que foi feito, em uma ou duas frases."},
            "situacao": {"type": ["string", "null"], "enum": [*SITUACOES, None],
                         "description": "concluido = serviço terminado; parcial = feito em parte; "
                                        "nao_executado = equipe não conseguiu executar."},
            "inicio": {"type": ["string", "null"], "description": "Data e hora de início, ISO 8601 (AAAA-MM-DDTHH:MM)."},
            "fim": {"type": ["string", "null"], "description": "Data e hora de término, ISO 8601."},
            "responsavel": {"type": ["string", "null"], "description": "Encarregado que assina a ficha."},
            "equipe": {"type": ["string", "null"]},
            "materiais": {"type": ["string", "null"]},
            "risco_remanescente": {"type": "boolean",
                                   "description": "Ainda há risco à segurança no local depois do serviço?"},
            "pendencias": {"type": ["string", "null"], "description": "O que ficou por fazer, se houver."},
            "assinada": {"type": "boolean", "description": "A ficha tem assinatura ou identificação do responsável?"},
            "observacoes": {"type": ["string", "null"],
                            "description": "Trechos ilegíveis, rasuras ou qualquer coisa que o CCO deva conferir."},
            "confianca": {"type": "number", "minimum": 0, "maximum": 1,
                          "description": "Sua confiança na leitura como um todo (legibilidade e completude)."},
        },
        "required": ["situacao", "risco_remanescente", "assinada", "confianca"],
    },
}

PROMPT_FICHA = """Você confere fichas de execução de serviços de manutenção de uma concessionária de rodovias.
A ficha pode ser um formulário digital, um PDF de texto, uma foto de papel preenchido à mão ou a transcrição
de um relato por voz da equipe de campo. Leia e chame a ferramenta registrar_execucao.

Regras:
- Transcreva só o que está escrito. Nunca invente protocolo, km, datas ou nomes: se não houver ou estiver
  ilegível, use null e explique em observacoes.
- Datas em ISO 8601 (AAAA-MM-DDTHH:MM). Se só houver hora, use a data de referência informada.
- risco_remanescente = true se a ficha indicar que o local ainda oferece perigo (ex.: sinalização provisória,
  peça solta, buraco só parcialmente fechado).
- Em relato por voz, a identificação de quem fala vale como assinatura.
- Baixe a confiança quando houver rasura, campo ilegível ou informação contraditória.
"""


# ----------------------------------------------------------------- LLM -----
def _ler_com_llm(doc: DocumentoCampo, cliente: Any, modelo: str, referencia: str, operador: Optional[str]) -> FichaExecucao:
    conteudo: list[dict] = []
    if doc.tipo == "pdf" and doc.conteudo:
        conteudo.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                        "data": base64.b64encode(doc.conteudo).decode()}})
    elif doc.tipo == "imagem" and doc.conteudo:
        conteudo.append({"type": "image", "source": {"type": "base64", "media_type": doc.media_type,
                                                     "data": base64.b64encode(doc.conteudo).decode()}})
    contexto = f"Tipo de documento: {doc.tipo}\nArquivo/origem: {doc.nome}\nData de referência: {referencia}\n"
    if operador:
        contexto += f"Quem enviou (identificado): {operador}\n"
    if doc.campos:
        contexto += "Campos de formulário já extraídos:\n" + "\n".join(f"- {k}: {v}" for k, v in doc.campos.items()) + "\n"
    if doc.tipo in ("voz", "texto"):
        contexto += f"\nConteúdo:\n{doc.texto}"
    conteudo.append({"type": "text", "text": contexto})
    resposta = cliente.messages.create(
        model=modelo, max_tokens=1000, system=PROMPT_FICHA, tools=[FERRAMENTA_FICHA],
        tool_choice={"type": "tool", "name": FERRAMENTA_FICHA["name"]},
        messages=[{"role": "user", "content": conteudo}],
    )
    dados = next(b.input for b in resposta.content if getattr(b, "type", None) == "tool_use")
    return normalizar(dados, metodo="llm", operador=operador)


# --------------------------------------------------------- Normalização ----
def _data(valor: Any, referencia: Optional[datetime] = None) -> Optional[str]:
    """Aceita ISO ou 'dd/mm/aaaa hh:mm' (ou só 'hh:mm' com data de referência) e devolve ISO com fuso."""
    if not valor:
        return None
    v = str(valor).strip()
    fuso = datetime.now().astimezone().tzinfo
    dt = None
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})(?:\D+(\d{1,2})[:h](\d{2}))?", v)
        if m:
            d, mes, a, h, mi = m.groups()
            a = int(a) + (2000 if len(a) == 2 else 0)
            dt = datetime(a, int(mes), int(d), int(h or 0), int(mi or 0))
        elif referencia and (m := re.search(r"\b(\d{1,2})[:h](\d{2})\b", v)):
            dt = referencia.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=fuso)
    return dt.isoformat(timespec="minutes")


def _situacao(v: Any) -> Optional[str]:
    if not v:
        return None
    t = ia._sem_acento(str(v))
    if "nao" in t and "execut" in t or "nao realizad" in t or "nao foi possivel" in t:
        return "nao_executado"
    if "parc" in t or "pendent" in t or "faltou" in t or "incomplet" in t:
        return "parcial"
    if "conclu" in t or "finaliz" in t or "execut" in t or "realizad" in t or "ok" == t.strip():
        return "concluido"
    return None


def _sim(v: Any) -> bool:
    return ia._sem_acento(str(v or "")).strip() in ("sim", "s", "x", "yes", "true", "1")


def _km(valor: Any) -> Optional[float]:
    """'102+300' -> 102.3 ; '118,5' -> 118.5 ; 'km 41' -> 41.0"""
    if valor in (None, ""):
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    m = re.search(r"(\d{1,3})(?:\s*[+,.]\s*(\d{1,3}))?", str(valor))
    if not m:
        return None
    frac = m.group(2) or "0"
    return float(m.group(1)) + (int(frac) / 1000 if len(frac) == 3 else float("0." + frac))


def normalizar(d: dict, metodo: str, operador: Optional[str] = None) -> FichaExecucao:
    km = _km(d.get("km"))
    prot = d.get("protocolo")
    if prot:
        m = re.search(r"MNT-?\s*(\d{4})-?\s*(\d{1,5})", str(prot).upper())
        prot = f"MNT-{m.group(1)}-{int(m.group(2)):05d}" if m else None
    sit = d.get("situacao")
    sit = sit if sit in SITUACOES else _situacao(sit)
    responsavel = d.get("responsavel") or operador
    try:
        confianca = max(0.0, min(1.0, float(d.get("confianca") or 0.0)))
    except (TypeError, ValueError):
        confianca = 0.0
    return FichaExecucao(
        protocolo=prot,
        rodovia=ia._norm_rodovia(d.get("rodovia"), estrito=True) or (d.get("rodovia") or None),
        km=km,
        sentido=(d.get("sentido") or None),
        servico_executado=(d.get("servico_executado") or None),
        situacao=sit,
        inicio=_data(d.get("inicio")),
        fim=_data(d.get("fim")),
        responsavel=responsavel or None,
        equipe=d.get("equipe") or None,
        materiais=d.get("materiais") or None,
        risco_remanescente=bool(d.get("risco_remanescente")) if not isinstance(d.get("risco_remanescente"), str)
        else _sim(d.get("risco_remanescente")),
        pendencias=d.get("pendencias") or None,
        assinada=bool(d.get("assinada")) if not isinstance(d.get("assinada"), str) else _sim(d.get("assinada")),
        observacoes=d.get("observacoes") or None,
        confianca=confianca,
        metodo=metodo,
    )


# -------------------------------------------------------------- Regras -----
ROTULOS = {
    "protocolo": r"protocolo",
    "rodovia": r"rodovia",
    "km": r"km|quilometro",
    "sentido": r"sentido",
    "servico_executado": r"servico executado|servico realizado|servico",
    "situacao": r"situacao|status",
    "inicio": r"inicio",
    "fim": r"termino|fim|conclusao",
    "responsavel": r"responsavel|encarregado",
    "equipe": r"equipe",
    "materiais": r"materiais|material",
    "risco_remanescente": r"risco remanescente|ainda ha risco",
    "pendencias": r"pendencias|pendencia",
    "assinatura": r"assinatura|assinado por",
}

RISCO_VOZ = ["ainda tem risco", "ainda ha risco", "risco remanescente", "ponta solta", "sinalizacao provisoria",
             "provisori", "isolei com cone", "isolado com cone", "deixei cone", "continua perigoso"]
FIM_VOZ = ["terminei", "acabei", "concluimos", "conclui", "finalizei", "finalizamos", "terminamos", "pronto"]


def _rotulado(texto_sem_acento: str, original: str) -> dict:
    """Lê 'Rótulo: valor' linha a linha (o texto sem acento serve para achar, o original para o valor)."""
    out: dict = {}
    linhas_sa = texto_sem_acento.splitlines()
    linhas_or = original.splitlines()
    for i, linha in enumerate(linhas_sa):
        for campo, padrao in ROTULOS.items():
            if campo in out:
                continue
            m = re.match(rf"\s*(?:{padrao})\s*(?:\([^)]*\))?\s*[:\-]\s*(.*)$", linha)
            if m:
                ini = len(linha) - len(m.group(1))
                out[campo] = linhas_or[i][ini:].strip() if i < len(linhas_or) else m.group(1).strip()
    return out


def _ler_com_regras(doc: DocumentoCampo, referencia: datetime, operador: Optional[str]) -> FichaExecucao:
    if doc.tipo == "imagem":
        return FichaExecucao(responsavel=operador, confianca=0.0, metodo="sem_leitura",
                             observacoes="Foto recebida sem leitura automática (IA indisponível). "
                                         "Um operador do CCO precisa ler a ficha.")
    if doc.campos and {"protocolo", "situacao"} & set(doc.campos):  # formulário digital da Motiva
        d = dict(doc.campos)
        d["assinada"] = bool(d.get("assinatura"))
        presentes = sum(1 for c in ("protocolo", "rodovia", "km", "situacao", "fim", "responsavel") if d.get(c))
        d["confianca"] = round(0.5 + 0.45 * presentes / 6, 2)
        return normalizar(d, metodo="formulario", operador=operador)

    original = doc.texto
    t = ia._sem_acento(original)
    d = _rotulado(t, original)
    if not d.get("protocolo"):
        m = re.search(r"mnt-?\s*\d{4}-?\s*\d{1,5}", t)
        if m:
            d["protocolo"] = m.group(0)
        elif m := re.search(r"protocolo\s*(?:numero|n[o.]?)?\s*(\d{1,5})\b", t):
            d["protocolo"] = f"MNT-{referencia.year}-{int(m.group(1)):05d}"
    if not d.get("rodovia"):
        d["rodovia"] = ia._norm_rodovia(original, estrito=True)
    if d.get("km") is not None:
        d["km"] = _km(d["km"])
    else:
        ext = ia._extrair_com_regras(Entrada(canal="voz", texto=original, origem="", chave_origem=""))
        d["km"] = ext.km
        d["sentido"] = d.get("sentido") or ext.sentido
    for c in ("inicio", "fim"):
        d[c] = _data(d.get(c), referencia)
    if doc.tipo == "voz":
        d.setdefault("servico_executado", re.sub(r"\s+", " ", original)[:200])
        if not d.get("situacao"):
            d["situacao"] = _situacao(original) or ("concluido" if any(p in t for p in FIM_VOZ) else None)
        if not d.get("fim") and any(p in t for p in FIM_VOZ + ["agora"]):
            d["fim"] = referencia.isoformat(timespec="minutes")  # relato feito ao terminar o serviço
        if "risco_remanescente" not in d:
            d["risco_remanescente"] = any(p in t for p in RISCO_VOZ)
        d["assinada"] = bool(operador)
    else:
        d["assinada"] = bool(d.get("assinatura")) and not re.fullmatch(r"[_\s.\-]*", d.get("assinatura", ""))
        d["risco_remanescente"] = _sim(d.get("risco_remanescente"))
    if d.get("situacao") and d["situacao"] not in SITUACOES:
        d["situacao"] = _situacao(d["situacao"])
    presentes = sum(1 for c in ("protocolo", "rodovia", "km", "situacao", "fim") if d.get(c))
    d["confianca"] = round(0.3 + 0.55 * presentes / 5, 2)
    return normalizar(d, metodo="regras", operador=operador)


# ------------------------------------------------------------------ API ----
def ler_ficha(doc: DocumentoCampo, cliente: Any = "auto", modelo: str = ia.MODELO_PADRAO,
              referencia: Optional[datetime] = None, operador: Optional[str] = None) -> FichaExecucao:
    """Lê a ficha com a IA; se ela não estiver disponível ou falhar, usa as regras."""
    referencia = referencia or datetime.now().astimezone()
    if cliente == "auto":
        cliente = ia._cliente_padrao()
    if cliente is not None:
        try:
            return _ler_com_llm(doc, cliente, modelo, referencia.isoformat(timespec="minutes"), operador)
        except Exception as exc:
            log.warning("Falha na leitura por IA (%s); usando regras.", exc)
    return _ler_com_regras(doc, referencia, operador)
