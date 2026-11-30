"""Regras de decisão do encerramento: conferem a ficha contra o protocolo e propõem uma ação.

O sistema só PROPÕE. Nenhuma ação final acontece sem a aprovação do supervisor
(ver `execucao.FluxoExecucao.decidir`).

Ordem das conferências e o que cada falha provoca:

| # | Conferência                                   | Se falhar                         |
|---|-----------------------------------------------|-----------------------------------|
| 1 | Leitura confiável (confiança >= limiar)       | revisão manual no CCO (exceção)   |
| 2 | Protocolo existe                              | revisão manual no CCO (exceção)   |
| 3 | Protocolo aberto e sem outra ficha na fila    | revisão manual no CCO (exceção)   |
| 4 | Campos obrigatórios e assinatura              | devolver à equipe                 |
| 5 | Local confere (rodovia e km dentro da folga)  | devolver à equipe                 |
| 6 | Datas coerentes                               | devolver à equipe                 |
| 7 | Serviço concluído e sem risco remanescente    | encerrar com pendência + OS nova  |
| 8 | Dentro do prazo                               | encerra, mas exige justificativa  |
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from .modelos import (ACAO_DEVOLVER, ACAO_ENCERRAR, ACAO_OS_COMPLEMENTAR, ACAO_REVISAO, STATUS_FECHADOS,
                      FichaExecucao)

RAIZ = Path(__file__).resolve().parents[2]

ROTULO_CAMPO = {"protocolo": "protocolo", "rodovia": "rodovia", "km": "km", "servico_executado": "serviço executado",
                "situacao": "situação", "fim": "data/hora de término", "responsavel": "responsável",
                "assinada": "assinatura"}


def carregar_config(caminho: Optional[str | Path] = None) -> dict:
    caminho = Path(caminho or os.getenv("MOTIVA_EXECUCAO", RAIZ / "config" / "execucao.json"))
    return json.loads(caminho.read_text(encoding="utf-8"))


def _dt(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(v)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.astimezone()


def _fmt(v: Optional[str]) -> str:
    dt = _dt(v)
    return dt.strftime("%d/%m/%Y %H:%M") if dt else "?"


def _v(id_: str, descricao: str, ok: Optional[bool], detalhe: str) -> dict:
    return {"id": id_, "descricao": descricao, "ok": ok, "detalhe": detalhe}


def avaliar(ficha: FichaExecucao, sol: Optional[dict], cfg: dict, agora: Optional[datetime] = None,
            outras_pendentes: Optional[list[str]] = None) -> tuple[list[dict], str, str, bool]:
    """Devolve (verificações, ação proposta, motivo, fora_do_prazo).

    `outras_pendentes`: ids de outras fichas do mesmo protocolo ainda aguardando aprovação.
    """
    agora = agora or datetime.now().astimezone()
    vs: list[dict] = []

    # 1-3: exceções que impedem qualquer sugestão automática
    leitura_ok = ficha.confianca >= cfg["limiar_leitura"]
    vs.append(_v("leitura", "Leitura do documento confiável", leitura_ok,
                 f"confiança {ficha.confianca:.0%} ({ficha.metodo}); mínimo {cfg['limiar_leitura']:.0%}"
                 + (f". {ficha.observacoes}" if ficha.observacoes and not leitura_ok else "")))
    if not ficha.protocolo:
        vs.append(_v("protocolo", "Protocolo identificado no registro", False, "a ficha não traz protocolo legível"))
    elif sol is None:
        vs.append(_v("protocolo", "Protocolo identificado no registro", False,
                     f"{ficha.protocolo} não existe no registro"))
    else:
        vs.append(_v("protocolo", "Protocolo identificado no registro", True,
                     f"{sol['protocolo']}: {sol['categoria']}, {sol['rodovia'] or '?'} km {sol['km'] if sol['km'] is not None else '?'}"))
        aberto = sol["status"] not in STATUS_FECHADOS
        vs.append(_v("aberto", "Protocolo ainda aberto", aberto,
                     f"status atual: {sol['status']}" + ("" if aberto else " (ficha repetida ou protocolo errado?)")))
        if outras_pendentes:
            vs.append(_v("duplicidade", "Sem outra ficha do protocolo na fila", False,
                         f"já há ficha aguardando aprovação: {', '.join(outras_pendentes)}"))

    # 4: campos obrigatórios
    faltando = [ROTULO_CAMPO.get(c, c) for c in cfg["campos_obrigatorios"]
                if getattr(ficha, c, None) in (None, "", False)]
    vs.append(_v("obrigatorios", "Campos obrigatórios e assinatura", not faltando,
                 "completos" if not faltando else "faltando: " + ", ".join(faltando)))

    # 5: local
    if sol is not None:
        problemas, avisos = [], []
        if ficha.rodovia and sol["rodovia"] and ficha.rodovia != sol["rodovia"]:
            problemas.append(f"rodovia da ficha {ficha.rodovia} ≠ registro {sol['rodovia']}")
        if ficha.km is not None and sol["km"] is not None:
            dif = abs(ficha.km - sol["km"])
            if dif > cfg["tolerancia_km"]:
                problemas.append(f"km da ficha {ficha.km:g} ≠ registro {sol['km']:g} (diferença {dif:.1f} km, "
                                 f"folga {cfg['tolerancia_km']:g} km)")
        elif sol["km"] is None:
            avisos.append("registro original sem km; conferir no mapa")
        ok = None if (avisos and not problemas) else not problemas
        vs.append(_v("local", "Local da ficha confere com o protocolo", ok,
                     "; ".join(problemas + avisos) or f"{ficha.rodovia or '?'} km "
                     f"{'?' if ficha.km is None else format(ficha.km, 'g')}"))

    # 6: datas
    inicio, fim = _dt(ficha.inicio), _dt(ficha.fim)
    prob = []
    if fim:
        if fim > agora + timedelta(minutes=10):
            prob.append(f"término {_fmt(ficha.fim)} está no futuro")
        if inicio and inicio > fim:
            prob.append("início depois do término")
        if sol is not None and fim < _dt(sol["recebida_em"]):
            prob.append(f"término antes da abertura do protocolo ({_fmt(sol['recebida_em'])})")
    vs.append(_v("datas", "Datas coerentes", None if not fim else not prob,
                 "; ".join(prob) or (f"início {_fmt(ficha.inicio)}, término {_fmt(ficha.fim)}" if fim
                                     else "sem término para conferir")))

    # 7: situação
    concluido = ficha.situacao == "concluido" and not ficha.risco_remanescente
    det = {"concluido": "serviço concluído", "parcial": "serviço parcial",
           "nao_executado": "serviço não executado"}.get(ficha.situacao or "", "situação não informada")
    if ficha.risco_remanescente:
        det += "; ficha aponta RISCO REMANESCENTE no local"
    if ficha.pendencias:
        det += f"; pendência: {ficha.pendencias}"
    vs.append(_v("situacao", "Serviço concluído e local seguro", concluido, det))

    # 8: prazo (não bloqueia, mas exige justificativa na aprovação)
    fora_prazo = False
    if sol is not None and fim and sol.get("prazo_atendimento"):
        prazo = _dt(sol["prazo_atendimento"])
        fora_prazo = bool(prazo and fim > prazo)
        atraso = ""
        if fora_prazo:
            h = (fim - prazo).total_seconds() / 3600
            atraso = f"; atraso de {h:.0f} h" if h >= 1 else f"; atraso de {h * 60:.0f} min"
        vs.append(_v("prazo", "Dentro do prazo de atendimento", not fora_prazo,
                     f"prazo {_fmt(sol['prazo_atendimento'])} ({sol['prioridade']}), término {_fmt(ficha.fim)}{atraso}"))

    falhou = {v["id"] for v in vs if v["ok"] is False}
    motivos = [f"{v['descricao']}: {v['detalhe']}" for v in vs if v["ok"] is False and v["id"] != "prazo"]
    if falhou & {"leitura", "protocolo", "aberto", "duplicidade"}:
        acao = ACAO_REVISAO
    elif falhou & {"obrigatorios", "local", "datas"}:
        acao = ACAO_DEVOLVER
    elif "situacao" in falhou:
        acao = ACAO_OS_COMPLEMENTAR
    else:
        acao = ACAO_ENCERRAR
        motivos = ["todas as conferências passaram"]
        if fora_prazo:
            motivos.append("concluído FORA DO PRAZO: a aprovação exige justificativa")
    return vs, acao, " | ".join(motivos), fora_prazo
