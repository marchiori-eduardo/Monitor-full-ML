-- grão: inventory_id
-- estoque parado: tem unidade disponível no Full, mas não vende há N dias

with data_ref as (
    select max(snapshot_date) as ref_date from {{ ref('fct_stock_daily') }}
),

estoque as (
    select fct.*
    from {{ ref('fct_stock_daily') }} as fct
    inner join data_ref on fct.snapshot_date = data_ref.ref_date
    where fct.available_quantity > 0
),

ultima_venda as (
    select
        inventory_id,
        max(sale_date) as last_sale_date
    from {{ ref('fct_sales_daily') }}
    where inventory_id is not null
    group by 1
),

primeira_foto as (
    select
        inventory_id,
        min(snapshot_date) as first_seen_date
    from {{ ref('fct_stock_daily') }}
    group by 1
),

parados as (
    select
        estoque.snapshot_date,
        estoque.inventory_id,
        estoque.available_quantity,
        ultima_venda.last_sale_date,
        -- sem nenhuma venda registrada, conta desde a primeira foto do inventário
        estoque.snapshot_date
            - coalesce(ultima_venda.last_sale_date, primeira_foto.first_seen_date) as days_without_sale
    from estoque
    inner join primeira_foto on primeira_foto.inventory_id = estoque.inventory_id
    left join ultima_venda on ultima_venda.inventory_id = estoque.inventory_id
)

select
    parados.snapshot_date,
    parados.inventory_id,
    inventarios.item_id,
    inventarios.variation_id,
    inventarios.title,
    inventarios.product_name,
    parados.available_quantity,
    parados.last_sale_date,
    parados.days_without_sale,
    -- valor a preço de venda (não temos o custo do produto)
    parados.available_quantity * inventarios.price as stock_value
from parados
left join {{ ref('dim_inventories') }} as inventarios
    on inventarios.inventory_id = parados.inventory_id
where parados.days_without_sale > {{ var('dias_estoque_parado') }}
