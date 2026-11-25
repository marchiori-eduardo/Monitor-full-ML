"""Alertas no Telegram: resumo diário dos marts e aviso de falha do pipeline.

Uso: python -m src.notify            (só mostra a mensagem, sem enviar)
     python -m src.notify --enviar   (envia o resumo)
"""

import argparse
import logging
import os
import time
from datetime import date
from typing import Any

import psycopg
import requests
from dotenv import load_dotenv
from psycopg.rows import dict_row

from src.load import obter_database_url

logger = logging.getLogger(__name__)

TELEGRAM_URL = "https://api.telegram.org/bot{token}/sendMessage"
TIMEOUT_SEGUNDOS = 30
TENTATIVAS = 3
PAUSA_SEGUNDOS = 5  # cresce a cada tentativa: 5 s, depois 10 s
MAXIMO_POR_BLOCO = 5

# Motivos de indisponibilidade vêm em inglês da API; os que faltarem saem como vieram.
MOTIVOS = {
    "damaged": "avariado",
    "lost": "perdido",
    "withdrawal": "em retirada",
    "transfer": "em transferência",
    "internal_process": "em processo interno",
    "noFiscalCoverage": "sem cobertura fiscal",
    "not_supported": "não suportado",
}

SQL_DATA ="SELECT max(snapshot_date) AS data FROM marts.fct_stock_daily"

# Os mais vendidos primeiro: são os que mais perdem venda sem estoque.
SQL_COBERTURA = """
    SELECT product_name AS title, available_quantity, avg_daily_sales, coverage_days
    FROM marts.mart_stock_coverage
    WHERE coverage_status = %s
    ORDER BY avg_daily_sales DESC
"""

SQL_PARADO = """
    SELECT product_name AS title, available_quantity, days_without_sale, stock_value
    FROM marts.mart_stale_stock
    ORDER BY stock_value DESC NULLS LAST
"""

SQL_INDISPONIVEL = """
    SELECT product_name AS title, reason, quantity
    FROM marts.mart_unavailable_stock
    ORDER BY quantity DESC
"""


def formatar_numero(valor: Any, casas: int = 1) -> str:
    """Formata no padrão brasileiro: 1.234,5."""
    # O Python usa vírgula no milhar e ponto no decimal; o X evita trocar duas vezes.
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def buscar_resumo() -> dict[str, Any]:
    """Lê dos marts tudo o que entra na mensagem."""
    # dict_row faz cada linha vir como dict (linha["title"]) em vez de tupla.
    with psycopg.connect(obter_database_url(), row_factory=dict_row) as conexao:
        return {
            "data": conexao.execute(SQL_DATA).fetchone()["data"],
            "ruptura": conexao.execute(SQL_COBERTURA, ("ruptura",)).fetchall(),
            "critico": conexao.execute(SQL_COBERTURA, ("critico",)).fetchall(),
            "parado": conexao.execute(SQL_PARADO).fetchall(),
            "indisponivel": conexao.execute(SQL_INDISPONIVEL).fetchall(),
        }


def montar_bloco(titulo: str, linhas: list[str]) -> list[str]:
    """Título, até 5 itens e um aviso de quantos ficaram de fora."""
    bloco = [titulo] + [f"• {linha}" for linha in linhas[:MAXIMO_POR_BLOCO]]
    restantes = len(linhas) - MAXIMO_POR_BLOCO
    if restantes > 0:
        bloco.append(f"  +{restantes} no dashboard")
    return bloco + [""]  # linha em branco separa os blocos


def montar_mensagem(resumo: dict[str, Any], link_dashboard: str = "") -> str:
    """Monta o texto do resumo diário; só entram blocos que têm itens."""
    data: date | None = resumo["data"]
    partes = [f"📦 Monitor Full — {data:%d/%m/%Y}" if data else "📦 Monitor Full", ""]

    if resumo["ruptura"]:
        linhas = [
            f"{item['title']} (vendia {formatar_numero(item['avg_daily_sales'])}/dia)"
            for item in resumo["ruptura"]
        ]
        partes += montar_bloco(f"🔴 Ruptura ({len(linhas)})", linhas)

    if resumo["critico"]:
        linhas = [
            f"{item['title']}: {item['available_quantity']} un., "
            f"{formatar_numero(item['coverage_days'])} dias de estoque"
            for item in resumo["critico"]
        ]
        partes += montar_bloco(f"🟠 Crítico ({len(linhas)})", linhas)

    if resumo["parado"]:
        total = sum(item["stock_value"] or 0 for item in resumo["parado"])
        linhas = [
            f"{item['title']}: {item['available_quantity']} un., "
            f"{item['days_without_sale']} dias sem venda"
            for item in resumo["parado"]
        ]
        titulo = f"💤 Parado ({len(linhas)}) — R$ {formatar_numero(total, 2)}"
        partes += montar_bloco(titulo, linhas)

    if resumo["indisponivel"]:
        linhas = [
            f"{item['title']}: {item['quantity']} un. "
            f"({MOTIVOS.get(item['reason'], item['reason'])})"
            for item in resumo["indisponivel"]
        ]
        partes += montar_bloco(f"⚠️ Indisponível ({len(linhas)})", linhas)

    # Só o cabeçalho e a linha em branco: nenhum bloco entrou.
    if len(partes) == 2:
        partes += ["✅ Nenhum item crítico hoje", ""]

    if link_dashboard:
        partes.append(f"📊 {link_dashboard}")
    return "\n".join(partes).strip()


def enviar_mensagem(chat_id: str, texto: str) -> None:
    """Envia um texto para um chat pelo bot."""
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token or not chat_id:
        raise ValueError("Preencha TELEGRAM_BOT_TOKEN e os chat_ids no .env.")

    for tentativa in range(1, TENTATIVAS + 1):
        try:
            resposta = requests.post(
                TELEGRAM_URL.format(token=token),
                json={"chat_id": chat_id, "text": texto},
                timeout=TIMEOUT_SEGUNDOS,
            )
        except (requests.Timeout, requests.ConnectionError) as erro:
            # O erro do requests traz a URL, que contém o token: por isso
            # só o tipo do erro é guardado.
            motivo = type(erro).__name__
        except requests.RequestException as erro:
            raise RuntimeError(f"Falha ao chamar o Telegram: {type(erro).__name__}") from None
        else:
            if resposta.status_code == 200:
                logger.info("Mensagem enviada ao Telegram")
                return
            # 429 e 5xx são passageiros; outro status (400, 401...) não melhora repetindo
            if resposta.status_code != 429 and resposta.status_code < 500:
                raise RuntimeError(f"Telegram respondeu {resposta.status_code}: {resposta.text[:200]}")
            motivo = f"status {resposta.status_code}"

        if tentativa < TENTATIVAS:
            logger.warning("Telegram falhou (%s), tentativa %d de %d", motivo, tentativa, TENTATIVAS)
            time.sleep(PAUSA_SEGUNDOS * tentativa)

    # Com timeout, a mensagem pode ter chegado mesmo assim; só a resposta se perdeu.
    raise RuntimeError(f"Falha ao chamar o Telegram após {TENTATIVAS} tentativas: {motivo}")


def enviar_resumo_diario(origem: str) -> None:
    """Envia o resumo ao dono; execuções com mock vão para o chat do dev."""
    load_dotenv()
    chat = "TELEGRAM_CHAT_ID_DEV" if origem == "mock" else "TELEGRAM_CHAT_ID_OWNER"
    texto = montar_mensagem(buscar_resumo(), os.getenv("DASHBOARD_URL", ""))
    enviar_mensagem(os.getenv(chat, ""), texto)


def enviar_falha(run_id: int, erro: str) -> None:
    """Avisa o dev que a execução falhou."""
    load_dotenv()
    texto = f"❌ Pipeline falhou (execução {run_id})\n\n{erro[:500]}"
    enviar_mensagem(os.getenv("TELEGRAM_CHAT_ID_DEV", ""), texto)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Resumo diário no Telegram")
    parser.add_argument("--enviar", action="store_true", help="envia de verdade ao chat do dev")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.enviar:
        enviar_resumo_diario("mock")
    else:
        load_dotenv()
        logger.info(montar_mensagem(buscar_resumo(), os.getenv("DASHBOARD_URL", "")))
