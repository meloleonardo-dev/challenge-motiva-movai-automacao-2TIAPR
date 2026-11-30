"""Testes do adaptador do Gemini, com um servidor HTTP local no lugar da API (sem rede e sem chave real)."""
import base64
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from solicitacoes import gemini, ia, leitura, redacao  # noqa: E402
from solicitacoes.documentos import DocumentoCampo, ler_arquivo  # noqa: E402
from solicitacoes.modelos import Entrada  # noqa: E402

FOTO = RAIZ / "docs" / "ficha-exemplo-foto.jpg"
LIDO = {"protocolo": "MNT-2026-00003", "rodovia": "SP-348", "km": 45, "servico_executado": "Roçada",
        "situacao": "concluido", "fim": "2026-11-23T15:40", "responsavel": "Júlio Mendes",
        "risco_remanescente": False, "assinada": True, "confianca": 0.9}


def _chamada(nome, args):
    return {"candidates": [{"content": {"parts": [{"functionCall": {"name": nome, "args": args}}]}}]}


class TesteGemini(unittest.TestCase):
    def setUp(self):
        self.recebidos, self.respostas = [], []
        caso = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                caso.recebidos.append((self.path, dict(self.headers), corpo))
                codigo, dados = caso.respostas.pop(0)
                b = json.dumps(dados).encode()
                self.send_response(codigo)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        p = mock.patch.object(gemini, "URL_BASE", f"http://127.0.0.1:{self.srv.server_port}")
        p.start()
        self.addCleanup(p.stop)
        self.cli = gemini.ClienteGemini("chave-de-teste", modelo="modelo-x", espera=0)

    def test_foto_vai_como_imagem_e_volta_lida(self):
        self.respostas = [(200, _chamada("registrar_execucao", LIDO))]
        f = leitura.ler_ficha(ler_arquivo(FOTO), cliente=self.cli)
        self.assertEqual((f.metodo, f.protocolo, f.rodovia, f.km), ("llm", "MNT-2026-00003", "SP-348", 45.0))
        caminho, _, corpo = self.recebidos[0]
        self.assertEqual(caminho, "/models/modelo-x:generateContent")
        dado = corpo["contents"][0]["parts"][0]["inlineData"]
        self.assertEqual(dado["mimeType"], "image/jpeg")
        self.assertEqual(base64.b64decode(dado["data"]), FOTO.read_bytes())
        self.assertEqual(corpo["toolConfig"]["functionCallingConfig"],
                         {"mode": "ANY", "allowedFunctionNames": ["registrar_execucao"]})

    def test_pdf_vai_como_pdf(self):
        self.respostas = [(200, _chamada("registrar_execucao", LIDO))]
        doc = DocumentoCampo(tipo="pdf", nome="f.pdf", conteudo=b"%PDF-1.4", media_type="application/pdf")
        leitura.ler_ficha(doc, cliente=self.cli)
        parte = self.recebidos[0][2]["contents"][0]["parts"][0]
        self.assertEqual(parte["inlineData"]["mimeType"], "application/pdf")

    def test_chave_so_no_cabecalho(self):
        self.respostas = [(200, _chamada("registrar_execucao", LIDO))]
        leitura.ler_ficha(ler_arquivo(FOTO), cliente=self.cli)
        caminho, cab, corpo = self.recebidos[0]
        self.assertEqual({k.lower(): v for k, v in cab.items()}["x-goog-api-key"], "chave-de-teste")
        self.assertNotIn("chave-de-teste", caminho + json.dumps(corpo))

    def test_esquemas_sem_tipo_em_lista(self):
        for f in (ia.FERRAMENTA_REGISTRO, leitura.FERRAMENTA_FICHA, redacao.FERRAMENTA_TEXTOS):
            for nome, s in gemini._esquema(f["input_schema"])["properties"].items():
                self.assertIsInstance(s["type"], str, nome)
                self.assertNotIn(None, s.get("enum", []))
        self.assertTrue(gemini._esquema({"type": ["string", "null"]})["nullable"])

    def test_classificacao_da_sprint1(self):
        self.respostas = [(200, _chamada("registrar_solicitacao", {
            "categoria": "iluminacao", "prioridade": "alta", "resumo": "poste", "rodovia": "SP-280", "km": 35,
            "confianca": 0.9}))]
        e = ia.interpretar(Entrada(canal="voz", texto="poste apagado", origem="t", chave_origem="t"), cliente=self.cli)
        self.assertEqual((e.metodo, e.categoria, e.km), ("llm", "iluminacao", 35.0))

    def test_tenta_de_novo_quando_ocupado(self):
        self.respostas = [(503, {}), (503, {}), (503, {}), (200, _chamada("registrar_execucao", LIDO))]
        self.assertEqual(leitura.ler_ficha(ler_arquivo(FOTO), cliente=self.cli).metodo, "llm")

    def test_cota_esgotada_nao_adivinha_a_foto(self):
        erro = (429, {"error": {"message": "cota; chave-de-teste"}})
        self.respostas = [erro, erro]
        with self.assertLogs(level="WARNING") as log:
            f = leitura.ler_ficha(ler_arquivo(FOTO), cliente=self.cli)
        self.assertEqual((f.metodo, f.confianca), ("sem_leitura", 0.0))
        self.assertNotIn("chave-de-teste", " ".join(log.output))

    def test_resposta_sem_ferramenta_cai_na_reserva(self):
        self.respostas = [(200, {"candidates": [{"content": {"parts": [{"text": "olá"}]}}]})]
        with self.assertLogs(level="WARNING"):
            self.assertEqual(leitura.ler_ficha(ler_arquivo(FOTO), cliente=self.cli).metodo, "sem_leitura")


class TesteEscolhaDaIA(unittest.TestCase):
    def _cliente(self, **env):
        with mock.patch.dict(os.environ, env):
            for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "MOTIVA_GEMINI_MODEL"):
                if k not in env:
                    os.environ.pop(k, None)
            return ia._cliente_padrao()

    def test_sem_chave_usa_regras(self):
        c = self._cliente()
        self.assertIsNone(c)
        self.assertEqual(ia.nome_ia(c), "Regras (sem chave de API)")

    def test_chave_gemini(self):
        c = self._cliente(GEMINI_API_KEY="x")
        self.assertIsInstance(c, gemini.ClienteGemini)
        self.assertEqual((c.modelo, ia.nome_ia(c)), (gemini.MODELO_GEMINI, "Gemini (API)"))

    def test_claude_tem_prioridade(self):
        c = self._cliente(GEMINI_API_KEY="x", ANTHROPIC_API_KEY="y")
        self.assertEqual(ia.nome_ia(c), "Claude (API)")


if __name__ == "__main__":
    unittest.main()
