"""Funções compartilhadas pelos scripts do painel."""
import io
import time
import zipfile
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "data"
DADOS.mkdir(exist_ok=True)

CVM = "https://dados.cvm.gov.br/dados/CIA_ABERTA"
HEADERS = {"User-Agent": "painel-investimentos/1.0"}


def baixar(url: str, tentativas: int = 4, timeout: int = 120) -> bytes:
    """Baixa uma URL com novas tentativas em caso de falha temporária."""
    for i in range(tentativas):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout)
            r.raise_for_status()
            return r.content
        except requests.RequestException as e:
            if i == tentativas - 1:
                raise
            espera = 5 * (i + 1)
            print(f"  falha em {url} ({e}); nova tentativa em {espera}s")
            time.sleep(espera)


def csv_cvm(conteudo: bytes) -> pd.DataFrame:
    """Lê um CSV da CVM (separador ';', codificação latin-1)."""
    return pd.read_csv(io.BytesIO(conteudo), sep=";", encoding="latin-1", dtype=str)


def csv_do_zip(conteudo: bytes, contem: str) -> pd.DataFrame:
    """Abre o CSV de um ZIP da CVM cujo nome contém o texto indicado."""
    with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
        nomes = [n for n in z.namelist() if contem in n]
        if not nomes:
            raise FileNotFoundError(f"'{contem}' não encontrado em {z.namelist()}")
        return csv_cvm(z.read(nomes[0]))
