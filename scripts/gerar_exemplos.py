"""Gera os e-mails e planilhas de exemplo em exemplos/ (dados fictícios)."""
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from openpyxl import Workbook

RAIZ = Path(__file__).resolve().parents[1] / "exemplos"
(RAIZ / "emails").mkdir(parents=True, exist_ok=True)
(RAIZ / "arquivos").mkdir(parents=True, exist_ok=True)

def eml(nome, de, assunto, corpo, html=None, anexo=None):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = de, "manutencao@exemplo-motiva.com.br", assunto
    m["Date"], m["Message-ID"] = formatdate(localtime=True), make_msgid(domain="exemplo.com")
    m.set_content(corpo)
    if html:
        m.add_alternative(html, subtype="html")
    if anexo:
        m.add_attachment(anexo[1].encode("utf-8"), maintype="text", subtype="csv", filename=anexo[0])
    (RAIZ / "emails" / nome).write_bytes(bytes(m))

eml("01_buraco.eml", "Mariana Souza <mariana.souza@exemplo.com>", "Buraco perigoso na pista",
    "Boa tarde,\n\nPassei hoje pela SP-330 no km 102+300, sentido Interior, e tem um buraco enorme na faixa da "
    "direita. Vi duas motos desviando em cima da hora, risco de acidente.\n\nMeu telefone é (19) 99876-5432.\n\nMariana")
eml("02_placa.eml", "Prefeitura de Jundiaí - Trânsito <transito@exemplo.gov.br>", "Placa de velocidade derrubada",
    "Prezados, informamos que a placa de velocidade máxima da BR-116 km 230 sentido Sul foi derrubada e está "
    "caída no acostamento. Solicitamos reposição.\nAtenciosamente,\nDepartamento de Trânsito")
eml("03_mato_html.eml", "Jorge <jorge.lima@exemplo.com>", "Mato alto",
    "Mato alto na SP-348 km 45, tampando a visão da saída.",
    html="<p>O <b>mato</b> está muito alto na SP-348 km 45, tampando a visão da placa da saída.</p>")
eml("04_duvida.eml", "Ana <ana.p@exemplo.com>", "Dúvida sobre pedágio",
    "Olá, gostaria de saber se a tag de pedágio funciona em todas as praças da concessionária.")
eml("05_lote_anexo.eml", "Supervisão Trecho Norte <sup.norte@exemplo-motiva.com.br>", "Lote de pendências da inspeção",
    "Segue em anexo a planilha com as pendências encontradas na inspeção de hoje.",
    anexo=("pendencias_inspecao.csv",
           "descricao;rodovia;km;sentido;solicitante\n"
           "Bueiro entupido causando água na pista;SP-330;118,5;Capital;Inspetor Paulo\n"
           "Faixa de pedestre apagada na marginal;SP-330;121;Interior;Inspetor Paulo\n"))

(RAIZ / "arquivos" / "solicitacoes_campo.csv").write_text(
    "data;solicitante;contato;rodovia;km;sentido;descricao\n"
    "14/10/2026;Usuário via 0800;(11) 98888-1111;SP-280;35;Interior;Poste apagado no trevo, trecho muito escuro à noite\n"
    "14/10/2026;Equipe de roçada;radio 12;SP-280;41;Capital;Árvore caiu parcialmente sobre o acostamento após chuva\n"
    "14/10/2026;Polícia Rodoviária;(11) 3333-0000;SP-280;52;Interior;Trinca longa no asfalto da faixa 2\n",
    encoding="utf-8")

wb = Workbook(); ws = wb.active; ws.title = "Solicitações"
ws.append(["Solicitante", "Telefone", "Rodovia", "KM", "Sentido", "Descrição"])
ws.append(["Concessionária vizinha", "(15) 3222-4444", "SP-075", 12, "Sul", "Guard rail amassado depois de colisão, ponta solta"])
ws.append(["Morador", None, "SP-075", 18, None, "Erosão na lateral do aterro perto da ponte, terra descendo pra pista quando chove"])
ws.append(["Fiscal de contrato", "fiscal@exemplo.gov.br", None, None, None, "Verificar pintura das faixas no trecho urbano"])
wb.save(RAIZ / "arquivos" / "planilha_ouvidoria.xlsx")
print("Exemplos gerados em", RAIZ)
