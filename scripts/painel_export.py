"""Prepara os arquivos que o painel (artefato no Claude) lê.

Saída em data/painel/:
  metricas.csv     métricas do MBA (sem os percentis brutos)
  semanal.csv      fechamento semanal ajustado, base 100, das ações líquidas, Ibovespa e CDI
  fundamentos.csv  indicadores fundamentalistas com a coluna liquida
  trimestres.csv   DRE, caixa e dívida por trimestre, em R$ milhões, desde o fim de 2021
  historico.csv    indicadores dos últimos 12 meses em cada trimestre, desde o fim de 2020
  noticias.csv     documentos da CVM e manchetes
  resumos.csv      resumo das notícias por IA (se existir)
  cdi.csv          índice do CDI desde 2000 (para a carteira)
  precos_ult.csv   último fechamento de cada ação (para a carteira)
  taxas.csv        Selic meta e TR (regra da poupança)

Uma rotina semanal do Claude copia esses arquivos para dentro do painel.
"""
import shutil

import pandas as pd

from comum import DADOS

SAIDA = DADOS / "painel"
COLS_METRICAS = [
    "ticker", "nome", "setor", "janela", "liquida", "historico_curto", "pregoes", "inicio", "fim",
    "retorno_acum_pct", "retorno_anual_pct", "cdi_acum_pct", "pct_do_cdi", "volatilidade_anual_pct",
    "dias_positivos_pct", "assimetria", "curtose", "var_1", "var_5", "var_10", "eccd_1", "eccd_5",
    "eccd_10", "dppi", "dp_diario_pct", "beta", "t_beta", "r2", "correlacao_ibov", "sharpe_anual",
    "drawdown_max_pct", "volume_fin_medio_3m", "media_diaria_pct", "t_media",
]
COLS_TRIM = ["receita", "ebitda", "lucro_controladora", "fco", "capex"]


def main():
    SAIDA.mkdir(exist_ok=True)
    metr = pd.read_csv(DADOS / "metricas.csv")
    metr[[c for c in COLS_METRICAS if c in metr.columns]].to_csv(SAIDA / "metricas.csv", index=False)
    liquidas = set(metr.loc[(metr["janela"] == "5a") & metr["liquida"], "ticker"])

    # semanal: sextas-feiras dos últimos 5 anos, base 100 na primeira sexta de cada série.
    # Vai para todas as ações (não só as líquidas): a carteira usa a variação do preço desde a compra.
    p = pd.read_parquet(DADOS / "precos.parquet", columns=["ticker", "data", "fechamento_ajustado"])
    fim = p["data"].max()
    p = p[p["data"] >= fim - pd.DateOffset(years=5)].dropna()
    # último fechamento de cada semana, com a data da sexta-feira (vale também em semana com feriado)
    p["data"] = p["data"] + pd.to_timedelta((4 - p["data"].dt.weekday) % 7, unit="D")
    p = p.sort_values("data").groupby(["ticker", "data"], as_index=False).last()
    cdi = pd.read_csv(DADOS / "cdi.csv", parse_dates=["data"]).set_index("data")["indice"]
    sextas = sorted(p["data"].unique())
    c = cdi.reindex(cdi.index.union(sextas)).ffill().loc[sextas]  # CDI acumulado até cada sexta
    p = pd.concat([p, pd.DataFrame({"ticker": "CDI", "data": sextas, "fechamento_ajustado": c.values})])
    p = p.sort_values(["ticker", "data"])
    p["indice"] = (p["fechamento_ajustado"] / p.groupby("ticker")["fechamento_ajustado"].transform("first") * 100).round(2)
    p[["data", "ticker", "indice"]].to_csv(SAIDA / "semanal.csv", index=False, date_format="%Y-%m-%d")

    fund = pd.read_csv(DADOS / "fundamentos.csv")
    fund["liquida"] = fund["ticker"].isin(liquidas)
    fund["cd_cvm"] = fund["cd_cvm"].astype(int)  # mesmo formato de trimestres e noticias
    fund.to_csv(SAIDA / "fundamentos.csv", index=False)

    q = pd.read_parquet(DADOS / "fundamentos_trimestral.parquet")
    q = q[q["cd_cvm"].isin(fund["cd_cvm"]) & (q["fim"] >= "2021-12-31")].copy()
    q["divida_liquida"] = (q["divida_bruta"] - q["caixa"].fillna(0) - q["aplicacoes"].fillna(0)).where(q["divida_bruta"].notna())
    t = q[["cd_cvm", "fim"]].copy()
    for col in COLS_TRIM + ["divida_liquida", "pl_controladora"]:
        t[col] = (q[col] / 1e6).round(1)
    t["cd_cvm"] = t["cd_cvm"].astype(int)
    t.sort_values(["cd_cvm", "fim"]).to_csv(SAIDA / "trimestres.csv", index=False, date_format="%Y-%m-%d")

    # histórico dos últimos 12 meses em cada trimestre (para comparar com 3 meses, 1, 2 e 5 anos atrás)
    h = pd.read_parquet(DADOS / "fundamentos_historico.parquet")
    h = h[h["cd_cvm"].isin(fund["cd_cvm"]) & (h["fim"] >= "2020-12-31")].copy()
    for col in h.columns.drop(["cd_cvm", "fim"]):
        if col.endswith("_12m") or col in ("divida_liquida", "pl_controladora", "ativo_total"):
            h[col] = (h[col] / 1e6).round(1)  # R$ milhões
        else:
            h[col] = h[col].round(2)
    h["cd_cvm"] = h["cd_cvm"].astype(int)
    h.sort_values(["cd_cvm", "fim"]).to_csv(SAIDA / "historico.csv", index=False, date_format="%Y-%m-%d")

    shutil.copy(DADOS / "noticias.csv", SAIDA / "noticias.csv")
    if (DADOS / "resumos.csv").exists():
        shutil.copy(DADOS / "resumos.csv", SAIDA / "resumos.csv")
    shutil.copy(DADOS / "cdi.csv", SAIDA / "cdi.csv")
    shutil.copy(DADOS / "precos_ultimos.csv", SAIDA / "precos_ult.csv")
    if (DADOS / "taxas.csv").exists():
        shutil.copy(DADOS / "taxas.csv", SAIDA / "taxas.csv")
    for f in sorted(SAIDA.iterdir()):
        print(f"{f.name}: {f.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
