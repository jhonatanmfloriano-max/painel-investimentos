"""Monta a lista de todas as ações negociadas na B3 a partir dos dados abertos da CVM.

Saída: data/universo.csv com ticker, código CVM, CNPJ, nome e setor.
Fontes:
  - Cadastro de companhias abertas (situação e setor)
  - FCA, tabela de valores mobiliários (códigos de negociação na bolsa)
"""
from datetime import date

import pandas as pd

from comum import CVM, DADOS, baixar, csv_cvm, csv_do_zip

TIPOS_ACAO = ("Ações Ordinárias", "Ações Preferenciais", "Units")


def carregar_fca() -> pd.DataFrame:
    """FCA do ano corrente, ou do anterior se o do ano ainda não saiu."""
    for ano in (date.today().year, date.today().year - 1):
        try:
            zipado = baixar(f"{CVM}/DOC/FCA/DADOS/fca_cia_aberta_{ano}.zip")
            return csv_do_zip(zipado, "valor_mobiliario")
        except Exception as e:
            print(f"FCA {ano} indisponível: {e}")
    raise RuntimeError("Nenhum FCA disponível")


def main():
    cad = csv_cvm(baixar(f"{CVM}/CAD/DADOS/cad_cia_aberta.csv"))
    cad = cad[cad["SIT"].str.upper().eq("ATIVO")]
    cad["CNPJ"] = cad["CNPJ_CIA"].str.replace(r"\D", "", regex=True)
    cad = cad.drop_duplicates("CNPJ")

    vm = carregar_fca()
    print("Colunas do FCA:", list(vm.columns))
    vm["CNPJ"] = vm["CNPJ_Companhia"].str.replace(r"\D", "", regex=True)
    vm = vm[vm["Codigo_Negociacao"].notna() & (vm["Codigo_Negociacao"].str.strip() != "")]
    vm = vm[vm["Mercado"].fillna("").str.contains("Bolsa", case=False)]
    vm = vm[vm["Valor_Mobiliario"].fillna("").str.startswith(TIPOS_ACAO)]
    if "Data_Fim_Negociacao" in vm.columns:
        vm = vm[vm["Data_Fim_Negociacao"].isna() | (vm["Data_Fim_Negociacao"].str.strip() == "")]
    # Cada empresa pode ter várias versões do FCA: fica a mais recente
    vm["Versao"] = pd.to_numeric(vm["Versao"], errors="coerce")
    ultima = vm.groupby("CNPJ")["Versao"].transform("max")
    vm = vm[vm["Versao"] == ultima]

    uni = vm.merge(cad, on="CNPJ", how="inner")
    uni = pd.DataFrame({
        "ticker": uni["Codigo_Negociacao"].str.strip().str.upper(),
        "tipo": uni["Valor_Mobiliario"],
        "segmento_b3": uni.get("Segmento"),
        "cd_cvm": uni["CD_CVM"].astype(int),
        "cnpj": uni["CNPJ"],
        "nome": uni["DENOM_COMERC"].fillna(uni["DENOM_SOCIAL"]),
        "setor": uni["SETOR_ATIV"],
        "composicao_unit": uni.get("Composicao_BDR_Unit"),
    })
    uni = uni[uni["ticker"].str.fullmatch(r"[A-Z][A-Z0-9]{3}\d{1,2}")]
    uni = uni.drop_duplicates("ticker").sort_values("ticker")
    uni.to_csv(DADOS / "universo.csv", index=False)
    print(f"{len(uni)} tickers de {uni['cnpj'].nunique()} empresas salvos em data/universo.csv")


if __name__ == "__main__":
    main()
