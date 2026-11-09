"""Roda o dbt usando a conexão do .env. Uso: python -m src.transform run"""

import logging
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

from src.load import obter_database_url

logger = logging.getLogger(__name__)

PASTA_DBT = Path(__file__).parent.parent / "dbt"


def montar_ambiente_dbt(url: str) -> dict[str, str]:
    """Separa o DATABASE_URL nas variáveis usadas no profiles.yml."""
    # o dbt não lê o .env e pede host, usuário e senha separados
    partes = urlsplit(url)
    return {
        **os.environ,
        "DBT_HOST": partes.hostname or "",
        "DBT_PORT": str(partes.port or 5432),
        "DBT_USER": unquote(partes.username or ""),
        "DBT_PASSWORD": unquote(partes.password or ""),
        "DBT_DBNAME": partes.path.lstrip("/"),
    }


def rodar_dbt(*argumentos: str) -> None:
    executavel = Path(sys.executable).parent / "dbt"  # instalado no mesmo venv do Python
    subprocess.run(
        [str(executavel), *argumentos],
        cwd=PASTA_DBT,
        env=montar_ambiente_dbt(obter_database_url()),
        check=True,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    rodar_dbt(*sys.argv[1:])
