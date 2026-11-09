"""Grava os dados extraídos: backup .json.gz local e tabelas raw no Postgres."""

import gzip
import json
import logging
import os
from datetime import datetime
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

logger = logging.getLogger(__name__)

PASTA_BRONZE = Path("data/bronze")

# Todas fazem upsert: ON CONFLICT atualiza a linha se a chave já existir, em vez de
# duplicar ou dar erro. É o que permite rodar duas vezes no mesmo dia (idempotência).
# Cada %s é preenchido pelo psycopg, que escapa os valores e evita SQL injection.
SQL_UPSERT = {
    "items": """
        INSERT INTO raw.items (item_id, payload, extracted_at)
        VALUES (%s, %s, %s)
        ON CONFLICT (item_id)
        DO UPDATE SET payload = EXCLUDED.payload, extracted_at = EXCLUDED.extracted_at
    """,
    "stock": """
        INSERT INTO raw.stock_snapshots (snapshot_date, inventory_id, payload, extracted_at)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (snapshot_date, inventory_id)
        DO UPDATE SET payload = EXCLUDED.payload, extracted_at = EXCLUDED.extracted_at
    """,
    "operations": """
        INSERT INTO raw.stock_operations (operation_id, payload, extracted_at)
        VALUES (%s, %s, %s)
        ON CONFLICT (operation_id)
        DO UPDATE SET payload = EXCLUDED.payload, extracted_at = EXCLUDED.extracted_at
    """,
    "orders": """
        INSERT INTO raw.orders (order_id, payload, extracted_at)
        VALUES (%s, %s, %s)
        ON CONFLICT (order_id)
        DO UPDATE SET payload = EXCLUDED.payload, extracted_at = EXCLUDED.extracted_at
    """,
}


def salvar_backup(dados: dict[str, list[dict]], agora: datetime, pasta_base: Path = PASTA_BRONZE) -> Path:
    """Salva um .json.gz por tipo em data/bronze/AAAA-MM-DD/; regravar substitui."""
    pasta = pasta_base / agora.strftime("%Y-%m-%d")
    # parents=True cria as pastas intermediárias; exist_ok=True não reclama se já existir.
    pasta.mkdir(parents=True, exist_ok=True)
    for tipo, registros in dados.items():
        # gzip.open funciona como open, mas comprime; "wt" é escrita em modo texto.
        with gzip.open(pasta / f"{tipo}.json.gz", "wt", encoding="utf-8") as arquivo:
            json.dump(registros, arquivo, ensure_ascii=False)  # Mantém os acentos legíveis.
    logger.info("Backup salvo em %s", pasta)
    return pasta


def obter_database_url() -> str:
    """Lê a conexão do .env; falha logo se ela não foi preenchida."""
    load_dotenv()
    url = os.getenv("DATABASE_URL", "")
    # "@HOST" é o texto do .env.example: sem isso, o erro seria uma falha de DNS confusa.
    if not url or "@HOST" in url:
        raise ValueError("Preencha DATABASE_URL no .env com a conexão do Supabase.")
    return url


def montar_linhas(dados: dict[str, list[dict]], agora: datetime) -> dict[str, list[tuple]]:
    """Transforma cada registro em uma tupla, na ordem das colunas do SQL."""
    # Jsonb avisa o psycopg para gravar o dict na coluna jsonb.
    # Parênteses criam uma tupla: uma sequência fixa de valores.
    return {
        "items": [(item["id"], Jsonb(item), agora) for item in dados["items"]],
        "stock": [
            (agora.date(), estoque["inventory_id"], Jsonb(estoque), agora)
            for estoque in dados["stock"]
        ],
        # str() porque essas colunas são texto: ids são identificadores, não contas.
        "operations": [(str(op["id"]), Jsonb(op), agora) for op in dados["operations"]],
        "orders": [(str(pedido["id"]), Jsonb(pedido), agora) for pedido in dados["orders"]],
    }


def carregar_raw(dados: dict[str, list[dict]], agora: datetime) -> None:
    """Grava tudo em uma única transação: ou entra tudo, ou nada."""
    # O with da conexão faz commit ao terminar bem e rollback se ocorrer uma exceção.
    with psycopg.connect(obter_database_url()) as conexao:
        with conexao.cursor() as cursor:
            for tipo, linhas in montar_linhas(dados, agora).items():
                if linhas:  # Lista vazia conta como False.
                    cursor.executemany(SQL_UPSERT[tipo], linhas)  # Roda o SQL para cada linha.
                logger.info("Gravadas %d linhas de %s", len(linhas), tipo)
