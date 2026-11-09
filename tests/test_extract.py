import json
from datetime import datetime, timezone

import pytest
import requests

from src import extract, mock_api

AGORA = datetime(2026, 11, 9, 11, 30, tzinfo=timezone.utc)


def test_extrair_tudo_com_mock():
    dados = extract.extrair_tudo(mock_api.get, AGORA)

    assert [item["id"] for item in dados["items"]] == ["MLBMOCK0001", "MLBMOCK0002"]
    assert [e["inventory_id"] for e in dados["stock"]] == ["MOCK00001", "MOCK00002", "MOCK00003"]
    assert len(dados["operations"]) == 3
    assert len(dados["orders"]) == 2


def test_nenhum_dado_pessoal_sobrevive():
    texto = json.dumps(extract.extrair_tudo(mock_api.get, AGORA), ensure_ascii=False)

    for proibido in ("buyer", "nickname", "first_name", "last_name", "email", "doc_number", "Ficticia"):
        assert proibido not in texto


def test_pedido_limpo_mantem_o_necessario_para_as_vendas():
    pedido = extract.extrair_tudo(mock_api.get, AGORA)["orders"][0]

    assert pedido["total_amount"] == 179.8
    assert pedido["shipping_id"] == 700000001
    assert pedido["order_items"][0]["quantity"] == 2
    assert pedido["order_items"][0]["item"]["id"] == "MLBMOCK0001"


def test_listar_inventory_ids_inclui_variacoes_sem_repetir():
    itens = [
        {"inventory_id": "B", "variations": None},
        {"inventory_id": None, "variations": [{"inventory_id": "A"}, {"inventory_id": "B"}]},
        {"inventory_id": None},
    ]
    assert extract.listar_inventory_ids(itens) == ["A", "B"]


def test_itens_sao_buscados_em_lotes():
    chamadas: list[dict] = []

    def get_falso(caminho, params):
        chamadas.append(params)
        return [{"id": i, "status_code": 200, "body": {"id": i}} for i in params["ids"].split(",")]

    ids = [f"MLB{i}" for i in range(45)]
    itens = extract.extrair_itens(get_falso, ids)

    assert [len(c["ids"].split(",")) for c in chamadas] == [20, 20, 5]
    assert len(itens) == 45


def test_item_com_erro_e_ignorado():
    def get_falso(caminho, params):
        return [{"id": "A", "status_code": 404, "body": {}}, {"id": "B", "status_code": 200, "body": {"id": "B"}}]

    assert extract.extrair_itens(get_falso, ["A", "B"]) == [{"id": "B"}]


def test_scroll_de_itens_percorre_todas_as_paginas():
    paginas = iter(
        [
            {"results": ["A"], "scroll_id": "s1"},
            {"results": ["B"], "scroll_id": "s1"},
            {"results": [], "scroll_id": None},
        ]
    )
    assert extract.extrair_ids_itens(lambda caminho, params: next(paginas), 1) == ["A", "B"]


def test_scroll_de_operacoes_para_com_texto_vazio():
    chamadas: list[str | None] = []
    paginas = iter(
        [
            {"paging": {"scroll": "abc"}, "results": [{"id": 1}]},
            {"paging": {"scroll": ""}, "results": [{"id": 2}]},
        ]
    )

    def get_falso(caminho, params):
        chamadas.append(params.get("scroll"))
        return next(paginas)

    operacoes = extract.extrair_operacoes(get_falso, 1, ["X"], AGORA, AGORA)
    assert [o["id"] for o in operacoes] == [1, 2]
    assert chamadas == [None, "abc"]


def test_pedidos_avancam_o_offset_ate_o_total():
    offsets: list[int] = []

    def get_falso(caminho, params):
        offsets.append(params["offset"])
        return {"paging": {"total": 60}, "results": [{"id": params["offset"]}]}

    pedidos = extract.extrair_pedidos(get_falso, 1, AGORA)
    assert offsets == [0, 50]
    assert len(pedidos) == 2


def erro_http(status: int) -> requests.HTTPError:
    resposta = requests.Response()
    resposta.status_code = status
    return requests.HTTPError(response=resposta)


def test_estoque_404_e_ignorado():
    def get_falso(caminho):
        if "RUIM" in caminho:
            raise erro_http(404)
        return {"inventory_id": "BOM"}

    assert extract.extrair_estoque(get_falso, ["RUIM", "BOM"]) == [{"inventory_id": "BOM"}]


def test_estoque_com_outro_erro_interrompe():
    def get_falso(caminho):
        raise erro_http(403)

    with pytest.raises(requests.HTTPError):
        extract.extrair_estoque(get_falso, ["X"])
