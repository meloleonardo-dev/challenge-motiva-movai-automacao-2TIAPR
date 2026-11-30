"""Painel web de aprovação (interface do supervisor do CCO).

    python -m solicitacoes painel            # http://localhost:8000

Só usa a biblioteca padrão do Python. Telas:
* /                  fila de aprovação, envio de ficha, relato por voz simulado, processar pasta
* /execucao/<id>     documento original, dados lidos pela IA, conferências, textos editáveis e decisão
* /protocolos        registro de solicitações com o status atualizado
* /protocolo/<p>     histórico de um protocolo
"""
from __future__ import annotations

import html
import json
import logging
import mimetypes
import re
import webbrowser
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import ia
from .documentos import EXTENSOES_ACEITAS
from .execucao import ErroAprovacao, FluxoExecucao
from .modelos import ACAO_REVISAO, ACOES, EXEC_AGUARDANDO, Execucao
from .regras_execucao import _fmt

log = logging.getLogger(__name__)
e = html.escape

CORES_ACAO = {"encerrar": "verde", "os_complementar": "laranja", "devolver_equipe": "amarelo", "revisao_manual": "vermelho"}
NOMES_ACAO = {"encerrar": "Encerrar", "os_complementar": "OS complementar", "devolver_equipe": "Devolver à equipe",
              "revisao_manual": "Revisão manual"}
NOMES_STATUS = {"aguardando_aprovacao": "aguardando aprovação", "executada": "aprovada e executada",
                "rejeitada": "rejeitada"}

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f3f5f8;color:#1d2733;font-size:15px}
header{background:#0b3d6b;color:#fff;padding:14px 28px;display:flex;align-items:center;gap:28px}
header b{font-size:18px;letter-spacing:.2px}header a{color:#cfe0f2;text-decoration:none;font-size:14px}header a:hover{color:#fff}
main{max-width:1280px;margin:0 auto;padding:22px 28px 60px}
h1{font-size:22px;margin:4px 0 16px}h2{font-size:16px;margin:0 0 12px;color:#0b3d6b}
.card{background:#fff;border:1px solid #dde3ea;border-radius:10px;padding:18px 20px;margin-bottom:18px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:18px}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #eef1f4;vertical-align:top;font-size:14px}
th{color:#5b6b7c;font-weight:600;font-size:12.5px;text-transform:uppercase;letter-spacing:.4px}
tr.link:hover{background:#f6f9fc;cursor:pointer}
.tag{display:inline-block;padding:3px 9px;border-radius:999px;font-size:12.5px;font-weight:600;white-space:nowrap}
.verde{background:#e1f4e7;color:#1b6b35}.laranja{background:#fdebd9;color:#a14b07}.amarelo{background:#fdf5d3;color:#7a5c00}
.vermelho{background:#fde2e2;color:#a42020}.cinza{background:#eceff3;color:#4b5866}.azul{background:#e3eefa;color:#0b3d6b}
.ok{color:#1b6b35;font-weight:700}.x{color:#a42020;font-weight:700}.na{color:#8a96a3;font-weight:700}
label{display:block;font-size:13px;color:#4b5866;margin:10px 0 4px;font-weight:600}
input,select,textarea{width:100%;padding:8px 10px;border:1px solid #c9d2dc;border-radius:7px;font:inherit;font-size:14px;background:#fff}
textarea{min-height:120px;font-family:ui-monospace,Consolas,monospace;font-size:13px;line-height:1.45}
button{padding:9px 18px;border:0;border-radius:7px;font:inherit;font-weight:600;cursor:pointer}
.btn{background:#0b3d6b;color:#fff}.btn-verde{background:#1e8449;color:#fff}.btn-vermelho{background:#fff;color:#a42020;border:1px solid #e3a5a5}
.btn-claro{background:#e3eefa;color:#0b3d6b}
.msg{padding:12px 16px;border-radius:8px;margin-bottom:16px;font-weight:500}.msg.ok{background:#e1f4e7;color:#1b6b35}.msg.erro{background:#fde2e2;color:#a42020}
.muted{color:#6b7886;font-size:13px}.doc{width:100%;height:640px;border:1px solid #dde3ea;border-radius:8px;background:#fafbfc}
img.doc{height:auto;max-height:720px;object-fit:contain}
.proposta{border-left:5px solid;padding:12px 16px;border-radius:8px;margin-bottom:14px}
.proposta.verde{border-color:#1e8449}.proposta.laranja{border-color:#d35400}.proposta.amarelo{border-color:#c9a400}.proposta.vermelho{border-color:#c0392b}
.big{font-size:28px;font-weight:700;color:#0b3d6b}.acoes{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap}
pre{white-space:pre-wrap;background:#f6f8fa;border:1px solid #e4e8ee;border-radius:8px;padding:12px;font-size:13px}
kbd{background:#eceff3;border-radius:4px;padding:1px 6px;font-size:12.5px}
"""


def _tag(acao: str) -> str:
    return f'<span class="tag {CORES_ACAO.get(acao, "cinza")}">{e(NOMES_ACAO.get(acao, acao))}</span>'


def _status_tag(ex: Execucao) -> str:
    cor = {"aguardando_aprovacao": "azul", "executada": "verde", "rejeitada": "cinza"}[ex.status]
    return f'<span class="tag {cor}">{e(NOMES_STATUS[ex.status])}</span>'


def _pagina(titulo: str, corpo: str, msg: str = "", erro: str = "") -> bytes:
    aviso = (f'<div class="msg ok">{e(msg)}</div>' if msg else "") + (f'<div class="msg erro">{e(erro)}</div>' if erro else "")
    return f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8"><title>{e(titulo)} · Motiva</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style></head><body>
<header><b>Motiva · Encerramento de OS</b><a href="/">Fila de aprovação</a><a href="/protocolos">Protocolos</a></header>
<main>{aviso}{corpo}</main></body></html>""".encode("utf-8")


class Painel:
    def __init__(self, fluxo: FluxoExecucao):
        self.fluxo = fluxo

    # ------------------------------------------------------------- telas --
    def inicio(self) -> str:
        pend = self.fluxo.pendentes()
        todas = self.fluxo.registro.listar_execucoes(limite=50)
        decididas = [x for x in todas if x.status != EXEC_AGUARDANDO][:12]
        linhas = "".join(
            f'<tr class="link" onclick="location=\'/execucao/{x.id}\'"><td><b>{x.id}</b><div class="muted">{e(x.canal)}</div></td>'
            f'<td>{e(x.protocolo or "?")}</td><td>{e(x.ficha.responsavel or "-")}</td><td>{_tag(x.acao_proposta)}'
            + (' <span class="tag vermelho">fora do prazo</span>' if x.fora_prazo else "")
            + f'</td><td class="muted">{e(x.motivo[:140])}</td></tr>' for x in pend) or \
            '<tr><td colspan="5" class="muted">Nenhuma ficha aguardando aprovação.</td></tr>'
        dec = "".join(
            f'<tr class="link" onclick="location=\'/execucao/{x.id}\'"><td>{x.id}</td><td>{e(x.protocolo or "?")}</td>'
            f'<td>{_tag(x.acao_final) if x.acao_final else "-"}</td><td>{_status_tag(x)}</td><td class="muted">{e(x.aprovador or "")}</td></tr>'
            for x in decididas) or '<tr><td colspan="5" class="muted">Nada decidido ainda.</td></tr>'
        n_ok = sum(1 for x in todas if x.status == "executada")
        aceitos = ", ".join(EXTENSOES_ACEITAS)
        return f"""
<div class="grid3">
 <div class="card"><div class="muted">Aguardando aprovação</div><div class="big">{len(pend)}</div></div>
 <div class="card"><div class="muted">Aprovadas e executadas</div><div class="big">{n_ok}</div></div>
 <div class="card"><div class="muted">Leitura por IA</div><div class="big" style="font-size:20px">{e(ia.nome_ia(self.fluxo.cliente))}</div></div>
</div>
<div class="card"><h2>Fila de aprovação</h2><table><tr><th>Execução</th><th>Protocolo</th><th>Responsável</th><th>Sugestão</th><th>Motivo</th></tr>{linhas}</table></div>
<div class="grid">
 <div class="card"><h2>Enviar ficha de execução</h2>
  <form method="post" action="/enviar" enctype="multipart/form-data">
   <label>Arquivo ({e(aceitos)})</label><input type="file" name="arquivo" required>
   <div class="acoes"><button class="btn">Enviar e processar</button></div></form>
  <form method="post" action="/processar" style="margin-top:14px"><span class="muted">ou processe tudo o que está em <kbd>dados/entrada/fichas</kbd></span>
   <div class="acoes"><button class="btn-claro">Processar pasta de entrada</button></div></form>
 </div>
 <div class="card"><h2>Relato por voz (simula o agente)</h2>
  <form method="post" action="/voz">
   <label>Quem fala</label><input name="operador" placeholder="Ex.: Sérgio Ramos (Conservação Verde)">
   <label>Transcrição</label><textarea name="relato" style="min-height:90px" placeholder="Terminei a limpeza do bueiro do protocolo 5, SP-330 km 118,5..."></textarea>
   <div class="acoes"><button class="btn">Registrar relato</button></div></form>
 </div>
</div>
<div class="card"><h2>Decididas recentemente</h2><table><tr><th>Execução</th><th>Protocolo</th><th>Ação final</th><th>Status</th><th>Aprovador</th></tr>{dec}</table></div>"""

    def execucao(self, ex: Execucao) -> str:
        f = ex.ficha
        if ex.arquivo and Path(ex.arquivo).suffix.lower() == ".pdf":
            doc = f'<iframe class="doc" src="/documento/{ex.id}#view=FitH&navpanes=0"></iframe>'
        elif ex.arquivo:
            doc = f'<img class="doc" src="/documento/{ex.id}" alt="ficha">'
        else:
            doc = f'<pre>{e(ex.resultado.get("transcricao", "(relato por voz)"))}</pre>'
        campos = [("Protocolo", f.protocolo), ("Rodovia / km", f"{f.rodovia or '?'} km {'?' if f.km is None else format(f.km, 'g')}"),
                  ("Sentido", f.sentido), ("Serviço executado", f.servico_executado),
                  ("Situação", f.situacao), ("Risco remanescente", "SIM" if f.risco_remanescente else "não"),
                  ("Pendências", f.pendencias), ("Início", _fmt(f.inicio)), ("Término", _fmt(f.fim)),
                  ("Responsável", f.responsavel), ("Equipe", f.equipe), ("Materiais", f.materiais),
                  ("Assinada", "sim" if f.assinada else "NÃO"), ("Observações da leitura", f.observacoes)]
        tab = "".join(f"<tr><th style='width:34%'>{e(k)}</th><td>{e(str(v)) if v not in (None, '') else '<span class=muted>—</span>'}</td></tr>"
                      for k, v in campos)
        conf = "".join(
            f"<tr><td class='{'ok' if v['ok'] else ('na' if v['ok'] is None else 'x')}'>{'✓' if v['ok'] else ('–' if v['ok'] is None else '✗')}</td>"
            f"<td><b>{e(v['descricao'])}</b><div class='muted'>{e(v['detalhe'])}</div></td></tr>" for v in ex.verificacoes)
        cor = CORES_ACAO[ex.acao_proposta]
        proposta = (f'<div class="proposta {cor}"><div class="muted">Sugestão do sistema</div>'
                    f'<div style="font-size:18px;font-weight:700;margin:4px 0">{e(ACOES[ex.acao_proposta])}</div>'
                    f'<div class="muted">{e(ex.motivo)}</div>'
                    + ('<div style="margin-top:6px"><span class="tag vermelho">Concluído fora do prazo: justificativa obrigatória</span></div>' if ex.fora_prazo else "")
                    + "</div>")
        leitura = f"Leitura: <b>{e(f.metodo)}</b>, confiança {f.confianca:.0%} · Textos: <b>{e(ex.metodo_redacao)}</b> · Processado em {ex.tempo_processamento_s:.1f} s"

        if ex.status == EXEC_AGUARDANDO:
            aprovadores = "".join(f'<option value="{k}">{e(v["nome"])} – {e(v["cargo"])}</option>'
                                  for k, v in self.fluxo.cfg["aprovadores"].items())
            opcoes = "".join(f'<option value="{k}" {"selected" if k == ex.acao_proposta else ""}>{e(v)}</option>'
                             for k, v in ACOES.items() if k != ACAO_REVISAO)
            if ex.acao_proposta == ACAO_REVISAO:
                opcoes = '<option value="" selected disabled>Escolha a ação…</option>' + opcoes
            textos = ""
            if ex.relatorio:
                textos += f'<label>Relatório de encerramento (registro interno)</label><textarea name="relatorio" style="min-height:220px">{e(ex.relatorio)}</textarea>'
            if ex.mensagem_solicitante:
                textos += f'<label>Resposta ao solicitante</label><textarea name="mensagem_solicitante" style="min-height:160px">{e(ex.mensagem_solicitante)}</textarea>'
            if ex.mensagem_equipe:
                textos += f'<label>Mensagem à equipe de campo</label><textarea name="mensagem_equipe" style="min-height:150px">{e(ex.mensagem_equipe)}</textarea>'
            if ex.descricao_os_complementar:
                textos += f'<label>Nova OS complementar</label><pre>{e(ex.descricao_os_complementar)}</pre>'
            decisao = f"""
<div class="card"><h2>Decisão do supervisor</h2>
 <p class="muted" style="margin-top:0">Nada é enviado nem alterado no registro antes desta aprovação. Os textos abaixo foram {'redigidos pela IA' if ex.metodo_redacao == 'llm' else 'gerados automaticamente'} e podem ser editados.</p>
 <form method="post" action="/execucao/{ex.id}/decidir">
  {textos}
  <div class="grid" style="gap:14px">
   <div><label>Aprovador</label><select name="aprovador">{aprovadores}</select></div>
   <div><label>Ação a executar</label><select name="acao">{opcoes}</select></div>
  </div>
  <label>Justificativa / comentário {'(obrigatória: fora do prazo)' if ex.fora_prazo else '(obrigatória para rejeitar ou mudar a ação)'}</label>
  <input name="comentario" placeholder="Ex.: equipe deslocada para atendimento de acidente">
  <div class="acoes"><button class="btn-verde" name="decisao" value="aprovar">Aprovar e executar</button>
   <button class="btn-vermelho" name="decisao" value="rejeitar">Rejeitar</button></div>
 </form></div>"""
            correcao = ""
            if ex.acao_proposta in (ACAO_REVISAO, "devolver_equipe"):
                sit = "".join(f'<option value="{s}" {"selected" if f.situacao == s else ""}>{s}</option>'
                              for s in ("", "concluido", "parcial", "nao_executado"))
                correcao = f"""
<div class="card"><h2>Corrigir dados lidos (exceção tratada pelo CCO)</h2>
 <p class="muted" style="margin-top:0">Use quando a leitura falhou ou o protocolo está errado. Depois de salvar, o sistema confere tudo de novo.</p>
 <form method="post" action="/execucao/{ex.id}/corrigir"><div class="grid3" style="gap:12px">
  <div><label>Protocolo</label><input name="protocolo" value="{e(f.protocolo or '')}"></div>
  <div><label>Rodovia</label><input name="rodovia" value="{e(f.rodovia or '')}"></div>
  <div><label>Km</label><input name="km" value="{'' if f.km is None else format(f.km, 'g')}"></div>
  <div><label>Situação</label><select name="situacao">{sit}</select></div>
  <div><label>Término (dd/mm/aaaa hh:mm)</label><input name="fim" value="{e(_fmt(f.fim) if f.fim else '')}"></div>
  <div><label>Responsável</label><input name="responsavel" value="{e(f.responsavel or '')}"></div>
 </div><label>Serviço executado</label><input name="servico_executado" value="{e(f.servico_executado or '')}">
  <label><input type="checkbox" name="assinada" value="sim" style="width:auto" {'checked' if f.assinada else ''}> Ficha assinada pelo responsável</label>
  <label>Operador que conferiu</label><select name="aprovador">{aprovadores}</select>
  <div class="acoes"><button class="btn-claro">Salvar e conferir de novo</button></div></form></div>"""
            decisao = (correcao + decisao) if ex.acao_proposta == ACAO_REVISAO else (decisao + correcao)
        else:
            r = ex.resultado
            arqs = "".join(f'<li><a href="/arquivo?p={quote(str(v))}">{e(k)}: {e(Path(str(v)).name)}</a></li>'
                           for k, v in r.items() if isinstance(v, str) and ("/" in v or "\\" in v) and Path(v).exists())
            extra = ""
            if r.get("novo_protocolo"):
                extra += f"<p>Nova OS: <a href='/protocolo/{e(r['novo_protocolo'])}'><b>{e(r['novo_protocolo'])}</b></a> → {e(r.get('nova_equipe') or '')}</p>"
            if r.get("status_protocolo"):
                extra += f"<p>Status do protocolo: <span class='tag azul'>{e(r['status_protocolo'])}</span></p>"
            decisao = f"""<div class="card"><h2>Decisão</h2>
<p>{_status_tag(ex)} {(' → ' + _tag(ex.acao_final)) if ex.acao_final else ''}</p>
<p><b>{e(ex.aprovador or '')}</b> em {e(_fmt(ex.decidido_em))}</p>{f"<p>Comentário: {e(ex.comentario)}</p>" if ex.comentario else ""}
{extra}{f"<p>Arquivos gerados:</p><ul>{arqs}</ul>" if arqs else ""}
{f"<label>Resposta enviada ao solicitante</label><pre>{e(ex.mensagem_solicitante)}</pre>" if ex.acao_final in ("encerrar", "os_complementar") and ex.mensagem_solicitante else ""}
</div>"""
        link_prot = f' · <a href="/protocolo/{e(ex.protocolo)}">histórico do protocolo</a>' if ex.protocolo else ""
        return f"""<h1>{ex.id} <span class="muted" style="font-size:15px">· protocolo {e(ex.protocolo or '?')} · {e(ex.canal)} · {e(ex.origem)}</span> {_status_tag(ex)}</h1>
<p class="muted" style="margin-top:-8px">{leitura}{link_prot}</p>
<div class="grid">
 <div><div class="card"><h2>Documento recebido</h2>{doc}</div></div>
 <div>{proposta}
  <div class="card"><h2>Conferências automáticas</h2><table>{conf}</table></div>
  <div class="card"><h2>{'Dados lidos pela IA' if f.metodo == 'llm' else 'Dados lidos do documento (' + e(f.metodo) + ')'}</h2><table>{tab}</table></div>
 </div>
</div>{decisao}"""

    def protocolos(self) -> str:
        cores = {"encerrada": "verde", "encerrada_com_pendencia": "laranja", "devolvida_equipe": "amarelo",
                 "triagem_manual": "vermelho", "encaminhada": "azul"}
        linhas = "".join(
            f"<tr class='link' onclick=\"location='/protocolo/{r['protocolo']}'\"><td><b>{r['protocolo']}</b></td><td>{e(r['canal'])}</td>"
            f"<td>{e(r['categoria'])}</td><td>{e(r['prioridade'])}</td><td>{e(r['rodovia'] or '?')} km {'' if r['km'] is None else format(r['km'], 'g')}</td>"
            f"<td><span class='tag {cores.get(r['status'], 'cinza')}'>{e(r['status'])}</span></td><td>{e(r['equipe'] or '')}</td>"
            f"<td class='muted'>{e(_fmt(r['prazo_atendimento']))}</td></tr>"
            for r in self.fluxo.registro.listar(limite=500))
        return f"""<h1>Protocolos</h1><div class="card"><table><tr><th>Protocolo</th><th>Canal</th><th>Categoria</th>
<th>Prioridade</th><th>Local</th><th>Status</th><th>Equipe</th><th>Prazo</th></tr>{linhas}</table></div>"""

    def protocolo(self, prot: str) -> str:
        r = self.fluxo.registro.buscar(prot)
        if not r:
            return f"<h1>Protocolo {e(prot)} não encontrado</h1>"
        hist = "".join(f"<tr><td class='muted'>{e(_fmt(h['quando']))}</td><td><b>{e(h['evento'])}</b></td><td>{e(h['autor'] or '')}</td><td>{e(h['detalhe'] or '')}</td></tr>"
                       for h in self.fluxo.registro.historico(prot)) or "<tr><td colspan=4 class='muted'>Sem eventos.</td></tr>"
        execs = [x for x in self.fluxo.registro.listar_execucoes(limite=500) if x.protocolo == r["protocolo"]]
        ex_l = "".join(f"<li><a href='/execucao/{x.id}'>{x.id}</a> {_tag(x.acao_proposta)} {_status_tag(x)}</li>" for x in execs)
        return f"""<h1>{e(r['protocolo'])} <span class="tag azul">{e(r['status'])}</span></h1>
<div class="grid"><div class="card"><h2>Solicitação</h2><table>
<tr><th>Categoria</th><td>{e(r['categoria'])} ({e(r['prioridade'])})</td></tr><tr><th>Local</th><td>{e(r['rodovia'] or '?')} km {r['km']} {e(r['sentido'] or '')}</td></tr>
<tr><th>Resumo</th><td>{e(r['resumo'])}</td></tr><tr><th>Solicitante</th><td>{e(r['solicitante'] or '-')} · {e(r['contato'] or '')}</td></tr>
<tr><th>Equipe</th><td>{e(r['equipe'] or '')}</td></tr><tr><th>Aberto em</th><td>{e(_fmt(r['recebida_em']))}</td></tr><tr><th>Prazo</th><td>{e(_fmt(r['prazo_atendimento']))}</td></tr>
</table></div><div class="card"><h2>Fichas de execução</h2><ul>{ex_l or '<li class=muted>nenhuma</li>'}</ul>
<h2 style="margin-top:18px">Histórico</h2><table>{hist}</table></div></div>"""


def _handler(painel: Painel):
    fluxo = painel.fluxo
    raiz_dados = fluxo.pipeline.pastas.raiz.resolve()

    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _enviar(self, corpo: bytes, tipo="text/html; charset=utf-8", status=200):
            self.send_response(status)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def _redir(self, local: str, msg: str = "", erro: str = ""):
            q = ("?msg=" + quote(msg)) if msg else (("?erro=" + quote(erro)) if erro else "")
            self.send_response(303)
            self.send_header("Location", local + q)
            self.end_headers()

        def _form(self) -> tuple[dict, dict]:
            n = int(self.headers.get("Content-Length") or 0)
            corpo = self.rfile.read(n)
            tipo = self.headers.get("Content-Type", "")
            if tipo.startswith("multipart/form-data"):
                msg = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {tipo}\r\n\r\n".encode() + corpo)
                campos, arquivos = {}, {}
                for parte in msg.iter_parts():
                    nome = parte.get_param("name", header="content-disposition")
                    if parte.get_filename():
                        arquivos[nome] = (parte.get_filename(), parte.get_payload(decode=True))
                    else:
                        campos[nome] = parte.get_content().strip()
                return campos, arquivos
            return {k: v[-1] for k, v in parse_qs(corpo.decode("utf-8"), keep_blank_values=True).items()}, {}

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[-1] for k, v in parse_qs(u.query).items()}
            msg, erro = q.get("msg", ""), q.get("erro", "")
            try:
                if u.path == "/":
                    return self._enviar(_pagina("Fila de aprovação", painel.inicio(), msg, erro))
                if u.path == "/protocolos":
                    return self._enviar(_pagina("Protocolos", painel.protocolos(), msg, erro))
                if m := re.fullmatch(r"/protocolo/([\w-]+)", u.path):
                    return self._enviar(_pagina(m.group(1), painel.protocolo(m.group(1)), msg, erro))
                if m := re.fullmatch(r"/execucao/([\w-]+)", u.path):
                    ex = fluxo.buscar(m.group(1))
                    if not ex:
                        return self._enviar(_pagina("Não encontrado", "<h1>Execução não encontrada</h1>"), status=404)
                    return self._enviar(_pagina(ex.id, painel.execucao(ex), msg, erro))
                if m := re.fullmatch(r"/documento/([\w-]+)", u.path):
                    ex = fluxo.buscar(m.group(1))
                    if ex and ex.arquivo and Path(ex.arquivo).exists():
                        tipo = mimetypes.guess_type(ex.arquivo)[0] or "application/octet-stream"
                        return self._enviar(Path(ex.arquivo).read_bytes(), tipo)
                if u.path == "/arquivo":
                    p = Path(unquote(q.get("p", ""))).resolve()
                    if raiz_dados in p.parents and p.exists():  # só arquivos da pasta de dados
                        return self._enviar(p.read_bytes(), "text/plain; charset=utf-8")
                return self._enviar(b"Nao encontrado", "text/plain", 404)
            except Exception as exc:  # o painel nunca derruba o servidor
                log.exception("Erro no painel")
                return self._enviar(_pagina("Erro", f"<h1>Erro</h1><pre>{e(str(exc))}</pre>"), status=500)

        def do_POST(self):
            u = urlparse(self.path)
            try:
                campos, arquivos = self._form()
                if u.path == "/enviar":
                    nome, dados = arquivos.get("arquivo", ("", b""))
                    nome = Path(nome or "").name
                    if not dados or Path(nome).suffix.lower() not in EXTENSOES_ACEITAS:
                        return self._redir("/", erro=f"Envie um arquivo {', '.join(EXTENSOES_ACEITAS)}.")
                    destino = fluxo.pasta_fichas
                    destino.mkdir(parents=True, exist_ok=True)
                    caminho = destino / nome
                    caminho.write_bytes(dados)
                    ex = fluxo.receber_arquivo(caminho)
                    fluxo.pasta_processadas.mkdir(parents=True, exist_ok=True)
                    caminho.replace(fluxo.pasta_processadas / nome)
                    if ex is None:
                        return self._redir("/", erro=f"A ficha {nome} já tinha sido recebida (mesmo conteúdo). Nada foi feito.")
                    return self._redir(f"/execucao/{ex.id}", msg=f"Ficha processada: sugestão {NOMES_ACAO[ex.acao_proposta]}.")
                if u.path == "/processar":
                    novas = fluxo.ciclo()
                    return self._redir("/", msg=f"{len(novas)} ficha(s) processada(s) da pasta de entrada.")
                if u.path == "/voz":
                    from . import agente_voz
                    r = agente_voz.registrar_execucao_voz(campos.get("relato", ""), operador=campos.get("operador") or None)
                    if not r["ok"]:
                        return self._redir("/", erro=r["fala"])
                    return self._redir(f"/execucao/{r['id']}", msg="Agente: " + r["fala"])
                if m := re.fullmatch(r"/execucao/([\w-]+)/decidir", u.path):
                    try:
                        ex = fluxo.decidir(m.group(1), aprovador=campos.get("aprovador", ""),
                                           decisao=campos.get("decisao", "aprovar"), acao=campos.get("acao") or None,
                                           comentario=campos.get("comentario"), relatorio=campos.get("relatorio"),
                                           mensagem_solicitante=campos.get("mensagem_solicitante"),
                                           mensagem_equipe=campos.get("mensagem_equipe"))
                    except ErroAprovacao as exc:
                        return self._redir(f"/execucao/{m.group(1)}", erro=str(exc))
                    txt = "Rejeitada. Nenhuma ação executada." if ex.status == "rejeitada" else \
                        f"Aprovada e executada: {ACOES[ex.acao_final]}."
                    return self._redir(f"/execucao/{ex.id}", msg=txt)
                if m := re.fullmatch(r"/execucao/([\w-]+)/corrigir", u.path):
                    dados = {k: v for k, v in campos.items() if k != "aprovador"}
                    dados["assinada"] = "sim" if campos.get("assinada") else ""
                    try:
                        ex = fluxo.corrigir_dados(m.group(1), campos.get("aprovador", ""), **dados)
                    except ErroAprovacao as exc:
                        return self._redir(f"/execucao/{m.group(1)}", erro=str(exc))
                    return self._redir(f"/execucao/{ex.id}",
                                       msg=f"Dados corrigidos. Nova sugestão: {NOMES_ACAO[ex.acao_proposta]}.")
                return self._enviar(b"Nao encontrado", "text/plain", 404)
            except Exception as exc:
                log.exception("Erro no painel")
                return self._enviar(_pagina("Erro", f"<h1>Erro</h1><pre>{e(str(exc))}</pre>"), status=500)

    return H


def servir(fluxo: FluxoExecucao, porta: int = 8000, abrir: bool = False) -> None:
    from . import agente_voz
    agente_voz.configurar(fluxo.pipeline, fluxo)
    srv = HTTPServer(("127.0.0.1", porta), _handler(Painel(fluxo)))
    url = f"http://localhost:{srv.server_address[1]}"
    print(f"Painel em {url}  (Ctrl+C para sair)")
    if abrir:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def criar_servidor(fluxo: FluxoExecucao, porta: int = 0) -> HTTPServer:
    """Usado nos testes: servidor sem bloquear."""
    from . import agente_voz
    agente_voz.configurar(fluxo.pipeline, fluxo)
    return HTTPServer(("127.0.0.1", porta), _handler(Painel(fluxo)))
