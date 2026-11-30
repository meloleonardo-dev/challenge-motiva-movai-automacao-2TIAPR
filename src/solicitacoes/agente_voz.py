"""Funções que o agente de voz chama (Sprint 1: abrir e consultar; Sprint 2: encerrar).

O agente transcreve a fala do profissional em campo e chama
`registrar_solicitacao_voz` com o texto. A função passa pelo mesmo pipeline dos
outros canais e devolve um dicionário com o protocolo e uma frase pronta para
ser falada de volta. `consultar_solicitacao` responde "qual o status do
protocolo X?".

`FERRAMENTAS_AGENTE` descreve as duas funções no formato de "tools" aceito por
LLMs (JSON Schema), para registrar direto no agente.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

from .modelos import STATUS_TRIAGEM, Entrada
from .pipeline import Pipeline

_pipeline: Optional[Pipeline] = None
_fluxo = None  # FluxoExecucao (Sprint 2), criado sob demanda


def _pl() -> Pipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = Pipeline.padrao()
    return _pipeline


def configurar(pipeline: Pipeline, fluxo=None) -> None:
    """Permite injetar um pipeline (ex.: em testes ou no servidor do agente)."""
    global _pipeline, _fluxo
    _pipeline = pipeline
    _fluxo = fluxo


def _fx():
    global _fluxo
    if _fluxo is None:
        from .execucao import FluxoExecucao
        _fluxo = FluxoExecucao(_pl())
    return _fluxo


def _falar_local(rodovia: Optional[str], km: Optional[float]) -> str:
    if rodovia and km is not None:
        return f"na {rodovia}, quilômetro {km:g}".replace(".", ",")
    if rodovia:
        return f"na {rodovia}"
    return "no local informado"


def registrar_solicitacao_voz(transcricao: str, operador: Optional[str] = None,
                              contato: Optional[str] = None, id_chamada: Optional[str] = None) -> dict[str, Any]:
    """Registra e encaminha uma solicitação ditada ao agente de voz."""
    if not transcricao or len(transcricao.strip()) < 5:
        return {"ok": False, "erro": "transcricao_vazia",
                "fala": "Não entendi a solicitação. Pode repetir o que precisa de manutenção e onde?"}
    id_chamada = id_chamada or uuid.uuid4().hex[:12]
    entrada = Entrada(canal="voz", texto=transcricao.strip(), origem=f"chamada {id_chamada}",
                      chave_origem=f"voz:{id_chamada}", solicitante=operador, contato=contato)
    s = _pl().processar(entrada)
    if s is None:
        return {"ok": False, "erro": "duplicada", "fala": "Essa chamada já foi registrada."}

    protocolo_falado = str(int(s.protocolo.split("-")[-1]))  # "MNT-2026-00014" -> "14"
    if s.status == STATUS_TRIAGEM:
        fala = (f"Registrei a solicitação com o protocolo {protocolo_falado}. "
                f"Ela vai passar por uma conferência no CCO antes de seguir para a equipe.")
    else:
        fala = (f"Registrei a solicitação de {s.categoria.replace('_', ' ')} {_falar_local(s.rodovia, s.km)}, "
                f"prioridade {s.prioridade}, protocolo {protocolo_falado}. "
                f"Já encaminhei para a equipe de {s.equipe}.")
    perguntas = {"rodovia": "Qual é a rodovia?", "km": "Em qual quilômetro?",
                 "sentido": "Em qual sentido?", "contato": None}
    falta = [perguntas[c] for c in s.campos_faltantes if perguntas.get(c)]
    if falta:
        fala += " Para completar o registro: " + " ".join(falta)
    return {"ok": True, "protocolo": s.protocolo, "status": s.status, "categoria": s.categoria,
            "prioridade": s.prioridade, "equipe": s.equipe, "prazo": s.prazo_atendimento,
            "campos_faltantes": s.campos_faltantes, "fala": fala}


def consultar_solicitacao(protocolo: str) -> dict[str, Any]:
    """Consulta status de uma solicitação pelo protocolo."""
    protocolo = protocolo.strip()
    if protocolo.isdigit():  # o usuário falou só o número: "catorze" -> "14"
        from datetime import datetime
        protocolo = f"MNT-{datetime.now().year}-{int(protocolo):05d}"
    r = _pl().registro.buscar(protocolo)
    if not r:
        return {"ok": False, "fala": f"Não encontrei o protocolo {protocolo}."}
    status = {"encaminhada": "encaminhada", "triagem_manual": "em conferência no CCO",
              "registrada": "registrada", "encerrada": "encerrada",
              "encerrada_com_pendencia": "encerrada com pendência (há uma OS complementar)",
              "devolvida_equipe": "aguardando correção da ficha pela equipe"}.get(r["status"], r["status"])
    return {"ok": True, **{k: r[k] for k in ("protocolo", "status", "categoria", "prioridade",
                                               "equipe", "prazo_atendimento")},
            "fala": f"A solicitação {r['protocolo']} está {status}"
                    + (f", com a equipe de {r['equipe']}" if r["equipe"] else "")
                    + f". Prazo de atendimento: {r['prazo_atendimento'] or 'a definir'}."}


# =========================================================================
# Sprint 2: encerramento da ordem de serviço
# =========================================================================
FALA_ACAO = {
    "encerrar": "encerrar o protocolo e responder ao solicitante",
    "os_complementar": "encerrar com pendência e abrir uma ordem de serviço complementar",
    "devolver_equipe": "devolver a ficha para a equipe corrigir",
    "revisao_manual": "mandar para revisão manual no CCO",
}


def _numero(protocolo: Optional[str]) -> str:
    try:
        return str(int((protocolo or "").split("-")[-1]))
    except ValueError:
        return protocolo or "sem número"


def _resumo_execucao(ex) -> dict[str, Any]:
    falhas = [v["detalhe"] for v in ex.verificacoes if v["ok"] is False and v["id"] != "prazo"]
    return {"id": ex.id, "protocolo": ex.protocolo, "acao_proposta": ex.acao_proposta, "motivo": ex.motivo,
            "fora_prazo": ex.fora_prazo, "status": ex.status, "problemas": falhas}


def registrar_execucao_voz(relato: str, operador: Optional[str] = None, protocolo: Optional[str] = None,
                           id_chamada: Optional[str] = None) -> dict[str, Any]:
    """A equipe de campo avisa por voz que terminou (ou não) o serviço."""
    if not relato or len(relato.strip()) < 10:
        return {"ok": False, "erro": "relato_vazio",
                "fala": "Não entendi. Diga o protocolo, o que foi feito e se o serviço ficou concluído."}
    ex = _fx().receber_relato(relato, operador=operador, id_chamada=id_chamada, protocolo=protocolo)
    if ex is None:
        return {"ok": False, "erro": "duplicada", "fala": "Esse relato já foi registrado."}
    falas = {
        "encerrar": f"Registrei a execução do protocolo {_numero(ex.protocolo)}. O supervisor vai conferir e "
                    f"aprovar o encerramento.",
        "os_complementar": f"Registrei que o protocolo {_numero(ex.protocolo)} ficou pendente. Vou sugerir ao "
                           f"supervisor abrir uma ordem complementar. Mantenha o local sinalizado.",
        "devolver_equipe": "Registrei, mas faltam dados para encerrar: " + "; ".join(
            v["detalhe"] for v in ex.verificacoes if v["ok"] is False and v["id"] != "prazo") + ". Pode completar?",
        "revisao_manual": "Registrei o relato, mas não consegui confirmar o protocolo. O CCO vai conferir.",
    }
    if ex.fora_prazo and ex.acao_proposta == "encerrar":
        falas["encerrar"] += " Atenção: o serviço terminou depois do prazo."
    return {"ok": True, **_resumo_execucao(ex), "fala": falas[ex.acao_proposta]}


def enviar_ficha_execucao(caminho_arquivo: str, operador: Optional[str] = None) -> dict[str, Any]:
    """Recebe a ficha (PDF ou foto) que o profissional mandou pelo app junto com a chamada."""
    from pathlib import Path
    if not Path(caminho_arquivo).exists():
        return {"ok": False, "erro": "arquivo_nao_encontrado", "fala": "Não recebi o arquivo da ficha."}
    try:
        ex = _fx().receber_arquivo(caminho_arquivo, operador=operador)
    except ValueError as exc:
        return {"ok": False, "erro": "formato", "fala": str(exc)}
    if ex is None:
        return {"ok": False, "erro": "duplicada", "fala": "Essa ficha já tinha sido enviada."}
    return {"ok": True, **_resumo_execucao(ex),
            "fala": f"Recebi a ficha do protocolo {_numero(ex.protocolo)}. Sugestão: {FALA_ACAO[ex.acao_proposta]}. "
                    "Aguardando aprovação do supervisor."}


def listar_aprovacoes_pendentes() -> dict[str, Any]:
    """Para o supervisor: o que está esperando decisão."""
    pend = _fx().pendentes()
    if not pend:
        return {"ok": True, "pendentes": [], "fala": "Não há encerramentos aguardando aprovação."}
    itens = [f"{_numero(e.id)}: protocolo {_numero(e.protocolo)}, sugestão {FALA_ACAO[e.acao_proposta]}"
             for e in pend[:5]]
    return {"ok": True, "pendentes": [_resumo_execucao(e) for e in pend],
            "fala": f"Há {len(pend)} aguardando aprovação. " + ". ".join(itens) + "."}


def decidir_encerramento(id_execucao: str, aprovador: str, decisao: str = "aprovar", acao: Optional[str] = None,
                         justificativa: Optional[str] = None) -> dict[str, Any]:
    """O supervisor aprova (ou rejeita) por voz. Só aqui a ação final é executada."""
    from .execucao import ErroAprovacao
    try:
        ex = _fx().decidir(id_execucao, aprovador=aprovador, decisao=decisao, acao=acao, comentario=justificativa)
    except ErroAprovacao as exc:
        return {"ok": False, "erro": "nao_permitido", "fala": str(exc)}
    if ex.status == "rejeitada":
        return {"ok": True, **_resumo_execucao(ex), "fala": f"Rejeitado. Nenhuma ação foi executada para {ex.id}."}
    r = ex.resultado
    fala = f"Feito: {FALA_ACAO[ex.acao_final]}."
    if r.get("novo_protocolo"):
        fala += f" Nova ordem: protocolo {_numero(r['novo_protocolo'])}, equipe de {r.get('nova_equipe')}."
    return {"ok": True, **_resumo_execucao(ex), "resultado": r, "fala": fala}


FERRAMENTAS_AGENTE = [
    {
        "name": "registrar_solicitacao_voz",
        "description": "Registra um pedido de manutenção da via ditado pelo profissional em campo e "
                       "encaminha à equipe responsável. Devolve o protocolo e uma frase para falar.",
        "input_schema": {
            "type": "object",
            "properties": {
                "transcricao": {"type": "string", "description": "O que o usuário disse, transcrito."},
                "operador": {"type": "string", "description": "Nome de quem está falando, se conhecido."},
                "contato": {"type": "string", "description": "Telefone ou rádio para retorno."},
                "id_chamada": {"type": "string", "description": "Id único da chamada (evita duplicidade)."},
            },
            "required": ["transcricao"],
        },
    },
    {
        "name": "consultar_solicitacao",
        "description": "Informa o status e o prazo de uma solicitação pelo número de protocolo.",
        "input_schema": {
            "type": "object",
            "properties": {"protocolo": {"type": "string", "description": "Ex.: MNT-2026-00012"}},
            "required": ["protocolo"],
        },
    },
]

FERRAMENTAS_AGENTE += [
    {
        "name": "registrar_execucao_voz",
        "description": "A equipe de campo informa por voz o resultado de um serviço (protocolo, o que foi feito, "
                       "se concluiu, se ainda há risco). Cria a proposta de encerramento para o supervisor aprovar.",
        "input_schema": {
            "type": "object",
            "properties": {
                "relato": {"type": "string", "description": "O que o profissional disse, transcrito."},
                "operador": {"type": "string", "description": "Nome e equipe de quem fala (vale como assinatura)."},
                "protocolo": {"type": "string", "description": "Número do protocolo, se dito separadamente."},
                "id_chamada": {"type": "string"},
            },
            "required": ["relato"],
        },
    },
    {
        "name": "enviar_ficha_execucao",
        "description": "Processa a ficha de execução (PDF ou foto) enviada pelo app durante a chamada.",
        "input_schema": {
            "type": "object",
            "properties": {"caminho_arquivo": {"type": "string"}, "operador": {"type": "string"}},
            "required": ["caminho_arquivo"],
        },
    },
    {
        "name": "listar_aprovacoes_pendentes",
        "description": "Lista os encerramentos que aguardam a aprovação do supervisor.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "decidir_encerramento",
        "description": "Registra a decisão do supervisor sobre um encerramento. Use somente quando o próprio "
                       "supervisor, identificado, disser explicitamente que aprova ou rejeita.",
        "input_schema": {
            "type": "object",
            "properties": {
                "id_execucao": {"type": "string", "description": "Ex.: EXE-2026-00003 ou só 3"},
                "aprovador": {"type": "string", "description": "Identificador do supervisor (ex.: rafael)."},
                "decisao": {"type": "string", "enum": ["aprovar", "rejeitar"]},
                "acao": {"type": "string", "enum": ["encerrar", "os_complementar", "devolver_equipe"],
                         "description": "Só se o supervisor quiser outra ação diferente da sugerida."},
                "justificativa": {"type": "string"},
            },
            "required": ["id_execucao", "aprovador", "decisao"],
        },
    },
]

FUNCOES = {"registrar_solicitacao_voz": registrar_solicitacao_voz,
           "consultar_solicitacao": consultar_solicitacao,
           "registrar_execucao_voz": registrar_execucao_voz,
           "enviar_ficha_execucao": enviar_ficha_execucao,
           "listar_aprovacoes_pendentes": listar_aprovacoes_pendentes,
           "decidir_encerramento": decidir_encerramento}


def executar_ferramenta(nome: str, argumentos: dict) -> dict:
    """Ponto único de despacho para o agente: executar_ferramenta(tool.name, tool.input)."""
    if nome not in FUNCOES:
        return {"ok": False, "erro": f"ferramenta desconhecida: {nome}"}
    return FUNCOES[nome](**argumentos)
