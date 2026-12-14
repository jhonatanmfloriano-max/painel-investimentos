"""Fase 2: indicadores fundamentalistas a partir dos ITR e DFP da CVM.

Entradas: data/cvm/*.parquet (cvm_baixar.py), data/universo.csv, data/precos.parquet
Saídas:
  data/fundamentos_trimestral.parquet  contas padronizadas por empresa e trimestre
  data/fundamentos.csv                 indicadores do último trimestre de cada empresa

Regras principais:
  - usa o consolidado; se a empresa só publica o individual, usa o individual
  - valores em R$ (contas em milhares são multiplicadas por 1.000)
  - DRE, fluxo de caixa e DVA vêm acumulados no ano: o trimestre é a diferença entre
    acumulados; o 4º trimestre é o DFP anual menos os 9 meses do ITR
  - indicadores de resultado usam os últimos 12 meses (soma de 4 trimestres)
  - as contas são achadas pelo nome (DS_CONTA), porque bancos e seguradoras usam
    códigos diferentes das demais empresas
"""
import re
from pathlib import Path

import numpy as np
import pandas as pd

from comum import DADOS

PASTA = DADOS / "cvm"
FINANCEIRAS = r"Bancos|Intermedia|Seguradora|Crédito|Arrendamento"
IR = 0.34

# (nome, demonstração, nível do código, expressão regular do nome da conta)
FLUXOS = [
    ("receita", "DRE", 1, r"^receita|^receitas da intermedia|^receitas das atividades segurad"),
    ("resultado_bruto", "DRE", 1, r"^resultado bruto"),
    ("ebit", "DRE", 1, r"^resultado antes do resultado financeiro"),
    ("lair", "DRE", 1, r"^resultado antes dos tributos"),
    ("lucro", "DRE", 1, r"^lucro.*(per[ií]odo|exerc[ií]cio)|^lucro ou preju"),
    ("lucro_controladora", "DRE", 2, r"atribu[ií]do a s[óo]cios da empresa controladora|atribu[ií]do aos s[óo]cios da controladora"),
    ("fco", "DFC", 1, r"^caixa l[ií]quido.*operaciona"),
    ("fci", "DFC", 1, r"^caixa l[ií]quido.*investimento"),
    ("fcf", "DFC", 1, r"^caixa l[ií]quido.*financiamento"),
    ("da", "DVA", 2, r"deprecia"),
]
SALDOS = [
    ("ativo_total", "BPA", 0, r"^ativo total"),
    ("ativo_circulante", "BPA", 1, r"^ativo circulante"),
    ("caixa", "BPA", 2, r"^caixa e equivalentes"),
    ("aplicacoes", "BPA", 2, r"^aplica[çc][õo]es financeiras"),
    ("passivo_circulante", "BPP", 1, r"^passivo circulante"),
    ("pl", "BPP", 1, r"^patrim[ôo]nio l[ií]quido"),
    ("pl_minoritarios", "BPP", 2, r"n[ãa]o controladores"),
]


def nivel(cod: pd.Series) -> pd.Series:
    return cod.str.count(r"\.")


def carregar() -> pd.DataFrame:
    partes = [pd.read_parquet(p) for p in sorted(PASTA.glob("*_[0-9][0-9][0-9][0-9].parquet"))]
    d = pd.concat(partes, ignore_index=True)
    d = d[d["CD_CVM"].notna() & d["VL_CONTA"].notna()]
    d["cd_cvm"] = d["CD_CVM"].astype(int)
    d["fim"] = pd.to_datetime(d["DT_FIM_EXERC"])
    d["ini"] = pd.to_datetime(d["DT_INI_EXERC"])
    d["valor"] = d["VL_CONTA"] * np.where(d["ESCALA_MOEDA"].str.upper().eq("MIL"), 1000, 1)
    d["dem"] = d["DEMON"].str.replace(r"_M[ID]$", "", regex=True)
    d["nivel"] = nivel(d["CD_CONTA"])
    d["conta"] = d["DS_CONTA"].str.strip().str.lower()
    # Consolidado quando existir para a empresa e data
    # (algumas empresas, como a TIM, entregam um consolidado zerado: só conta se tiver valores)
    tem_con = d[(d["AMBITO"] == "con") & (d["VL_CONTA"] != 0)].groupby(["cd_cvm", "DT_REFER"]).size().rename("n_con")
    d = d.join(tem_con, on=["cd_cvm", "DT_REFER"])
    d = d[(d["AMBITO"] == "con") == d["n_con"].notna()]
    # DFC: método indireto quando existir, senão direto
    tem_mi = d[d["DEMON"] == "DFC_MI"].groupby(["cd_cvm", "DT_REFER"]).size().rename("n_mi")
    d = d.join(tem_mi, on=["cd_cvm", "DT_REFER"])
    d = d[~((d["DEMON"] == "DFC_MD") & d["n_mi"].notna())]
    return d


def achar(d: pd.DataFrame, regras) -> pd.DataFrame:
    """Para cada regra, a primeira conta (menor código) cujo nome casa com a expressão."""
    out = []
    for nome, dem, niv, rx in regras:
        s = d[(d["dem"] == dem) & (d["nivel"] == niv) & d["conta"].str.contains(rx, regex=True)]
        s = s.sort_values("CD_CONTA").groupby(["cd_cvm", "fim", "ini"], dropna=False).head(1)
        if nome == "lucro":  # o lucro do período é a última conta que casa
            s = d[(d["dem"] == dem) & (d["nivel"] == niv) & d["conta"].str.contains(rx, regex=True)]
            s = s.sort_values("CD_CONTA").groupby(["cd_cvm", "fim", "ini"], dropna=False).tail(1)
        out.append(s.assign(item=nome)[["cd_cvm", "fim", "ini", "item", "valor"]])
    return pd.concat(out)


def somas_dfc(d: pd.DataFrame) -> pd.DataFrame:
    """Capex e dividendos pagos, somando as linhas do fluxo de caixa pelo nome."""
    dfc = d[(d["dem"] == "DFC") & (d["nivel"] == 2)]
    capex = dfc[dfc["CD_CONTA"].str.startswith("6.02")
                & dfc["conta"].str.contains(r"imobilizado|intang", regex=True)
                & ~dfc["conta"].str.contains(r"venda|aliena|recebimento", regex=True)
                & (dfc["valor"] < 0)]
    divs = dfc[dfc["CD_CONTA"].str.startswith("6.03")
               & dfc["conta"].str.contains(r"dividendo|jcp|juros sobre (?:o )?capital", regex=True)
               & ~dfc["conta"].str.contains(r"n[ãa]o controlador", regex=True)
               & (dfc["valor"] < 0)]
    a = capex.groupby(["cd_cvm", "fim", "ini"])["valor"].sum().reset_index().assign(item="capex")
    b = divs.groupby(["cd_cvm", "fim", "ini"])["valor"].sum().reset_index().assign(item="dividendos_pagos")
    return pd.concat([a, b])


def divida(d: pd.DataFrame) -> pd.DataFrame:
    s = d[(d["dem"] == "BPP") & (d["nivel"] == 2)
          & d["CD_CONTA"].str.match(r"^2\.0[12]\.") & d["conta"].str.contains(r"empr[ée]stimos e financiamentos")]
    return s.groupby(["cd_cvm", "fim"])["valor"].sum().rename("divida_bruta").reset_index()


def trimestralizar(fl: pd.DataFrame) -> pd.DataFrame:
    """Converte valores acumulados no ano em valores do trimestre."""
    fl = fl.dropna(subset=["ini"])
    # Fica só o acumulado do ano (o início mais antigo de cada documento)
    fl = fl[fl["ini"] == fl.groupby(["cd_cvm", "fim", "item"])["ini"].transform("min")]
    fl = fl.drop_duplicates(["cd_cvm", "fim", "item"], keep="last")
    fl["meses"] = ((fl["fim"] - fl["ini"]).dt.days / 30.44).round().astype(int)
    fl = fl[fl["meses"].isin([3, 6, 9, 12])].sort_values(["cd_cvm", "item", "ini", "fim"])
    g = fl.groupby(["cd_cvm", "item", "ini"])
    anterior_val = g["valor"].shift(1)
    anterior_mes = g["meses"].shift(1)
    fl["tri"] = np.where(fl["meses"] == 3, fl["valor"],
                         np.where(anterior_mes == fl["meses"] - 3, fl["valor"] - anterior_val, np.nan))
    return fl.pivot_table(index=["cd_cvm", "fim"], columns="item", values="tri", aggfunc="first")


def acoes_por_unit(texto) -> float | None:
    """Lê a composição da unit no FCA, como "1 ON + 4 PN", e devolve o total de ações por unit."""
    if not isinstance(texto, str):
        return None
    n = [int(x) for x in re.findall(r"(\d+)\s*(?:a[çc](?:[õo]es|[ãa]o)\s*)?(?:ON|PN|ordin|prefer|[A-Z]{4}\d)", texto, flags=re.I)]
    return float(sum(n)) if n else None


def precos_atuais() -> tuple[pd.DataFrame, pd.Timestamp]:
    p = pd.read_parquet(DADOS / "precos.parquet")
    ult = p.sort_values("data").groupby("ticker").tail(1).set_index("ticker")
    p["fin"] = p["fechamento"] * p["volume"]
    liquidez = p[p["data"] > p["data"].max() - pd.Timedelta(days=91)].groupby("ticker")["fin"].mean()
    ult["liquidez"] = liquidez
    return ult, p["data"].max()


def salvar_historico(t: pd.DataFrame):
    """Indicadores dos últimos 12 meses em cada trimestre, para comparar a empresa com ela mesma no tempo."""
    h = t.copy()
    q = lambda a, b: (h[a] / h[b].where(h[b] != 0))
    h["divida_liquida"] = h["divida_bruta"] - h["caixa"].fillna(0) - h["aplicacoes"].fillna(0)
    h["margem_bruta"] = q("resultado_bruto_12m", "receita_12m") * 100
    h["margem_ebitda"] = q("ebitda_12m", "receita_12m") * 100
    h["margem_liquida"] = q("lucro_controladora_12m", "receita_12m") * 100
    h["roe"] = (h["lucro_controladora_12m"] / h["pl_medio"].where(h["pl_medio"] > 0)) * 100
    h["divida_liq_ebitda"] = h["divida_liquida"] / h["ebitda_12m"].where(h["ebitda_12m"] > 0)
    h["divida_liq_pl"] = h["divida_liquida"] / h["pl"].where(h["pl"] > 0)
    h["liquidez_corrente"] = q("ativo_circulante", "passivo_circulante")
    h["fcl_12m"] = h["fco_12m"] + h["capex_12m"].fillna(0)
    cols = ["cd_cvm", "fim", "receita_12m", "ebitda_12m", "lucro_controladora_12m", "fco_12m", "fcl_12m",
            "dividendos_pagos_12m", "margem_bruta", "margem_ebitda", "margem_liquida", "roe",
            "divida_liquida", "divida_liq_ebitda", "divida_liq_pl", "liquidez_corrente", "pl_controladora",
            "ativo_total"]
    h[cols].to_parquet(DADOS / "fundamentos_historico.parquet", index=False)


def main():
    d = carregar()
    print(f"{d['cd_cvm'].nunique()} empresas, {len(d)} linhas")

    fl = pd.concat([achar(d, FLUXOS), somas_dfc(d)])
    tri = trimestralizar(fl)
    sal = achar(d, SALDOS).drop(columns="ini").drop_duplicates(["cd_cvm", "fim", "item"], keep="last")
    sal = sal.pivot_table(index=["cd_cvm", "fim"], columns="item", values="valor", aggfunc="first")
    sal = sal.join(divida(d).set_index(["cd_cvm", "fim"]))
    base = tri.join(sal, how="outer").reset_index().sort_values(["cd_cvm", "fim"])
    for c in ["lucro_controladora", "capex", "dividendos_pagos", "da", "divida_bruta", "aplicacoes", "pl_minoritarios"]:
        if c not in base:
            base[c] = np.nan
    # Algumas empresas informam zero na linha "atribuído aos controladores": usa o lucro total
    sem_attr = base["lucro_controladora"].isna() | ((base["lucro_controladora"] == 0) & (base["lucro"] != 0))
    base.loc[sem_attr, "lucro_controladora"] = base.loc[sem_attr, "lucro"]
    base["pl_controladora"] = base["pl"] - base["pl_minoritarios"].fillna(0)
    base["ebitda"] = base["ebit"] - base["da"].fillna(0)  # D&A vem negativo na DVA
    base.to_parquet(DADOS / "fundamentos_trimestral.parquet", index=False)

    # Últimos 12 meses: soma de 4 trimestres consecutivos
    fluxos = ["receita", "resultado_bruto", "ebit", "ebitda", "lair", "lucro", "lucro_controladora",
              "fco", "fci", "fcf", "capex", "dividendos_pagos", "da"]
    base = base.set_index("fim")
    ttm = []
    for cd, g in base.groupby("cd_cvm"):
        g = g[~g.index.duplicated(keep="last")].asfreq("QE-DEC") if len(g) else g
        r = g[fluxos].rolling(4, min_periods=4).sum()
        r.columns = [c + "_12m" for c in fluxos]
        x = pd.concat([g.drop(columns="cd_cvm"), r], axis=1)
        x["cd_cvm"] = cd
        ttm.append(x)
    t = pd.concat(ttm).reset_index().rename(columns={"index": "fim"})
    t = t.sort_values(["cd_cvm", "fim"])
    gb = t.groupby("cd_cvm")
    t["pl_medio"] = (t["pl_controladora"] + gb["pl_controladora"].shift(4)) / 2
    t["receita_12m_ano_ant"] = gb["receita_12m"].shift(4)
    t["lucro_12m_ano_ant"] = gb["lucro_controladora_12m"].shift(4)
    t["receita_12m_3a_ant"] = gb["receita_12m"].shift(12)
    t = t[t["receita_12m"].notna() | t["lucro_controladora_12m"].notna()]
    salvar_historico(t)
    ult = t.sort_values("fim").groupby("cd_cvm").tail(1).set_index("cd_cvm")

    universo = pd.read_csv(DADOS / "universo.csv")
    precos, data_preco = precos_atuais()
    universo = universo.join(precos[["fechamento", "liquidez"]], on="ticker")

    # Quantidade de ações em circulação (capital integralizado menos tesouraria). O arquivo da CVM
    # mistura empresas que informam em unidades e em milhares: a escala é decidida mais abaixo
    cap = pd.concat([pd.read_parquet(p) for p in PASTA.glob("*_capital_*.parquet")])
    cap["cnpj"] = cap["CNPJ_CIA"].str.replace(r"\D", "", regex=True)
    cap = cap.sort_values("DT_REFER").groupby("cnpj").tail(1).set_index("cnpj")
    for c in ["QT_ACAO_ORDIN_CAP_INTEGR", "QT_ACAO_PREF_CAP_INTEGR", "QT_ACAO_ORDIN_TESOURO", "QT_ACAO_PREF_TESOURO"]:
        cap[c] = pd.to_numeric(cap[c], errors="coerce").fillna(0)
    cap["on"] = cap["QT_ACAO_ORDIN_CAP_INTEGR"] - cap["QT_ACAO_ORDIN_TESOURO"]
    cap["pn"] = cap["QT_ACAO_PREF_CAP_INTEGR"] - cap["QT_ACAO_PREF_TESOURO"]

    linhas = []
    for (cd, cnpj), g in universo.groupby(["cd_cvm", "cnpj"]):
        if cd not in ult.index:
            continue
        g = g.sort_values("liquidez", ascending=False)
        principal = g.iloc[0]
        on = g[g["ticker"].str.endswith("3") & g["fechamento"].notna()]
        pn = g[g["ticker"].str.match(r".*[45678]$") & g["fechamento"].notna()]
        p_on = on["fechamento"].iloc[0] if len(on) else np.nan
        p_pn = pn["fechamento"].iloc[0] if len(pn) else np.nan
        p_on, p_pn = (p_on if pd.notna(p_on) else p_pn), (p_pn if pd.notna(p_pn) else p_on)
        c = cap.loc[str(cnpj).zfill(14)] if str(cnpj).zfill(14) in cap.index else None
        mc = (c["on"] * p_on + c["pn"] * p_pn) if c is not None and pd.notna(p_on) else np.nan  # escala ainda indefinida
        units = g[g["ticker"].str.endswith("11") & g["fechamento"].notna()]
        if pd.isna(mc) and c is not None and len(units):
            # Só a unit é negociada: preço por ação = preço da unit ÷ ações por unit
            por_unit = acoes_por_unit(units["composicao_unit"].iloc[0] if "composicao_unit" in units else None)
            if por_unit:
                mc = (c["on"] + c["pn"]) * units["fechamento"].iloc[0] / por_unit
        linhas.append({"cd_cvm": cd, "ticker": principal["ticker"],
                       "tickers": " ".join(g["ticker"]), "nome": principal["nome"], "setor": principal["setor"],
                       "valor_mercado": mc if mc and mc > 0 else np.nan,
                       "acoes_circulacao": (c["on"] + c["pn"]) if c is not None else np.nan})
    f = pd.DataFrame(linhas).set_index("cd_cvm").join(ult, how="inner")
    # Escala da quantidade de ações: a que deixa o P/VP num intervalo plausível (0,05 a 100)
    pvp_unid = f["valor_mercado"] / f["pl_controladora"].where(f["pl_controladora"] > 0)
    plaus = lambda x: x.between(0.05, 100)
    escala = np.where(plaus(pvp_unid * 1000), 1000, np.where(plaus(pvp_unid), 1, np.nan))
    # Patrimônio negativo: quantidades abaixo de 10 milhões costumam estar em milhares
    escala = np.where(np.isnan(escala) & f["valor_mercado"].notna(),
                      np.where(f["acoes_circulacao"] < 1e7, 1000, 1), escala)
    f["valor_mercado"] = f["valor_mercado"] * escala
    f["acoes_circulacao"] = f["acoes_circulacao"] * escala
    f["financeira"] = f["setor"].fillna("").str.contains(FINANCEIRAS, regex=True)

    div = lambda a, b: np.where((b != 0) & pd.notna(b) & pd.notna(a), a / b, np.nan)
    f["caixa_total"] = f["caixa"].fillna(0) + f["aplicacoes"].fillna(0)
    f["divida_liquida"] = f["divida_bruta"] - f["caixa_total"]
    f["margem_bruta"] = div(f["resultado_bruto_12m"], f["receita_12m"]) * 100
    f["margem_ebit"] = div(f["ebit_12m"], f["receita_12m"]) * 100
    f["margem_ebitda"] = div(f["ebitda_12m"], f["receita_12m"]) * 100
    f["margem_liquida"] = div(f["lucro_controladora_12m"], f["receita_12m"]) * 100
    f["roe"] = div(f["lucro_controladora_12m"], f["pl_medio"]) * 100
    f.loc[f["pl_medio"] <= 0, "roe"] = np.nan
    f["roa"] = div(f["lucro_12m"], f["ativo_total"]) * 100
    capital_investido = f["pl"] + f["divida_liquida"]
    f["roic"] = div(f["ebit_12m"] * (1 - IR), capital_investido.where(capital_investido > 0)) * 100
    f["divida_liq_ebitda"] = div(f["divida_liquida"], f["ebitda_12m"].where(f["ebitda_12m"] > 0))
    f["divida_liq_pl"] = div(f["divida_liquida"], f["pl"].where(f["pl"] > 0))
    f["liquidez_corrente"] = div(f["ativo_circulante"], f["passivo_circulante"])
    f["cresc_receita_12m"] = (div(f["receita_12m"], f["receita_12m_ano_ant"].where(f["receita_12m_ano_ant"] > 0)) - 1) * 100
    f["cresc_lucro_12m"] = (div(f["lucro_controladora_12m"], f["lucro_12m_ano_ant"].where(f["lucro_12m_ano_ant"] > 0)) - 1) * 100
    with np.errstate(invalid="ignore"):
        f["cagr_receita_3a"] = (np.power(div(f["receita_12m"], f["receita_12m_3a_ant"].where(f["receita_12m_3a_ant"] > 0)), 1 / 3) - 1) * 100
    f["fcl_12m"] = f["fco_12m"] + f["capex_12m"].fillna(0)
    f["fco_sobre_lucro"] = div(f["fco_12m"], f["lucro_controladora_12m"].where(f["lucro_controladora_12m"] > 0))
    f["payout"] = div(-f["dividendos_pagos_12m"].fillna(0), f["lucro_controladora_12m"].where(f["lucro_controladora_12m"] > 0)) * 100
    mc = f["valor_mercado"]
    ev = mc + f["divida_liquida"]
    f["p_l"] = div(mc, f["lucro_controladora_12m"].where(f["lucro_controladora_12m"] > 0))
    f["p_vp"] = div(mc, f["pl_controladora"].where(f["pl_controladora"] > 0))
    f["ev_ebitda"] = div(ev, f["ebitda_12m"].where(f["ebitda_12m"] > 0))
    f["ev_ebit"] = div(ev, f["ebit_12m"].where(f["ebit_12m"] > 0))
    f["dividend_yield"] = div(-f["dividendos_pagos_12m"].fillna(0), mc) * 100
    f["fcl_yield"] = div(f["fcl_12m"], mc) * 100
    # Para bancos e seguradoras, dívida, margens e EBITDA não se aplicam
    nao_aplica = ["margem_bruta", "margem_ebit", "margem_ebitda", "margem_liquida", "roic", "divida_liquida",
                  "divida_liq_ebitda", "divida_liq_pl", "liquidez_corrente", "ev_ebitda", "ev_ebit", "fcl_12m",
                  "fcl_yield", "fco_sobre_lucro", "ebitda_12m", "divida_bruta"]
    f.loc[f["financeira"], nao_aplica] = np.nan
    f["data_balanco"] = f["fim"].dt.date
    f["data_preco"] = data_preco.date()

    colunas = ["ticker", "tickers", "nome", "setor", "financeira", "data_balanco", "data_preco",
               "valor_mercado", "receita_12m", "ebitda_12m", "ebit_12m", "lucro_controladora_12m", "pl_controladora",
               "divida_bruta", "caixa_total", "divida_liquida", "fco_12m", "capex_12m", "fcl_12m", "dividendos_pagos_12m",
               "margem_bruta", "margem_ebitda", "margem_ebit", "margem_liquida", "roe", "roic", "roa",
               "divida_liq_ebitda", "divida_liq_pl", "liquidez_corrente",
               "cresc_receita_12m", "cresc_lucro_12m", "cagr_receita_3a", "fco_sobre_lucro", "payout",
               "p_l", "p_vp", "ev_ebitda", "ev_ebit", "dividend_yield", "fcl_yield"]
    f = f.reset_index()[["cd_cvm"] + colunas].sort_values("ticker")
    num = f.select_dtypes("number").columns
    f[num] = f[num].round(4) + 0.0  # tira o "-0"
    f.to_csv(DADOS / "fundamentos.csv", index=False)
    print(f"Indicadores de {len(f)} empresas; último balanço mais comum: {f['data_balanco'].mode().iat[0]}")


if __name__ == "__main__":
    main()
