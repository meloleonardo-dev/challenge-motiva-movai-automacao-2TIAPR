"""Mostra um arquivo .eml de forma legível no terminal (usado na demo).

Uso: python scripts/ver_eml.py caminho/do/email.eml
"""
import html
import re
import sys
from email import policy
from email.parser import BytesParser


def corpo(msg) -> str:
    parte = msg.get_body(preferencelist=("plain", "html"))
    if parte is None:
        return "(sem texto)"
    texto = parte.get_content()
    if parte.get_content_type() == "text/html":
        texto = re.sub(r"<br\s*/?>|</p>", "\n", texto, flags=re.I)
        texto = html.unescape(re.sub(r"<[^>]+>", "", texto))
    return texto.strip()


def main() -> None:
    for caminho in sys.argv[1:]:
        with open(caminho, "rb") as f:
            msg = BytesParser(policy=policy.default).parse(f)
        print("=" * 72)
        for campo in ("From", "To", "Cc", "Subject", "Date"):
            if msg[campo]:
                rotulo = {"From": "De", "To": "Para", "Cc": "Cópia", "Subject": "Assunto", "Date": "Data"}[campo]
                print(f"{rotulo + ':':9}{msg[campo]}")
        anexos = [p.get_filename() for p in msg.iter_attachments() if p.get_filename()]
        if anexos:
            print(f"{'Anexos:':9}{', '.join(anexos)}")
        print("-" * 72)
        print(corpo(msg))
        print("=" * 72)


if __name__ == "__main__":
    main()
