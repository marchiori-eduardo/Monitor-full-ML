"""Imita a API do Mercado Livre lendo os JSONs de tests/fixtures/.

Tem a mesma assinatura de client.get. Assim, o extract.py roda igual com mock ou
com a API real, e paginação e limpeza de dados também são exercitadas com mock.
"""

import json
from pathlib import Path
from typing import Any

# __file__ é este arquivo; .parent sobe uma pasta; a barra junta partes do caminho.
PASTA_FIXTURES = Path(__file__).parent.parent / "tests" / "fixtures"


def ler_fixture(nome: str) -> Any:
    with open(PASTA_FIXTURES / nome, encoding="utf-8") as arquivo:
        return json.load(arquivo)


def get(caminho: str, params: dict | None = None) -> Any:
    """Devolve a fixture correspondente ao endpoint pedido."""
    params = params or {}  # Se params for None, usa um dict vazio.

    if caminho == "/users/me":
        return ler_fixture("users_me.json")

    if caminho.endswith("/items/search"):
        # Como na API real, a chamada seguinte com scroll_id encerra a lista.
        if "scroll_id" in params:
            return {"results": [], "scroll_id": None}
        return ler_fixture("items_search.json")

    if caminho == "/items/bulk":
        ids = params["ids"].split(",")
        return [elemento for elemento in ler_fixture("items_bulk.json") if elemento["id"] in ids]

    if caminho.startswith("/inventories/"):
        # "/inventories/MOCK00001/stock/fulfillment" separado por "/" tem o id no índice 2.
        return ler_fixture("stock.json")[caminho.split("/")[2]]

    if caminho == "/stock/fulfillment/operations/search":
        pagina = ler_fixture("operations.json")
        pagina["results"] = [
            operacao
            for operacao in pagina["results"]
            if operacao["inventory_id"] == params["inventory_id"]
        ]
        return pagina

    if caminho == "/orders/search":
        pagina = ler_fixture("orders_search.json")
        if params.get("offset", 0) > 0:
            pagina["results"] = []
        return pagina

    raise ValueError(f"Endpoint sem fixture: {caminho}")
