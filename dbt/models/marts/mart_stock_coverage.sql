-- grão: inventory_id (situação na foto mais recente)
-- cobertura = por quantos dias o estoque disponível aguenta no ritmo atual de vendas

with data_ref as (
    select max(snapshot_date) as ref_date from {{ ref('fct_stock_daily') }}
),

estoque as (
    select fct.*
    from {{ ref('fct_stock_daily') }} as fct
    inner join data_ref on fct.snapshot_date = data_ref.ref_date
),

vendas as (
    select
        fct.inventory_id,
        sum(fct.units_sold) as units_sold
    from {{ ref('fct_sales_daily') }} as fct
    cross join data_ref
    where fct.inventory_id is not null
        and fct.sale_date > data_ref.ref_date - {{ var('dias_media_vendas') }}
    group by 1
),

calculo as (
    select
        estoque.snapshot_date,
        estoque.inventory_id,
        estoque.available_quantity,
        coalesce(vendas.units_sold, 0) as units_sold_window,
        -- divide pela janela inteira: dia sem venda também entra na média
        coalesce(vendas.units_sold, 0)::numeric / {{ var('dias_media_vendas') }} as avg_daily_sales
    from estoque
    left join vendas on vendas.inventory_id = estoque.inventory_id
),

cobertura as (
    select
        *,
        -- sem venda na janela não dá para calcular (divisão por zero): fica nulo
        available_quantity / nullif(avg_daily_sales, 0) as coverage_days
    from calculo
)

select
    cobertura.snapshot_date,
    cobertura.inventory_id,
    inventarios.item_id,
    inventarios.variation_id,
    inventarios.title,
    inventarios.product_name,
    cobertura.available_quantity,
    cobertura.units_sold_window,
    round(cobertura.avg_daily_sales, 2) as avg_daily_sales,
    round(cobertura.coverage_days, 1) as coverage_days,
    case
        -- zerado só é ruptura se o produto vinha vendendo; sem venda, não há o que perder
        when cobertura.available_quantity = 0 and cobertura.avg_daily_sales > 0 then 'ruptura'
        when cobertura.avg_daily_sales = 0 then 'sem_venda'
        when cobertura.coverage_days < {{ var('dias_cobertura_critico') }} then 'critico'
        when cobertura.coverage_days < {{ var('dias_cobertura_atencao') }} then 'atencao'
        when cobertura.coverage_days > {{ var('dias_cobertura_excesso') }} then 'excesso'
        else 'ok'
    end as coverage_status
from cobertura
left join {{ ref('dim_inventories') }} as inventarios
    on inventarios.inventory_id = cobertura.inventory_id
