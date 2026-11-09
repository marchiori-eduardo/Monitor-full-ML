-- grão: pedido x linha do pedido
-- um pedido pode ter mais de um produto; cada produto vira uma linha

with fonte as (
    select * from {{ source('raw', 'orders') }}
)

select
    fonte.order_id,
    linha.numero as line_number,
    (fonte.payload ->> 'date_created')::timestamptz as created_at,
    fonte.payload ->> 'status' as order_status,
    linha.dados -> 'item' ->> 'id' as item_id,
    (linha.dados -> 'item' ->> 'variation_id')::bigint as variation_id,
    (linha.dados ->> 'quantity')::int as quantity,
    (linha.dados ->> 'unit_price')::numeric as unit_price,
    (linha.dados ->> 'sale_fee')::numeric as sale_fee,
    fonte.extracted_at
from fonte
-- with ordinality numera os elementos da lista (1, 2, 3...)
cross join lateral jsonb_array_elements(fonte.payload -> 'order_items')
    with ordinality as linha (dados, numero)
