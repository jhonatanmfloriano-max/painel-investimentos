"""Baixa os preços diários dos últimos 5 anos de todas as ações do universo e do Ibovespa no Yahoo.

Saída: data/precos.parquet com ticker, data, abertura, maxima, minima,
fechamento, fechamento_ajustado e volume.
Baixa sempre o período inteiro: assim o fechamento ajustado fica coerente
quando sai um provento ou desdobramento novo.
"""
import time
from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from comum import DADOS

ANOS = 5
LOTE = 50
IBOV = "^BVSP"
COLUNAS = {"Date": "data", "Open": "abertura", "High": "maxima", "Low": "minima",
           "Close": "fechamento", "Adj Close": "fechamento_ajustado", "Volume": "volume"}


def baixar_lote(tickers, inicio):
    simbolos = [t if t.startswith("^") else f"{t}.SA" for t in tickers]
    for tentativa in range(3):
        try:
            df = yf.download(simbolos, start=inicio, auto_adjust=False, actions=False,
                             group_by="ticker", progress=False, threads=True)
            break
        except Exception as e:
            print(f"  erro no lote ({e}); tentando de novo")
            time.sleep(10 * (tentativa + 1))
    else:
        return []
    partes = []
    for t, s in zip(tickers, simbolos):
        if s not in df.columns.get_level_values(0):
            continue
        d = df[s].dropna(subset=["Close"]).reset_index()
        if not d.empty:
            d.insert(0, "ticker", "IBOV" if t == IBOV else t)
            partes.append(d)
    return partes


def main():
    tickers = pd.read_csv(DADOS / "universo.csv")["ticker"].tolist() + [IBOV]
    inicio = date.today() - timedelta(days=365 * ANOS + 10)
    partes = []
    for i in range(0, len(tickers), LOTE):
        print(f"Lote {i // LOTE + 1}: {len(tickers[i:i + LOTE])} tickers")
        partes += baixar_lote(tickers[i:i + LOTE], inicio)
        time.sleep(2)
    if not partes:
        raise RuntimeError("Nenhum preço baixado do Yahoo")

    base = pd.concat(partes).rename(columns=COLUNAS)[["ticker", *COLUNAS.values()]]
    base["data"] = pd.to_datetime(base["data"]).dt.tz_localize(None)
    base = base[base["data"].dt.weekday < 5]  # o Yahoo às vezes devolve uma linha parcial no fim de semana
    base = base.sort_values(["ticker", "data"]).reset_index(drop=True)
    if "IBOV" not in set(base["ticker"]):
        raise RuntimeError("Ibovespa não veio do Yahoo; mantendo a base anterior")
    base.to_parquet(DADOS / "precos.parquet", index=False)
    # último fechamento (sem ajuste) de cada ação, para avaliar a carteira no painel
    ult = base.dropna(subset=["fechamento"]).sort_values("data").groupby("ticker").tail(1)
    ult = ult.assign(fechamento=ult["fechamento"].round(4))
    ult[["ticker", "data", "fechamento"]].sort_values("ticker").to_csv(
        DADOS / "precos_ultimos.csv", index=False, date_format="%Y-%m-%d")

    sem = sorted({"IBOV" if t == IBOV else t for t in tickers} - set(base["ticker"]))
    print(f"{base['ticker'].nunique()} tickers, {len(base)} linhas, até {base['data'].max().date()}")
    if sem:
        print(f"{len(sem)} tickers sem dados no Yahoo: {', '.join(sem)}")


if __name__ == "__main__":
    main()
