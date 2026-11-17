-- grão: inventory_id x motivo (situação na foto mais recente)
-- estoque que está no Full mas não pode ser vendido (avaria, retirada, etc.)

with indisponivel as (
    select * from {{ ref('stg_stock_unavailable') }}
    where snapshot_date = (select max(snapshot_date) from {{ ref('fct_stock_daily') }})
        and quantity > 0
)

select
    indisponivel.snapshot_date,
    indisponivel.inventory_id,
    inventarios.item_id,
    inventarios.variation_id,
    inventarios.title,
    inventarios.product_name,
    indisponivel.reason,
    indisponivel.quantity,
    indisponivel.quantity * inventarios.price as stock_value
from indisponivel
left join {{ ref('dim_inventories') }} as inventarios
    on inventarios.inventory_id = indisponivel.inventory_id
