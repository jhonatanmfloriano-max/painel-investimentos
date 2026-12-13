"""Fase 3: notícias por empresa.

Fontes:
  - CVM (IPE): fatos relevantes, comunicados ao mercado e avisos aos acionistas,
    que é onde as empresas informam troca de executivos, aquisições, dividendos etc.
  - Google Notícias (RSS): manchetes gerais citando a empresa.

Saída: data/noticias.csv com data, ticker, cd_cvm, fonte, categoria, tema, titulo e link.
Mantém 12 meses de documentos da CVM e 90 dias de manchetes do Google Notícias.
Os temas são marcados por palavras-chave (sem custo); uma classificação por IA pode
substituir essa etapa depois.
"""
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

import pandas as pd

from comum import CVM, DADOS, baixar, csv_do_zip

ARQUIVO = DADOS / "noticias.csv"
CATEGORIAS_CVM = ("Fato Relevante", "Comunicado ao Mercado", "Aviso aos Acionistas")
DIAS_CVM, DIAS_GOOGLE = 365, 90

TEMAS = [
    ("Executivos e conselho", r"\b(ceo|cfo|diretor|diretora|presidente|renúncia|renuncia|conselh|eleição|eleito|nomea|sucess|executiv|destitu)"),
    ("Resultados", r"resultado|lucro|prejuízo|prejuizo|balanço|trimestre|\b[1-4]t\d{2}\b|guidance|projeç|receita|ebitda"),
    ("Dividendos e recompra", r"dividend|\bjcp\b|juros sobre (?:o )?capital|provento|recompra|bonifica"),
    ("Fusões e aquisições", r"aquisi|fusão|fusao|incorpora|venda de (?:ativo|particip)|compra de|desinvest|joint venture|oferta pública de aquisição|\bopa\b"),
    ("Dívida e capital", r"debênture|debenture|emissão|emissao|follow-on|oferta|rating|captaç|captac|empréstimo|recuperação judicial|recuperacao judicial|reestrutura"),
    ("Jurídico e regulatório", r"processo|ação judicial|acordo|multa|cade|\bcvm\b|investigaç|tcu|anp|aneel|anatel|licença|licenca|sanção"),
    ("Operação", r"produção|producao|operaç|operac|vendas|contrato|investimento|expansão|expansao|fábrica|fabrica|greve|acidente|paralisa"),
]


def tema(texto: str) -> str:
    t = (texto or "").lower()
    achados = [nome for nome, rx in TEMAS if re.search(rx, t)]
    return "; ".join(achados) if achados else "Outros"


def cvm_ipe(universo: pd.DataFrame) -> pd.DataFrame:
    partes = []
    hoje = date.today()
    for ano in sorted({hoje.year, (hoje - timedelta(days=DIAS_CVM)).year}):
        try:
            ipe = csv_do_zip(baixar(f"{CVM}/DOC/IPE/DADOS/ipe_cia_aberta_{ano}.zip", timeout=300), "ipe_cia_aberta")
        except Exception as e:
            print(f"IPE {ano} indisponível: {e}")
            continue
        print(f"IPE {ano}: colunas {list(ipe.columns)}")
        partes.append(ipe)
    if not partes:
        return pd.DataFrame()
    ipe = pd.concat(partes)
    ipe = ipe[ipe["Categoria"].isin(CATEGORIAS_CVM)]
    ipe["data"] = pd.to_datetime(ipe["Data_Entrega"], errors="coerce")
    ipe = ipe[ipe["data"] >= pd.Timestamp(hoje - timedelta(days=DIAS_CVM))]
    ipe["cd_cvm"] = pd.to_numeric(ipe["Codigo_CVM"], errors="coerce")
    principal = universo.drop_duplicates("cd_cvm").set_index("cd_cvm")["ticker"]
    ipe = ipe[ipe["cd_cvm"].isin(principal.index)]
    assunto = ipe["Assunto"].fillna("").str.strip()
    titulo = assunto.where(assunto != "", ipe["Tipo"].fillna(ipe["Categoria"]))
    return pd.DataFrame({
        "data": ipe["data"].dt.strftime("%Y-%m-%d"),
        "ticker": ipe["cd_cvm"].map(principal),
        "cd_cvm": ipe["cd_cvm"].astype(int),
        "fonte": "CVM",
        "categoria": ipe["Categoria"],
        "titulo": titulo.str.slice(0, 300),
        "link": ipe["Link_Download"],
    })


def nome_busca(nome: str) -> str:
    """Nome comercial sem sufixos societários, para a busca."""
    n = re.sub(r"\b(S\.?/?A\.?|S/A|CIA\.?|COMPANHIA|PARTICIPA[ÇC][ÕO]ES|HOLDING|EM RECUPERA[ÇC][ÃA]O JUDICIAL)\b", " ", str(nome), flags=re.I)
    n = re.sub(r"[-–].*$", "", n)
    return re.sub(r"\s+", " ", n).strip().title()


def google(universo: pd.DataFrame) -> pd.DataFrame:
    linhas = []
    limite = datetime.now().astimezone() - timedelta(days=DIAS_GOOGLE)
    empresas = universo.drop_duplicates("cd_cvm")
    for _, e in empresas.iterrows():
        consulta = f'"{nome_busca(e["nome"])}" OR {e["ticker"]} when:30d'
        url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(consulta)
               + "&hl=pt-BR&gl=BR&ceid=BR:pt-419")
        try:
            raiz = ET.fromstring(baixar(url, tentativas=2, timeout=30))
        except Exception as ex:
            print(f"  Google Notícias falhou para {e['ticker']}: {ex}")
            continue
        for item in list(raiz.iter("item"))[:15]:
            try:
                quando = parsedate_to_datetime(item.findtext("pubDate"))
            except Exception:
                continue
            if quando < limite:
                continue
            fonte = item.findtext("source") or "Google Notícias"
            titulo = (item.findtext("title") or "").rsplit(" - ", 1)[0]
            linhas.append({"data": quando.strftime("%Y-%m-%d"), "ticker": e["ticker"], "cd_cvm": int(e["cd_cvm"]),
                           "fonte": fonte, "categoria": "Notícia", "titulo": titulo[:300], "link": item.findtext("link")})
        time.sleep(1)
    return pd.DataFrame(linhas)


def main():
    universo = pd.read_csv(DADOS / "universo.csv")
    met = pd.read_csv(DADOS / "metricas.csv")
    liquidas = set(met[(met["janela"] == "5a") & met["liquida"]]["ticker"])
    # Ticker principal de cada empresa: o mais líquido
    precos = pd.read_parquet(DADOS / "precos.parquet")
    vol = (precos["fechamento"] * precos["volume"]).groupby(precos["ticker"]).mean()
    universo["vol"] = universo["ticker"].map(vol).fillna(0)
    universo = universo.sort_values("vol", ascending=False)

    cvm = cvm_ipe(universo)
    print(f"CVM: {len(cvm)} documentos")
    # Manchetes só das empresas líquidas, para não sobrecarregar o Google Notícias
    emp_liq = universo[universo["ticker"].isin(liquidas)].drop_duplicates("cd_cvm")
    goo = google(emp_liq)
    print(f"Google Notícias: {len(goo)} manchetes de {goo['ticker'].nunique() if len(goo) else 0} empresas")

    novo = pd.concat([cvm, goo], ignore_index=True)
    if ARQUIVO.exists():
        antigo = pd.read_csv(ARQUIVO)
        novo = pd.concat([novo, antigo[antigo["fonte"] != "CVM"]], ignore_index=True)
    novo = novo.drop_duplicates(["ticker", "titulo"], keep="first")
    corte = (date.today() - timedelta(days=DIAS_GOOGLE)).isoformat()
    novo = novo[(novo["fonte"] == "CVM") | (novo["data"] >= corte)]
    novo["tema"] = novo["titulo"].map(tema)
    novo = novo.sort_values(["data", "ticker"], ascending=[False, True])
    novo[["data", "ticker", "cd_cvm", "fonte", "categoria", "tema", "titulo", "link"]].to_csv(ARQUIVO, index=False)
    print(f"{len(novo)} itens salvos em data/noticias.csv")


if __name__ == "__main__":
    main()
