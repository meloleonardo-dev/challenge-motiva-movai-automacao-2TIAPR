"""Testes de ponta a ponta. Rodar com:  python -m unittest discover -s tests"""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from solicitacoes import agente_voz, ia  # noqa: E402
from solicitacoes.modelos import Entrada  # noqa: E402
from solicitacoes.pipeline import Pipeline  # noqa: E402


class ClienteFalso:
    """Imita o cliente da Anthropic devolvendo um tool_use fixo."""

    def __init__(self, dados):
        self.dados = dados
        self.chamadas = []
        self.messages = self

    def create(self, **kwargs):
        self.chamadas.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input=self.dados)])


def entrada(texto, canal="email", chave=None):
    return Entrada(canal=canal, texto=texto, origem="teste", chave_origem=chave or texto)


class TestIA(unittest.TestCase):
    def test_regras_extraem_local(self):
        e = ia.interpretar(entrada("Buraco enorme na SP 330 km 102+300 sentido Interior, risco de acidente"), cliente=None)
        self.assertEqual((e.categoria, e.prioridade, e.rodovia, e.km, e.sentido),
                         ("pavimento", "alta", "SP-330", 102.3, "Interior"))
        self.assertEqual(e.metodo, "regras")

    def test_regras_planilha_com_dois_pontos(self):
        e = ia.interpretar(entrada("Bueiro entupido\nrodovia: SP-330\nkm: 118,5\nsentido: Capital"), cliente=None)
        self.assertEqual((e.categoria, e.km, e.sentido), ("drenagem", 118.5, "Capital"))

    def test_nao_manutencao_vira_outros(self):
        e = ia.interpretar(entrada("Quero saber o valor do pedágio"), cliente=None)
        self.assertEqual(e.categoria, "outros")
        self.assertIn("rodovia", e.campos_faltantes)

    def test_llm_usa_ferramenta_e_normaliza(self):
        cli = ClienteFalso({"categoria": "iluminacao", "prioridade": "alta", "resumo": "Poste apagado no trevo",
                            "rodovia": "sp280", "km": "35", "risco_seguranca": True,
                            "campos_faltantes": ["contato"], "confianca": 0.93})
        e = ia.interpretar(entrada("poste apagado no trevo da sp280 km 35"), cliente=cli)
        self.assertEqual((e.categoria, e.rodovia, e.km, e.metodo), ("iluminacao", "SP-280", 35.0, "llm"))
        self.assertEqual(cli.chamadas[0]["tool_choice"]["name"], "registrar_solicitacao")

    def test_llm_categoria_invalida_vira_outros(self):
        cli = ClienteFalso({"categoria": "inventada", "prioridade": "urgentissima", "resumo": "x",
                            "risco_seguranca": False, "campos_faltantes": [], "confianca": 0.9})
        e = ia.interpretar(entrada("texto"), cliente=cli)
        self.assertEqual((e.categoria, e.prioridade), ("outros", "media"))

    def test_falha_no_llm_cai_nas_regras(self):
        class Quebrado:
            messages = SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(RuntimeError("sem rede")))
        e = ia.interpretar(entrada("mato alto na SP-348 km 45"), cliente=Quebrado())
        self.assertEqual((e.metodo, e.categoria), ("regras", "conservacao_verde"))


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pl = Pipeline.padrao(self.tmp, cliente_llm=None)
        agente_voz.configurar(self.pl)

    def tearDown(self):
        self.pl.registro.fechar()
        shutil.rmtree(self.tmp)

    def _copiar_exemplos(self):
        shutil.copytree(RAIZ / "exemplos" / "emails", self.pl.pastas.emails)
        shutil.copytree(RAIZ / "exemplos" / "arquivos", self.pl.pastas.arquivos)

    def test_ciclo_completo(self):
        self._copiar_exemplos()
        novas = self.pl.ciclo()
        canais = {s.canal for s in novas}
        self.assertEqual(canais, {"email", "arquivo"})
        # 4 e-mails com pedido (o 5º só traz anexo) + 2 linhas do anexo + 3 do CSV + 3 do XLSX
        self.assertEqual(len(novas), 12)
        self.assertEqual(len(list(self.pl.pastas.notificacoes.glob("*.eml"))), 12)
        # entradas foram movidas: rodar de novo não gera nada
        self.assertEqual(self.pl.ciclo(), [])

    def test_duplicada_nao_registra_duas_vezes(self):
        e = entrada("buraco na SP-330 km 10", chave="x1")
        self.assertIsNotNone(self.pl.processar(e))
        self.assertIsNone(self.pl.processar(e))

    def test_baixa_confianca_vai_para_triagem(self):
        s = self.pl.processar(entrada("informação sobre tag de pedágio"))
        self.assertEqual((s.status, s.equipe), ("triagem_manual", "CCO - Triagem"))

    def test_prioridade_alta_copia_cco(self):
        s = self.pl.processar(entrada("defensa rompida na SP-075 km 12, risco", chave="d1"))
        eml = (self.pl.pastas.notificacoes / f"{s.protocolo}.eml").read_text()
        self.assertIn("Cc: cco.plantao@", eml)
        self.assertIn("defensas@", eml)


class TestAgenteVoz(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pl = Pipeline.padrao(self.tmp, cliente_llm=None)
        agente_voz.configurar(self.pl)

    def tearDown(self):
        self.pl.registro.fechar()
        shutil.rmtree(self.tmp)

    def test_registrar_e_consultar(self):
        r = agente_voz.registrar_solicitacao_voz("poste apagado na SP-280 quilômetro 35 sentido interior",
                                                 id_chamada="c1")
        self.assertTrue(r["ok"])
        self.assertEqual(r["categoria"], "iluminacao")
        self.assertIn("protocolo", r["fala"])
        numero = str(int(r["protocolo"].split("-")[-1]))
        c = agente_voz.executar_ferramenta("consultar_solicitacao", {"protocolo": numero})
        self.assertTrue(c["ok"])
        self.assertEqual(c["protocolo"], r["protocolo"])

    def test_pede_dados_faltantes(self):
        r = agente_voz.registrar_solicitacao_voz("tem um buraco grande aqui", id_chamada="c2")
        self.assertIn("Qual é a rodovia?", r["fala"])

    def test_transcricao_vazia(self):
        self.assertFalse(agente_voz.registrar_solicitacao_voz("  ")["ok"])


if __name__ == "__main__":
    unittest.main()
