"""Selic meta e TR do Banco Central, usadas na regra de rendimento da poupança.

Regra (depósitos desde 04/05/2012): se a Selic meta passa de 8,5% ao ano, a poupança rende
0,5% ao mês + TR; senão, 70% da Selic ao mês + TR.
Saída: data/taxas.csv com serie, data e valor (Selic em % ao ano, TR em % ao mês).
Se o Banco Central falhar, mantém o arquivo anterior.
"""
import json
import time

import pandas as pd

from comum import DADOS, baixar

ARQUIVO = DADOS / "taxas.csv"
SERIES = {"selic_meta": 432, "tr": 226}
URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{}/dados/ultimos/{}?formato=json"


def ultimo(codigo: int):
    for tentativa in range(4):
        try:
            dados = json.loads(baixar(URL.format(codigo, 5)))
            d = dados[-1]
            return d["data"], float(d["valor"])
        except Exception as e:
            print(f"  série {codigo}: {e}; nova tentativa")
            time.sleep(10 * (tentativa + 1))
    return None


def main():
    linhas = []
    for nome, cod in SERIES.items():
        r = ultimo(cod)
        if r:
            linhas.append({"serie": nome, "data": pd.to_datetime(r[0], format="%d/%m/%Y").date(), "valor": r[1]})
            print(f"{nome}: {r[1]} em {r[0]}")
    if len(linhas) < len(SERIES):
        if ARQUIVO.exists():
            print("AVISO: Banco Central indisponível. Mantendo as taxas anteriores.")
            return
        if not linhas:
            raise RuntimeError("Sem taxas do Banco Central")
    pd.DataFrame(linhas).to_csv(ARQUIVO, index=False)


if __name__ == "__main__":
    main()
