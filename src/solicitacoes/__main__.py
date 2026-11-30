"""Linha de comando.

    python -m solicitacoes demo                 # copia exemplos e roda um ciclo
    python -m solicitacoes ciclo                # uma rodada de captura
    python -m solicitacoes monitorar -i 60      # roda continuamente
    python -m solicitacoes listar [--status triagem_manual]
    python -m solicitacoes exportar saida/registro.csv
    python -m solicitacoes voz "tem um buraco grande na SP-330 km 102 sentido interior"
    python -m solicitacoes consultar MNT-2026-00001

Sprint 2 – encerramento da ordem de serviço:
    python -m solicitacoes demo2 [--limpar] [--so-preparar]
    python -m solicitacoes fichas                       # processa dados/entrada/fichas
    python -m solicitacoes ficha caminho/ficha.pdf      # processa uma ficha (PDF, foto, .txt)
    python -m solicitacoes execucao-voz "terminei o tapa-buraco do protocolo 1..." --operador "Marcos"
    python -m solicitacoes pendentes
    python -m solicitacoes ver EXE-2026-00001
    python -m solicitacoes aprovar 1 --aprovador rafael [--acao os_complementar] [--comentario "..."]
    python -m solicitacoes rejeitar 1 --aprovador rafael --comentario "..."
    python -m solicitacoes corrigir 5 --aprovador rafael --protocolo 3 --km 45 ...
    python -m solicitacoes painel [--porta 8000] [--abrir]
    python -m solicitacoes ganho
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import time
from pathlib import Path

from . import agente_voz
from .execucao import ErroAprovacao, FluxoExecucao
from .modelos import ACOES
from .pipeline import Pipeline

RAIZ = Path(__file__).resolve().parents[2]


def _tabela(linhas: list[dict]) -> None:
    if not linhas:
        print("(nenhuma solicitação)")
        return
    print(f"{'PROTOCOLO':<16}{'CANAL':<9}{'CATEGORIA':<19}{'PRIOR.':<7}{'LOCAL':<18}{'IA':<12}{'STATUS':<25}EQUIPE")
    for r in linhas:
        local = f"{r['rodovia'] or '?'} km {r['km'] if r['km'] is not None else '?'}"
        ia = f"{r['metodo_ia']} {r['confianca']:.0%}"
        print(f"{r['protocolo']:<16}{r['canal']:<9}{r['categoria']:<19}{r['prioridade']:<7}{local:<18}{ia:<12}{r['status']:<25}{r['equipe'] or ''}")


def _tabela_execucoes(execs) -> None:
    if not execs:
        print("(nenhuma ficha)")
        return
    print(f"{'EXECUÇÃO':<16}{'CANAL':<8}{'PROTOCOLO':<16}{'LEITURA':<17}{'SUGESTÃO':<17}{'PRAZO':<7}{'STATUS':<22}MOTIVO")
    for x in execs:
        leitura = f"{x.ficha.metodo} {x.ficha.confianca:.0%}"
        print(f"{x.id:<16}{x.canal:<8}{(x.protocolo or '?'):<16}{leitura:<17}{x.acao_proposta:<17}"
              f"{('ATRASO' if x.fora_prazo else 'ok'):<7}{x.status:<22}{x.motivo[:90]}")


def _mostrar_execucao(x) -> None:
    print(f"\n{x.id} · {x.canal} · {x.origem} · protocolo {x.protocolo or '?'} · {x.status}")
    print(f"Leitura: {x.ficha.metodo} ({x.ficha.confianca:.0%}) · textos: {x.metodo_redacao} · {x.tempo_processamento_s:.2f} s")
    print("\nConferências:")
    for v in x.verificacoes:
        marca = "OK" if v["ok"] else ("--" if v["ok"] is None else "X ")
        print(f"  [{marca}] {v['descricao']}: {v['detalhe']}")
    print(f"\nSUGESTÃO: {ACOES[x.acao_proposta]}\nMotivo: {x.motivo}")
    for titulo, txt in (("RELATÓRIO", x.relatorio), ("RESPOSTA AO SOLICITANTE", x.mensagem_solicitante),
                        ("MENSAGEM À EQUIPE", x.mensagem_equipe), ("OS COMPLEMENTAR", x.descricao_os_complementar)):
        if txt:
            print(f"\n--- {titulo} ---\n{txt}")
    if x.status != "aguardando_aprovacao":
        print(f"\nDECISÃO: {x.status} por {x.aprovador} em {x.decidido_em} · ação {x.acao_final} · {x.comentario or ''}")
        print(json.dumps(x.resultado, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="solicitacoes", description="Automação de solicitações de manutenção da via")
    ap.add_argument("--dados", help="pasta de dados (padrão: ./dados)")
    ap.add_argument("--sem-llm", action="store_true", help="usa só as regras, sem chamar a API")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    sub.add_parser("ciclo")
    m = sub.add_parser("monitorar"); m.add_argument("-i", "--intervalo", type=int, default=60)
    l = sub.add_parser("listar"); l.add_argument("--status")
    e = sub.add_parser("exportar"); e.add_argument("destino", nargs="?", default="dados/saida/registro.csv")
    v = sub.add_parser("voz"); v.add_argument("texto"); v.add_argument("--operador")
    c = sub.add_parser("consultar"); c.add_argument("protocolo")
    # Sprint 2
    d2 = sub.add_parser("demo2", help="prepara protocolos, gera fichas de exemplo e processa")
    d2.add_argument("--limpar", action="store_true", help="apaga a pasta de dados antes")
    d2.add_argument("--so-preparar", action="store_true", help="só gera protocolos e fichas (para enviar pelo painel)")
    sub.add_parser("fichas", help="processa as fichas da pasta de entrada")
    fi = sub.add_parser("ficha"); fi.add_argument("arquivo"); fi.add_argument("--operador")
    ev = sub.add_parser("execucao-voz"); ev.add_argument("relato"); ev.add_argument("--operador"); ev.add_argument("--protocolo")
    sub.add_parser("pendentes")
    sub.add_parser("execucoes")
    vr = sub.add_parser("ver"); vr.add_argument("id")
    for nome in ("aprovar", "rejeitar"):
        p_ = sub.add_parser(nome); p_.add_argument("id"); p_.add_argument("--aprovador", required=True)
        p_.add_argument("--comentario"); p_.add_argument("--acao", choices=[k for k in ACOES if k != "revisao_manual"])
    co = sub.add_parser("corrigir"); co.add_argument("id"); co.add_argument("--aprovador", required=True)
    for campo in FluxoExecucao.CAMPOS_CORRIGIVEIS:
        co.add_argument(f"--{campo.replace('_', '-')}", dest=campo)
    pn = sub.add_parser("painel"); pn.add_argument("--porta", type=int, default=8000); pn.add_argument("--abrir", action="store_true")
    sub.add_parser("ganho", help="estimativa de ganho em relação ao processo manual")
    a = ap.parse_args(argv)

    if a.cmd == "demo2" and a.limpar:
        pasta = Path(a.dados or "dados")
        if pasta.exists():
            shutil.rmtree(pasta)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    pl = Pipeline.padrao(a.dados, cliente_llm=None if a.sem_llm else "auto")
    fluxo = FluxoExecucao(pl)
    agente_voz.configurar(pl, fluxo)

    if a.cmd == "demo":
        ex = RAIZ / "exemplos"
        pl.pastas.emails.mkdir(parents=True, exist_ok=True)
        pl.pastas.arquivos.mkdir(parents=True, exist_ok=True)
        for f in (ex / "emails").glob("*.eml"):
            shutil.copy(f, pl.pastas.emails)
        for f in list((ex / "arquivos").glob("*.csv")) + list((ex / "arquivos").glob("*.xlsx")):
            shutil.copy(f, pl.pastas.arquivos)
        pl.ciclo()
        print("\nAgente de voz:")
        print(json.dumps(agente_voz.registrar_solicitacao_voz(
            "Aqui é o inspetor Carlos. Defensa rompida depois do acidente na SP-330 quilômetro 151 "
            "sentido capital, tem pedaço de ferro na pista.", operador="Carlos (inspeção)",
            id_chamada="demo-001"), ensure_ascii=False, indent=2))
        print()
        _tabela(pl.registro.listar())
        print(f"\nNotificações geradas em: {pl.pastas.notificacoes}")
    elif a.cmd == "ciclo":
        _tabela([s.to_dict() for s in pl.ciclo()])
    elif a.cmd == "monitorar":
        print(f"Monitorando a cada {a.intervalo}s (Ctrl+C para sair)")
        while True:
            pl.ciclo()
            time.sleep(a.intervalo)
    elif a.cmd == "listar":
        _tabela(pl.registro.listar(a.status))
    elif a.cmd == "exportar":
        print(pl.registro.exportar_csv(a.destino))
    elif a.cmd == "voz":
        print(json.dumps(agente_voz.registrar_solicitacao_voz(a.texto, operador=a.operador), ensure_ascii=False, indent=2))
    elif a.cmd == "consultar":
        print(json.dumps(agente_voz.consultar_solicitacao(a.protocolo), ensure_ascii=False, indent=2))

    # ------------------------------------------------------------ Sprint 2 --
    elif a.cmd == "demo2":
        from . import demo
        if pl.registro.listar(limite=1):
            raise SystemExit("A pasta de dados já tem registros. Rode com --limpar para recomeçar a demo.")
        out = demo.rodar(pl, processar=not a.so_preparar)
        print("\nProtocolos usados na demo:", json.dumps(out["protocolos"], ensure_ascii=False))
        print(f"Fichas de exemplo em: {out['pasta_fichas']}")
        if not a.so_preparar:
            print("\nAgente de voz (relato da equipe):")
            print(json.dumps(out["voz"], ensure_ascii=False, indent=2))
            print()
            _tabela_execucoes(fluxo.pendentes())
            print("\nNada foi encerrado ainda: tudo aguarda aprovação. Abra o painel ou use 'aprovar'.")
    elif a.cmd == "fichas":
        _tabela_execucoes(fluxo.ciclo())
    elif a.cmd == "ficha":
        x = fluxo.receber_arquivo(a.arquivo, operador=a.operador)
        print("Ficha repetida: já tinha sido recebida." if x is None else "")
        if x:
            _mostrar_execucao(x)
    elif a.cmd == "execucao-voz":
        print(json.dumps(agente_voz.registrar_execucao_voz(a.relato, operador=a.operador, protocolo=a.protocolo),
                         ensure_ascii=False, indent=2))
    elif a.cmd == "pendentes":
        _tabela_execucoes(fluxo.pendentes())
    elif a.cmd == "execucoes":
        _tabela_execucoes(list(reversed(pl.registro.listar_execucoes())))
    elif a.cmd == "ver":
        x = fluxo.buscar(a.id)
        if x is None:
            raise SystemExit(f"{a.id} não encontrada")
        _mostrar_execucao(x)
    elif a.cmd in ("aprovar", "rejeitar"):
        try:
            x = fluxo.decidir(a.id, aprovador=a.aprovador, decisao=a.cmd, acao=a.acao, comentario=a.comentario)
        except ErroAprovacao as exc:
            raise SystemExit(f"NÃO PERMITIDO: {exc}")
        _mostrar_execucao(x)
    elif a.cmd == "corrigir":
        campos = {c: getattr(a, c) for c in FluxoExecucao.CAMPOS_CORRIGIVEIS if getattr(a, c) is not None}
        try:
            x = fluxo.corrigir_dados(a.id, a.aprovador, **campos)
        except ErroAprovacao as exc:
            raise SystemExit(f"NÃO PERMITIDO: {exc}")
        _mostrar_execucao(x)
    elif a.cmd == "painel":
        from .painel import servir
        servir(fluxo, a.porta, a.abrir)
    elif a.cmd == "ganho":
        from .ganho import imprimir
        imprimir(pl.registro)


if __name__ == "__main__":
    main()
