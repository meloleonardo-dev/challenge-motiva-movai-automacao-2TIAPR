"""Testes da Sprint 2 (encerramento da OS). Rodar com:  python -m unittest discover -s tests"""
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import timedelta
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from solicitacoes import agente_voz, demo, leitura, redacao  # noqa: E402
from solicitacoes.documentos import ler_arquivo  # noqa: E402
from solicitacoes.execucao import ErroAprovacao, FluxoExecucao  # noqa: E402
from solicitacoes.pipeline import Pipeline  # noqa: E402


class ClienteFalso:
    """Imita o cliente da Anthropic: devolve um tool_use por ferramenta pedida."""

    def __init__(self, respostas: dict):
        self.respostas = respostas
        self.chamadas = []
        self.messages = self

    def create(self, **kw):
        self.chamadas.append(kw)
        nome = kw["tool_choice"]["name"]
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input=self.respostas[nome])])


class Base(unittest.TestCase):
    cliente = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.pl = Pipeline.padrao(self.tmp, cliente_llm=None)
        self.prot, self.base, self.pasta = demo.preparar(self.pl)
        self.pl.cliente_llm = self.cliente
        self.fx = FluxoExecucao(self.pl)
        agente_voz.configurar(self.pl, self.fx)

    def tearDown(self):
        self.pl.registro.fechar()
        shutil.rmtree(self.tmp)

    def ficha(self, nome):
        return self.fx.receber_arquivo(self.pasta / nome)

    def status(self, protocolo):
        return self.pl.registro.buscar(protocolo)["status"]


class TestLeituraERegras(Base):
    def test_formulario_concluido_propoe_encerrar(self):
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        self.assertEqual((ex.protocolo, ex.acao_proposta, ex.fora_prazo), (self.prot["pavimento"], "encerrar", False))
        self.assertEqual((ex.ficha.km, ex.ficha.metodo), (102.3, "formulario"))
        self.assertIn("Mariana", ex.mensagem_solicitante)

    def test_parcial_com_risco_propoe_os_complementar(self):
        ex = self.ficha("ficha_02_defensa_parcial.pdf")
        self.assertEqual(ex.acao_proposta, "os_complementar")
        self.assertTrue(ex.ficha.risco_remanescente)
        self.assertIn(redacao.MARCADOR_NOVO_PROTOCOLO, ex.mensagem_solicitante)

    def test_km_divergente_devolve_a_equipe(self):
        ex = self.ficha("ficha_03_iluminacao_km_errado.pdf")
        self.assertEqual(ex.acao_proposta, "devolver_equipe")
        self.assertIn("km da ficha 53", ex.mensagem_equipe)

    def test_pdf_de_texto_fora_do_prazo(self):
        ex = self.ficha("ficha_04_placa_relatorio.pdf")
        self.assertEqual((ex.acao_proposta, ex.fora_prazo, ex.ficha.metodo), ("encerrar", True, "regras"))
        self.assertEqual((ex.ficha.rodovia, ex.ficha.km), ("BR-116", 230.0))

    def test_foto_sem_ia_vai_para_revisao_manual(self):
        ex = self.ficha("ficha_05_rocada_foto.jpg")
        self.assertEqual((ex.acao_proposta, ex.ficha.metodo), ("revisao_manual", "sem_leitura"))

    def test_protocolo_inexistente_vai_para_revisao_manual(self):
        ex = self.ficha("ficha_06_protocolo_inexistente.pdf")
        self.assertEqual(ex.acao_proposta, "revisao_manual")
        self.assertIn("não existe", ex.motivo)

    def test_segunda_ficha_do_mesmo_protocolo_vai_para_revisao(self):
        self.ficha("ficha_01_pavimento_ok.pdf")
        r = agente_voz.registrar_execucao_voz(f"Terminei o tapa-buraco do {self.prot['pavimento']}, SP-330 km 102,3. "
                                              "Serviço concluído.", operador="Marcos", id_chamada="dup")
        self.assertEqual(r["acao_proposta"], "revisao_manual")
        self.assertIn("aguardando aprovação", " ".join(r["problemas"]))

    def test_ficha_repetida_e_ignorada(self):
        self.assertIsNotNone(self.ficha("ficha_01_pavimento_ok.pdf"))
        self.assertIsNone(self.ficha("ficha_01_pavimento_ok.pdf"))

    def test_relato_por_voz(self):
        numero = int(self.prot["arvore"].split("-")[-1])
        r = agente_voz.registrar_execucao_voz(
            f"Terminei a retirada da árvore do protocolo {numero}, SP-280 km 41. Serviço concluído.",
            operador="Sérgio Ramos", id_chamada="t1")
        self.assertTrue(r["ok"])
        self.assertEqual((r["protocolo"], r["acao_proposta"]), (self.prot["arvore"], "encerrar"))
        self.assertIn("supervisor", r["fala"])


class TestAprovacaoHumana(Base):
    def test_nada_acontece_antes_da_aprovacao(self):
        self.ficha("ficha_01_pavimento_ok.pdf")
        self.assertEqual(self.status(self.prot["pavimento"]), "encaminhada")
        self.assertFalse((self.tmp / "saida" / "encerramentos").exists())

    def test_aprovar_encerra_e_responde(self):
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        ex = self.fx.decidir(ex.id, aprovador="rafael")
        self.assertEqual(self.status(self.prot["pavimento"]), "encerrada")
        eml = Path(ex.resultado["resposta_solicitante"]).read_text(encoding="utf-8")
        self.assertIn("mariana.souza@exemplo.com", eml)
        self.assertTrue(Path(ex.resultado["relatorio_arquivo"]).exists())

    def test_os_complementar_abre_novo_protocolo_alta(self):
        ex = self.ficha("ficha_02_defensa_parcial.pdf")
        ex = self.fx.decidir(ex.id, aprovador="ana")
        novo = self.pl.registro.buscar(ex.resultado["novo_protocolo"])
        self.assertEqual((novo["categoria"], novo["prioridade"], novo["status"]), ("defensa", "alta", "encaminhada"))
        self.assertEqual(self.status(self.prot["defensa"]), "encerrada_com_pendencia")
        self.assertIn(novo["protocolo"], ex.mensagem_solicitante)

    def test_devolver_envia_a_equipe_e_mantem_aberto(self):
        ex = self.ficha("ficha_03_iluminacao_km_errado.pdf")
        ex = self.fx.decidir(ex.id, aprovador="rafael")
        self.assertEqual(self.status(self.prot["iluminacao"]), "devolvida_equipe")
        self.assertIn("iluminacao@", Path(ex.resultado["mensagem_equipe"]).read_text(encoding="utf-8"))

    def test_fora_do_prazo_exige_justificativa(self):
        ex = self.ficha("ficha_04_placa_relatorio.pdf")
        with self.assertRaises(ErroAprovacao):
            self.fx.decidir(ex.id, aprovador="rafael")
        self.fx.decidir(ex.id, aprovador="rafael", comentario="equipe em atendimento de acidente")
        self.assertEqual(self.status(self.prot["sinalizacao"]), "encerrada")

    def test_aprovador_nao_autorizado(self):
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        with self.assertRaises(ErroAprovacao):
            self.fx.decidir(ex.id, aprovador="marcos")

    def test_quem_executou_nao_aprova(self):
        self.fx.cfg["aprovadores"]["marcos"] = {"nome": "Marcos Teixeira", "cargo": "Encarregado"}
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        with self.assertRaisesRegex(ErroAprovacao, "próprio"):
            self.fx.decidir(ex.id, aprovador="marcos")

    def test_revisao_manual_nao_pode_ser_aprovada_sem_escolher_acao(self):
        ex = self.ficha("ficha_06_protocolo_inexistente.pdf")
        with self.assertRaises(ErroAprovacao):
            self.fx.decidir(ex.id, aprovador="rafael")

    def test_mudar_acao_exige_justificativa(self):
        ex = self.ficha("ficha_03_iluminacao_km_errado.pdf")
        with self.assertRaises(ErroAprovacao):
            self.fx.decidir(ex.id, aprovador="rafael", acao="encerrar")
        ex = self.fx.decidir(ex.id, aprovador="rafael", acao="encerrar", comentario="km 53 foi erro de digitação, conferido por foto")
        self.assertEqual(self.status(self.prot["iluminacao"]), "encerrada")
        self.assertTrue(ex.mensagem_solicitante)  # textos refeitos para a nova ação

    def test_rejeitar_exige_motivo_e_nao_executa(self):
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        with self.assertRaises(ErroAprovacao):
            self.fx.decidir(ex.id, aprovador="rafael", decisao="rejeitar")
        ex = self.fx.decidir(ex.id, aprovador="rafael", decisao="rejeitar", comentario="ficha de teste")
        self.assertEqual(ex.status, "rejeitada")
        self.assertEqual(self.status(self.prot["pavimento"]), "encaminhada")

    def test_nao_decide_duas_vezes(self):
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        self.fx.decidir(ex.id, aprovador="rafael")
        with self.assertRaises(ErroAprovacao):
            self.fx.decidir(ex.id, aprovador="ana")

    def test_operador_corrige_foto_e_sistema_reconfere(self):
        ex = self.ficha("ficha_05_rocada_foto.jpg")
        ex = self.fx.corrigir_dados(ex.id, "rafael", protocolo=self.prot["conservacao_verde"], rodovia="SP-348",
                                    km="45", servico_executado="Roçada manual", situacao="concluido",
                                    fim=(self.base + timedelta(hours=50)).isoformat(),
                                    responsavel="Júlio Mendes", assinada="sim")
        self.assertEqual((ex.acao_proposta, ex.ficha.metodo), ("encerrar", "operador"))
        self.assertEqual(len(ex.resultado["correcoes"]), 1)

    def test_agente_aprova_por_voz(self):
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        p = agente_voz.executar_ferramenta("listar_aprovacoes_pendentes", {})
        self.assertEqual(len(p["pendentes"]), 1)
        r = agente_voz.executar_ferramenta("decidir_encerramento",
                                           {"id_execucao": ex.id, "aprovador": "carla", "decisao": "aprovar"})
        self.assertFalse(r["ok"])  # não autorizado
        r = agente_voz.executar_ferramenta("decidir_encerramento",
                                           {"id_execucao": ex.id, "aprovador": "rafael", "decisao": "aprovar"})
        self.assertTrue(r["ok"])
        c = agente_voz.consultar_solicitacao(self.prot["pavimento"])
        self.assertIn("encerrada", c["fala"])


class TestComIA(Base):
    """Com um cliente simulado: a leitura e a redação passam pelo LLM (tool use)."""

    cliente = ClienteFalso({
        "registrar_execucao": {"protocolo": None, "rodovia": "SP 348", "km": "45", "situacao": "concluido",
                               "servico_executado": "Roçada manual 300 m²", "fim": None, "responsavel": "Júlio Mendes",
                               "risco_remanescente": False, "assinada": True, "confianca": 0.9},
        "redigir_textos": {"relatorio": "Relatório gerado pela IA.", "mensagem_solicitante": "Olá! Pedido atendido."},
    })

    def setUp(self):
        super().setUp()
        self.cliente.chamadas.clear()

    def test_foto_vai_como_imagem_para_o_modelo(self):
        r = self.cliente.respostas["registrar_execucao"]
        r["protocolo"] = self.prot["conservacao_verde"]
        r["fim"] = (self.base + timedelta(hours=50)).strftime("%Y-%m-%dT%H:%M")
        ex = self.ficha("ficha_05_rocada_foto.jpg")
        leitura_call = self.cliente.chamadas[0]
        self.assertEqual(leitura_call["messages"][0]["content"][0]["type"], "image")
        self.assertEqual((ex.ficha.metodo, ex.ficha.rodovia, ex.acao_proposta), ("llm", "SP-348", "encerrar"))
        self.assertEqual((ex.metodo_redacao, ex.relatorio), ("llm", "Relatório gerado pela IA."))

    def test_pdf_vai_como_documento(self):
        self.ficha("ficha_04_placa_relatorio.pdf")
        self.assertEqual(self.cliente.chamadas[0]["messages"][0]["content"][0]["type"], "document")

    def test_falha_da_ia_cai_nas_regras(self):
        class Quebrado:
            messages = SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(RuntimeError("sem rede")))
        f = leitura.ler_ficha(ler_arquivo(self.pasta / "ficha_01_pavimento_ok.pdf"), cliente=Quebrado())
        self.assertEqual(f.metodo, "formulario")


class TestPainel(Base):
    def test_painel_aprova_pela_interface(self):
        from solicitacoes.painel import criar_servidor
        ex = self.ficha("ficha_01_pavimento_ok.pdf")
        srv = criar_servidor(self.fx)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            self.assertIn(ex.id, urllib.request.urlopen(url + "/").read().decode())
            self.assertIn("Conferências", urllib.request.urlopen(f"{url}/execucao/{ex.id}").read().decode())
            dados = urllib.parse.urlencode({"aprovador": "rafael", "decisao": "aprovar", "acao": "encerrar"}).encode()
            pagina = urllib.request.urlopen(f"{url}/execucao/{ex.id}/decidir", data=dados).read().decode()
            self.assertIn("Aprovada e executada", pagina)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(self.status(self.prot["pavimento"]), "encerrada")


class TestGanho(unittest.TestCase):
    def test_calculo(self):
        from solicitacoes import ganho
        r = ganho.calcular(ganho.carregar())
        self.assertGreater(r["min_por_ficha_manual"], r["min_por_ficha_auto"])
        self.assertTrue(0 < r["reducao_pct"] < 100)


if __name__ == "__main__":
    unittest.main()
