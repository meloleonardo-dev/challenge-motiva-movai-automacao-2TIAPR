"""Orquestra o caminho completo: entrada -> IA -> registro -> encaminhamento."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from . import captura, ia, roteamento
from .modelos import STATUS_REGISTRADA, Entrada, Solicitacao
from .registro import Registro

log = logging.getLogger(__name__)


@dataclass
class Pastas:
    raiz: Path = Path(os.getenv("MOTIVA_PASTA_DADOS", "dados"))

    @property
    def emails(self) -> Path: return self.raiz / "entrada" / "emails"
    @property
    def arquivos(self) -> Path: return self.raiz / "entrada" / "arquivos"
    @property
    def processados(self) -> Path: return self.raiz / "processados"
    @property
    def notificacoes(self) -> Path: return self.raiz / "saida" / "notificacoes"
    @property
    def banco(self) -> Path: return self.raiz / "solicitacoes.db"


@dataclass
class Pipeline:
    registro: Registro
    config: dict = field(default_factory=roteamento.carregar_config)
    pastas: Pastas = field(default_factory=Pastas)
    cliente_llm: Any = "auto"

    @classmethod
    def padrao(cls, raiz: Optional[str | Path] = None, cliente_llm: Any = "auto") -> "Pipeline":
        pastas = Pastas(Path(raiz)) if raiz else Pastas()
        return cls(Registro(pastas.banco), pastas=pastas, cliente_llm=cliente_llm)

    def processar(self, entrada: Entrada, ajustes: Optional[dict] = None) -> Optional[Solicitacao]:
        """Processa uma entrada. Devolve None se ela já tinha sido registrada.

        `ajustes` sobrescreve campos da interpretação (Sprint 2: a OS complementar herda
        categoria, local e prioridade da solicitação original).
        """
        if self.registro.ja_processada(entrada.chave_origem):
            log.info("Ignorando duplicada: %s", entrada.origem)
            return None
        ext = ia.interpretar(entrada, cliente=self.cliente_llm)
        for campo, valor in (ajustes or {}).items():
            setattr(ext, campo, valor)
        if ajustes:
            ext.campos_faltantes = [c for c in ext.campos_faltantes if getattr(ext, c, None) in (None, "")]
        s = Solicitacao(
            protocolo=self.registro.proximo_protocolo(),
            canal=entrada.canal, origem=entrada.origem, chave_origem=entrada.chave_origem,
            recebida_em=entrada.recebida_em, texto_original=entrada.texto,
            categoria=ext.categoria, prioridade=ext.prioridade, resumo=ext.resumo,
            rodovia=ext.rodovia, km=ext.km, sentido=ext.sentido,
            solicitante=ext.solicitante, contato=ext.contato,
            risco_seguranca=ext.risco_seguranca, campos_faltantes=ext.campos_faltantes,
            confianca=ext.confianca, metodo_ia=ext.metodo, status=STATUS_REGISTRADA,
        )
        self.registro.salvar(s)  # registra antes de encaminhar: nada se perde se o envio falhar
        try:
            destino = roteamento.encaminhar(s, self.config, self.pastas.notificacoes)
            self.registro.salvar(s)
            log.info("%s [%s/%s] -> %s (%s)", s.protocolo, s.categoria, s.prioridade, s.equipe, destino)
        except Exception as exc:
            log.error("%s registrada, mas o encaminhamento falhou: %s", s.protocolo, exc)
        return s

    def processar_varias(self, entradas: Iterable[Entrada]) -> list[Solicitacao]:
        return [s for e in entradas if (s := self.processar(e))]

    def ciclo(self) -> list[Solicitacao]:
        """Uma rodada de captura em todos os canais."""
        p = self.pastas
        novas = self.processar_varias(captura.ler_imap(p.arquivos))
        novas += self.processar_varias(captura.ler_pasta_eml(p.emails, p.arquivos))
        for arq in p.emails.glob("*.eml") if p.emails.exists() else []:
            (p.processados / "emails").mkdir(parents=True, exist_ok=True)
            arq.rename(p.processados / "emails" / arq.name)
        novas += self.processar_varias(captura.ler_pasta_arquivos(p.arquivos, p.processados / "arquivos"))
        return novas
