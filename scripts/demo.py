"""Demonstração: envia três documentos de exemplo para a API e mostra o resultado.

Uso: python -m scripts.demo --api http://localhost:8000
Os três documentos ficam gravados no banco e servem de dados de exemplo.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx

EXEMPLOS = [
    ("01_nfe.xml", "application/xml"),
    ("14_rechnung_chf_scan.pdf", "application/pdf"),
    ("17_qrbill_rechnung_chf.pdf", "application/pdf"),
]
PASTA = Path(__file__).resolve().parent.parent / "eval" / "documentos"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8000")
    args = parser.parse_args()

    with httpx.Client(base_url=args.api, timeout=120) as cliente:
        for nome, tipo in EXEMPLOS:
            conteudo = (PASTA / nome).read_bytes()
            r = cliente.post("/documentos", files={"arquivo": (nome, conteudo, tipo)})
            r.raise_for_status()
            doc = r.json()
            dados = doc["dados"]
            print(f"\n=== {nome} -> {doc['status']} (camada: {doc['camada_texto']})")
            print(f"id: {doc['id']}")
            print(f"tipo: {dados['tipo_documento']}  número: {dados['numero']}")
            print(f"emissor: {dados['emissor']['nome']} ({dados['emissor']['identificador']})")
            print(f"emissão: {dados['data_emissao']}  vencimento: {dados['data_vencimento']}")
            print(f"itens: {len(dados['itens'])}  total: {dados['total']} {dados['moeda']}")
            if dados["iban"]:
                print(f"IBAN: {dados['iban']}")
            print("origem dos campos:", json.dumps(doc["origens"], ensure_ascii=False))
            if doc["motivos_revisao"]:
                print("motivos de revisão:", "; ".join(doc["motivos_revisao"]))

        pendentes = cliente.get("/documentos/revisao").json()
        print(f"\nPendentes de revisão: {len(pendentes)}")
        print(f"CSV: {args.api}/exportar?formato=csv   Swagger: {args.api}/docs")


if __name__ == "__main__":
    main()
