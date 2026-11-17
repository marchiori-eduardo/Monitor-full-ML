"""Gera uma loja fictícia com histórico e grava na raw, para o dashboard ter o que mostrar.

Uso: python -m src.sintetico (opções: --dias, --semente, --sem-dbt).
Os dados saem no mesmo formato que o extract.py entrega; nenhum comprador é gerado.
"""

import argparse
import logging
import math
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

import psycopg

from src import load, transform

logger = logging.getLogger(__name__)

SELLER_ID = 999000222
PRAZO_REPOSICAO = 3  # dias entre pedir a reposição e ela chegar no Full
# peso de cada dia de um ciclo de 7: a venda sobe no meio e cai no fim
SAZONALIDADE = (1.0, 1.0, 1.05, 1.1, 1.15, 0.9, 0.8)
TAXA_VENDA = 0.12
CHANCE_CANCELADO = 0.04
DIAS_COM_INDISPONIVEL = 25  # o estoque travado aparece só nos últimos dias do histórico


@dataclass
class Perfil:
    """Como o estoque de um produto se comporta ao longo do histórico."""

    repoe: bool = True
    ponto: float = 22  # pede reposição quando o estoque cai a este tanto de dias de venda
    lote: float = 30  # tamanho da reposição, em dias de venda
    cobertura_final: float | None = None  # termina com exatamente estes dias de cobertura
    dias_zerado: int | None = None  # termina zerado há este número de dias
    pausa: tuple[int, int] | None = None  # intervalo de dias sem pedir reposição
    dias_sem_venda: int = 0  # para de vender este número de dias antes do fim
    sobra_dias: float = 0  # sem reposição: estoque que sobra no fim, em dias de venda
    sobra_unidades: int = 0  # idem, em unidades


# os perfis com fim forçado usam lotes pequenos para o estoque estar baixo na reta final
PERFIS = {
    "ok": Perfil(),
    "atencao": Perfil(ponto=7, lote=14, cobertura_final=11),
    "critico": Perfil(ponto=7, lote=14, cobertura_final=4),
    "critico_urgente": Perfil(ponto=7, lote=14, cobertura_final=2),
    "ruptura": Perfil(ponto=7, lote=14, dias_zerado=6),
    "ruptura_recente": Perfil(ponto=7, lote=14, dias_zerado=2),
    "ruptura_passada": Perfil(pausa=(10, 52)),
    "excesso": Perfil(repoe=False, sobra_dias=220),
    "parado": Perfil(repoe=False, dias_sem_venda=45, sobra_unidades=18),
    "sem_giro": Perfil(repoe=False, sobra_unidades=15),
    "esgotado": Perfil(repoe=False),
}

# (título, preço, categoria, variações); cada variação é
# (nome ou None, perfil, vendas por dia, indisponível por motivo)
CATALOGO = [
    ("Garrafa Térmica Inox 1L", 89.90, "MLB1234", [(None, "ok", 6.0, {"damaged": 3})]),
    ("Garrafa Térmica Inox 500ml", 69.90, "MLB1234", [(None, "atencao", 4.0, {})]),
    ("Copo Térmico 473ml com Tampa", 59.90, "MLB1234", [
        ("Preto", "critico", 5.0, {}),
        ("Branco", "ok", 3.0, {}),
        ("Rosa", "ruptura", 2.5, {}),
    ]),
    ("Kit 6 Potes Herméticos de Vidro", 129.90, "MLB2345", [(None, "ok", 3.0, {"damaged": 2, "lost": 1})]),
    ("Jogo de Facas Inox 6 Peças", 99.90, "MLB2345", [(None, "ruptura", 2.0, {})]),
    ("Frigideira Antiaderente 24cm", 79.90, "MLB2345", [(None, "critico", 3.5, {})]),
    ("Panela de Pressão 4,5L", 149.90, "MLB2345", [(None, "ok", 2.0, {})]),
    ("Escorredor de Louça Inox", 119.90, "MLB2345", [(None, "excesso", 0.4, {})]),
    ("Organizador de Gavetas 3 Peças", 39.90, "MLB3456", [(None, "ok", 5.0, {})]),
    ("Tábua de Corte de Bambu", 44.90, "MLB2345", [(None, "atencao", 2.5, {})]),
    ("Mop Giratório com Balde", 139.90, "MLB3456", [(None, "ruptura_passada", 2.0, {})]),
    ("Lixeira Inox 5L com Pedal", 89.90, "MLB3456", [(None, "parado", 1.0, {})]),
    ("Luminária de Mesa LED", 74.90, "MLB4567", [
        ("Branca", "ok", 2.0, {}),
        ("Preta", "parado", 0.8, {}),
    ]),
    ("Aquecedor Portátil 1500W", 199.90, "MLB4567", [(None, "parado", 0.7, {"withdrawal": 5})]),
    ("Toalha de Banho Algodão", 49.90, "MLB5678", [
        ("Azul", "ok", 3.0, {}),
        ("Cinza", "critico_urgente", 2.0, {}),
        ("Bege", "sem_giro", 0.0, {}),
        ("Verde", "esgotado", 0.0, {}),
    ]),
    ("Jogo de Lençol Casal 4 Peças", 119.90, "MLB5678", [(None, "excesso", 0.5, {"noFiscalCoverage": 12})]),
    ("Travesseiro Viscoelástico", 99.90, "MLB5678", [(None, "ok", 2.5, {})]),
    ("Kit 20 Cabides de Veludo", 54.90, "MLB3456", [(None, "ok", 4.0, {})]),
    ("Sapateira Organizadora 10 Andares", 109.90, "MLB3456", [(None, "sem_giro", 0.0, {})]),
    ("Balança de Cozinha Digital", 34.90, "MLB2345", [(None, "ok", 6.0, {"transfer": 8})]),
    ("Mixer Portátil para Café", 29.90, "MLB2345", [(None, "ruptura_recente", 4.0, {})]),
    ("Filtro de Água para Torneira", 79.90, "MLB2345", [(None, "atencao", 1.5, {})]),
    ("Kit 12 Panos de Microfibra", 39.90, "MLB3456", [(None, "ok", 4.5, {"internal_process": 2})]),
    ("Dispenser de Sabonete Automático", 69.90, "MLB3456", [(None, "ruptura_passada", 1.5, {})]),
    ("Suporte Ajustável para Notebook", 84.90, "MLB4567", [(None, "excesso", 0.3, {})]),
    ("Tapete Antiderrapante para Banheiro", 44.90, "MLB5678", [(None, "critico", 1.2, {})]),
]

SQL_ITENS_DE_OUTRA_ORIGEM = """
    SELECT count(*) FROM raw.items
    WHERE item_id NOT LIKE 'MLBSINT%' AND item_id NOT LIKE 'MLBMOCK%'
"""

# apaga só o que este gerador criou, para uma nova geração não se misturar com a anterior
SQL_LIMPEZA = (
    "DELETE FROM raw.items WHERE item_id LIKE 'MLBSINT%'",
    "DELETE FROM raw.stock_snapshots WHERE inventory_id LIKE 'SINT%'",
    "DELETE FROM raw.stock_operations WHERE payload ->> 'inventory_id' LIKE 'SINT%'",
    f"DELETE FROM raw.orders WHERE payload ->> 'seller_id' = '{SELLER_ID}'",
)


def sortear_procura(sorteio: random.Random, media: float) -> int:
    """Sorteia quantas unidades foram procuradas em um dia (distribuição de Poisson)."""
    if media <= 0:
        return 0
    limite = math.exp(-media)
    unidades = 0
    acumulado = sorteio.random()
    while acumulado > limite:
        unidades += 1
        acumulado *= sorteio.random()
    return unidades


def simular(perfil: Perfil, venda_dia: float, dias: int, sorteio: random.Random) -> dict:
    """Simula o estoque dia a dia: foto de manhã, vendas durante o dia, reposições.

    Devolve as fotos (disponível no início de cada dia), as vendas de cada dia
    e as chegadas de reposição como (dia, quantidade, saldo depois).
    """
    ultimo = dias - 1  # no último dia só existe a foto, como numa execução de manhã
    fim_das_vendas = ultimo - perfil.dias_sem_venda
    procura = [
        sortear_procura(sorteio, venda_dia * SAZONALIDADE[dia % 7]) if dia < fim_das_vendas else 0
        for dia in range(ultimo)
    ]

    if perfil.repoe:
        disponivel = round((perfil.ponto + perfil.lote / 2) * venda_dia)
    else:
        disponivel = sum(procura) + round(perfil.sobra_dias * venda_dia) + perfil.sobra_unidades

    # nos perfis com fim forçado, a última reposição chega neste dia, já na medida certa
    tem_fim_forcado = perfil.cobertura_final is not None or perfil.dias_zerado is not None
    dia_do_ajuste = ultimo - 30 if tem_fim_forcado else None

    fotos: list[int] = []
    vendas: list[int] = []
    chegadas: list[tuple[int, int, int]] = []
    pendente: tuple[int, int] | None = None  # (dia da chegada, quantidade)

    for dia in range(dias):
        if pendente and pendente[0] == dia:
            disponivel += pendente[1]
            chegadas.append((dia, pendente[1], disponivel))
            pendente = None

        if dia == dia_do_ajuste:
            if perfil.dias_zerado is not None:
                # o suficiente para vender até zerar, e nada mais
                necessario = sum(procura[dia : ultimo - perfil.dias_zerado + 1])
            else:
                # mesma conta do mart: vendas da janela de 30 dias, divididas por 30
                media_real = sum(procura[ultimo - 29 : ultimo]) / 30
                necessario = sum(procura[dia:ultimo]) + round(perfil.cobertura_final * media_real)
            if necessario > disponivel:
                chegadas.append((dia, necessario - disponivel, necessario))
                disponivel = necessario

        fotos.append(disponivel)
        if dia == ultimo:
            break

        vendido = min(procura[dia], disponivel)
        disponivel -= vendido
        vendas.append(vendido)

        em_pausa = perfil.pausa is not None and perfil.pausa[0] <= dia < perfil.pausa[1]
        antes_do_ajuste = dia_do_ajuste is None or dia + PRAZO_REPOSICAO < dia_do_ajuste
        if perfil.repoe and pendente is None and not em_pausa and antes_do_ajuste:
            if disponivel <= perfil.ponto * venda_dia:
                pendente = (dia + PRAZO_REPOSICAO, max(1, round(perfil.lote * venda_dia)))

    return {"fotos": fotos, "vendas": vendas, "chegadas": chegadas}


def montar_inventarios(dias: int, sorteio: random.Random) -> list[dict]:
    """Abre o catálogo em inventários (um por anúncio ou variação) já simulados."""
    inventarios: list[dict] = []
    for numero, (titulo, preco, categoria, variacoes) in enumerate(CATALOGO, start=1):
        for nome, perfil, venda_dia, indisponivel in variacoes:
            ordem = len(inventarios) + 1
            inventarios.append(
                {
                    "inventory_id": f"SINT{ordem:05d}",
                    "item_id": f"MLBSINT{numero:04d}",
                    "variation_id": 5000 + ordem if nome else None,
                    "variacao": nome,
                    "titulo": titulo,
                    "preco": preco,
                    "categoria": categoria,
                    "sku": f"SKU-{numero:03d}",
                    "indisponivel": indisponivel,
                    **simular(PERFIS[perfil], venda_dia, dias, sorteio),
                }
            )
    return inventarios


def montar_itens(inventarios: list[dict], inicio: date) -> list[dict]:
    """Monta os anúncios no formato do /items/bulk, juntando as variações de cada um."""
    itens: dict[str, dict] = {}
    for inv in inventarios:
        item = itens.setdefault(
            inv["item_id"],
            {
                "id": inv["item_id"],
                "title": inv["titulo"],
                "status": "active",
                "price": inv["preco"],
                "currency_id": "BRL",
                "category_id": inv["categoria"],
                "seller_id": SELLER_ID,
                "inventory_id": None,
                "available_quantity": 0,
                "sold_quantity": 0,
                "seller_custom_field": inv["sku"],
                "variations": [],
                "date_created": f"{inicio - timedelta(days=200)}T12:00:00.000Z",
                "last_updated": f"{inicio + timedelta(days=len(inv['fotos']) - 1)}T10:00:00.000Z",
            },
        )
        item["available_quantity"] += inv["fotos"][-1]
        item["sold_quantity"] += sum(inv["vendas"])
        if inv["variation_id"] is None:
            item["inventory_id"] = inv["inventory_id"]
        else:
            item["variations"].append(
                {
                    "id": inv["variation_id"],
                    "inventory_id": inv["inventory_id"],
                    "available_quantity": inv["fotos"][-1],
                    "attribute_combinations": [{"id": "COLOR", "name": "Cor", "value_name": inv["variacao"]}],
                }
            )
    return list(itens.values())


def montar_estoque_do_dia(inventarios: list[dict], dia: int, dias: int) -> list[dict]:
    """Monta a foto de um dia no formato do /inventories/{id}/stock/fulfillment."""
    estoques = []
    for inv in inventarios:
        travado = inv["indisponivel"] if dia >= dias - DIAS_COM_INDISPONIVEL else {}
        disponivel = inv["fotos"][dia]
        estoques.append(
            {
                "inventory_id": inv["inventory_id"],
                "total": disponivel + sum(travado.values()),
                "available_quantity": disponivel,
                "not_available_quantity": sum(travado.values()),
                "not_available_detail": [
                    {"status": motivo, "quantity": quantidade} for motivo, quantidade in travado.items()
                ],
                "external_references": [
                    {"type": "item", "id": inv["item_id"], "variation_id": inv["variation_id"]}
                ],
            }
        )
    return estoques


def montar_operacoes(inventarios: list[dict], inicio: date) -> list[dict]:
    """Cada chegada de reposição vira uma entrada (INBOUND_RECEPTION) no Full."""
    operacoes = []
    for inv in inventarios:
        for dia, quantidade, saldo in inv["chegadas"]:
            operacoes.append(
                {
                    "id": 800000000 + len(operacoes) + 1,
                    "seller_id": SELLER_ID,
                    "inventory_id": inv["inventory_id"],
                    "date_created": f"{inicio + timedelta(days=dia)}T09:00:00Z",
                    "type": "INBOUND_RECEPTION",
                    "detail": {"available_quantity": quantidade, "not_available_detail": []},
                    "result": {
                        "total": saldo,
                        "available_quantity": saldo,
                        "not_available_quantity": 0,
                        "not_available_detail": [],
                    },
                    "external_references": [{"type": "inbound_id", "value": f"{len(operacoes) + 1:04d}"}],
                }
            )
    return operacoes


def montar_pedido(numero: int, inv: dict, dia: date, quantidade: int, status: str, sorteio: random.Random) -> dict:
    """Monta um pedido já no formato limpo do extract.py (sem comprador)."""
    # horário comercial de Brasília; o mart converte para achar o dia da venda
    momento = datetime.combine(dia, time(sorteio.randint(8, 21), sorteio.randint(0, 59), sorteio.randint(0, 59)))
    criado = f"{momento:%Y-%m-%dT%H:%M:%S}.000-03:00"
    total = round(inv["preco"] * quantidade, 2)
    pago = status == "paid"
    return {
        "id": 5000000000000000 + numero,
        "date_created": criado,
        "date_closed": criado if pago else None,
        "last_updated": criado,
        "pack_id": None,
        "total_amount": total,
        "paid_amount": total if pago else 0,
        "currency_id": "BRL",
        "status": status,
        "tags": [status],
        "shipping_id": 7000000000 + numero if pago else None,
        "seller_id": SELLER_ID,
        "order_items": [
            {
                "quantity": quantidade,
                "unit_price": inv["preco"],
                "full_unit_price": inv["preco"],
                "sale_fee": round(inv["preco"] * TAXA_VENDA, 2),
                "currency_id": "BRL",
                "item": {
                    "id": inv["item_id"],
                    "title": inv["titulo"],
                    "category_id": inv["categoria"],
                    "variation_id": inv["variation_id"],
                    "seller_sku": inv["sku"],
                },
            }
        ],
    }


def montar_pedidos(inventarios: list[dict], inicio: date, sorteio: random.Random) -> list[dict]:
    """Divide as vendas de cada dia em pedidos de 1 a 3 unidades."""
    pedidos: list[dict] = []
    for inv in inventarios:
        for dia, vendido in enumerate(inv["vendas"]):
            data = inicio + timedelta(days=dia)
            restante = vendido
            while restante > 0:
                quantidade = min(restante, sorteio.choices((1, 2, 3), weights=(80, 15, 5))[0])
                pedidos.append(montar_pedido(len(pedidos) + 1, inv, data, quantidade, "paid", sorteio))
                restante -= quantidade
                # pedido cancelado não mexe no estoque; serve para a regra "só pago conta"
                if sorteio.random() < CHANCE_CANCELADO:
                    pedidos.append(montar_pedido(len(pedidos) + 1, inv, data, 1, "cancelled", sorteio))
    return pedidos


def gerar(fim: date, dias: int = 90, semente: int = 42) -> dict:
    """Gera a loja inteira: anúncios, pedidos, operações e uma foto de estoque por dia.

    A mesma semente gera sempre a mesma loja; mudar o fim só desloca as datas.
    """
    sorteio = random.Random(semente)
    inicio = fim - timedelta(days=dias - 1)
    inventarios = montar_inventarios(dias, sorteio)
    return {
        "items": montar_itens(inventarios, inicio),
        "orders": montar_pedidos(inventarios, inicio, sorteio),
        "operations": montar_operacoes(inventarios, inicio),
        "stock_por_dia": {
            inicio + timedelta(days=dia): montar_estoque_do_dia(inventarios, dia, dias) for dia in range(dias)
        },
    }


def montar_linhas(dados: dict, agora: datetime) -> dict[str, list[tuple]]:
    """Reaproveita o load.montar_linhas; só o estoque entra uma vez para cada dia."""
    linhas = load.montar_linhas(
        {"items": dados["items"], "stock": [], "operations": dados["operations"], "orders": dados["orders"]},
        agora,
    )
    vazio = {"items": [], "operations": [], "orders": []}
    for dia, estoques in dados["stock_por_dia"].items():
        # a data da foto sai do momento da extração, então cada dia ganha o seu
        momento = datetime.combine(dia, time(10, 40), tzinfo=timezone.utc)
        linhas["stock"] += load.montar_linhas({**vazio, "stock": estoques}, momento)["stock"]
    return linhas


def carregar(dados: dict, agora: datetime) -> None:
    """Troca os dados sintéticos antigos pelos novos, em uma única transação."""
    linhas = montar_linhas(dados, agora)
    with psycopg.connect(load.obter_database_url()) as conexao:
        with conexao.cursor() as cursor:
            cursor.execute(SQL_ITENS_DE_OUTRA_ORIGEM)
            if cursor.fetchone()[0] > 0:
                raise RuntimeError("A raw já tem anúncios de uma loja real; os dados sintéticos não entram junto.")
            for sql in SQL_LIMPEZA:
                cursor.execute(sql)
            for tipo, registros in linhas.items():
                cursor.executemany(load.SQL_UPSERT[tipo], registros)
                logger.info("Gravadas %d linhas de %s", len(registros), tipo)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera dados sintéticos e grava na raw")
    parser.add_argument("--dias", type=int, default=90, help="tamanho do histórico")
    parser.add_argument("--semente", type=int, default=42, help="muda a loja gerada")
    parser.add_argument("--sem-dbt", action="store_true", help="só carrega a raw, sem rodar o dbt")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    agora = datetime.now(timezone.utc)
    carregar(gerar(agora.date(), args.dias, args.semente), agora)
    if not args.sem_dbt:
        transform.rodar_dbt("build")


if __name__ == "__main__":
    main()
