"""Demonstração da Sprint 2 com dados fictícios.

1. Abre os protocolos do Sprint 1 (e-mails e planilhas de exemplo) como se tivessem
   chegado há 3 dias, para que prazos e datas façam sentido.
2. Gera as fichas de execução de exemplo (PDF, PDF de texto, foto) em dados/exemplos_fichas.
3. (opcional) Processa as fichas e um relato por voz, deixando tudo na fila de aprovação.
"""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path

from . import agente_voz, exemplos_fichas
from .execucao import FluxoExecucao
from .pipeline import Pipeline

RAIZ = Path(__file__).resolve().parents[2]
DIAS_ATRAS = 3


def _achar(pl: Pipeline, categoria: str, rodovia: str, km: float) -> str:
    for r in pl.registro.listar(limite=1000):
        if r["rodovia"] == rodovia and r["km"] is not None and abs(r["km"] - km) < 0.6:
            return r["protocolo"]
    raise RuntimeError(f"Protocolo de {categoria} em {rodovia} km {km} não encontrado no registro.")


def preparar(pl: Pipeline) -> tuple[dict, datetime, Path]:
    ex = RAIZ / "exemplos"
    pl.pastas.emails.mkdir(parents=True, exist_ok=True)
    pl.pastas.arquivos.mkdir(parents=True, exist_ok=True)
    for f in (ex / "emails").glob("*.eml"):
        shutil.copy(f, pl.pastas.emails)
    for f in list((ex / "arquivos").glob("*.csv")) + list((ex / "arquivos").glob("*.xlsx")):
        shutil.copy(f, pl.pastas.arquivos)
    pl.ciclo()

    # simula que os pedidos chegaram há 3 dias: recalcula abertura e prazo
    base = (datetime.now().astimezone() - timedelta(days=DIAS_ATRAS)).replace(second=0, microsecond=0)
    horas = pl.config["prazo_horas"]
    with pl.registro._con as con:
        for r in pl.registro.listar(limite=1000):
            prazo = base + timedelta(hours=horas.get(r["prioridade"], 48))
            con.execute("UPDATE solicitacoes SET recebida_em = ?, prazo_atendimento = ? WHERE protocolo = ?",
                        (base.isoformat(timespec="seconds"), prazo.isoformat(timespec="minutes"), r["protocolo"]))

    protocolos = {
        "pavimento": _achar(pl, "pavimento", "SP-330", 102.3),
        "sinalizacao": _achar(pl, "sinalizacao", "BR-116", 230),
        "conservacao_verde": _achar(pl, "conservacao_verde", "SP-348", 45),
        "defensa": _achar(pl, "defensa", "SP-075", 12),
        "iluminacao": _achar(pl, "iluminacao", "SP-280", 35),
        "arvore": _achar(pl, "conservacao_verde", "SP-280", 41),
    }
    pasta = pl.pastas.raiz / "exemplos_fichas"
    exemplos_fichas.gerar(pasta, protocolos, base)
    return protocolos, base, pasta


def rodar(pl: Pipeline, processar: bool = True) -> dict:
    protocolos, base, pasta = preparar(pl)
    fluxo = FluxoExecucao(pl)
    agente_voz.configurar(pl, fluxo)
    out = {"protocolos": protocolos, "pasta_fichas": str(pasta), "execucoes": []}
    if processar:
        fluxo.pasta_fichas.mkdir(parents=True, exist_ok=True)
        for f in sorted(pasta.iterdir()):
            shutil.copy(f, fluxo.pasta_fichas)
        out["execucoes"] = fluxo.ciclo()
        numero = str(int(protocolos["arvore"].split("-")[-1]))
        out["voz"] = agente_voz.registrar_execucao_voz(exemplos_fichas.RELATO_VOZ.format(numero=numero),
                                                       operador="Sérgio Ramos (Conservação Verde)",
                                                       id_chamada="demo-execucao-001")
    return out
