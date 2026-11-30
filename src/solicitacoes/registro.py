"""Registro estruturado das solicitações em SQLite."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Optional

from .modelos import Execucao, FichaExecucao, Solicitacao, agora_iso

ESQUEMA = """
CREATE TABLE IF NOT EXISTS solicitacoes (
    protocolo          TEXT PRIMARY KEY,
    canal              TEXT NOT NULL,
    origem             TEXT NOT NULL,
    chave_origem       TEXT NOT NULL UNIQUE,
    recebida_em        TEXT NOT NULL,
    texto_original     TEXT NOT NULL,
    categoria          TEXT NOT NULL,
    prioridade         TEXT NOT NULL,
    resumo             TEXT NOT NULL,
    rodovia            TEXT,
    km                 REAL,
    sentido            TEXT,
    solicitante        TEXT,
    contato            TEXT,
    risco_seguranca    INTEGER NOT NULL,
    campos_faltantes   TEXT NOT NULL,
    confianca          REAL NOT NULL,
    metodo_ia          TEXT NOT NULL,
    status             TEXT NOT NULL,
    equipe             TEXT,
    email_responsavel  TEXT,
    prazo_atendimento  TEXT,
    encaminhada_em     TEXT
);
CREATE INDEX IF NOT EXISTS idx_status ON solicitacoes(status);

-- Sprint 2: fichas de execução, fila de aprovação e histórico de cada protocolo
CREATE TABLE IF NOT EXISTS execucoes (
    id                 TEXT PRIMARY KEY,
    chave_origem       TEXT NOT NULL UNIQUE,
    protocolo          TEXT,
    status             TEXT NOT NULL,
    recebida_em        TEXT NOT NULL,
    dados              TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_exec_status ON execucoes(status);

CREATE TABLE IF NOT EXISTS historico (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    protocolo  TEXT NOT NULL,
    quando     TEXT NOT NULL,
    evento     TEXT NOT NULL,
    autor      TEXT,
    detalhe    TEXT
);
CREATE INDEX IF NOT EXISTS idx_hist_prot ON historico(protocolo);
"""


class Registro:
    def __init__(self, caminho: str | Path = "dados/solicitacoes.db"):
        self.caminho = str(caminho)
        if self.caminho != ":memory:":
            Path(self.caminho).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.caminho, check_same_thread=False)  # o painel pode rodar em outra thread
        self._con.row_factory = sqlite3.Row
        self._con.executescript(ESQUEMA)

    def ja_processada(self, chave_origem: str) -> bool:
        cur = self._con.execute("SELECT 1 FROM solicitacoes WHERE chave_origem = ?", (chave_origem,))
        return cur.fetchone() is not None

    def proximo_protocolo(self) -> str:
        ano = datetime.now().year
        cur = self._con.execute("SELECT COUNT(*) FROM solicitacoes WHERE protocolo LIKE ?", (f"MNT-{ano}-%",))
        return f"MNT-{ano}-{cur.fetchone()[0] + 1:05d}"

    def salvar(self, s: Solicitacao) -> None:
        d = s.to_dict()
        d["campos_faltantes"] = json.dumps(d["campos_faltantes"], ensure_ascii=False)
        d["risco_seguranca"] = int(d["risco_seguranca"])
        cols = ", ".join(d)
        marks = ", ".join(f":{k}" for k in d)
        with self._con:
            self._con.execute(f"INSERT OR REPLACE INTO solicitacoes ({cols}) VALUES ({marks})", d)

    def buscar(self, protocolo: str) -> Optional[dict]:
        cur = self._con.execute("SELECT * FROM solicitacoes WHERE protocolo = ?", (protocolo.upper(),))
        row = cur.fetchone()
        return _linha(row) if row else None

    def listar(self, status: Optional[str] = None, limite: int = 50) -> list[dict]:
        sql, args = "SELECT * FROM solicitacoes", []
        if status:
            sql += " WHERE status = ?"
            args.append(status)
        sql += " ORDER BY protocolo LIMIT ?"
        args.append(limite)
        return [_linha(r) for r in self._con.execute(sql, args)]

    def exportar_csv(self, destino: str | Path) -> Path:
        import csv
        linhas = self.listar(limite=100000)
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        with open(destino, "w", newline="", encoding="utf-8-sig") as f:
            if linhas:
                w = csv.DictWriter(f, fieldnames=list(linhas[0]), delimiter=";")
                w.writeheader()
                w.writerows(linhas)
        return destino

    # ------------------------------------------------------- Sprint 2 ----
    def atualizar_status(self, protocolo: str, status: str) -> None:
        with self._con:
            self._con.execute("UPDATE solicitacoes SET status = ? WHERE protocolo = ?", (status, protocolo))

    def registrar_evento(self, protocolo: str, evento: str, autor: Optional[str] = None,
                         detalhe: Optional[str] = None) -> None:
        with self._con:
            self._con.execute("INSERT INTO historico (protocolo, quando, evento, autor, detalhe) VALUES (?, ?, ?, ?, ?)",
                              (protocolo, agora_iso(), evento, autor, detalhe))

    def historico(self, protocolo: str) -> list[dict]:
        cur = self._con.execute("SELECT quando, evento, autor, detalhe FROM historico WHERE protocolo = ? ORDER BY id",
                                (protocolo,))
        return [dict(r) for r in cur]

    def proximo_id_execucao(self) -> str:
        ano = datetime.now().year
        cur = self._con.execute("SELECT COUNT(*) FROM execucoes WHERE id LIKE ?", (f"EXE-{ano}-%",))
        return f"EXE-{ano}-{cur.fetchone()[0] + 1:05d}"

    def execucao_ja_recebida(self, chave_origem: str) -> bool:
        cur = self._con.execute("SELECT 1 FROM execucoes WHERE chave_origem = ?", (chave_origem,))
        return cur.fetchone() is not None

    def salvar_execucao(self, e: Execucao) -> None:
        with self._con:
            self._con.execute(
                "INSERT OR REPLACE INTO execucoes (id, chave_origem, protocolo, status, recebida_em, dados) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (e.id, e.chave_origem, e.protocolo, e.status, e.recebida_em,
                 json.dumps(e.to_dict(), ensure_ascii=False)))

    def buscar_execucao(self, id_: str) -> Optional[Execucao]:
        cur = self._con.execute("SELECT dados FROM execucoes WHERE id = ?", (id_.strip().upper(),))
        row = cur.fetchone()
        return _execucao(row["dados"]) if row else None

    def listar_execucoes(self, status: Optional[str] = None, limite: int = 200) -> list[Execucao]:
        sql, args = "SELECT dados FROM execucoes", []
        if status:
            sql += " WHERE status = ?"
            args.append(status)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limite)
        return [_execucao(r["dados"]) for r in self._con.execute(sql, args)]

    def fechar(self) -> None:
        with closing(self._con):
            pass


def _linha(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["campos_faltantes"] = json.loads(d["campos_faltantes"])
    d["risco_seguranca"] = bool(d["risco_seguranca"])
    return d


def _execucao(dados: str) -> Execucao:
    d = json.loads(dados)
    d["ficha"] = FichaExecucao(**d["ficha"])
    return Execucao(**d)
