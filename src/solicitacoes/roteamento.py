"""Encaminhamento automático ao responsável.

Regra de negócio:
1. Categoria define a equipe (config/roteamento.json).
2. Se a IA tiver confiança abaixo do limiar, ou a categoria for "outros",
   a solicitação vai para triagem manual no CCO em vez de ir direto à equipe.
3. Prioridade define o prazo de atendimento; prioridade alta copia o plantão do CCO.

A notificação é um e-mail. Com SMTP configurado (variáveis MOTIVA_SMTP_*), ele é
enviado de verdade; sem SMTP, o e-mail é gravado como .eml em saida/notificacoes
para conferência.
"""
from __future__ import annotations

import json
import os
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

from .modelos import STATUS_ENCAMINHADA, STATUS_TRIAGEM, Solicitacao, agora_iso

RAIZ = Path(__file__).resolve().parents[2]


def carregar_config(caminho: Optional[str | Path] = None) -> dict:
    caminho = Path(caminho or os.getenv("MOTIVA_ROTEAMENTO", RAIZ / "config" / "roteamento.json"))
    return json.loads(caminho.read_text(encoding="utf-8"))


def definir_destino(s: Solicitacao, cfg: dict) -> tuple[str, str, str]:
    """Devolve (status, equipe, email) para a solicitação."""
    if s.categoria == "outros" or s.confianca < cfg["limiar_confianca"] or s.categoria not in cfg["equipes"]:
        t = cfg["triagem_manual"]
        return STATUS_TRIAGEM, t["equipe"], t["email"]
    e = cfg["equipes"][s.categoria]
    return STATUS_ENCAMINHADA, e["equipe"], e["email"]


def montar_email(s: Solicitacao, cfg: dict, remetente: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = remetente
    msg["To"] = s.email_responsavel
    if s.prioridade == "alta" and cfg.get("copia_prioridade_alta"):
        msg["Cc"] = cfg["copia_prioridade_alta"]
    marcador = "[TRIAGEM] " if s.status == STATUS_TRIAGEM else ""
    msg["Subject"] = f"{marcador}[{s.prioridade.upper()}] {s.protocolo} - {s.categoria} - {s.rodovia or '?'} km {s.km if s.km is not None else '?'}"
    local = f"{s.rodovia or 'rodovia não informada'}, km {s.km if s.km is not None else '?'}"
    if s.sentido:
        local += f", sentido {s.sentido}"
    faltando = ", ".join(s.campos_faltantes) or "nenhum"
    motivo = ""
    if s.status == STATUS_TRIAGEM:
        motivo = (f"\nMotivo da triagem manual: a IA não teve segurança suficiente na classificação "
                  f"(confiança {s.confianca:.0%}, categoria '{s.categoria}'). Confirme e reencaminhe.\n")
    msg.set_content(f"""Nova solicitação de manutenção encaminhada para {s.equipe}.
{motivo}
Protocolo:        {s.protocolo}
Categoria:        {s.categoria}
Prioridade:       {s.prioridade}  (risco à segurança: {'sim' if s.risco_seguranca else 'não'})
Prazo:            {s.prazo_atendimento}
Local:            {local}
Resumo:           {s.resumo}
Solicitante:      {s.solicitante or '-'}  |  Contato: {s.contato or '-'}
Dados faltantes:  {faltando}
Canal de entrada: {s.canal} ({s.origem})
Interpretação:    {s.metodo_ia}, confiança {s.confianca:.0%}

Texto original:
{s.texto_original}
""")
    return msg


def enviar(msg: EmailMessage, pasta_saida: Path, nome_arquivo: str) -> str:
    host = os.getenv("MOTIVA_SMTP_HOST")
    if host:
        porta = int(os.getenv("MOTIVA_SMTP_PORT", "587"))
        with smtplib.SMTP(host, porta, timeout=30) as smtp:
            smtp.starttls()
            if os.getenv("MOTIVA_SMTP_USER"):
                smtp.login(os.environ["MOTIVA_SMTP_USER"], os.environ["MOTIVA_SMTP_PASSWORD"])
            smtp.send_message(msg)
        return f"smtp:{msg['To']}"
    pasta_saida.mkdir(parents=True, exist_ok=True)
    arquivo = pasta_saida / f"{nome_arquivo}.eml"
    arquivo.write_bytes(bytes(msg))
    return str(arquivo)


def encaminhar(s: Solicitacao, cfg: dict, pasta_saida: str | Path = "saida/notificacoes") -> str:
    """Preenche destino e prazo na solicitação e envia a notificação."""
    s.status, s.equipe, s.email_responsavel = definir_destino(s, cfg)
    horas = cfg["prazo_horas"].get(s.prioridade, 48)
    recebida = datetime.fromisoformat(s.recebida_em)
    s.prazo_atendimento = (recebida + timedelta(hours=horas)).isoformat(timespec="minutes")
    remetente = os.getenv("MOTIVA_SMTP_FROM", "automacao.solicitacoes@exemplo-motiva.com.br")
    destino = enviar(montar_email(s, cfg, remetente), Path(pasta_saida), s.protocolo)
    s.encaminhada_em = agora_iso()
    return destino
