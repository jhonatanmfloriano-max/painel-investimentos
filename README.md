# Painel de investimentos

Painel pessoal de análise de ações da B3 com três pilares:

1. **Histórico de preços** (5 anos, diário): retorno, risco e estatísticas do MBA (log-retorno, desvio-padrão, assimetria, curtose, VaR, ECCD, DPPI, beta e R² contra o Ibovespa, Sharpe contra o CDI).
2. **Fundamentos** (ITR trimestral e DFP anual da CVM): rentabilidade, endividamento, crescimento, caixa e valuation.
3. **Notícias**: fatos relevantes da CVM e notícias gerais.

Depois: registro da carteira e comparação com CDI e Ibovespa.

## Como os dados se atualizam

Um robô (GitHub Actions, arquivo `.github/workflows/atualizar.yml`) roda de segunda a sexta às 18h30 de Brasília e grava os resultados na pasta `data/`. Outro robô (`.github/workflows/cvm.yml`) baixa os balanços da CVM no dia 1 de cada mês. Para rodar na hora: aba **Actions** > **Atualização diária** (ou **Balanços CVM**) > **Run workflow**.

| Arquivo | Conteúdo | Fonte |
|---|---|---|
| `data/universo.csv` | todas as ações negociadas, com código CVM, CNPJ e setor | CVM: cadastro e FCA |
| `data/precos.parquet` | preços diários de 5 anos, mais o Ibovespa (ticker `IBOV`) | Yahoo Finance |
| `data/cdi.csv` | CDI diário e índice acumulado | Banco Central, SGS série 12 |
| `data/metricas.csv` | métricas do MBA por ação, janelas de 5 anos e 1 ano | calculado |
| `data/correlacao.csv` | correlação dos retornos entre as ações líquidas | calculado |
| `data/cvm/` | ITR e DFP de 2019 em diante (contas até o 4º nível) e quantidade de ações | CVM, robô mensal |
| `data/fundamentos_trimestral.parquet` | contas padronizadas por empresa e trimestre | calculado |
| `data/fundamentos.csv` | indicadores do último balanço: rentabilidade, dívida, crescimento, caixa e valuation | calculado |

## Estrutura

- `scripts/universo.py`: monta a lista de ações
- `scripts/precos.py`: baixa os preços
- `scripts/cdi.py`: baixa o CDI
- `scripts/cvm_baixar.py`: baixa ITR e DFP (robô mensal, `.github/workflows/cvm.yml`)
- `scripts/fundamentos.py`: indicadores fundamentalistas (regras no topo do arquivo)
- `scripts/metricas.py`: calcula as métricas do MBA (ver convenções no topo do arquivo)
- `scripts/comum.py`: funções compartilhadas

## Fases do projeto

- [x] Fase 0: repositório, robô diário, lista de ações, preços e CDI
- [x] Fase 1: métricas quantitativas do MBA (dados); telas no painel a fazer
- [x] Fase 2: fundamentos CVM (dados); tela a fazer
- [ ] Fase 3: notícias
- [ ] Fase 4: ranking que junta os três pilares
- [ ] Fase 5: carteira contra o CDI
- [ ] Fase 6: produto para terceiros

## Painel e rotina semanal (atualizado em 13/12/2026)

- `scripts/painel_export.py` gera em `data/painel/` os arquivos que o painel lê (inclui `historico.csv`, com os indicadores dos últimos 12 meses em cada trimestre, `cdi.csv` desde 2000, `precos_ult.csv` e `variacoes.csv`, com a variação de cada ação no dia, em 5 e em 21 pregões, para as maiores altas e quedas do Comparativo geral).
- Todo sábado às 7h43 (Brasília) uma tarefa agendada do Claude escreve os resumos das notícias por IA (`data/resumos.csv`) e copia os arquivos de `data/painel/` para o painel.
- A carteira pessoal (Fase 5) fica guardada no próprio painel, visível só para o dono; nada dela vai para este repositório.
