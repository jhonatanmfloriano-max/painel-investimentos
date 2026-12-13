"""Baixa a taxa CDI diária (série 12 do SGS, Banco Central) e monta o índice acumulado.

Saída: data/cdi.csv com data, taxa_dia (% ao dia) e indice (base 1 no início).
"""
import json
from datetime import date, timedelta

import pandas as pd

from comum import DADOS, baixar

SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados?formato=json&dataInicial={}&dataFinal={}"


def main():
    fim = date.today()
    inicio = fim - timedelta(days=365 * 5 + 30)
    url = SGS.format(inicio.strftime("%d/%m/%Y"), fim.strftime("%d/%m/%Y"))
    df = pd.DataFrame(json.loads(baixar(url)))
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y")
    df["taxa_dia"] = df["valor"].astype(float)
    df["indice"] = (1 + df["taxa_dia"] / 100).cumprod()
    df[["data", "taxa_dia", "indice"]].to_csv(DADOS / "cdi.csv", index=False)
    print(f"CDI: {len(df)} dias, de {df['data'].min().date()} a {df['data'].max().date()}")


if __name__ == "__main__":
    main()
