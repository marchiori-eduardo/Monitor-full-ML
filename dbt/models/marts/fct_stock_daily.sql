-- grão: inventory_id x dia

select
    snapshot_date,
    inventory_id,
    total_quantity,
    available_quantity,
    not_available_quantity,
    available_quantity = 0 as is_out_of_stock
from {{ ref('stg_stock_snapshots') }}
