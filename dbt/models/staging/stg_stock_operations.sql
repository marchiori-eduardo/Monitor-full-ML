-- grão: movimentação de estoque

with fonte as (
    select * from {{ source('raw', 'stock_operations') }}
)

select
    operation_id,
    payload ->> 'inventory_id' as inventory_id,
    (payload ->> 'date_created')::timestamptz as created_at,
    payload ->> 'type' as operation_type,
    -- detail traz a variação causada pela operação; result, o saldo depois dela
    (payload -> 'detail' ->> 'available_quantity')::int as available_change,
    (payload -> 'result' ->> 'total')::int as total_after,
    (payload -> 'result' ->> 'available_quantity')::int as available_after,
    extracted_at
from fonte
