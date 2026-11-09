-- grão: anúncio

with fonte as (
    select * from {{ source('raw', 'items') }}
)

select
    item_id,
    payload ->> 'title' as title,
    payload ->> 'status' as status,
    (payload ->> 'price')::numeric as price,
    payload ->> 'category_id' as category_id,
    payload ->> 'seller_custom_field' as seller_sku,
    extracted_at
from fonte
