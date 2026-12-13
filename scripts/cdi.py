"""Baixa a taxa CDI diária (série 12 do SGS, Banco Central) e monta o índice acumulado.

Saída: data/cdi.csv com data, taxa_dia (% ao dia) e indice (base 1 no início).
Guarda desde 2000, para comparar com o CDI investimentos antigos (como um imóvel).
O Banco Central limita cada consulta a 10 anos, por isso a busca é feita em partes.
Se a API do Banco Central falhar, mantém o arquivo anterior e segue.
"""
import json
import time
from datetime import date, timedelta

import pandas as pd

from comum import DADOS, baixar

SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.12/dados?formato=json&dataInicial={}&dataFinal={}"
ARQUIVO = DADOS / "cdi.csv"
INICIO = date(2000, 1, 1)


def buscar(url: str) -> list:
    for tentativa in range(4):
        try:
            return json.loads(baixar(url))
        except (ValueError, Exception) as e:
            print(f"  resposta inválida do Banco Central ({e}); nova tentativa")
            time.sleep(15 * (tentativa + 1))
    raise RuntimeError("API do Banco Central indisponível")


def main():
    fim = date.today()
    partes, ini = [], INICIO
    while ini <= fim:
        ate = min(date(ini.year + 9, 12, 31), fim)
        partes.append((ini, ate))
        ini = ate + timedelta(days=1)
    try:
        linhas = []
        for a, b in partes:
            linhas += buscar(SGS.format(a.strftime("%d/%m/%Y"), b.strftime("%d/%m/%Y")))
        df = pd.DataFrame(linhas).drop_duplicates("data")
    except RuntimeError as e:
        if ARQUIVO.exists():
            print(f"AVISO: {e}. Mantendo o CDI anterior.")
            return
        raise
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y")
    df = df.sort_values("data")
    df["taxa_dia"] = df["valor"].astype(float)
    df["indice"] = (1 + df["taxa_dia"] / 100).cumprod()
    df[["data", "taxa_dia", "indice"]].to_csv(ARQUIVO, index=False)
    print(f"CDI: {len(df)} dias, de {df['data'].min().date()} a {df['data'].max().date()}")


if __name__ == "__main__":
    main()
