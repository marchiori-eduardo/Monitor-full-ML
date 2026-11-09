-- grão: anúncio do Full
-- curva ABC: poucos itens costumam concentrar a maior parte do faturamento

with data_ref as (
    select max(snapshot_date) as ref_date from {{ ref('fct_stock_daily') }}
),

vendas as (
    select
        fct.item_id,
        sum(fct.units_sold) as units_sold,
        sum(fct.revenue) as revenue
    from {{ ref('fct_sales_daily') }} as fct
    cross join data_ref
    where fct.sale_date > data_ref.ref_date - {{ var('dias_curva_abc') }}
    group by 1
),

itens as (
    select
        itens.item_id,
        itens.title,
        coalesce(vendas.units_sold, 0) as units_sold,
        coalesce(vendas.revenue, 0) as revenue
    from {{ ref('stg_items') }} as itens
    left join vendas on vendas.item_id = itens.item_id
),

acumulado as (
    select
        *,
        sum(revenue) over () as total_revenue,
        -- soma do maior faturamento até o item atual; item_id desempata
        sum(revenue) over (order by revenue desc, item_id) as cumulative_revenue
    from itens
)

select
    item_id,
    title,
    units_sold,
    revenue,
    round(revenue / nullif(total_revenue, 0), 4) as revenue_share,
    round(cumulative_revenue / nullif(total_revenue, 0), 4) as cumulative_share,
    case
        when revenue = 0 then 'C'
        -- olha o acumulado antes do item, para o campeão de vendas ser sempre A
        when (cumulative_revenue - revenue) / total_revenue < {{ var('limite_classe_a') }} then 'A'
        when (cumulative_revenue - revenue) / total_revenue < {{ var('limite_classe_b') }} then 'B'
        else 'C'
    end as abc_class
from acumulado
