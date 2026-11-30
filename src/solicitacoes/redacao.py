"""IA gerando os textos operacionais do encerramento.

Para cada ficha o sistema redige, conforme a ação proposta:
* relatório de encerramento (registro interno do CCO);
* resposta ao solicitante (linguagem simples, sem jargão nem dados internos);
* mensagem de devolução à equipe (o que corrigir na ficha);
* descrição da OS complementar (quando o serviço ficou parcial ou com risco).

Com a API: Claude ou Gemini via *tool use*, usando só os dados conferidos (o prompt proíbe
inventar). Sem a API: modelos de texto preenchidos com os mesmos dados. Em ambos os
casos o supervisor lê e pode editar tudo antes de aprovar.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

from . import ia
from .modelos import ACAO_DEVOLVER, ACAO_ENCERRAR, ACAO_OS_COMPLEMENTAR, ACAO_REVISAO, ACOES, Execucao
from .regras_execucao import _fmt

log = logging.getLogger(__name__)

MARCADOR_NOVO_PROTOCOLO = "{NOVO_PROTOCOLO}"

FERRAMENTA_TEXTOS = {
    "name": "redigir_textos",
    "description": "Entrega os textos do encerramento de uma ordem de serviço.",
    "input_schema": {
        "type": "object",
        "properties": {
            "relatorio": {"type": "string", "description": "Relatório interno de encerramento, objetivo, 6 a 12 linhas."},
            "mensagem_solicitante": {"type": ["string", "null"],
                                     "description": "Resposta a quem fez o pedido. Null se a ação não prevê resposta."},
            "mensagem_equipe": {"type": ["string", "null"],
                                "description": "Mensagem à equipe de campo dizendo o que corrigir. Null se não se aplica."},
            "descricao_os_complementar": {"type": ["string", "null"],
                                          "description": "Texto da nova ordem de serviço. Null se não se aplica."},
        },
        "required": ["relatorio"],
    },
}

PROMPT_TEXTOS = f"""Você redige textos operacionais do CCO de uma concessionária de rodovias, a partir de dados JÁ conferidos.
Escreva em português do Brasil, frases curtas, sem emojis.

Textos por ação:
- encerrar: relatorio + mensagem_solicitante.
- os_complementar: relatorio + mensagem_solicitante (explique que parte foi feita e que uma nova ordem foi aberta;
  escreva exatamente {MARCADOR_NOVO_PROTOCOLO} onde entra o número dela) + descricao_os_complementar (o que falta,
  local e se há risco).
- devolver_equipe: relatorio (curto) + mensagem_equipe (liste cada correção necessária, de forma direta e respeitosa).
- revisao_manual: só relatorio, explicando ao operador do CCO por que o sistema não sugeriu ação.

Regras:
- Use apenas os dados fornecidos. Não invente datas, nomes, materiais ou números.
- A mensagem ao solicitante não cita nomes de funcionários nem detalhes internos; trata a pessoa pelo nome se houver;
  cita o protocolo; agradece o aviso; assina "Central de Manutenção – Motiva".
- Se o serviço terminou fora do prazo, o relatório registra o atraso. A mensagem ao solicitante não precisa detalhar.
"""


def _dados(ex: Execucao, sol: Optional[dict], acao: str) -> dict:
    return {
        "acao": acao, "descricao_acao": ACOES[acao], "motivo": ex.motivo, "fora_do_prazo": ex.fora_prazo,
        "solicitacao": None if sol is None else {k: sol.get(k) for k in (
            "protocolo", "categoria", "prioridade", "resumo", "rodovia", "km", "sentido", "solicitante",
            "recebida_em", "prazo_atendimento", "equipe")},
        "ficha": ex.ficha.to_dict(),
        "conferencias": [{k: v[k] for k in ("descricao", "ok", "detalhe")} for v in ex.verificacoes],
    }


def _com_llm(ex: Execucao, sol: Optional[dict], acao: str, cliente: Any, modelo: str) -> dict:
    r = cliente.messages.create(
        model=modelo, max_tokens=1500, system=PROMPT_TEXTOS, tools=[FERRAMENTA_TEXTOS],
        tool_choice={"type": "tool", "name": FERRAMENTA_TEXTOS["name"]},
        messages=[{"role": "user", "content": json.dumps(_dados(ex, sol, acao), ensure_ascii=False, indent=1)}],
    )
    d = next(b.input for b in r.content if getattr(b, "type", None) == "tool_use")
    if acao == ACAO_OS_COMPLEMENTAR and d.get("mensagem_solicitante") \
            and MARCADOR_NOVO_PROTOCOLO not in d["mensagem_solicitante"]:
        d["mensagem_solicitante"] += f"\nNova ordem de serviço: {MARCADOR_NOVO_PROTOCOLO}."
    return {k: (d.get(k) or "").strip() for k in ("relatorio", "mensagem_solicitante", "mensagem_equipe",
                                                  "descricao_os_complementar")} | {"metodo": "llm"}


# ------------------------------------------------------ modelos de texto ---
def _local(rodovia, km, sentido=None) -> str:
    s = f"{rodovia or 'rodovia ?'}, km " + (format(km, "g").replace(".", ",") if km is not None else "?")
    return s + (f", sentido {sentido}" if sentido else "")


def _modelo(ex: Execucao, sol: Optional[dict], acao: str) -> dict:
    f = ex.ficha
    servico = (f.servico_executado or "não informado").rstrip(". ")
    prot = (sol or {}).get("protocolo") or f.protocolo or "(sem protocolo)"
    conf = "\n".join(f"  [{'OK' if v['ok'] else ('--' if v['ok'] is None else 'X ')}] {v['descricao']}: {v['detalhe']}"
                     for v in ex.verificacoes)
    linhas = [f"RELATÓRIO DE ENCERRAMENTO – {prot}"]
    if sol:
        linhas.append(f"Pedido: {sol['categoria']} em {_local(sol['rodovia'], sol['km'], sol['sentido'])}; "
                      f"aberto em {_fmt(sol['recebida_em'])}, prioridade {sol['prioridade']}, "
                      f"prazo {_fmt(sol['prazo_atendimento'])}.")
        linhas.append(f"Descrição original: {sol['resumo']}")
    linhas.append(f"Execução: {servico}.")
    linhas.append(f"Equipe: {f.equipe or '-'} | Responsável: {f.responsavel or '-'} | "
                  f"Início: {_fmt(f.inicio)} | Término: {_fmt(f.fim)}")
    if f.materiais:
        linhas.append(f"Materiais: {f.materiais}")
    sit = {"concluido": "concluído", "parcial": "parcial", "nao_executado": "não executado"}.get(f.situacao or "", "?")
    linhas.append(f"Situação: {sit}. Risco remanescente: {'SIM' if f.risco_remanescente else 'não'}."
                  + (f" Pendências: {f.pendencias}" if f.pendencias else ""))
    if ex.fora_prazo:
        linhas.append("Atenção: serviço concluído fora do prazo de atendimento.")
    linhas.append(f"Conferências automáticas:\n{conf}")
    linhas.append(f"Ação proposta: {ACOES[acao]}. Motivo: {ex.motivo}")
    if acao == ACAO_REVISAO:
        linhas.append("O sistema não sugeriu ação automática. Confira o documento original e escolha a ação.")
    out = {"relatorio": "\n".join(linhas), "mensagem_solicitante": "", "mensagem_equipe": "",
           "descricao_os_complementar": "", "metodo": "modelo"}

    nome = ((sol or {}).get("solicitante") or "").split(" - ")[0].strip()
    saud = f"Olá, {nome}." if nome else "Olá."
    if sol and acao == ACAO_ENCERRAR:
        out["mensagem_solicitante"] = (
            f"{saud}\n\nO seu pedido de manutenção (protocolo {prot}) em {_local(sol['rodovia'], sol['km'], sol['sentido'])} "
            f"foi atendido em {_fmt(f.fim)}.\nServiço realizado: {servico}.\n\n"
            "Obrigado por avisar. Se notar qualquer problema no local, responda esta mensagem citando o protocolo.\n\n"
            "Central de Manutenção – Motiva")
    if sol and acao == ACAO_OS_COMPLEMENTAR:
        out["mensagem_solicitante"] = (
            f"{saud}\n\nFizemos um primeiro atendimento ao seu pedido (protocolo {prot}) em "
            f"{_local(sol['rodovia'], sol['km'], sol['sentido'])}: {servico}.\n"
            f"Uma parte do serviço ainda precisa ser concluída e já abrimos uma nova ordem de serviço, "
            f"protocolo {MARCADOR_NOVO_PROTOCOLO}, que segue com prioridade.\n\n"
            "Obrigado por avisar.\n\nCentral de Manutenção – Motiva")
        out["descricao_os_complementar"] = (
            f"OS complementar do protocolo {prot} ({sol['categoria']}). "
            f"Pendência deixada pela equipe: {f.pendencias or 'serviço não concluído'}. "
            f"Local: {_local(sol['rodovia'], sol['km'], sol['sentido'])}. "
            + ("Há RISCO REMANESCENTE no local (sinalização provisória)." if f.risco_remanescente else ""))
    if acao == ACAO_DEVOLVER:
        erros = [f"- {v['descricao']}: {v['detalhe']}" for v in ex.verificacoes if v["ok"] is False]
        out["mensagem_equipe"] = (
            f"Equipe {f.equipe or (sol or {}).get('equipe') or ''},\n\n"
            f"A ficha de execução do protocolo {prot} voltou para correção antes do encerramento:\n"
            + "\n".join(erros)
            + "\n\nPor favor, confira e reenvie a ficha corrigida. O protocolo continua aberto.\n\nCCO – Motiva")
    return out


def redigir(ex: Execucao, sol: Optional[dict], acao: Optional[str] = None, cliente: Any = "auto",
            modelo: str = ia.MODELO_PADRAO) -> dict:
    acao = acao or ex.acao_proposta
    if cliente == "auto":
        cliente = ia._cliente_padrao()
    if cliente is not None:
        try:
            return _com_llm(ex, sol, acao, cliente, modelo)
        except Exception as exc:
            log.warning("Falha na redação por IA (%s); usando modelos de texto.", exc)
    return _modelo(ex, sol, acao)
