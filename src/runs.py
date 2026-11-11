"""Registra cada execução do pipeline em ops.etl_runs."""

import logging
from datetime import datetime, timezone

import psycopg
from psycopg.types.json import Jsonb

from src.load import obter_database_url

logger = logging.getLogger(__name__)

TAMANHO_MAXIMO_ERRO = 2000

SQL_INICIO = """
    INSERT INTO ops.etl_runs (started_at, status, source)
    VALUES (%s, 'running', %s)
    RETURNING run_id
"""

SQL_FIM = """
    UPDATE ops.etl_runs
    SET finished_at = %s, status = %s, rows_extracted = %s, error = %s
    WHERE run_id = %s
"""


def registrar_inicio(agora: datetime, origem: str) -> int:
    """Cria a linha da execução como 'running' e devolve o run_id."""
    # Conexão própria, separada da carga: o registro precisa ficar gravado
    # mesmo quando a transação da carga for desfeita por um erro.
    with psycopg.connect(obter_database_url()) as conexao:
        # RETURNING devolve o id gerado pelo banco; fetchone lê essa única linha.
        run_id = conexao.execute(SQL_INICIO, (agora, origem)).fetchone()[0]
    logger.info("Execução %d iniciada", run_id)
    return run_id


def registrar_fim(
    run_id: int, status: str, linhas: dict[str, int] | None = None, erro: str | None = None
) -> None:
    """Fecha a execução com 'success' ou 'failed'."""
    if erro:
        erro = erro[:TAMANHO_MAXIMO_ERRO]  # mensagens de erro podem ser enormes
    fim = datetime.now(timezone.utc)
    # Jsonb(None) gravaria o texto "null"; o None puro vira NULL de verdade.
    contagens = Jsonb(linhas) if linhas is not None else None
    with psycopg.connect(obter_database_url()) as conexao:
        conexao.execute(SQL_FIM, (fim, status, contagens, erro, run_id))
    logger.info("Execução %d finalizada: %s", run_id, status)
