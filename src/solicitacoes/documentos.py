"""Abre o documento de campo que a equipe enviou: PDF (formulário ou texto), foto ou texto.

O resultado é um `DocumentoCampo` com o que dá para tirar sem IA (texto do PDF e
campos de formulário) e com os bytes originais, que a IA recebe quando está ligada
(a IA lê PDF e imagem diretamente, inclusive ficha escaneada ou escrita à mão).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

EXT_IMAGEM = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
EXTENSOES_ACEITAS = (".pdf", ".txt", *EXT_IMAGEM)


@dataclass
class DocumentoCampo:
    tipo: str  # pdf | imagem | texto | voz
    nome: str
    texto: str = ""
    campos: dict = field(default_factory=dict)
    conteudo: Optional[bytes] = None
    media_type: Optional[str] = None

    @property
    def chave(self) -> str:
        """Impressão digital do conteúdo: a mesma ficha enviada duas vezes não gera duas execuções."""
        base = self.conteudo if self.conteudo is not None else self.texto.encode("utf-8")
        return f"{self.tipo}:" + hashlib.sha1(base).hexdigest()[:16]


def _valor_campo(v) -> str:
    v = "" if v is None else str(v)
    if v in ("/Off", "Off"):
        return ""
    if v in ("/Yes", "/On", "Yes", "On"):
        return "sim"
    return v.strip()


def ler_pdf(caminho: Path) -> DocumentoCampo:
    from pypdf import PdfReader

    conteudo = caminho.read_bytes()
    with open(caminho, "rb") as f:  # fecha o arquivo logo (no Windows, arquivo aberto não pode ser movido)
        leitor = PdfReader(f)
        campos = {k: _valor_campo(v.get("/V")) for k, v in (leitor.get_fields() or {}).items()}
        texto = "\n".join((p.extract_text() or "") for p in leitor.pages)
    return DocumentoCampo("pdf", caminho.name, texto.strip(), {k: v for k, v in campos.items() if v},
                          conteudo, "application/pdf")


def ler_arquivo(caminho: str | Path) -> DocumentoCampo:
    caminho = Path(caminho)
    ext = caminho.suffix.lower()
    if ext == ".pdf":
        return ler_pdf(caminho)
    if ext in EXT_IMAGEM:
        return DocumentoCampo("imagem", caminho.name, conteudo=caminho.read_bytes(), media_type=EXT_IMAGEM[ext])
    if ext == ".txt":
        return de_texto(caminho.read_text(encoding="utf-8", errors="ignore"), caminho.name, tipo="texto")
    raise ValueError(f"Formato não suportado: {caminho.name} (aceitos: {', '.join(EXTENSOES_ACEITAS)})")


def de_texto(texto: str, nome: str, tipo: str = "voz") -> DocumentoCampo:
    return DocumentoCampo(tipo, nome, texto=texto.strip())
