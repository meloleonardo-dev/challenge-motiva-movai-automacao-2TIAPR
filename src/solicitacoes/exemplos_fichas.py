"""Gera fichas de execução fictícias para a demonstração e os testes.

Cada ficha cobre um caminho do fluxo:

| Arquivo                               | Formato            | Caminho esperado                         |
|---------------------------------------|--------------------|------------------------------------------|
| ficha_01_pavimento_ok.pdf             | formulário PDF     | encerrar                                 |
| ficha_02_defensa_parcial.pdf          | formulário PDF     | OS complementar (risco remanescente)     |
| ficha_03_iluminacao_km_errado.pdf     | formulário PDF     | devolver à equipe (km não confere)       |
| ficha_04_placa_relatorio.pdf          | PDF de texto livre | encerrar, mas fora do prazo              |
| ficha_05_rocada_foto.jpg              | foto de papel      | IA lê; sem IA vai para revisão manual    |
| ficha_06_protocolo_inexistente.pdf    | formulário PDF     | revisão manual (protocolo não existe)    |

As datas são relativas a `base` (a abertura dos protocolos), para que prazo e
coerência de datas façam sentido em qualquer dia em que a demo rodar.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from pathlib import Path

CAMPOS = [
    ("protocolo", "Protocolo"), ("rodovia", "Rodovia"), ("km", "Km"), ("sentido", "Sentido"),
    ("equipe", "Equipe"), ("responsavel", "Responsável (encarregado)"),
    ("inicio", "Início (dd/mm/aaaa hh:mm)"), ("fim", "Término (dd/mm/aaaa hh:mm)"),
    ("servico_executado", "Serviço executado"), ("materiais", "Materiais"),
    ("situacao", "Situação (Concluído / Parcial / Não executado)"), ("risco_remanescente", "Risco remanescente (Sim / Não)"),
    ("pendencias", "Pendências"), ("assinatura", "Assinatura do responsável"),
]


def _d(dt: datetime) -> str:
    return dt.strftime("%d/%m/%Y %H:%M")


def _fontes():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    try:
        pdfmetrics.registerFont(TTFont("DejaVu", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
        pdfmetrics.registerFont(TTFont("DejaVu-B", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))
        return "DejaVu", "DejaVu-B"
    except Exception:
        return "Helvetica", "Helvetica-Bold"


def ficha_formulario(caminho: Path, valores: dict) -> Path:
    """Formulário PDF preenchível (AcroForm), como o app de campo exportaria."""
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    normal, negrito = _fontes()
    c = canvas.Canvas(str(caminho), pagesize=A4)
    w, h = A4
    c.setFillColor(HexColor("#0B3D6B"))
    c.rect(0, h - 70, w, 70, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont(negrito, 16)
    c.drawString(40, h - 42, "MOTIVA · Ficha de Execução de Serviço")
    c.setFont(normal, 9)
    c.drawString(40, h - 58, "Manutenção corretiva da via · preencher e enviar ao CCO ao final do serviço")
    c.setFillColor(HexColor("#222222"))
    y = h - 100
    for nome, rotulo in CAMPOS:
        alto = nome in ("servico_executado", "pendencias", "materiais")
        altura = 38 if alto else 20
        c.setFont(normal, 8.5)
        c.drawString(40, y, rotulo)
        c.acroForm.textfield(name=nome, value=str(valores.get(nome, "")).replace("–", "-"), x=40, y=y - altura - 3, width=w - 80,
                             height=altura, fontSize=10, borderColor=HexColor("#9AA9B8"),
                             fillColor=HexColor("#F5F8FB"), textColor=HexColor("#111111"), forceBorder=True,
                             fieldFlags="multiline" if alto else "")
        y -= altura + 20
    if valores.get("assinatura"):  # rubrica desenhada
        c.setStrokeColor(HexColor("#1B3A8C"))
        c.setLineWidth(1.2)
        p = c.beginPath()
        x0, y0 = 320, y + 30
        p.moveTo(x0, y0)
        for i in range(1, 14):
            p.lineTo(x0 + i * 9, y0 + (8 if i % 2 else -6) + (i % 3))
        c.drawPath(p, stroke=1, fill=0)
    c.setFont(normal, 7.5)
    c.setFillColor(HexColor("#666666"))
    c.drawString(40, 30, "Documento fictício gerado para demonstração acadêmica (Motiva · Sprint 2 · Grupo MOV.AI).")
    c.save()
    return caminho


def ficha_texto(caminho: Path, linhas: list[str]) -> Path:
    """PDF de texto corrido, como um relatório digitado e exportado (sem campos de formulário)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    normal, negrito = _fontes()
    c = canvas.Canvas(str(caminho), pagesize=A4)
    w, h = A4
    y = h - 60
    c.setFont(negrito, 14)
    c.drawString(50, y, linhas[0])
    y -= 30
    c.setFont(normal, 10.5)
    for linha in linhas[1:]:
        if not linha:
            y -= 8
            continue
        c.drawString(50, y, linha)
        y -= 17
    c.save()
    return caminho


def ficha_foto(caminho: Path, linhas: list[tuple[str, str]], titulo: str) -> Path:
    """Simula a foto de uma ficha em papel preenchida à mão (só a IA consegue ler)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    rnd = random.Random(7)
    W, H = 1240, 1650
    img = Image.new("RGB", (W, H), (238, 233, 220))
    d = ImageDraw.Draw(img)

    def fonte(tam, bold=False, italico=False):
        dejavu = "DejaVuSans-Bold.ttf" if bold else ("DejaVuSans-Oblique.ttf" if italico else "DejaVuSans.ttf")
        windows = "arialbd.ttf" if bold else ("ariali.ttf" if italico else "arial.ttf")
        for caminho in (f"/usr/share/fonts/truetype/dejavu/{dejavu}", dejavu, windows):
            try:
                return ImageFont.truetype(caminho, tam)
            except OSError:
                continue
        return ImageFont.load_default(tam)

    d.text((80, 70), titulo, fill=(30, 30, 30), font=fonte(42, bold=True))
    d.text((80, 128), "Preencher com letra legível · entregar ao CCO", fill=(90, 90, 90), font=fonte(24))
    y = 200
    for rotulo, valor in linhas:
        d.text((80, y), rotulo, fill=(60, 60, 60), font=fonte(24))
        d.line((80, y + 78, W - 80, y + 78), fill=(150, 150, 150), width=2)
        d.text((100 + rnd.randint(-4, 6), y + 32 + rnd.randint(-3, 3)), valor, fill=(25, 45, 140),
               font=fonte(34, italico=True))
        y += 104
    img = img.rotate(1.6, resample=Image.BICUBIC, expand=False, fillcolor=(70, 70, 70))
    ruido = Image.effect_noise((W, H), 18).convert("RGB")
    img = Image.blend(img, ruido, 0.06).filter(ImageFilter.GaussianBlur(0.8))
    img.save(caminho, quality=82)
    return caminho


def gerar(pasta: str | Path, protocolos: dict[str, str], base: datetime) -> list[Path]:
    """Gera as seis fichas. `protocolos` mapeia categoria -> protocolo (ex.: {'pavimento': 'MNT-2026-00001'})."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    ano = base.year
    arquivos = []

    arquivos.append(ficha_formulario(pasta / "ficha_01_pavimento_ok.pdf", {
        "protocolo": protocolos["pavimento"], "rodovia": "SP-330", "km": "102+300", "sentido": "Interior",
        "equipe": "Conservação de Pavimento – Turma 3", "responsavel": "Marcos Teixeira",
        "inicio": _d(base + timedelta(hours=1, minutes=10)), "fim": _d(base + timedelta(hours=3, minutes=20)),
        "servico_executado": "Tapa-buraco na faixa da direita: corte, limpeza, pintura de ligação e "
                             "aplicação de CBUQ com compactação. Área aprox. 1,8 m².",
        "materiais": "CBUQ 0,3 t; emulsão RR-1C 10 L", "situacao": "Concluído", "risco_remanescente": "Não",
        "pendencias": "", "assinatura": "Marcos Teixeira"}))

    arquivos.append(ficha_formulario(pasta / "ficha_02_defensa_parcial.pdf", {
        "protocolo": protocolos["defensa"], "rodovia": "SP-075", "km": "12", "sentido": "Sul",
        "equipe": "Dispositivos de Segurança – Turma 1", "responsavel": "Patrícia Gomes",
        "inicio": _d(base + timedelta(hours=1, minutes=30)), "fim": _d(base + timedelta(hours=3)),
        "servico_executado": "Retirada da ponta solta e das lâminas amassadas; área isolada com cones e "
                             "sinalização provisória.",
        "materiais": "12 cones; 2 cavaletes", "situacao": "Parcial", "risco_remanescente": "Sim",
        "pendencias": "Instalar 2 lâminas novas e o terminal absorvedor (peças em falta no almoxarifado).",
        "assinatura": "Patrícia Gomes"}))

    arquivos.append(ficha_formulario(pasta / "ficha_03_iluminacao_km_errado.pdf", {
        "protocolo": protocolos["iluminacao"], "rodovia": "SP-280", "km": "53", "sentido": "Interior",
        "equipe": "Iluminação e Elétrica – Turma 2", "responsavel": "Rogério Alves",
        "inicio": _d(base + timedelta(hours=2)), "fim": _d(base + timedelta(hours=3, minutes=30)),
        "servico_executado": "Troca de 3 luminárias LED e do relé fotoelétrico do trevo.",
        "materiais": "3 luminárias LED 150 W; 1 relé", "situacao": "Concluído", "risco_remanescente": "Não",
        "pendencias": "", "assinatura": "Rogério Alves"}))

    fim_placa = base + timedelta(hours=60)
    arquivos.append(ficha_texto(pasta / "ficha_04_placa_relatorio.pdf", [
        "Relatório de serviço – Sinalização Viária",
        f"Protocolo: {protocolos['sinalizacao']}",
        "Rodovia: BR-116    Km: 230    Sentido: Sul",
        "Equipe: Sinalização Viária – Turma 4",
        "Responsável: Fernanda Costa",
        f"Início: {_d(fim_placa - timedelta(hours=2))}",
        f"Término: {_d(fim_placa)}",
        "",
        "Serviço executado: reinstalação da placa R-19 (velocidade máxima 80 km/h) com poste novo",
        "e base de concreto. A placa antiga estava caída no acostamento e foi recolhida.",
        "A equipe só conseguiu ir ao local depois de liberar o atendimento a um acidente no km 214.",
        "",
        "Materiais: placa R-19 refletiva; poste de aço galvanizado; concreto 0,05 m³",
        "Situação: concluído",
        "Risco remanescente: não",
        "Pendências: nenhuma",
        "",
        "Assinatura: Fernanda Costa",
    ]))

    arquivos.append(ficha_foto(pasta / "ficha_05_rocada_foto.jpg", [
        ("Protocolo", protocolos["conservacao_verde"]), ("Rodovia / Km / Sentido", "SP-348  km 45  Norte"),
        ("Equipe", "Conservação Verde – Turma 6"), ("Responsável", "Júlio Mendes"),
        ("Início", _d(base + timedelta(hours=48))), ("Término", _d(base + timedelta(hours=50))),
        ("Serviço executado", "Roçada manual 300 m² e poda junto à placa"),
        ("Situação", "Concluído"), ("Risco remanescente", "Não"), ("Assinatura", "Júlio Mendes"),
    ], "MOTIVA – Ficha de Execução (papel)"))

    arquivos.append(ficha_formulario(pasta / "ficha_06_protocolo_inexistente.pdf", {
        "protocolo": f"MNT-{ano}-00099", "rodovia": "SP-330", "km": "140", "sentido": "Capital",
        "equipe": "Conservação de Pavimento – Turma 3", "responsavel": "Marcos Teixeira",
        "inicio": _d(base + timedelta(hours=4)), "fim": _d(base + timedelta(hours=5)),
        "servico_executado": "Selagem de trincas.", "situacao": "Concluído", "risco_remanescente": "Não",
        "assinatura": "Marcos Teixeira"}))
    return arquivos


RELATO_VOZ = ("Aqui é o Sérgio, da conservação verde. Terminei agora a retirada da árvore do protocolo {numero}, "
              "SP-280 quilômetro 41, sentido capital. Cortamos o tronco, tiramos os galhos do acostamento e "
              "deixamos tudo limpo. Serviço concluído, sem risco no local.")
