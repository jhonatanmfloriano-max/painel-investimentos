"""Fase 1: métricas quantitativas por ação, seguindo o material do MBA (Prof. Fábio Gomes).

Entradas: data/precos.parquet, data/cdi.csv, data/universo.csv
Saídas:
  data/metricas.csv     uma linha por ação e janela (1 a 5 anos)
  data/correlacao.csv   matriz de correlação dos log-retornos (5 anos, só ações líquidas)

Convenções (iguais às do Excel usado no curso):
  - log-retorno diário em %: r = 100 * ln(P_t / P_t-1), com o fechamento ajustado
  - desvio-padrão amostral (DESVPAD.A), assimetria (DISTORÇÃO), curtose em excesso (CURT)
  - VaR = percentil dos retornos (PERCENTIL.INC); ECCD = média dos retornos abaixo do VaR
  - DPPI = raiz( soma (r - média)^2 dos retornos abaixo da média / (n - 1) )
  - beta, alfa e R² pela regressão r_ação = a + b * r_Ibovespa
  - anualização com 252 pregões
"""
import numpy as np
import pandas as pd

from comum import DADOS

DIAS_ANO = 252
JANELAS = {"5a": 5, "4a": 4, "3a": 3, "2a": 2, "1a": 1}
LIQUIDEZ_MIN = 1_000_000  # R$ por dia, média dos últimos 3 meses
MIN_OBS = 120


def drawdown_maximo(precos: pd.Series) -> float:
    return float((precos / precos.cummax() - 1).min() * 100)


def metricas(px: pd.Series, ibov: pd.Series, rf: pd.Series) -> dict | None:
    """px, ibov: preços ajustados indexados por data; rf: log-retorno diário do CDI em %."""
    r = (100 * np.log(px / px.shift(1))).dropna()
    n = len(r)
    if n < MIN_OBS or r.std(ddof=1) == 0:
        return None
    media, dp = r.mean(), r.std(ddof=1)
    anos = n / DIAS_ANO
    ret_acum = px.iloc[-1] / px.iloc[0] - 1
    cdi_acum = np.exp(rf.reindex(r.index).fillna(0).sum() / 100) - 1

    var = {q: np.percentile(r, q) for q in (1, 5, 10)}
    eccd = {q: r[r < var[q]].mean() for q in (1, 5, 10)}
    dppi = np.sqrt(((r[r < media] - media) ** 2).sum() / (n - 1))

    # Regressão contra o Ibovespa nos dias em que os dois negociaram
    ri = (100 * np.log(ibov / ibov.shift(1))).dropna()
    j = pd.concat([r, ri], axis=1, join="inner").dropna()
    y, x = j.iloc[:, 0].to_numpy(), j.iloc[:, 1].to_numpy()
    b = np.cov(x, y, ddof=1)[0, 1] / np.var(x, ddof=1)
    a = y.mean() - b * x.mean()
    resid = y - a - b * x
    m = len(y)
    s2 = (resid ** 2).sum() / (m - 2)
    ep_b = np.sqrt(s2 / ((x - x.mean()) ** 2).sum())
    r2 = 1 - (resid ** 2).sum() / ((y - y.mean()) ** 2).sum()

    excesso = r - rf.reindex(r.index).fillna(0)
    return {
        "pregoes": n,
        "inicio": r.index[0].date(),
        "fim": r.index[-1].date(),
        "retorno_acum_pct": ret_acum * 100,
        "retorno_anual_pct": ((1 + ret_acum) ** (1 / anos) - 1) * 100,
        "cdi_acum_pct": cdi_acum * 100,
        "pct_do_cdi": ret_acum / cdi_acum * 100 if cdi_acum > 0 else np.nan,
        "media_diaria_pct": media,
        "t_media": media / (dp / np.sqrt(n)),
        "dp_diario_pct": dp,
        "volatilidade_anual_pct": dp * np.sqrt(DIAS_ANO),
        "dias_positivos_pct": (r > 0).mean() * 100,
        "assimetria": r.skew(),
        "curtose": r.kurt(),
        "p1": var[1], "p5": var[5], "p50": np.percentile(r, 50), "p95": np.percentile(r, 95), "p99": np.percentile(r, 99),
        "var_1": var[1], "var_5": var[5], "var_10": var[10],
        "eccd_1": eccd[1], "eccd_5": eccd[5], "eccd_10": eccd[10],
        "dppi": dppi,
        "beta": b,
        "alfa_diario": a,
        "t_beta": b / ep_b,
        "r2": r2,
        "correlacao_ibov": np.corrcoef(x, y)[0, 1],
        "sharpe_anual": excesso.mean() / dp * np.sqrt(DIAS_ANO),
        "drawdown_max_pct": drawdown_maximo(px),
    }


def main():
    precos = pd.read_parquet(DADOS / "precos.parquet")
    precos = precos[precos["fechamento_ajustado"] > 0]
    universo = pd.read_csv(DADOS / "universo.csv")
    cdi = pd.read_csv(DADOS / "cdi.csv", parse_dates=["data"]).set_index("data")
    rf = 100 * np.log(1 + cdi["taxa_dia"] / 100)

    adj = precos.pivot(index="data", columns="ticker", values="fechamento_ajustado").sort_index()
    ibov = adj.pop("IBOV").dropna()
    fim = adj.index.max()

    # Liquidez: volume financeiro médio dos últimos 3 meses e presença em pregões no último ano
    fin = (precos["fechamento"] * precos["volume"]).groupby([precos["ticker"], precos["data"]]).sum().unstack(0)
    ult3m = fin[fin.index > fim - pd.Timedelta(days=91)]
    ult1a = fin[fin.index > fim - pd.Timedelta(days=365)]
    vol_fin = ult3m.mean()
    presenca = (ult1a > 0).mean() * 100

    linhas = []
    for janela, anos in JANELAS.items():
        ini = fim - pd.DateOffset(years=anos)
        ib = ibov[ibov.index >= ini]
        for t in adj.columns:
            px = adj[t][adj.index >= ini].dropna()
            m = metricas(px, ib, rf)
            if m:
                linhas.append({"ticker": t, "janela": janela, **m})

    met = pd.DataFrame(linhas)
    met["volume_fin_medio_3m"] = met["ticker"].map(vol_fin)
    met["presenca_pregoes_1a_pct"] = met["ticker"].map(presenca)
    met["liquida"] = (met["volume_fin_medio_3m"] >= LIQUIDEZ_MIN) & (met["presenca_pregoes_1a_pct"] >= 90)
    met = met.merge(universo[["ticker", "nome", "setor"]], on="ticker", how="left")
    # histórico curto: menos de 60% dos pregões da janela (em 5 anos, menos de 3 anos)
    anos_j = met["janela"].map(JANELAS)
    met["historico_curto"] = (anos_j >= 2) & (met["pregoes"] < 0.6 * anos_j * DIAS_ANO)
    ordem = ["ticker", "nome", "setor", "janela", "liquida", "historico_curto"]
    met = met[ordem + [c for c in met.columns if c not in ordem]]
    met.round(6).to_csv(DADOS / "metricas.csv", index=False)

    liquidas = met.loc[(met["janela"] == "5a") & met["liquida"], "ticker"]
    ini5 = fim - pd.DateOffset(years=5)
    r = 100 * np.log(adj.loc[adj.index >= ini5, liquidas] / adj.loc[adj.index >= ini5, liquidas].shift(1))
    with np.errstate(invalid="ignore", divide="ignore"):
        corr = r.corr(min_periods=DIAS_ANO)
    corr.round(4).to_csv(DADOS / "correlacao.csv")

    n5 = (met["janela"] == "5a").sum()
    print(f"Métricas de {n5} ações (5 anos) e {(met['janela'] == '1a').sum()} (1 ano); "
          f"{len(liquidas)} líquidas na matriz de correlação")


if __name__ == "__main__":
    main()
