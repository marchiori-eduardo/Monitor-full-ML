-- grão: dia x anúncio x variação
-- inclui vendas de anúncios fora do Full; nesses, inventory_id fica nulo

with linhas as (
    select * from {{ ref('stg_order_items') }}
    where order_status = 'paid'  -- cancelado ou aguardando pagamento não conta como venda
),

ligacoes as (
    select * from {{ ref('stg_item_inventories') }}
)

select
    -- o dia da venda segue o horário de Brasília, não UTC
    (linhas.created_at at time zone 'America/Sao_Paulo')::date as sale_date,
    linhas.item_id,
    linhas.variation_id,
    ligacoes.inventory_id,
    sum(linhas.quantity) as units_sold,
    sum(linhas.quantity * linhas.unit_price) as revenue,
    count(distinct linhas.order_id) as orders_count
from linhas
left join ligacoes
    on ligacoes.item_id = linhas.item_id
    -- "is not distinct from" compara tratando nulo = nulo (anúncio sem variação)
    and ligacoes.variation_id is not distinct from linhas.variation_id
group by 1, 2, 3, 4
