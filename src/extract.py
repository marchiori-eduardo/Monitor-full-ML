"""Busca os dados na API e remove dados pessoais antes de qualquer gravação."""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import requests

logger = logging.getLogger(__name__)

# Tipo de "uma função que faz o GET": pode ser client.get ou mock_api.get.
# Em Python, funções podem ser passadas como parâmetro, como qualquer outro valor.
GetApi = Callable[..., Any]

TAMANHO_LOTE_ITENS = 20
LIMITE_PEDIDOS_POR_PAGINA = 50
# Buscar alguns dias para trás recupera o que uma execução com falha tenha perdido.
# Não duplica, porque a carga faz upsert. A API aceita no máximo 60 dias em operações.
JANELA_DIAS = 7

# Pedimos só os campos úteis, para caber nos 500 MB do banco gratuito.
ATRIBUTOS_ITEM = ",".join(
    f"body.{campo}"  # Em /items/bulk, cada atributo leva o prefixo "body.".
    for campo in (
        "id", "title", "status", "price", "currency_id", "category_id", "seller_id",
        "inventory_id", "available_quantity", "sold_quantity", "seller_custom_field",
        "variations", "date_created", "last_updated",
    )
)

# LGPD: lista do que PODE ser guardado. Se a API criar um campo novo com dado pessoal,
# ele fica de fora automaticamente, o que não aconteceria com uma lista de proibidos.
CAMPOS_PEDIDO = (
    "id", "date_created", "date_closed", "last_updated", "pack_id",
    "total_amount", "paid_amount", "currency_id", "status", "tags",
)
CAMPOS_ITEM_DO_PEDIDO = ("quantity", "unit_price", "full_unit_price", "sale_fee", "currency_id")
CAMPOS_PRODUTO_DO_PEDIDO = ("id", "title", "category_id", "variation_id", "seller_sku")


def extrair_ids_itens(get_api: GetApi, seller_id: int) -> list[str]:
    """Lista os anúncios do Full, página por página, usando scroll."""
    caminho = f"/users/{seller_id}/items/search"
    # search_type=scan funciona com qualquer quantidade, inclusive acima de 1000 itens.
    params: dict[str, Any] = {"logistic_type": "fulfillment", "search_type": "scan", "limit": 100}

    ids: list[str] = []
    while True:
        pagina = get_api(caminho, params)
        ids.extend(pagina["results"])  # extend adiciona cada elemento à lista.
        scroll_id = pagina.get("scroll_id")  # .get devolve None se a chave não existir.
        if not pagina["results"] or not scroll_id:
            return ids
        params["scroll_id"] = scroll_id


def extrair_itens(get_api: GetApi, ids: list[str]) -> list[dict]:
    """Busca os detalhes dos anúncios em lotes, com uma chamada por lote."""
    itens: list[dict] = []
    # range(início, fim, passo) dá 0, 20, 40...; ids[0:20] é o fatiamento (slice) da lista.
    for inicio in range(0, len(ids), TAMANHO_LOTE_ITENS):
        lote = ids[inicio : inicio + TAMANHO_LOTE_ITENS]
        resposta = get_api("/items/bulk", {"ids": ",".join(lote), "attributes": ATRIBUTOS_ITEM})
        for elemento in resposta:
            # Cada item tem seu próprio status, mesmo quando a chamada geral dá certo.
            if elemento.get("status_code") == 200:
                itens.append(elemento["body"])
            else:
                logger.warning("Item %s ignorado: %s", elemento.get("id"), elemento.get("status_code"))
    return itens


def listar_inventory_ids(itens: list[dict]) -> list[str]:
    """Junta os inventory_id dos anúncios e das variações, sem repetir."""
    ids: set[str] = set()  # set é uma coleção sem repetição, como o HashSet do Java.
    for item in itens:
        if item.get("inventory_id"):
            ids.add(item["inventory_id"])
        # "or []" garante uma lista vazia quando variations vier ausente ou nula.
        for variacao in item.get("variations") or []:
            if variacao.get("inventory_id"):
                ids.add(variacao["inventory_id"])
    return sorted(ids)


def extrair_estoque(get_api: GetApi, inventory_ids: list[str]) -> list[dict]:
    """Busca o estoque Full de cada inventory_id."""
    estoques: list[dict] = []
    for inventory_id in inventory_ids:
        try:
            estoques.append(get_api(f"/inventories/{inventory_id}/stock/fulfillment"))
        except requests.HTTPError as erro:
            # Um inventário inexistente não deve derrubar a coleta dos outros.
            # Qualquer outro erro é relançado, porque indica um problema de verdade.
            if erro.response.status_code != 404:
                raise
            logger.warning("Inventário %s não encontrado no Full", inventory_id)
    return estoques


def extrair_operacoes(
    get_api: GetApi, seller_id: int, inventory_ids: list[str], inicio: datetime, fim: datetime
) -> list[dict]:
    """Busca as movimentações de estoque de cada inventory_id."""
    operacoes: list[dict] = []
    for inventory_id in inventory_ids:
        params: dict[str, Any] = {
            "seller_id": seller_id,
            "inventory_id": inventory_id,
            # strftime formata uma data como texto: 2026-11-09.
            "date_from": inicio.strftime("%Y-%m-%d"),
            "date_to": fim.strftime("%Y-%m-%d"),
        }
        while True:
            pagina = get_api("/stock/fulfillment/operations/search", params)
            operacoes.extend(pagina["results"])
            scroll = pagina["paging"].get("scroll")
            # A API sinaliza o fim com scroll nulo; "not" cobre nulo e texto vazio.
            if not pagina["results"] or not scroll:
                break  # Sai só do while; o for continua no próximo inventory_id.
            params["scroll"] = scroll
    return operacoes


def remover_dados_pessoais(pedido: dict) -> dict:
    """Copia só os campos permitidos; o comprador não é copiado."""
    # Compreensão de dict: monta {campo: valor} para cada campo da lista permitida.
    limpo: dict[str, Any] = {campo: pedido.get(campo) for campo in CAMPOS_PEDIDO}
    # O id do envio liga o pedido às operações de estoque, que o informam.
    limpo["shipping_id"] = (pedido.get("shipping") or {}).get("id")
    limpo["seller_id"] = (pedido.get("seller") or {}).get("id")
    limpo["order_items"] = [
        {
            **{campo: linha.get(campo) for campo in CAMPOS_ITEM_DO_PEDIDO},  # ** copia os pares.
            "item": {campo: linha["item"].get(campo) for campo in CAMPOS_PRODUTO_DO_PEDIDO},
        }
        for linha in pedido.get("order_items") or []
    ]
    return limpo


def extrair_pedidos(get_api: GetApi, seller_id: int, inicio: datetime) -> list[dict]:
    """Busca os pedidos alterados desde a data dada, já sem dados pessoais."""
    params: dict[str, Any] = {
        "seller": seller_id,
        # Filtra por última alteração para capturar também cancelamentos de pedidos antigos.
        # A API considera só até a hora, por isso os minutos vão zerados.
        "order.date_last_updated.from": inicio.strftime("%Y-%m-%dT%H:00:00.000-00:00"),
        "limit": LIMITE_PEDIDOS_POR_PAGINA,
        "offset": 0,
    }
    pedidos: list[dict] = []
    while True:
        pagina = get_api("/orders/search", params)
        # A limpeza acontece aqui, antes de o pedido ir para qualquer outro lugar.
        pedidos.extend(remover_dados_pessoais(pedido) for pedido in pagina["results"])
        params["offset"] += LIMITE_PEDIDOS_POR_PAGINA
        if not pagina["results"] or params["offset"] >= pagina["paging"]["total"]:
            return pedidos


def extrair_tudo(get_api: GetApi, agora: datetime) -> dict[str, list[dict]]:
    """Roda todas as extrações e devolve os dados separados por tipo."""
    inicio = agora - timedelta(days=JANELA_DIAS)  # timedelta representa uma duração.
    seller_id = get_api("/users/me")["id"]

    itens = extrair_itens(get_api, extrair_ids_itens(get_api, seller_id))
    inventory_ids = listar_inventory_ids(itens)
    dados = {
        "items": itens,
        "stock": extrair_estoque(get_api, inventory_ids),
        "operations": extrair_operacoes(get_api, seller_id, inventory_ids, inicio, agora),
        "orders": extrair_pedidos(get_api, seller_id, inicio),
    }
    for tipo, registros in dados.items():
        logger.info("Extraídos %d registros de %s", len(registros), tipo)
    return dados
