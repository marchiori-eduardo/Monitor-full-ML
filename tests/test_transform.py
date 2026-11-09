from src.transform import montar_ambiente_dbt


def test_separa_a_url_nas_variaveis_do_dbt():
    ambiente = montar_ambiente_dbt("postgresql://postgres.abc:senha@host.exemplo.com:5432/postgres")

    assert ambiente["DBT_HOST"] == "host.exemplo.com"
    assert ambiente["DBT_PORT"] == "5432"
    assert ambiente["DBT_USER"] == "postgres.abc"
    assert ambiente["DBT_PASSWORD"] == "senha"
    assert ambiente["DBT_DBNAME"] == "postgres"


def test_senha_com_caractere_codificado_e_decodificada():
    ambiente = montar_ambiente_dbt("postgresql://u:a%40b@h:5432/d")

    assert ambiente["DBT_PASSWORD"] == "a@b"
