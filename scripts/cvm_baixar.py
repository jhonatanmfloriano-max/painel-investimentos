"""Fase 2: baixa os demonstrativos ITR (trimestral) e DFP (anual) da CVM.

Guarda só o necessário em data/cvm/<tipo>_<ano>.parquet: versão mais recente de cada
documento, exercício atual (ÚLTIMO), contas até o 4º nível (ex.: 3.11.01) das
demonstrações BPA, BPP, DRE, DFC (método indireto e direto) e DVA, consolidadas e
individuais, mais a composição do capital (quantidade de ações).

Anos antigos não mudam: só o ano atual e o anterior são baixados de novo.
Use --tudo para baixar todos os anos.
"""
import sys
from datetime import date

import pandas as pd

from comum import CVM, DADOS, baixar, csv_do_zip

PASTA = DADOS / "cvm"
PASTA.mkdir(exist_ok=True)
PRIMEIRO_ANO = 2019  # 5 anos de histórico + 1 ano para cálculo de 12 meses e crescimento
DEMONS = ["BPA", "BPP", "DRE", "DFC_MI", "DFC_MD", "DVA"]
COLS = ["CNPJ_CIA", "CD_CVM", "DT_REFER", "VERSAO", "DT_INI_EXERC", "DT_FIM_EXERC",
        "ESCALA_MOEDA", "CD_CONTA", "DS_CONTA", "VL_CONTA"]


def processar(tipo: str, ano: int):
    url = f"{CVM}/DOC/{tipo.upper()}/DADOS/{tipo}_cia_aberta_{ano}.zip"
    print(f"Baixando {url}")
    try:
        zipado = baixar(url, timeout=300)
    except Exception as e:
        print(f"  indisponível: {e}")
        return
    partes = []
    for dem in DEMONS:
        for ambito in ("con", "ind"):
            try:
                df = csv_do_zip(zipado, f"{tipo}_cia_aberta_{dem}_{ambito}_{ano}")
            except FileNotFoundError:
                continue
            df = df[df["ORDEM_EXERC"].str.upper().str.startswith("ÚLTIMO") | df["ORDEM_EXERC"].str.upper().str.startswith("ULTIMO")]
            df = df[df["CD_CONTA"].str.count(r"\.") <= 3]
            df = df[[c for c in COLS if c in df.columns]].copy()
            df["DEMON"] = dem
            df["AMBITO"] = ambito
            partes.append(df)
    base = pd.concat(partes, ignore_index=True)
    base["VERSAO"] = pd.to_numeric(base["VERSAO"])
    ultima = base.groupby(["CD_CVM", "DT_REFER"])["VERSAO"].transform("max")
    base = base[base["VERSAO"] == ultima]
    base["VL_CONTA"] = pd.to_numeric(base["VL_CONTA"], errors="coerce")
    base.to_parquet(PASTA / f"{tipo}_{ano}.parquet", index=False)
    print(f"  {len(base)} linhas, {base['CD_CVM'].nunique()} empresas")

    try:
        cap = csv_do_zip(zipado, f"{tipo}_cia_aberta_composicao_capital_{ano}")
        cap["VERSAO"] = pd.to_numeric(cap["VERSAO"])
        cap = cap[cap["VERSAO"] == cap.groupby(["CNPJ_CIA", "DT_REFER"])["VERSAO"].transform("max")]
        cap.to_parquet(PASTA / f"{tipo}_capital_{ano}.parquet", index=False)
    except FileNotFoundError:
        print("  sem composição do capital")


def main():
    hoje = date.today().year
    tudo = "--tudo" in sys.argv
    for ano in range(PRIMEIRO_ANO, hoje + 1):
        for tipo in ("itr", "dfp"):
            existe = (PASTA / f"{tipo}_{ano}.parquet").exists()
            if tudo or not existe or ano >= hoje - 1:
                processar(tipo, ano)


if __name__ == "__main__":
    main()
