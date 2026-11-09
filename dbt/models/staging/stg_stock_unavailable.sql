-- grão: inventory_id x dia x motivo
-- abre a lista not_available_detail: uma linha por motivo de indisponibilidade

with fonte as (
    select * from {{ source('raw', 'stock_snapshots') }}
)

select
    fonte.snapshot_date,
    fonte.inventory_id,
    detalhe ->> 'status' as reason,
    (detalhe ->> 'quantity')::int as quantity
from fonte
cross join lateral jsonb_array_elements(
    coalesce(nullif(fonte.payload -> 'not_available_detail', 'null'::jsonb), '[]'::jsonb)
) as detalhe
