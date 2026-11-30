"""Captura automática das solicitações.

E-mail
  * Caixa real via IMAP (Gmail, Outlook etc.), lendo só mensagens não lidas.
  * Pasta local de arquivos .eml (para demonstração e testes sem servidor).
  Anexos .csv/.xlsx de um e-mail são salvos na pasta de entrada de arquivos e
  entram pelo caminho de planilha.

Arquivo
  * Qualquer .csv ou .xlsx deixado na pasta de entrada vira uma solicitação por
    linha. Depois de lido, o arquivo é movido para "processados".
"""
from __future__ import annotations

import csv
import email
import hashlib
import html
import imaplib
import logging
import os
import re
import shutil
from email import policy
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Iterator

from .modelos import Entrada

log = logging.getLogger(__name__)

COLUNAS_TEXTO = ("descricao", "descrição", "solicitacao", "solicitação", "ocorrencia", "ocorrência",
                 "texto", "mensagem", "problema", "observacao", "observação")
COLUNAS_SOLICITANTE = ("solicitante", "nome", "responsavel", "responsável")
COLUNAS_CONTATO = ("contato", "telefone", "email", "e-mail", "celular")


def _hash(*partes: str) -> str:
    return hashlib.sha1("|".join(partes).encode("utf-8")).hexdigest()[:16]


# --------------------------------------------------------------- E-mail ----
def _corpo_texto(msg: EmailMessage) -> str:
    parte = msg.get_body(preferencelist=("plain", "html"))
    if parte is None:
        return ""
    conteudo = parte.get_content()
    if parte.get_content_type() == "text/html":
        conteudo = html.unescape(re.sub(r"<[^>]+>", " ", conteudo))
    # remove histórico de respostas encaminhadas
    conteudo = re.split(r"\n-{2,}\s*Mensagem original|\nEm .{5,80} escreveu:", conteudo)[0]
    return re.sub(r"[ \t]+", " ", conteudo).strip()


def entrada_de_email(msg: EmailMessage, pasta_anexos: Path | None = None) -> Entrada | None:
    nome, endereco = parseaddr(msg.get("From", ""))
    assunto = msg.get("Subject", "").strip()
    corpo = _corpo_texto(msg)

    tem_planilha = False
    if pasta_anexos is not None:
        for anexo in msg.iter_attachments():
            arquivo = anexo.get_filename() or ""
            if arquivo.lower().endswith((".csv", ".xlsx")):
                pasta_anexos.mkdir(parents=True, exist_ok=True)
                destino = pasta_anexos / f"email_{_hash(msg.get('Message-ID', assunto))}_{Path(arquivo).name}"
                destino.write_bytes(anexo.get_payload(decode=True))
                log.info("Anexo %s salvo para captura de arquivo", destino.name)
                tem_planilha = True

    # E-mail que só carrega uma planilha: as linhas dela são as solicitações,
    # o corpo é apenas a mensagem de envio e não vira registro próprio.
    if tem_planilha:
        return None
    texto = f"{assunto}\n{corpo}".strip()
    if len(corpo) < 5 and not assunto:
        return None
    return Entrada(
        canal="email",
        texto=texto,
        origem=endereco or "desconhecido",
        chave_origem="email:" + (msg.get("Message-ID") or _hash(endereco, assunto, corpo)),
        solicitante=nome or None,
        contato=endereco or None,
    )


def ler_pasta_eml(pasta: str | Path, pasta_anexos: Path | None = None) -> Iterator[Entrada]:
    for arq in sorted(Path(pasta).glob("*.eml")):
        msg = email.message_from_bytes(arq.read_bytes(), policy=policy.default)
        e = entrada_de_email(msg, pasta_anexos)
        if e:
            yield e


def ler_imap(pasta_anexos: Path | None = None) -> Iterator[Entrada]:
    """Lê e marca como lidas as mensagens não lidas da caixa configurada."""
    host = os.getenv("MOTIVA_IMAP_HOST")
    if not host:
        return
    usuario, senha = os.environ["MOTIVA_IMAP_USER"], os.environ["MOTIVA_IMAP_PASSWORD"]
    caixa = os.getenv("MOTIVA_IMAP_FOLDER", "INBOX")
    with imaplib.IMAP4_SSL(host) as imap:
        imap.login(usuario, senha)
        imap.select(caixa)
        _, ids = imap.search(None, "UNSEEN")
        for num in ids[0].split():
            _, dados = imap.fetch(num, "(RFC822)")  # marca como lida
            msg = email.message_from_bytes(dados[0][1], policy=policy.default)
            e = entrada_de_email(msg, pasta_anexos)
            if e:
                yield e


# -------------------------------------------------------------- Arquivo ----
def _linhas_planilha(caminho: Path) -> list[dict]:
    if caminho.suffix.lower() == ".csv":
        bruto = caminho.read_bytes()
        texto = bruto.decode("utf-8-sig", errors="ignore") if bruto[:3] == b"\xef\xbb\xbf" else None
        if texto is None:
            try:
                texto = bruto.decode("utf-8")
            except UnicodeDecodeError:
                texto = bruto.decode("latin-1")
        dialeto = csv.Sniffer().sniff(texto.splitlines()[0], delimiters=";,\t")
        return list(csv.DictReader(texto.splitlines(), dialect=dialeto))
    from openpyxl import load_workbook
    wb = load_workbook(caminho, read_only=True, data_only=True)
    try:  # read_only mantém o arquivo aberto; no Windows isso impede mover a planilha depois
        ws = wb.active
        linhas = ws.iter_rows(values_only=True)
        cabecalho = [str(c).strip() if c is not None else f"col{i}" for i, c in enumerate(next(linhas))]
        return [dict(zip(cabecalho, l)) for l in linhas if any(v not in (None, "") for v in l)]
    finally:
        wb.close()


def _achar(linha: dict, nomes: tuple[str, ...]) -> str | None:
    for k, v in linha.items():
        if k and str(k).strip().lower() in nomes and v not in (None, ""):
            return str(v).strip()
    return None


def entradas_de_planilha(caminho: str | Path) -> Iterator[Entrada]:
    caminho = Path(caminho)
    for i, linha in enumerate(_linhas_planilha(caminho), start=2):  # linha 1 = cabeçalho
        principal = _achar(linha, COLUNAS_TEXTO)
        # todas as colunas viram contexto para a IA; a descrição vem primeiro
        extras = "\n".join(f"{k}: {v}" for k, v in linha.items()
                           if v not in (None, "") and str(v).strip() != principal)
        texto = f"{principal or ''}\n{extras}".strip()
        if not texto:
            continue
        yield Entrada(
            canal="arquivo",
            texto=texto,
            origem=f"{caminho.name}:linha {i}",
            chave_origem="arquivo:" + _hash(texto),
            solicitante=_achar(linha, COLUNAS_SOLICITANTE),
            contato=_achar(linha, COLUNAS_CONTATO),
        )


def ler_pasta_arquivos(pasta: str | Path, pasta_processados: str | Path) -> Iterator[Entrada]:
    pasta, processados = Path(pasta), Path(pasta_processados)
    for arq in sorted(list(pasta.glob("*.csv")) + list(pasta.glob("*.xlsx"))):
        try:
            yield from entradas_de_planilha(arq)
        except Exception as exc:
            log.error("Não foi possível ler %s: %s", arq.name, exc)
            continue
        processados.mkdir(parents=True, exist_ok=True)
        shutil.move(str(arq), processados / arq.name)
