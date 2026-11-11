-- grão: execução do pipeline
-- view, e não tabela como os outros marts: o dbt roda no meio da execução,
-- então uma tabela guardaria a execução atual ainda como 'running'
{{ config(materialized='view') }}

with execucoes as (
    select * from {{ source('ops', 'etl_runs') }}
)

select
    run_id,
    source,
    status,
    started_at,
    finished_at,
    (started_at at time zone 'America/Sao_Paulo') as started_at_local,
    -- epoch transforma o intervalo em segundos
    round(extract(epoch from finished_at - started_at))::int as duration_seconds,
    (rows_extracted ->> 'items')::int as items_rows,
    (rows_extracted ->> 'stock')::int as stock_rows,
    (rows_extracted ->> 'operations')::int as operations_rows,
    (rows_extracted ->> 'orders')::int as orders_rows,
    error,
    -- mesmo valor em todas as linhas: há quantas horas o pipeline rodou com sucesso
    round(
        extract(epoch from now() - max(finished_at) filter (where status = 'success') over ()) / 3600,
        1
    ) as hours_since_last_success
from execucoes
