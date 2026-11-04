# Monitor Full ML

> 🚧 **Em construção** — projeto sendo desenvolvido em etapas. Veja o [status](#status).

Pipeline de dados que monitora o estoque **Full (fulfillment)** e as vendas de uma loja no **Mercado Livre**, guardando um histórico diário que a própria plataforma não mantém e transformando esses dados em alertas e indicadores para a tomada de decisão.

## O problema

No Mercado Envios Full, o estoque fica nos armazéns do Mercado Livre. O painel do vendedor mostra a situação **de agora**, mas não guarda o histórico de estoque ao longo do tempo. Na prática, isso dificulta responder perguntas como:

- Quais produtos vão acabar nos próximos dias?
- Quantos dias cada item ficou zerado — e quanto deixou de vender por isso?
- Quais produtos estão parados no armazém, gerando custo sem vender?
- Quanto estoque está travado por avaria ou devolução?

## A solução

Um pipeline **ELT** que roda diariamente:

1. **Extrai** os dados da API oficial do Mercado Livre (somente leitura).
2. **Carrega** as respostas cruas no Postgres, criando o histórico diário.
3. **Transforma** com dbt em camadas (raw → staging → marts), com testes de qualidade.
4. **Entrega** os indicadores por dois canais:
   - 📱 **Alerta diário no Telegram** com o que exige ação (rupturas, itens críticos, estoque parado).
   - 📊 **Dashboard** para análise detalhada.

## Arquitetura

```mermaid
flowchart LR
    API[API Mercado Livre] -->|Python| RAW[(raw<br/>JSON bruto)]
    RAW -->|dbt| STG[(staging<br/>dados limpos)]
    STG -->|dbt| MARTS[(marts<br/>indicadores)]
    MARTS --> TG[Telegram<br/>alerta diário]
    MARTS --> DASH[Looker Studio<br/>dashboard]
    PY[Python] -.-> OPS[(ops<br/>tokens e execuções)]
```

| Camada | Conteúdo |
|---|---|
| `raw` | Respostas da API como vieram (`jsonb`), nunca alteradas |
| `staging` | Dados limpos, tipados e padronizados |
| `marts` | Tabelas prontas para consumo: estoque diário, cobertura, curva ABC, rupturas, estoque parado |
| `ops` | Controle do pipeline: tokens e histórico de execuções |

## Indicadores planejados

- **Dias de cobertura** por produto (estoque disponível ÷ média de vendas)
- **Rupturas** e **venda perdida estimada**
- **Curva ABC** por faturamento
- **Estoque parado** e **estoque indisponível** (avaria, devolução)
- **Saúde do pipeline** (execuções, falhas, atualização dos dados)

## Stack

| Uso | Ferramenta |
|---|---|
| Extração e carga | Python (`requests`, `psycopg`) |
| Transformação e testes | dbt (Postgres) |
| Banco de dados | PostgreSQL (Supabase) |
| Agendamento | systemd timer / GitHub Actions |
| Alertas | Telegram Bot API |
| Dashboard | Looker Studio |
| Testes | pytest + testes do dbt |

## Segurança e privacidade

- Acesso à API via **OAuth 2.0 com permissões somente leitura** — o pipeline não altera nada na loja.
- Credenciais em variáveis de ambiente, nunca no código.
- **LGPD:** dados pessoais de compradores não são armazenados; o pipeline guarda apenas o necessário para métricas de estoque e vendas.

## Status

- [x] Aplicação criada no Mercado Livre Developers
- [x] Autenticação OAuth com renovação automática de token
- [ ] Extração dos dados (itens, estoque Full, operações, pedidos)
- [ ] Modelagem com dbt (staging e marts)
- [ ] Agendamento e monitoramento das execuções
- [ ] Alerta diário no Telegram
- [ ] Dashboard
- [ ] Validação com dados reais da loja

## Próximos passos

- Previsão de vendas e reposição (forecasting) após acumular histórico suficiente
- Versão pública com dados sintéticos para demonstração

## Autor

**Eduardo Lima Marchiori** — estudante de Ciência de Dados (UTFPR)
