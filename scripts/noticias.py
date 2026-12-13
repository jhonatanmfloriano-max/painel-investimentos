"""Fase 3: notícias por empresa.

Fontes:
  - CVM (IPE): fatos relevantes, comunicados ao mercado e avisos aos acionistas,
    que é onde as empresas informam troca de executivos, aquisições, dividendos etc.
  - Google Notícias ou Bing Notícias (RSS): manchetes gerais citando a empresa.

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
    n = re.sub(r"[^\w\s&]", " ", n)
    return re.sub(r"\s+", " ", n).strip().title()


MERCADO = re.compile(r"\b(a[çc][õo]es|a[çc][ãa]o|bolsa|ibovespa|b3|lucr\w*|preju[íi]zo|dividend\w*|jcp|resultado\w*|trimestr\w*|"
                     r"receita|ebitda|ceo|presidente|conselho|diretor\w*|mercado|investidor\w*|recompra|aquisi\w*|fus[ãa]o|rating|"
                     r"d[íi]vida|deb[êe]nture\w*|bilh\w*|milh\w*|sobe|sobem|subiu|cai|caem|caiu|alta|queda|dispara\w*|despenca\w*|"
                     r"pre[çc]o-alvo|recomenda\w*|valor de mercado|balan[çc]o|guidance)\b", re.I)


def relevante(titulo: str, ticker: str, nome: str) -> bool:
    """A manchete cita o ticker, ou cita a empresa (com maiúscula) num contexto de mercado."""
    if re.search(rf"\b{re.escape(ticker[:4])}\d{{1,2}}\b", titulo, re.I):
        return True
    return bool(re.search(rf"\b{re.escape(nome)}\b", titulo)) and bool(MERCADO.search(titulo))


FONTES_RSS = {
    "Google Notícias": lambda q: "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:30d") + "&hl=pt-BR&gl=BR&ceid=BR:pt-419",
    "Bing Notícias": lambda q: "https://www.bing.com/news/search?q=" + urllib.parse.quote(q) + "&format=rss&setlang=pt-br&cc=br",
}


def manchetes(universo: pd.DataFrame) -> pd.DataFrame:
    """Manchetes por empresa. Usa a primeira fonte que responder; uma fonte que falha
    5 vezes seguidas é deixada de lado nesta execução (o Google às vezes bloqueia servidores)."""
    linhas = []
    limite = datetime.now().astimezone() - timedelta(days=DIAS_GOOGLE)
    falhas = {f: 0 for f in FONTES_RSS}
    for _, e in universo.drop_duplicates("cd_cvm").iterrows():
        nome = nome_busca(e["nome"])
        consulta = f'{e["ticker"]} OR "{nome} ações" OR "{nome} lucro" OR "{nome} bolsa"'
        raiz = None
        for fonte, url in FONTES_RSS.items():
            if falhas[fonte] >= 5:
                continue
            try:
                raiz = ET.fromstring(baixar(url(consulta), tentativas=1, timeout=20))
                falhas[fonte] = 0
                break
            except Exception as ex:
                falhas[fonte] += 1
                print(f"  {fonte} falhou para {e['ticker']}: {str(ex)[:80]}")
        if raiz is None:
            if all(v >= 5 for v in falhas.values()):
                print("Nenhuma fonte de manchetes respondeu; seguindo só com a CVM.")
                break
            continue
        for item in list(raiz.iter("item"))[:15]:
            try:
                quando = parsedate_to_datetime(item.findtext("pubDate"))
                if quando.tzinfo is None:
                    quando = quando.astimezone()
            except Exception:
                continue
            if quando < limite:
                continue
            origem = item.findtext("source") or fonte
            titulo = (item.findtext("title") or "").rsplit(" - ", 1)[0]
            if not relevante(titulo, e["ticker"], nome):
                continue
            linhas.append({"data": quando.strftime("%Y-%m-%d"), "ticker": e["ticker"], "cd_cvm": int(e["cd_cvm"]),
                           "fonte": origem, "categoria": "Notícia", "titulo": titulo[:300], "link": item.findtext("link")})
        time.sleep(1.5)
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
    goo = manchetes(emp_liq)
    print(f"Manchetes: {len(goo)} manchetes de {goo['ticker'].nunique() if len(goo) else 0} empresas")

    novo = pd.concat([cvm, goo], ignore_index=True)
    if ARQUIVO.exists():
        antigo = pd.read_csv(ARQUIVO)
        antigo = antigo[antigo["fonte"] != "CVM"]
        nomes = universo.drop_duplicates("ticker").set_index("ticker")["nome"].map(nome_busca)
        ok = [relevante(str(t), k, nomes.get(k, k)) for t, k in zip(antigo["titulo"], antigo["ticker"])]
        novo = pd.concat([novo, antigo[ok]], ignore_index=True)
    novo = novo.drop_duplicates(["ticker", "titulo"], keep="first")
    corte = (date.today() - timedelta(days=DIAS_GOOGLE)).isoformat()
    novo = novo[(novo["fonte"] == "CVM") | (novo["data"] >= corte)]
    novo["tema"] = novo["titulo"].map(tema)
    novo = novo.sort_values(["data", "ticker"], ascending=[False, True])
    novo[["data", "ticker", "cd_cvm", "fonte", "categoria", "tema", "titulo", "link"]].to_csv(ARQUIVO, index=False)
    print(f"{len(novo)} itens salvos em data/noticias.csv")


if __name__ == "__main__":
    main()
