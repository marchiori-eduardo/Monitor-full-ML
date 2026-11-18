-- Consultas personalizadas das fontes de dados do Looker Studio.
-- O conector só lista o schema public, então cada fonte é uma destas consultas.
-- Todas leem só o schema marts, que é o que o usuário dashboard_leitura enxerga.


-- name: Visão geral
-- Uma linha só, com os números dos cartões. A data de referência é a foto mais
-- recente, não o dia de hoje: com dados atrasados, as janelas continuam coerentes.
with ref as (
    select max(snapshot_date) as ref_date from marts.fct_stock_daily
),

estoque as (
    select
        count(*) as inventories,
        sum(fct.available_quantity) as available_units,
        sum(fct.available_quantity * dim.price) as available_value
    from marts.fct_stock_daily as fct
    inner join ref on fct.snapshot_date = ref.ref_date
    left join marts.dim_inventories as dim on dim.inventory_id = fct.inventory_id
),

vendas as (
    select
        sum(fct.revenue) filter (where fct.sale_date > ref.ref_date - 30) as revenue_30d,
        sum(fct.revenue) filter (
            where fct.sale_date <= ref.ref_date - 30 and fct.sale_date > ref.ref_date - 60
        ) as revenue_prev_30d,
        sum(fct.units_sold) filter (where fct.sale_date > ref.ref_date - 30) as units_30d
    from marts.fct_sales_daily as fct
    cross join ref
)

select
    ref.ref_date,
    estoque.inventories,
    estoque.available_units,
    estoque.available_value,
    vendas.revenue_30d,
    vendas.revenue_prev_30d,
    -- variação contra os 30 dias anteriores (0.10 = +10%)
    round(vendas.revenue_30d / nullif(vendas.revenue_prev_30d, 0) - 1, 4) as revenue_change,
    vendas.units_30d,
    (select count(*) from marts.mart_stock_coverage where coverage_status = 'ruptura') as stockout_items,
    (select count(*) from marts.mart_stock_coverage where coverage_status = 'critico') as critical_items,
    (select count(*) from marts.mart_stale_stock) as stale_items,
    (select coalesce(sum(stock_value), 0) from marts.mart_stale_stock) as stale_value,
    (select coalesce(sum(stock_value), 0) from marts.mart_unavailable_stock) as unavailable_value,
    (select coalesce(sum(estimated_lost_revenue), 0) from marts.mart_stockouts where is_ongoing)
        as lost_revenue_ongoing
from ref
cross join estoque
cross join vendas


-- name: Cobertura de estoque
-- status_order põe o mais urgente no topo; sem venda fica por último
select
    *,
    case coverage_status
        when 'ruptura' then 1
        when 'critico' then 2
        when 'atencao' then 3
        when 'ok' then 4
        when 'excesso' then 5
        else 6
    end as status_order
from marts.mart_stock_coverage


-- name: Vendas diárias
-- anúncio fora do Full não tem inventário; nesse caso fica o id do anúncio
select
    fct.sale_date,
    fct.item_id,
    coalesce(dim.product_name, fct.item_id) as product_name,
    fct.units_sold,
    fct.revenue,
    fct.orders_count
from marts.fct_sales_daily as fct
left join marts.dim_inventories as dim on dim.inventory_id = fct.inventory_id


-- name: Estoque diário
select
    fct.snapshot_date,
    fct.inventory_id,
    dim.product_name,
    fct.available_quantity,
    fct.not_available_quantity,
    case when fct.is_out_of_stock then 1 else 0 end as out_of_stock
from marts.fct_stock_daily as fct
left join marts.dim_inventories as dim on dim.inventory_id = fct.inventory_id


-- name: Curva ABC
select * from marts.mart_abc_curve


-- name: Estoque parado
select * from marts.mart_stale_stock


-- name: Estoque indisponível
select
    *,
    case reason
        when 'damaged' then 'Avariado'
        when 'lost' then 'Perdido'
        when 'withdrawal' then 'Em retirada'
        when 'transfer' then 'Em transferência'
        when 'internal_process' then 'Em processo interno'
        when 'noFiscalCoverage' then 'Sem cobertura fiscal'
        when 'not_supported' then 'Não suportado'
        else reason
    end as reason_label
from marts.mart_unavailable_stock


-- name: Rupturas
select * from marts.mart_stockouts


-- name: Pipeline
select * from marts.mart_pipeline_health
