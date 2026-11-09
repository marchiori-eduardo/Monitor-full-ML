-- grão: inventory_id
-- dados descritivos do inventário (título, preço), para os marts não repetirem o join

with ligacoes as (
    select * from {{ ref('stg_item_inventories') }}
),

itens as (
    select * from {{ ref('stg_items') }}
)

-- o mesmo inventário pode estar em mais de um anúncio;
-- distinct on fica com um só por inventory_id (o primeiro do order by)
select distinct on (ligacoes.inventory_id)
    ligacoes.inventory_id,
    ligacoes.item_id,
    ligacoes.variation_id,
    itens.title,
    itens.price,
    itens.seller_sku,
    count(*) over (partition by ligacoes.inventory_id) as listings_count
from ligacoes
inner join itens on itens.item_id = ligacoes.item_id
order by ligacoes.inventory_id, ligacoes.item_id
