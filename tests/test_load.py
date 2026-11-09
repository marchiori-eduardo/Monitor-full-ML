import gzip
import json
from datetime import date, datetime, timezone

import pytest

from src import load

AGORA = datetime(2026, 11, 9, 11, 30, tzinfo=timezone.utc)
DADOS = {
    "items": [{"id": "MLB1", "title": "Garrafa térmica"}],
    "stock": [{"inventory_id": "INV1", "total": 3}],
    "operations": [{"id": 77}],
    "orders": [],
}


def test_backup_grava_json_gz_na_pasta_do_dia(tmp_path):
    pasta = load.salvar_backup(DADOS, AGORA, tmp_path)

    assert pasta == tmp_path / "2026-11-09"
    with gzip.open(pasta / "items.json.gz", "rt", encoding="utf-8") as arquivo:
        assert json.load(arquivo) == DADOS["items"]
    assert (pasta / "orders.json.gz").exists()


def test_montar_linhas_usa_as_chaves_do_upsert():
    linhas = load.montar_linhas(DADOS, AGORA)

    assert linhas["items"][0][0] == "MLB1"
    assert linhas["stock"][0][:2] == (date(2026, 11, 9), "INV1")
    assert linhas["operations"][0][0] == "77"
    assert linhas["orders"] == []


@pytest.mark.parametrize("url", ["", "postgresql://USER:PASSWORD@HOST:5432/postgres"])
def test_database_url_vazia_ou_de_exemplo_falha_com_mensagem_clara(monkeypatch, url):
    monkeypatch.setattr(load, "load_dotenv", lambda: None)
    monkeypatch.setenv("DATABASE_URL", url)

    with pytest.raises(ValueError, match="DATABASE_URL"):
        load.obter_database_url()


def test_cada_upsert_tem_on_conflict():
    assert set(load.SQL_UPSERT) == {"items", "stock", "operations", "orders"}
    assert all("ON CONFLICT" in sql for sql in load.SQL_UPSERT.values())


def test_carregar_raw_executa_upsert_apenas_para_tipos_com_linhas(monkeypatch):
    executados: list[tuple] = []

    class CursorFalso:
        def __enter__(self):
            return self

        def __exit__(self, *erro):
            return False

        def executemany(self, sql, linhas):
            executados.append((sql, linhas))

    class ConexaoFalsa(CursorFalso):
        def cursor(self):
            return CursorFalso()

    monkeypatch.setattr(load, "obter_database_url", lambda: "url-falsa")
    monkeypatch.setattr(load.psycopg, "connect", lambda url: ConexaoFalsa())

    load.carregar_raw(DADOS, AGORA)

    assert len(executados) == 3
    assert "raw.items" in executados[0][0]
