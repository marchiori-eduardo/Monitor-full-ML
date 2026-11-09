-- grão: inventory_id x dia

with fonte as (
    select * from {{ source('raw', 'stock_snapshots') }}
)

select
    snapshot_date,
    inventory_id,
    -- ->> lê o campo do jsonb como texto, daí o cast
    (payload ->> 'total')::int as total_quantity,
    (payload ->> 'available_quantity')::int as available_quantity,
    (payload ->> 'not_available_quantity')::int as not_available_quantity,
    extracted_at
from fonte
