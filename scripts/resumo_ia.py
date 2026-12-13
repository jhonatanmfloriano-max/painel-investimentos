"""Resumo das notícias por IA (gratuito, via GitHub Models).

Para cada empresa líquida com notícias nos últimos 30 dias, junta os títulos dos
documentos da CVM e das manchetes e pede a um modelo de linguagem um resumo curto
em português, com o tom geral (positivo, neutro ou negativo).

Usa o GitHub Models, que é gratuito dentro do limite diário e funciona com a
permissão do próprio robô (GITHUB_TOKEN), sem chave paga. Várias empresas vão num
mesmo pedido para caber no limite. Se o serviço falhar, mantém os resumos antigos.

Saída: data/resumos.csv com ticker, data, tom, resumo e qtd_noticias.
"""
import json
import os
import sys
import time
from datetime import date, timedelta

import pandas as pd
import requests

from comum import DADOS

ARQUIVO = DADOS / "resumos.csv"
URL = "https://models.github.ai/inference/chat/completions"
MODELOS = ["openai/gpt-4.1-mini", "openai/gpt-4o-mini"]
DIAS = 30
MAX_TITULOS = 20
POR_PEDIDO = 6
PAUSA = 6  # segundos entre pedidos (limite por minuto do plano gratuito)

INSTRUCOES = (
    "Você é um analista de ações brasileiro. Para cada empresa abaixo há uma lista "
    "de títulos de notícias e comunicados à CVM dos últimos 30 dias, com data. "
    "Escreva para cada empresa um resumo em português de 2 a 3 frases, objetivo, "
    "destacando o que importa para o investidor (resultados, dividendos, troca de "
    "executivos, aquisições, dívida, processos). Ignore títulos genéricos como "
    "cotação ou fórum. Não invente fatos que não estejam nos títulos. Classifique o "
    "tom como positivo, neutro ou negativo. Responda só com JSON no formato "
    '{"TICKER": {"tom": "...", "resumo": "..."}, ...}.'
)


def pedir(texto: str, token: str) -> dict:
    erro = None
    for modelo in MODELOS:
        for tentativa in range(3):
            try:
                r = requests.post(
                    URL,
                    headers={"Authorization": f"Bearer {token}",
                             "Accept": "application/vnd.github+json",
                             "X-GitHub-Api-Version": "2022-11-28",
                             "Content-Type": "application/json"},
                    allow_redirects=False,
                    json={"model": modelo, "temperature": 0.2,
                          "response_format": {"type": "json_object"},
                          "messages": [{"role": "system", "content": INSTRUCOES},
                                       {"role": "user", "content": texto}]},
                    timeout=90,
                )
                if r.status_code == 429:
                    espera = int(r.headers.get("retry-after", "60") or 60)
                    if espera > 300:
                        raise RuntimeError(f"limite diário atingido ({modelo})")
                    time.sleep(espera)
                    continue
                if r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
                try:
                    conteudo = r.json()["choices"][0]["message"]["content"] or ""
                except Exception:
                    raise RuntimeError(f"HTTP {r.status_code} {r.headers.get('content-type')} "
                                       f"location={r.headers.get('location')} hist={[h.status_code for h in r.history]}: {r.text[:300]!r}")
                if "{" not in conteudo:
                    raise RuntimeError(f"resposta sem JSON: {conteudo[:300]!r}")
                inicio, fim = conteudo.find("{"), conteudo.rfind("}")
                return json.loads(conteudo[inicio:fim + 1])
            except Exception as e:  # tenta de novo e depois o próximo modelo
                erro = e
                print(f"  {modelo}, tentativa {tentativa + 1}: {e}"[:400])
                time.sleep(5)
    raise RuntimeError(f"falha no GitHub Models: {erro}")


def main():
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("Sem GITHUB_TOKEN: resumo por IA não executado.")
        return
    noticias = pd.read_csv(DADOS / "noticias.csv", parse_dates=["data"])
    metr = pd.read_csv(DADOS / "metricas.csv")
    liquidas = set(metr.loc[(metr["janela"] == "1a") & metr["liquida"], "ticker"])
    nomes = metr.drop_duplicates("ticker").set_index("ticker")["nome"].to_dict()

    corte = pd.Timestamp(date.today() - timedelta(days=DIAS))
    rec = noticias[(noticias["data"] >= corte) & noticias["ticker"].isin(liquidas)]
    rec = rec.drop_duplicates(["ticker", "titulo"]).sort_values("data", ascending=False)

    blocos = []
    for tk, g in rec.groupby("ticker"):
        g = g.head(MAX_TITULOS)
        linhas = [f"- {d:%d/%m} [{c}] {t}" for d, c, t in
                  zip(g["data"], g["categoria"], g["titulo"])]
        blocos.append((tk, len(g), f"## {tk} ({nomes.get(tk, '')})\n" + "\n".join(linhas)))
    print(f"{len(blocos)} empresas com notícias nos últimos {DIAS} dias")

    saida, hoje = [], date.today().isoformat()
    for i in range(0, len(blocos), POR_PEDIDO):
        lote = blocos[i:i + POR_PEDIDO]
        try:
            resp = pedir("\n\n".join(b[2] for b in lote), token)
        except RuntimeError as e:
            print(f"Interrompido: {e}")
            break
        for tk, n, _ in lote:
            item = resp.get(tk) or {}
            if item.get("resumo"):
                tom = str(item.get("tom", "neutro")).lower().strip()
                tom = tom if tom in ("positivo", "neutro", "negativo") else "neutro"
                saida.append({"ticker": tk, "data": hoje, "tom": tom,
                              "resumo": item["resumo"].strip(), "qtd_noticias": n})
        print(f"  lote {i // POR_PEDIDO + 1}: {len(saida)} resumos até agora")
        time.sleep(PAUSA)

    novos = pd.DataFrame(saida, columns=["ticker", "data", "tom", "resumo", "qtd_noticias"])
    if ARQUIVO.exists():  # mantém resumos antigos de quem não foi atualizado agora
        antigos = pd.read_csv(ARQUIVO)
        antigos = antigos[~antigos["ticker"].isin(novos["ticker"])]
        novos = pd.concat([novos, antigos], ignore_index=True)
    if novos.empty:
        print("Nenhum resumo gerado.")
        sys.exit(1)
    novos.sort_values("ticker").to_csv(ARQUIVO, index=False)
    print(f"Salvo {ARQUIVO} com {len(novos)} empresas")


if __name__ == "__main__":
    main()
