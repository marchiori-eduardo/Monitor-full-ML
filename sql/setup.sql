-- Prepara o banco. Pode rodar mais de uma vez: IF NOT EXISTS ignora o que já existe.
-- Os schemas staging e marts são criados pelo dbt, na fase 3.

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS ops;

-- Bronze: a resposta da API fica inteira em payload (jsonb). O dbt tipa os campos depois.
CREATE TABLE IF NOT EXISTS raw.items (
    item_id      text PRIMARY KEY,
    payload      jsonb NOT NULL,
    extracted_at timestamptz NOT NULL
);

-- Uma foto do estoque por inventário e dia: é o histórico que o Mercado Livre não guarda.
CREATE TABLE IF NOT EXISTS raw.stock_snapshots (
    snapshot_date date NOT NULL,
    inventory_id  text NOT NULL,
    payload       jsonb NOT NULL,
    extracted_at  timestamptz NOT NULL,
    PRIMARY KEY (snapshot_date, inventory_id)
);

CREATE TABLE IF NOT EXISTS raw.stock_operations (
    operation_id text PRIMARY KEY,
    payload      jsonb NOT NULL,
    extracted_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS raw.orders (
    order_id     text PRIMARY KEY,
    payload      jsonb NOT NULL,
    extracted_at timestamptz NOT NULL
);

-- O CHECK garante uma única linha: só existe um conjunto de tokens por vez.
CREATE TABLE IF NOT EXISTS ops.ml_tokens (
    id            smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    access_token  text NOT NULL,
    refresh_token text NOT NULL,
    expires_at    timestamptz NOT NULL,
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.etl_runs (
    run_id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at     timestamptz NOT NULL,
    finished_at    timestamptz,
    status         text NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    rows_extracted jsonb,
    error          text
);

-- Separa as execuções de teste (mock) das reais (api).
ALTER TABLE ops.etl_runs ADD COLUMN IF NOT EXISTS source text;

-- RLS sem políticas bloqueia o acesso pelas chaves públicas da API do Supabase.
-- O script conecta como dono das tabelas, que não é afetado.
ALTER TABLE raw.items            ENABLE ROW LEVEL SECURITY;
ALTER TABLE raw.stock_snapshots  ENABLE ROW LEVEL SECURITY;
ALTER TABLE raw.stock_operations ENABLE ROW LEVEL SECURITY;
ALTER TABLE raw.orders           ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops.ml_tokens        ENABLE ROW LEVEL SECURITY;
ALTER TABLE ops.etl_runs         ENABLE ROW LEVEL SECURITY;
