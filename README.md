# Monitor Full ML

Pipeline de dados **ELT** que monitora o estoque **Full (fulfillment)** e as vendas de uma loja no **Mercado Livre**. Ele guarda um histórico diário que a própria plataforma não mantém e transforma esses dados em um alerta diário no Telegram e em um dashboard.

> **Estudo de caso.** O projeto foi construído para uma loja real, mas a autorização da conta da loja ficou fora do meu alcance: a verificação de identidade do Mercado Livre depende do titular da conta. Por isso, ele foi encerrado neste ponto. A autenticação roda na **API real** (OAuth com renovação automática, executando todo dia), e os indicadores são demonstrados com uma **loja sintética** de 90 dias, gerada para exercitar todos os casos. Veja [o que foi validado e o que não foi](#o-que-foi-validado-e-o-que-não-foi).

![Visão geral do dashboard](docs/img/visao-geral.png)

## O problema

No Mercado Envios Full, o estoque fica nos armazéns do Mercado Livre. O painel do vendedor mostra a situação **de agora**, mas não guarda o histórico. Na prática, isso dificulta responder perguntas como:

- Quais produtos vão acabar nos próximos dias?
- Quantos dias cada item ficou zerado, e quanto deixou de vender por isso?
- Quais produtos estão parados no armazém, ocupando espaço sem vender?
- Quanto estoque está travado por avaria, perda ou processo interno?

## A solução

Um pipeline que roda uma vez por dia no GitHub Actions:

1. **Extrai** os dados da API oficial do Mercado Livre, só com permissões de leitura.
2. **Carrega** as respostas cruas no Postgres (`jsonb`), formando o histórico diário, com backup `.json.gz` guardado como artefato.
3. **Transforma** com dbt em camadas (raw → staging → marts) e roda os testes de qualidade.
4. **Entrega** os indicadores:
   - 📱 **Telegram:** um resumo diário só com o que exige ação, mais o link do dashboard. Falhas do pipeline vão para outro chat, o do desenvolvedor.
   - 📊 **Looker Studio:** cinco páginas para investigar os números.
5. **Registra** cada execução (início, fim, status, linhas por endpoint, erro) em `ops.etl_runs`.

## Arquitetura

```mermaid
flowchart LR
    GH[GitHub Actions<br/>agendamento diário] --> PY
    API[API Mercado Livre] -->|Python| RAW[(raw<br/>JSON bruto)]
    SIN[Gerador sintético] -->|Python| RAW
    RAW -->|dbt| STG[(staging<br/>dados limpos)]
    STG -->|dbt| MARTS[(marts<br/>indicadores)]
    MARTS --> TG[Telegram<br/>resumo diário]
    MARTS --> DASH[Looker Studio<br/>dashboard]
    PY[Python] -.-> OPS[(ops<br/>tokens e execuções)]
```

| Camada | Conteúdo |
|---|---|
| `raw` | Respostas da API como vieram (`jsonb`) + `extracted_at`, já sem dados pessoais |
| `staging` | 6 views do dbt: dados limpos, tipados e com uma linha por variação |
| `marts` | 9 modelos prontos para consumo, independentes da ferramenta de BI |
| `ops` | Tokens OAuth e histórico de execuções |

### Marts

| Modelo | Grão | Responde |
|---|---|---|
| `fct_stock_daily` | inventário × dia | Estoque disponível e indisponível ao longo do tempo |
| `fct_sales_daily` | anúncio × variação × dia | Unidades, faturamento e pedidos |
| `dim_inventories` | inventário | Nome do produto com a variação ("Camiseta - Azul"), preço |
| `mart_stock_coverage` | inventário | Dias de cobertura e status: ruptura, crítico, atenção, ok, excesso |
| `mart_stockouts` | inventário × período zerado | Dias em ruptura e venda perdida estimada |
| `mart_stale_stock` | inventário | Estoque parado: unidades sem venda há N dias e valor parado |
| `mart_unavailable_stock` | inventário × motivo | Estoque travado e o motivo |
| `mart_abc_curve` | anúncio | Curva ABC por faturamento |
| `mart_pipeline_health` | execução | Status, duração, linhas e horas desde o último sucesso |

Os limites (janela da média, dias de cobertura, dias para estoque parado) ficam em `vars` no `dbt_project.yml`, para ajustar sem mexer no SQL.

## Dashboard

Feito no Looker Studio, conectado ao Supabase por um usuário de banco **somente leitura**, que enxerga apenas o schema `marts`.

| Reposição | Saúde do estoque |
|---|---|
| ![Reposição](docs/img/reposicao.png) | ![Saúde do estoque](docs/img/saude-estoque.png) |

| Vendas | Pipeline |
|---|---|
| ![Vendas](docs/img/vendas.png) | ![Pipeline](docs/img/pipeline.png) |

- **Visão geral:** estoque e faturamento dos últimos 30 dias contra os 30 anteriores, rupturas, itens críticos, valor parado e indisponível.
- **Reposição:** lista de ação ordenada por urgência (ruptura → crítico → atenção).
- **Saúde do estoque:** estoque parado, indisponível por motivo e evolução do estoque.
- **Vendas:** tendência diária com média móvel, ticket médio, ranking e curva ABC (Pareto).
- **Pipeline:** execuções, falhas, duração e hora de início (oculta para o dono da loja).

### Alerta no Telegram

<img src="docs/img/telegram.png" alt="Resumo diário no Telegram" width="320">

Uma mensagem por dia, só com o que exige ação (🔴 ruptura, 🟠 crítico, 💤 parado, ⚠️ indisponível), no máximo 5 itens por bloco e o link do dashboard. Um dia sem problemas também gera mensagem ("✅ Nenhum item crítico hoje"), que serve de prova de que o pipeline rodou.

## Qualidade e confiabilidade

- **Testes:** 73 testes com pytest (cliente HTTP, extração, carga, orquestração, alertas, gerador sintético) e 51 testes do dbt (`not_null`, `unique`, `accepted_values` e chave única de `fct_sales_daily`), rodando a cada execução.
- **Freshness da `raw`:** o dbt avisa quando anúncios e estoque não recebem dados há mais de 26 h.
- **Idempotência:** rodar duas vezes no mesmo dia não duplica nada (chave única por dia e inventário; upsert no resto).
- **Cliente HTTP único:** token automático, timeout e retry com backoff para 429 e 5xx.
- **Registro de execuções:** cada execução grava início, fim, status, linhas por endpoint e o erro. O resumo do Telegram faz parte da execução: se ele não for entregue, a execução conta como falha e o aviso vai para o chat do desenvolvedor.

## Segurança e privacidade

- **OAuth 2.0 com PKCE**, com permissões **somente leitura**: o pipeline só faz `GET` e não altera nada na loja.
- O refresh token muda a cada renovação; ele fica no banco (`ops.ml_tokens`), não em arquivo.
- Segredos em variáveis de ambiente e GitHub Secrets, nunca no código.
- **LGPD:** os pedidos passam por uma lista do que **pode** ser guardado (datas, status, valores, produto), **antes** da gravação na `raw`. Nada do comprador entra, e um campo novo que a API venha a criar fica de fora por padrão.
- Usuário de banco separado e somente leitura para o dashboard; actions do GitHub travadas por hash; workflow com permissão só de leitura.

## Dados sintéticos

`src/sintetico.py` gera uma loja fictícia com 26 anúncios (32 inventários com variações) e 90 dias de histórico, com semente fixa (sempre os mesmos dados):

- Demanda diária sorteada por Poisson, com sazonalidade semanal.
- Perfis por produto que garantem todos os casos do dashboard: ruptura em andamento e passada, crítico, atenção, excesso, estoque parado, sem giro e estoque indisponível.
- Pedidos sem nenhum dado de comprador e ~4% de cancelamentos.
- O gerador se recusa a rodar se a `raw` tiver dados de uma loja real.

## O que foi validado e o que não foi

| Parte | Situação |
|---|---|
| OAuth com PKCE, renovação do token e `/users/me` | ✅ API real |
| Busca de anúncios e de pedidos | ✅ API real, mas a conta de teste não tem anúncios no Full nem vendas (0 registros) |
| `/items/bulk`, estoque Full e movimentações | ⚠️ Só com mocks baseados na documentação |
| Pipeline completo agendado (extração → dbt → Telegram) | ✅ Rodando todo dia no GitHub Actions desde 11/11/2026 |
| Indicadores e dashboard | ✅ Com a loja sintética |
| Regras de negócio (ruptura, cobertura, estoque parado) | ⚠️ Definidas por mim, sem validação com o dono da loja |

## Decisões e aprendizados

- **ELT com `jsonb` na `raw`:** guardar a resposta inteira permite refazer as transformações sem chamar a API de novo e manter um histórico que a plataforma não guarda.
- **O dbt reaplica as permissões** (`+grants`): cada execução recria as tabelas dos marts, e sem isso o usuário do dashboard perderia o acesso todo dia.
- **`mart_pipeline_health` é uma view, não uma tabela:** o dbt roda no meio da execução, então uma tabela guardaria a execução atual ainda como `running`.
- **Looker Studio e schemas:** o conector só lista o schema `public`, então cada fonte é uma consulta personalizada (versionadas em `sql/dashboard_queries.sql`).
- **Falha depois do sucesso:** em duas execuções, o Telegram demorou a responder e o job falhou depois de o banco já ter gravado `success`. A correção foi tentar de novo só em erros passageiros e incluir o resumo no registro da execução.
- **Agendamento do GitHub Actions:** o cron marcado para 07:40 começa, na prática, entre 14h e 19h, porque o GitHub não garante o horário. Avaliei disparar o workflow pelo `pg_cron` do Supabase e optei por manter o cron, já que o atraso não prejudicava o uso.

## Limitações conhecidas

- A **venda perdida** é estimada pela média dos últimos 30 dias; em rupturas longas, os dias zerados puxam a média para baixo e a estimativa fica subestimada. Calcular a média só nos dias com estoque resolveria.
- A extração de estoque e movimentações não foi testada com dados reais.

## Como rodar

```bash
pip install -r requirements.txt
cp .env.example .env              # preencha as variáveis
psql "$DATABASE_URL" -f sql/setup.sql

python -m pytest                  # testes
python -m src.main --source mock  # pipeline completo com os mocks
python -m src.sintetico           # loja sintética de 90 dias + dbt
python -m src.transform build     # só o dbt (modelos + testes)
python -m src.notify              # mostra o resumo do Telegram sem enviar
```

Com uma conta do Mercado Livre: `python -m src.auth_inicial` para a autorização inicial e `python -m src.main --source api` para a extração real.

## Stack

| Uso | Ferramenta |
|---|---|
| Extração e carga | Python (`requests`, `psycopg`) |
| Transformação e testes | dbt-core + dbt-postgres |
| Banco de dados | PostgreSQL (Supabase) |
| Agendamento | GitHub Actions |
| Alertas | Telegram Bot API |
| Dashboard | Looker Studio |
| Testes | pytest + testes do dbt |

## Autor

**Eduardo Lima Marchiori**, estudante de Ciência de Dados (UTFPR)
