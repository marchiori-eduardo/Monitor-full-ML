-- grão: inventory_id x período em ruptura
-- junta os dias seguidos com disponível zerado em um período só

with data_ref as (
    select max(snapshot_date) as ref_date from {{ ref('fct_stock_daily') }}
),

zerados as (
    select
        inventory_id,
        snapshot_date,
        -- em dias seguidos, data e numeração sobem juntas, então a diferença se repete;
        -- quando há um intervalo, a diferença muda e começa outro período
        snapshot_date - (row_number() over (
            partition by inventory_id order by snapshot_date
        ))::int as grupo
    from {{ ref('fct_stock_daily') }}
    where is_out_of_stock
),

periodos as (
    select
        inventory_id,
        min(snapshot_date) as started_on,
        max(snapshot_date) as last_day_out,
        count(*) as days_out
    from zerados
    group by inventory_id, grupo
)

select
    periodos.inventory_id,
    -- os dados do produto vêm da dimensão: a cobertura só tem quem está na foto de hoje
    inventarios.item_id,
    inventarios.variation_id,
    inventarios.title,
    inventarios.product_name,
    periodos.started_on,
    periodos.last_day_out,
    periodos.days_out,
    periodos.last_day_out = data_ref.ref_date as is_ongoing,
    -- estimativa: o que teria vendido nesses dias, no ritmo médio atual
    round(periodos.days_out * cobertura.avg_daily_sales, 1) as estimated_lost_units,
    round(periodos.days_out * cobertura.avg_daily_sales * inventarios.price, 2) as estimated_lost_revenue
from periodos
cross join data_ref
left join {{ ref('mart_stock_coverage') }} as cobertura
    on cobertura.inventory_id = periodos.inventory_id
left join {{ ref('dim_inventories') }} as inventarios
    on inventarios.inventory_id = periodos.inventory_id
