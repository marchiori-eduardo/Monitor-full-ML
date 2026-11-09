-- teste próprio: o dbt considera falha qualquer linha que este select devolver
-- aqui, uma combinação dia x anúncio x variação que apareça mais de uma vez

select
    sale_date,
    item_id,
    variation_id,
    count(*) as repeticoes
from {{ ref('fct_sales_daily') }}
group by 1, 2, 3
having count(*) > 1
