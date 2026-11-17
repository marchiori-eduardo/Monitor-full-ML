-- Usuário do dashboard: só lê o schema marts.
-- Rodar uma vez no SQL Editor do Supabase, trocando <SENHA> na hora de executar.

CREATE ROLE dashboard_leitura WITH LOGIN PASSWORD '<SENHA>';

-- usage deixa "entrar" no schema; sem ele o select nas tabelas não funciona
GRANT USAGE ON SCHEMA marts TO dashboard_leitura;

-- vale para o que já existe; o dbt recria as tabelas a cada execução,
-- então o select das próximas vem do +grants no dbt_project.yml
GRANT SELECT ON ALL TABLES IN SCHEMA marts TO dashboard_leitura;

-- uma consulta pesada do dashboard não pode ficar presa no banco
ALTER ROLE dashboard_leitura SET statement_timeout = '30s';
