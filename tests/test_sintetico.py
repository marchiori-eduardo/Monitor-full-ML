import random
from datetime import date, datetime, timedelta, timezone

from src import sintetico

FIM = date(2026, 11, 13)
DIAS = 90
DADOS = sintetico.gerar(FIM, DIAS)


def classificar(disponivel: int, vendas_30d: int) -> str:
    """Mesma regra do mart_stock_coverage, com os limites do dbt_project.yml."""
    media = vendas_30d / 30
    if media == 0:
        return "sem_venda"
    if disponivel == 0:
        return "ruptura"
    cobertura = disponivel / media
    if cobertura < 7:
        return "critico"
    if cobertura < 15:
        return "atencao"
    if cobertura > 90:
        return "excesso"
    return "ok"


def vendas_pagas_por_inventario(desde: date) -> dict[str, int]:
    """Soma as unidades dos pedidos pagos a partir de uma data, por inventário."""
    inventario_de = {}
    for item in DADOS["items"]:
        if item["inventory_id"]:
            inventario_de[(item["id"], None)] = item["inventory_id"]
        for variacao in item["variations"]:
            inventario_de[(item["id"], variacao["id"])] = variacao["inventory_id"]

    vendas: dict[str, int] = {}
    for pedido in DADOS["orders"]:
        if pedido["status"] != "paid" or date.fromisoformat(pedido["date_created"][:10]) < desde:
            continue
        linha = pedido["order_items"][0]
        inventario = inventario_de[(linha["item"]["id"], linha["item"]["variation_id"])]
        vendas[inventario] = vendas.get(inventario, 0) + linha["quantity"]
    return vendas


def test_mesma_semente_gera_a_mesma_loja():
    assert sintetico.gerar(FIM, DIAS) == DADOS


def test_mudar_o_fim_so_desloca_as_datas():
    outro = sintetico.gerar(FIM + timedelta(days=5), DIAS)

    assert list(outro["stock_por_dia"].values()) == list(DADOS["stock_por_dia"].values())
    assert max(outro["stock_por_dia"]) == FIM + timedelta(days=5)


def test_uma_foto_por_inventario_em_cada_dia():
    inventarios = sum(len(variacoes) for _, _, _, variacoes in sintetico.CATALOGO)

    assert len(DADOS["stock_por_dia"]) == DIAS
    assert max(DADOS["stock_por_dia"]) == FIM
    assert all(len(estoques) == inventarios for estoques in DADOS["stock_por_dia"].values())


def test_estoque_nunca_fica_negativo_e_o_total_fecha():
    for estoques in DADOS["stock_por_dia"].values():
        for estoque in estoques:
            assert estoque["available_quantity"] >= 0
            assert estoque["total"] == estoque["available_quantity"] + estoque["not_available_quantity"]
            assert estoque["not_available_quantity"] == sum(d["quantity"] for d in estoque["not_available_detail"])


def test_pedidos_nao_tem_dados_de_comprador():
    campos_permitidos = {
        "id", "date_created", "date_closed", "last_updated", "pack_id", "total_amount", "paid_amount",
        "currency_id", "status", "tags", "shipping_id", "seller_id", "order_items",
    }
    assert all(set(pedido) == campos_permitidos for pedido in DADOS["orders"])


def test_nao_ha_venda_no_dia_da_ultima_foto():
    assert max(pedido["date_created"][:10] for pedido in DADOS["orders"]) == str(FIM - timedelta(days=1))


def test_ultima_foto_tem_todos_os_status_de_cobertura():
    vendas = vendas_pagas_por_inventario(FIM - timedelta(days=29))
    status = [
        classificar(estoque["available_quantity"], vendas.get(estoque["inventory_id"], 0))
        for estoque in DADOS["stock_por_dia"][FIM]
    ]

    assert set(status) == {"ruptura", "sem_venda", "critico", "atencao", "ok", "excesso"}
    # os casos que pedem ação precisam aparecer mais de uma vez para encher o dashboard
    assert status.count("ruptura") >= 3
    assert status.count("critico") >= 3
    assert status.count("atencao") >= 3


def test_ha_estoque_parado_e_estoque_indisponivel():
    vendas =vendas_pagas_por_inventario(FIM - timedelta(days=DIAS))
    recentes = vendas_pagas_por_inventario(FIM - timedelta(days=30))
    parados = [
        estoque
        for estoque in DADOS["stock_por_dia"][FIM]
        if estoque["available_quantity"] > 0
        and estoque["inventory_id"] in vendas
        and estoque["inventory_id"] not in recentes
    ]
    indisponiveis = [e for e in DADOS["stock_por_dia"][FIM] if e["not_available_quantity"] > 0]

    assert len(parados) >= 3
    assert len(indisponiveis) >= 5


def test_perfil_de_ruptura_termina_zerado_pelos_dias_pedidos():
    perfil = sintetico.Perfil(ponto=7, lote=14, dias_zerado=6)

    resultado = sintetico.simular(perfil, 3.0, DIAS, random.Random(1))

    assert resultado["fotos"][-6:] == [0] * 6
    assert resultado["fotos"][-7] > 0


def test_montar_linhas_cria_uma_linha_de_estoque_por_dia_e_inventario():
    agora = datetime(2026, 11, 13, 13, 0, tzinfo=timezone.utc)

    linhas = sintetico.montar_linhas(DADOS, agora)

    assert len(linhas["stock"]) == DIAS * len(DADOS["stock_por_dia"][FIM])
    assert {linha[0] for linha in linhas["stock"]} == set(DADOS["stock_por_dia"])
    assert len(linhas["items"]) == len(sintetico.CATALOGO)
    assert len(linhas["orders"]) == len(DADOS["orders"])
