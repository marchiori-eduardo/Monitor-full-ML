"""Cliente HTTP único: toda chamada de dados à API do Mercado Livre passa por aqui.

Concentra em um lugar só o que toda chamada precisa: token, timeout e retry.
"""

import logging
import time
from typing import Any

import requests

from src.auth import API_URL, TIMEOUT_SEGUNDOS, obter_access_token

logger = logging.getLogger(__name__)

MAX_TENTATIVAS = 5


def status_temporario(status: int) -> bool:
    """429 (muitas chamadas) e 5xx (falha do servidor) costumam passar se esperarmos."""
    return status == 429 or status >= 500


def calcular_espera(tentativa: int, resposta: requests.Response | None) -> int:
    """Devolve quantos segundos esperar antes de tentar de novo."""
    # A API pode dizer quanto esperar no cabeçalho Retry-After. Se disser, obedecemos.
    # O "resposta is not None" evita erro nas falhas de rede, em que não há resposta.
    if resposta is not None and resposta.headers.get("Retry-After", "").isdigit():
        return int(resposta.headers["Retry-After"])
    # Backoff exponencial: ** é potência, então as esperas são 1s, 2s, 4s, 8s.
    return 2**tentativa


# "dict | None" significa: pode ser um dict ou None. O "= None" torna o parâmetro opcional.
# Any é usado porque a resposta pode ser um dict ou uma lista, dependendo do endpoint.
def get(caminho: str, params: dict | None = None) -> Any:
    """Faz um GET na API e devolve o JSON; só falha depois de esgotar as tentativas."""
    url = f"{API_URL}{caminho}"

    for tentativa in range(MAX_TENTATIVAS):
        ultima_tentativa = tentativa == MAX_TENTATIVAS - 1
        resposta = None
        try:
            resposta = requests.get(
                url,
                # O token é pedido a cada tentativa, porque uma execução longa pode
                # passar do horário de expiração. Ele só é renovado quando precisa.
                headers={"Authorization": f"Bearer {obter_access_token()}"},
                params=params,  # O requests monta o ?chave=valor da URL.
                timeout=TIMEOUT_SEGUNDOS,
            )
        # Timeout e falha de conexão não têm status: chegam como exceções.
        except (requests.Timeout, requests.ConnectionError) as erro:
            if ultima_tentativa:
                raise  # raise sozinho relança a mesma exceção que foi capturada.
            motivo = type(erro).__name__  # Nome da classe do erro, como "Timeout".
        else:
            # O bloco else do try só roda se nenhuma exceção aconteceu.
            if not status_temporario(resposta.status_code) or ultima_tentativa:
                if not resposta.ok:
                    # O corpo costuma explicar o motivo; raise_for_status só traz o status.
                    logger.error("Erro %s em %s: %s", resposta.status_code, caminho, resposta.text)
                resposta.raise_for_status()
                return resposta.json()
            motivo = f"status {resposta.status_code}"

        espera = calcular_espera(tentativa, resposta)
        # Registra caminho e motivo; o token nunca entra no log.
        logger.warning(
            "%s em %s; tentativa %d de %d, nova chamada em %ds",
            motivo, caminho, tentativa + 1, MAX_TENTATIVAS, espera,
        )
        time.sleep(espera)

    # Nunca chega aqui: a última tentativa sempre retorna ou gera uma exceção.
    raise RuntimeError("Fim inesperado do loop de tentativas.")
