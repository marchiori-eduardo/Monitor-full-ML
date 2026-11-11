"""Orquestra o pipeline: extrai, carrega na raw e roda o dbt.

Uso: python -m src.main --source mock (ou api).
"""

import argparse
import logging
from datetime import datetime, timezone

from src import client, extract, load, mock_api, runs, transform


def rodar_pipeline(origem: str, agora: datetime) -> None:
    usando_mock = origem == "mock"
    run_id = runs.registrar_inicio(agora, origem)
    linhas: dict[str, int] | None = None

    try:
        # Sem parênteses: guardamos a função em si, sem chamá-la.
        get_api = mock_api.get if usando_mock else client.get
        dados = extract.extrair_tudo(get_api, agora)
        linhas = {tipo: len(registros) for tipo, registros in dados.items()}

        # O backup vem antes do banco: se a carga falhar, a extração não se perde.
        # A subpasta mock evita sobrescrever o backup real do mesmo dia.
        pasta = load.PASTA_BRONZE / "mock" if usando_mock else load.PASTA_BRONZE
        load.salvar_backup(dados, agora, pasta)
        load.carregar_raw(dados, agora)

        # build recria os modelos e roda os testes na ordem das dependências;
        # se um teste falhar, os modelos que dependem dele não são atualizados.
        transform.rodar_dbt("build")
    except Exception as erro:
        # Registra a falha e relança: o programa precisa terminar com erro
        # para o agendador perceber que a execução não deu certo.
        runs.registrar_fim(run_id, "failed", linhas, f"{type(erro).__name__}: {erro}")
        raise

    runs.registrar_fim(run_id, "success", linhas)


def main() -> None:
    # argparse lê as opções passadas na linha de comando.
    parser = argparse.ArgumentParser(description="ETL do Monitor Full ML")
    parser.add_argument("--source", choices=["mock", "api"], required=True)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    # O banco e os arquivos ficam em UTC, conforme a convenção do projeto.
    rodar_pipeline(args.source, datetime.now(timezone.utc))


if __name__ == "__main__":
    main()
