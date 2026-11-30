"""Estimativa de ganho do encerramento automatizado em relação ao processo manual.

As premissas ficam em config/ganho.json (tempo de cada etapa manual, volume diário,
taxa de exceções). Quando já há fichas processadas na base, o relatório mostra também
o que foi medido (tempo de processamento e exceções). A taxa medida na demo não entra
no cálculo, porque as fichas de exemplo foram montadas de propósito para cobrir as exceções.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from .modelos import ACAO_ENCERRAR

RAIZ = Path(__file__).resolve().parents[2]


def carregar(caminho: Optional[str | Path] = None) -> dict:
    caminho = Path(caminho or os.getenv("MOTIVA_GANHO", RAIZ / "config" / "ganho.json"))
    return json.loads(caminho.read_text(encoding="utf-8"))


def calcular(cfg: dict) -> dict:
    taxa = cfg["taxa_excecao_padrao"]
    manual = sum(cfg["manual_min"].values()) + taxa * cfg["manual_excecao_min"]
    auto = sum(cfg["automatizado_min"].values()) + taxa * cfg["automatizado_excecao_min"]
    n, dias = cfg["fichas_por_dia"], cfg["dias_uteis_mes"]
    h_dia_m, h_dia_a = manual * n / 60, auto * n / 60
    return {
        "taxa_excecao": taxa,
        "min_por_ficha_manual": round(manual, 1), "min_por_ficha_auto": round(auto, 1),
        "horas_dia_manual": round(h_dia_m, 1), "horas_dia_auto": round(h_dia_a, 1),
        "horas_mes_manual": round(h_dia_m * dias), "horas_mes_auto": round(h_dia_a * dias),
        "horas_mes_liberadas": round((h_dia_m - h_dia_a) * dias),
        "reducao_pct": round(100 * (1 - auto / manual)),
        "operadores_equivalentes": round((h_dia_m - h_dia_a) / cfg["horas_produtivas_por_operador_dia"], 1),
    }


def medir(registro) -> Optional[dict]:
    execs = registro.listar_execucoes(limite=100000)
    if not execs:
        return None
    exc = [x for x in execs if x.acao_proposta != ACAO_ENCERRAR or x.fora_prazo]
    return {"fichas": len(execs), "taxa_excecao": round(len(exc) / len(execs), 2),
            "tempo_medio_s": round(sum(x.tempo_processamento_s for x in execs) / len(execs), 2),
            "metodos": sorted({x.ficha.metodo for x in execs})}


def imprimir(registro=None, cfg: Optional[dict] = None) -> dict:
    cfg = cfg or carregar()
    medido = medir(registro) if registro is not None else None
    r = calcular(cfg)
    print("ESTIMATIVA DE GANHO – encerramento de OS (premissas em config/ganho.json)\n")
    print(f"{'Etapa':<46}{'Manual':>9}{'Automatizado':>15}")
    for etapa, m in cfg["manual_min"].items():
        print(f"{etapa:<46}{m:>7.1f} min")
    for etapa, m in cfg["automatizado_min"].items():
        print(f"{etapa:<46}{'':>9}{m:>11.1f} min")
    print(f"{'Exceções (× taxa de ' + format(r['taxa_excecao'], '.0%') + ')':<46}"
          f"{r['taxa_excecao'] * cfg['manual_excecao_min']:>7.1f} min{r['taxa_excecao'] * cfg['automatizado_excecao_min']:>11.1f} min")
    print("-" * 70)
    print(f"{'Por ficha':<46}{r['min_por_ficha_manual']:>7.1f} min{r['min_por_ficha_auto']:>11.1f} min")
    print(f"{'Por dia (' + str(cfg['fichas_por_dia']) + ' fichas)':<46}{r['horas_dia_manual']:>9.1f} h{r['horas_dia_auto']:>13.1f} h")
    print(f"{'Por mês (' + str(cfg['dias_uteis_mes']) + ' dias úteis)':<46}{r['horas_mes_manual']:>9} h{r['horas_mes_auto']:>13} h")
    print(f"\nRedução do tempo de operador: {r['reducao_pct']}%  ·  {r['horas_mes_liberadas']} h/mês liberadas  ·  "
          f"≈ {r['operadores_equivalentes']} operador(es) em tempo integral")
    if medido:
        print(f"\nMedido nesta base: {medido['fichas']} fichas, {medido['taxa_excecao']:.0%} com exceção, "
              f"processamento automático médio de {medido['tempo_medio_s']} s por ficha (leitura: {', '.join(medido['metodos'])}).")
        print("(A taxa de exceção medida não entra no cálculo: as fichas da demo cobrem as exceções de propósito.)")
    print("\nAs premissas de tempo manual são estimativas do grupo; validar cronometrando fichas reais.")
    return r
