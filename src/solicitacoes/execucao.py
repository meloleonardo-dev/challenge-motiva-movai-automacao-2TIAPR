"""Sprint 2 – encerramento da ordem de serviço, de ponta a ponta.

    ficha de campo (PDF, foto, voz)
      -> IA lê o documento                       (leitura.py)
      -> regras conferem e propõem uma ação      (regras_execucao.py)
      -> IA redige relatório e mensagens         (redacao.py)
      -> fila de aprovação                       <- NADA acontece antes daqui
      -> supervisor aprova, muda a ação ou rejeita
      -> ação final: encerra o protocolo, responde ao solicitante,
         abre a OS complementar ou devolve a ficha à equipe

O fluxo pode ser disparado pela pasta monitorada, pela linha de comando, pelo painel
web ou pelo agente de voz (agente_voz.py). Todos passam por esta classe.
"""
from __future__ import annotations

import logging
import os
import shutil
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Optional

from . import ia, leitura, redacao, regras_execucao, roteamento
from .documentos import EXTENSOES_ACEITAS, DocumentoCampo, de_texto, ler_arquivo
from .modelos import (ACAO_DEVOLVER, ACAO_ENCERRAR, ACAO_OS_COMPLEMENTAR, ACAO_REVISAO, ACOES, EXEC_AGUARDANDO,
                      EXEC_EXECUTADA, EXEC_REJEITADA, STATUS_DEVOLVIDA, STATUS_ENCERRADA, STATUS_ENCERRADA_PENDENCIA,
                      Entrada, Execucao, agora_iso)
from .pipeline import Pipeline

log = logging.getLogger(__name__)


class ErroAprovacao(ValueError):
    """Decisão recusada por uma regra de controle (aprovador, justificativa, estado)."""


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if unicodedata.category(c) != "Mn")


@dataclass
class FluxoExecucao:
    pipeline: Pipeline
    cfg: dict = field(default_factory=regras_execucao.carregar_config)

    def __post_init__(self) -> None:
        c = self.pipeline.cliente_llm
        self.cliente: Any = ia._cliente_padrao() if c == "auto" else c
        raiz = self.pipeline.pastas.raiz
        self.pasta_fichas = raiz / "entrada" / "fichas"
        self.pasta_processadas = raiz / "processados" / "fichas"
        self.pasta_documentos = raiz / "documentos"
        self.pasta_encerramentos = raiz / "saida" / "encerramentos"
        self.pasta_retornos = raiz / "saida" / "retornos"

    @property
    def registro(self):
        return self.pipeline.registro

    # ---------------------------------------------------------- entrada ----
    def receber_arquivo(self, caminho: str | Path, operador: Optional[str] = None) -> Optional[Execucao]:
        """Processa uma ficha em arquivo. Guarda uma cópia do original para o supervisor consultar."""
        caminho = Path(caminho)
        doc = ler_arquivo(caminho)
        return self._processar(doc, canal=doc.tipo, origem=caminho.name, chave=doc.chave, operador=operador,
                               original=caminho)

    def receber_relato(self, texto: str, operador: Optional[str] = None, id_chamada: Optional[str] = None,
                       protocolo: Optional[str] = None) -> Optional[Execucao]:
        """Relato por voz da equipe ao terminar o serviço (transcrição do agente)."""
        if protocolo and protocolo.strip().isdigit():
            protocolo = f"MNT-{datetime.now().year}-{int(protocolo):05d}"
        corpo = f"Protocolo: {protocolo}\n{texto}" if protocolo and protocolo.upper() not in texto.upper() else texto
        doc = de_texto(corpo, f"chamada {id_chamada or '-'}")
        chave = f"voz:{id_chamada}" if id_chamada else doc.chave
        return self._processar(doc, canal="voz", origem=doc.nome, chave=chave, operador=operador)

    def ciclo(self) -> list[Execucao]:
        """Processa todas as fichas deixadas na pasta de entrada e move cada uma para processados."""
        novas = []
        if not self.pasta_fichas.exists():
            return novas
        for arq in sorted(self.pasta_fichas.iterdir()):
            if arq.suffix.lower() not in EXTENSOES_ACEITAS:
                continue
            try:
                e = self.receber_arquivo(arq)
                if e:
                    novas.append(e)
            except Exception as exc:  # documento corrompido não pode travar a fila
                log.error("Não foi possível ler a ficha %s: %s", arq.name, exc)
                continue
            self.pasta_processadas.mkdir(parents=True, exist_ok=True)
            shutil.move(str(arq), self.pasta_processadas / arq.name)
        return novas

    def _processar(self, doc: DocumentoCampo, canal: str, origem: str, chave: str,
                   operador: Optional[str] = None, original: Optional[Path] = None) -> Optional[Execucao]:
        if self.registro.execucao_ja_recebida(chave):
            log.info("Ficha repetida ignorada: %s", origem)
            return None
        t0 = time.perf_counter()
        ficha = leitura.ler_ficha(doc, cliente=self.cliente, operador=operador)
        ex = Execucao(id=self.registro.proximo_id_execucao(), recebida_em=agora_iso(), canal=canal,
                      origem=origem, chave_origem=chave, ficha=ficha)
        if original is not None:
            self.pasta_documentos.mkdir(parents=True, exist_ok=True)
            copia = self.pasta_documentos / f"{ex.id}{original.suffix.lower()}"
            shutil.copy(original, copia)
            ex.arquivo = str(copia)
        elif doc.tipo == "voz":
            ex.resultado["transcricao"] = doc.texto
        self._avaliar_e_redigir(ex)
        ex.tempo_processamento_s = round(time.perf_counter() - t0, 2)
        self.registro.salvar_execucao(ex)
        if ex.protocolo:
            self.registro.registrar_evento(ex.protocolo, "ficha_recebida", operador or ficha.responsavel,
                                           f"{ex.id} via {canal}; proposta: {ex.acao_proposta}")
        log.info("%s %s -> proposta %s (%s)", ex.id, ex.protocolo or "?", ex.acao_proposta, ex.motivo)
        return ex

    def _avaliar_e_redigir(self, ex: Execucao) -> None:
        sol = self.registro.buscar(ex.ficha.protocolo) if ex.ficha.protocolo else None
        ex.protocolo = sol["protocolo"] if sol else ex.ficha.protocolo
        outras = [x.id for x in self.registro.listar_execucoes(EXEC_AGUARDANDO)
                  if ex.protocolo and x.protocolo == ex.protocolo and x.id != ex.id]
        ex.verificacoes, ex.acao_proposta, ex.motivo, ex.fora_prazo = regras_execucao.avaliar(
            ex.ficha, sol, self.cfg, outras_pendentes=outras)
        self._redigir(ex, sol, ex.acao_proposta)

    def _redigir(self, ex: Execucao, sol: Optional[dict], acao: str) -> None:
        t = redacao.redigir(ex, sol, acao, cliente=self.cliente)
        ex.relatorio, ex.mensagem_solicitante = t["relatorio"], t["mensagem_solicitante"]
        ex.mensagem_equipe, ex.descricao_os_complementar = t["mensagem_equipe"], t["descricao_os_complementar"]
        ex.metodo_redacao = t["metodo"]

    # -------------------------------------------------------- consultas ----
    def pendentes(self) -> list[Execucao]:
        return list(reversed(self.registro.listar_execucoes(EXEC_AGUARDANDO)))

    def buscar(self, id_: str) -> Optional[Execucao]:
        id_ = id_.strip()
        if id_.isdigit():
            id_ = f"EXE-{datetime.now().year}-{int(id_):05d}"
        return self.registro.buscar_execucao(id_)

    # ------------------------------------------------- correção no CCO -----
    CAMPOS_CORRIGIVEIS = ("protocolo", "rodovia", "km", "sentido", "servico_executado", "situacao", "inicio", "fim",
                          "responsavel", "equipe", "pendencias", "risco_remanescente", "assinada")

    def corrigir_dados(self, id_: str, aprovador: str, **campos) -> Execucao:
        """Exceção tratada por uma pessoa: o operador do CCO lê o documento (ex.: foto sem IA ou protocolo
        errado), corrige os campos e o sistema confere tudo de novo. A ficha continua aguardando aprovação."""
        ex = self._pendente(id_)
        self._aprovador(aprovador, ex)
        novos = {k: v for k, v in campos.items() if k in self.CAMPOS_CORRIGIVEIS and v not in (None, "")}
        if str(novos.get("protocolo", "")).strip().isdigit():
            novos["protocolo"] = f"MNT-{datetime.now().year}-{int(novos['protocolo']):05d}"
        if not novos:
            raise ErroAprovacao("Nenhum campo para corrigir.")
        d = ex.ficha.to_dict()
        antes = {k: d.get(k) for k in novos}
        d.update(novos)
        d["confianca"] = 1.0  # dados conferidos por uma pessoa
        ficha = leitura.normalizar(d, metodo="operador")
        ficha.observacoes = ex.ficha.observacoes
        ex.ficha = ficha
        self._avaliar_e_redigir(ex)
        ex.resultado.setdefault("correcoes", []).append(
            {"por": aprovador, "em": agora_iso(), "antes": antes, "depois": {k: getattr(ficha, k) for k in novos}})
        self.registro.salvar_execucao(ex)
        if ex.protocolo:
            self.registro.registrar_evento(ex.protocolo, f"{ex.id}_corrigida", aprovador, ", ".join(novos))
        return ex

    def corrigir_protocolo(self, id_: str, protocolo: str, aprovador: str) -> Execucao:
        return self.corrigir_dados(id_, aprovador, protocolo=protocolo)

    # --------------------------------------------------- aprovação humana --
    def _pendente(self, id_: str) -> Execucao:
        ex = self.buscar(id_)
        if ex is None:
            raise ErroAprovacao(f"Execução {id_} não encontrada.")
        if ex.status != EXEC_AGUARDANDO:
            raise ErroAprovacao(f"{ex.id} já foi decidida ({ex.status} por {ex.aprovador}).")
        return ex

    def _aprovador(self, aprovador: str, ex: Execucao) -> dict:
        ap = self.cfg["aprovadores"].get((aprovador or "").strip().lower())
        if ap is None:
            raise ErroAprovacao(f"'{aprovador}' não está autorizado a aprovar encerramentos "
                                f"(autorizados: {', '.join(self.cfg['aprovadores'])}).")
        resp = _sem_acento(ex.ficha.responsavel or "")
        if resp and _sem_acento(ap["nome"]) in resp:
            raise ErroAprovacao("Quem executou o serviço não pode aprovar o próprio encerramento.")
        return ap

    def decidir(self, id_: str, aprovador: str, decisao: str = "aprovar", acao: Optional[str] = None,
                comentario: Optional[str] = None, relatorio: Optional[str] = None,
                mensagem_solicitante: Optional[str] = None, mensagem_equipe: Optional[str] = None) -> Execucao:
        """Ponto único de decisão humana. Só aqui uma ação final é executada."""
        ex = self._pendente(id_)
        ap = self._aprovador(aprovador, ex)
        comentario = (comentario or "").strip() or None
        decisao = decisao.strip().lower()
        if decisao not in ("aprovar", "rejeitar"):
            raise ErroAprovacao("Decisão deve ser 'aprovar' ou 'rejeitar'.")

        if decisao == "rejeitar":
            if not comentario:
                raise ErroAprovacao("Para rejeitar, informe o motivo.")
            ex.status, ex.acao_final = EXEC_REJEITADA, None
        else:
            acao_final = acao or ex.acao_proposta
            if acao_final not in ACOES:
                raise ErroAprovacao(f"Ação desconhecida: {acao_final}.")
            if acao_final == ACAO_REVISAO:
                raise ErroAprovacao("A ficha está em revisão manual: escolha a ação (encerrar, OS complementar "
                                    "ou devolver à equipe) ou rejeite.")
            if acao_final != ex.acao_proposta and self.cfg.get("exigir_justificativa_ao_mudar_acao") and not comentario:
                raise ErroAprovacao(f"Você mudou a ação sugerida ({ex.acao_proposta} → {acao_final}): "
                                    "escreva a justificativa.")
            if acao_final in (ACAO_ENCERRAR, ACAO_OS_COMPLEMENTAR):
                if not ex.protocolo or self.registro.buscar(ex.protocolo) is None:
                    raise ErroAprovacao("Não é possível encerrar sem um protocolo válido. Corrija o protocolo antes.")
                if ex.fora_prazo and self.cfg.get("exigir_justificativa_fora_prazo") and not comentario:
                    raise ErroAprovacao("Serviço concluído fora do prazo: registre a justificativa do atraso.")
            sol = self.registro.buscar(ex.protocolo) if ex.protocolo else None
            if acao_final != ex.acao_proposta:
                self._redigir(ex, sol, acao_final)  # textos adequados à nova ação
            ex.relatorio = relatorio if relatorio is not None else ex.relatorio
            ex.mensagem_solicitante = mensagem_solicitante if mensagem_solicitante is not None else ex.mensagem_solicitante
            ex.mensagem_equipe = mensagem_equipe if mensagem_equipe is not None else ex.mensagem_equipe
            ex.acao_final = acao_final
            ex.aprovador = f"{ap['nome']} ({ap['cargo']})"
            ex.resultado.update(self._executar(ex, sol, ap, comentario))
            ex.status = EXEC_EXECUTADA

        ex.aprovador = f"{ap['nome']} ({ap['cargo']})"
        ex.decidido_em = agora_iso()
        ex.comentario = comentario
        self.registro.salvar_execucao(ex)
        if ex.protocolo:
            self.registro.registrar_evento(ex.protocolo, f"{ex.id}_{decisao}", ex.aprovador,
                                           f"ação: {ex.acao_final or '-'}; {comentario or ''}".strip("; "))
        log.info("%s %s por %s (ação %s)", ex.id, decisao, ex.aprovador, ex.acao_final)
        return ex

    # ------------------------------------------------------ ação final -----
    def _arquivo_relatorio(self, ex: Execucao, ap: dict, comentario: Optional[str]) -> str:
        self.pasta_encerramentos.mkdir(parents=True, exist_ok=True)
        arq = self.pasta_encerramentos / f"{ex.protocolo or 'sem-protocolo'}_{ex.id}.txt"
        rodape = f"\n\nAprovado por {ap['nome']} ({ap['cargo']}) em {agora_iso()}."
        if comentario:
            rodape += f"\nJustificativa/comentário: {comentario}"
        arq.write_text(ex.relatorio + rodape + "\n", encoding="utf-8")
        return str(arq)

    def _responder_solicitante(self, ex: Execucao, sol: dict, texto: str) -> str:
        contato = sol.get("contato") or ""
        if "@" in contato:
            msg = EmailMessage()
            msg["From"] = os.getenv("MOTIVA_SMTP_FROM", "automacao.solicitacoes@exemplo-motiva.com.br")
            msg["To"] = contato
            msg["Subject"] = f"Seu pedido de manutenção {sol['protocolo']} foi atendido"
            msg.set_content(texto)
            return roteamento.enviar(msg, self.pipeline.pastas.notificacoes, f"{sol['protocolo']}_resposta")
        # sem e-mail: o texto vira roteiro de retorno para o CCO (telefone, 0800) ou fica só no registro
        self.pasta_retornos.mkdir(parents=True, exist_ok=True)
        arq = self.pasta_retornos / f"{sol['protocolo']}.txt"
        arq.write_text(f"Retorno ao solicitante: {sol.get('solicitante') or '-'} | contato: {contato or 'não informado'}"
                       f"\n\n{texto}\n", encoding="utf-8")
        return str(arq)

    def _executar(self, ex: Execucao, sol: Optional[dict], ap: dict, comentario: Optional[str]) -> dict:
        r: dict = {"acao": ex.acao_final, "descricao": ACOES[ex.acao_final]}
        if ex.acao_final in (ACAO_ENCERRAR, ACAO_OS_COMPLEMENTAR):
            assert sol is not None
            mensagem = ex.mensagem_solicitante
            if ex.acao_final == ACAO_OS_COMPLEMENTAR:
                f = ex.ficha
                nova = self.pipeline.processar(
                    Entrada(canal="execucao", texto=ex.descricao_os_complementar or (f.pendencias or "Serviço pendente"),
                            origem=f"{ex.id} ({sol['protocolo']})", chave_origem=f"execucao:{ex.id}",
                            solicitante=f"Equipe de campo – {f.equipe or f.responsavel or '-'}"),
                    ajustes={"categoria": sol["categoria"], "rodovia": sol["rodovia"], "km": sol["km"],
                             "sentido": sol["sentido"], "confianca": 1.0,
                             "prioridade": "alta" if f.risco_remanescente else sol["prioridade"],
                             "risco_seguranca": bool(f.risco_remanescente or sol["risco_seguranca"]),
                             "resumo": (ex.descricao_os_complementar or "OS complementar")[:200],
                             "metodo": "herdado"})
                r["novo_protocolo"] = nova.protocolo if nova else None
                r["nova_equipe"] = nova.equipe if nova else None
                if nova:
                    ex.relatorio += f"\nOS complementar aberta: {nova.protocolo} – {nova.equipe}, prioridade {nova.prioridade}."
                mensagem = mensagem.replace(redacao.MARCADOR_NOVO_PROTOCOLO, r["novo_protocolo"] or "a definir")
                ex.mensagem_solicitante = mensagem
                self.registro.atualizar_status(sol["protocolo"], STATUS_ENCERRADA_PENDENCIA)
                if nova:
                    self.registro.registrar_evento(nova.protocolo, "aberta_como_complementar", ex.aprovador,
                                                   f"origem {sol['protocolo']}")
            else:
                self.registro.atualizar_status(sol["protocolo"], STATUS_ENCERRADA)
            r["relatorio_arquivo"] = self._arquivo_relatorio(ex, ap, comentario)
            r["resposta_solicitante"] = self._responder_solicitante(ex, sol, mensagem) if mensagem else None
            r["status_protocolo"] = self.registro.buscar(sol["protocolo"])["status"]
        elif ex.acao_final == ACAO_DEVOLVER:
            destino_email = (sol or {}).get("email_responsavel") or self.pipeline.config["triagem_manual"]["email"]
            msg = EmailMessage()
            msg["From"] = os.getenv("MOTIVA_SMTP_FROM", "automacao.solicitacoes@exemplo-motiva.com.br")
            msg["To"] = destino_email
            msg["Subject"] = f"[DEVOLVIDA] Ficha de execução {ex.protocolo or ex.id} precisa de correção"
            msg.set_content(ex.mensagem_equipe or ex.motivo)
            r["mensagem_equipe"] = roteamento.enviar(msg, self.pipeline.pastas.notificacoes,
                                                     f"{ex.protocolo or ex.id}_devolucao_{ex.id}")
            if sol:
                self.registro.atualizar_status(sol["protocolo"], STATUS_DEVOLVIDA)
                r["status_protocolo"] = STATUS_DEVOLVIDA
        return r
