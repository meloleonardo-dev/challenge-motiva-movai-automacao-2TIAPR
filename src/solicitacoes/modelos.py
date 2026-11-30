"""Modelo de dados da solicitação de manutenção da via."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional

CATEGORIAS = {
    "pavimento": "Buraco, trinca, afundamento ou desnível no pavimento",
    "sinalizacao": "Placa danificada, faixa apagada, tacha ou semáforo com defeito",
    "defensa": "Defensa metálica, barreira de concreto ou guarda-corpo danificado",
    "drenagem": "Bueiro entupido, alagamento, erosão ou água na pista",
    "iluminacao": "Poste apagado, luminária quebrada ou fiação exposta",
    "conservacao_verde": "Roçada, poda, árvore caída ou vegetação invadindo a pista",
    "outros": "Qualquer pedido de manutenção que não se encaixe nas categorias acima",
}

PRIORIDADES = ("alta", "media", "baixa")

STATUS_REGISTRADA = "registrada"
STATUS_ENCAMINHADA = "encaminhada"
STATUS_TRIAGEM = "triagem_manual"


def agora_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


@dataclass
class Entrada:
    """Texto bruto que chegou por algum canal, antes da IA."""

    canal: str  # "email" | "arquivo" | "voz"
    texto: str
    origem: str  # remetente, nome do arquivo + linha, id da chamada
    chave_origem: str  # usada para não processar a mesma entrada duas vezes
    recebida_em: str = field(default_factory=agora_iso)
    solicitante: Optional[str] = None
    contato: Optional[str] = None


@dataclass
class Extracao:
    """Resultado da interpretação feita pela IA (ou pelas regras de reserva)."""

    categoria: str
    prioridade: str
    resumo: str
    rodovia: Optional[str] = None
    km: Optional[float] = None
    sentido: Optional[str] = None
    solicitante: Optional[str] = None
    contato: Optional[str] = None
    risco_seguranca: bool = False
    campos_faltantes: list[str] = field(default_factory=list)
    confianca: float = 0.0
    metodo: str = "llm"  # "llm" | "regras"


@dataclass
class Solicitacao:
    protocolo: str
    canal: str
    origem: str
    chave_origem: str
    recebida_em: str
    texto_original: str
    categoria: str
    prioridade: str
    resumo: str
    rodovia: Optional[str]
    km: Optional[float]
    sentido: Optional[str]
    solicitante: Optional[str]
    contato: Optional[str]
    risco_seguranca: bool
    campos_faltantes: list[str]
    confianca: float
    metodo_ia: str
    status: str
    equipe: Optional[str] = None
    email_responsavel: Optional[str] = None
    prazo_atendimento: Optional[str] = None
    encaminhada_em: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


# =========================================================================
# Sprint 2: encerramento da ordem de serviço a partir da ficha de campo
# =========================================================================

STATUS_ENCERRADA = "encerrada"
STATUS_ENCERRADA_PENDENCIA = "encerrada_com_pendencia"
STATUS_DEVOLVIDA = "devolvida_equipe"
STATUS_FECHADOS = (STATUS_ENCERRADA, STATUS_ENCERRADA_PENDENCIA)

SITUACOES = ("concluido", "parcial", "nao_executado")

ACAO_ENCERRAR = "encerrar"
ACAO_OS_COMPLEMENTAR = "os_complementar"
ACAO_DEVOLVER = "devolver_equipe"
ACAO_REVISAO = "revisao_manual"
ACOES = {
    ACAO_ENCERRAR: "Encerrar o protocolo e responder ao solicitante",
    ACAO_OS_COMPLEMENTAR: "Encerrar com pendência e abrir OS complementar",
    ACAO_DEVOLVER: "Devolver a ficha à equipe para correção",
    ACAO_REVISAO: "Revisão manual no CCO (o sistema não sugere ação)",
}

EXEC_AGUARDANDO = "aguardando_aprovacao"
EXEC_EXECUTADA = "executada"
EXEC_REJEITADA = "rejeitada"


@dataclass
class FichaExecucao:
    """O que a IA (ou as regras de reserva) leu na ficha de execução do serviço."""

    protocolo: Optional[str] = None
    rodovia: Optional[str] = None
    km: Optional[float] = None
    sentido: Optional[str] = None
    servico_executado: Optional[str] = None
    situacao: Optional[str] = None  # concluido | parcial | nao_executado
    inicio: Optional[str] = None  # ISO 8601
    fim: Optional[str] = None
    responsavel: Optional[str] = None
    equipe: Optional[str] = None
    materiais: Optional[str] = None
    risco_remanescente: bool = False
    pendencias: Optional[str] = None
    assinada: bool = False
    observacoes: Optional[str] = None
    confianca: float = 0.0
    metodo: str = "regras"  # llm | formulario | regras | sem_leitura

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Execucao:
    """Uma ficha recebida, a decisão proposta pelo sistema e a decisão humana."""

    id: str
    recebida_em: str
    canal: str  # pdf | imagem | voz | texto
    origem: str
    chave_origem: str
    ficha: FichaExecucao
    arquivo: Optional[str] = None
    protocolo: Optional[str] = None
    verificacoes: list[dict] = field(default_factory=list)
    acao_proposta: str = ACAO_REVISAO
    motivo: str = ""
    fora_prazo: bool = False
    relatorio: str = ""
    mensagem_solicitante: str = ""
    mensagem_equipe: str = ""
    descricao_os_complementar: str = ""
    metodo_redacao: str = "modelo"
    status: str = EXEC_AGUARDANDO
    aprovador: Optional[str] = None
    decidido_em: Optional[str] = None
    acao_final: Optional[str] = None
    comentario: Optional[str] = None
    resultado: dict = field(default_factory=dict)
    tempo_processamento_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)
