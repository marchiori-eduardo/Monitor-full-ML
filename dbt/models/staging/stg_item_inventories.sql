-- grão: anúncio x variação
-- liga cada anúncio (ou variação) ao seu inventory_id, que é a chave do estoque no Full

with fonte as (
    select * from {{ source('raw', 'items') }}
),

-- anúncio sem variação: o inventory_id fica no próprio anúncio
sem_variacao as (
    select
        item_id,
        null::bigint as variation_id,
        null::text as variation_name,
        payload ->> 'inventory_id' as inventory_id
    from fonte
    where payload ->> 'inventory_id' is not null
),

-- anúncio com variações: cada variação tem o seu
com_variacao as (
    select
        fonte.item_id,
        (variacao ->> 'id')::bigint as variation_id,
        -- junta os atributos que diferenciam a variação (cor, tamanho...): "Azul / M"
        (
            select string_agg(atributo ->> 'value_name', ' / ')
            from jsonb_array_elements(
                coalesce(nullif(variacao -> 'attribute_combinations', 'null'::jsonb), '[]'::jsonb)
            ) as atributo
        ) as variation_name,
        variacao ->> 'inventory_id' as inventory_id
    from fonte
    -- jsonb_array_elements abre a lista em uma linha por elemento;
    -- o coalesce troca "variations" nulo por lista vazia, senão a função dá erro
    cross join lateral jsonb_array_elements(
        coalesce(nullif(fonte.payload -> 'variations', 'null'::jsonb), '[]'::jsonb)
    ) as variacao
    where variacao ->> 'inventory_id' is not null
)

select * from sem_variacao
union all
select * from com_variacao
