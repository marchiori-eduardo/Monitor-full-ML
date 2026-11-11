from datetime import date
from decimal import Decimal

import pytest
import requests

from src import notify

VAZIO = {"data": date(2026, 11, 9), "ruptura": [], "critico": [], "parado": [], "indisponivel": []}


def test_dia_sem_problemas_avisa_que_esta_tudo_certo():
    mensagem = notify.montar_mensagem(VAZIO)

    assert "09/11/2026" in mensagem
    assert "✅ Nenhum item crítico hoje" in mensagem


def test_blocos_trazem_os_numeros_no_padrao_brasileiro():
    resumo = {
        **VAZIO,
        "ruptura": [{"title": "Garrafa", "avg_daily_sales": Decimal("1.5")}],
        "critico": [{"title": "Camiseta", "available_quantity": 3, "coverage_days": Decimal("2.1")}],
        "parado": [
            {"title": "Caneca", "available_quantity": 12, "days_without_sale": 45,
             "stock_value": Decimal("1234.5")}
        ],
        "indisponivel": [{"title": "Garrafa", "reason": "damaged", "quantity": 3}],
    }

    mensagem = notify.montar_mensagem(resumo, "https://exemplo.com/painel")

    assert "🔴 Ruptura (1)" in mensagem
    assert "Garrafa (vendia 1,5/dia)" in mensagem
    assert "Camiseta: 3 un., 2,1 dias de estoque" in mensagem
    assert "💤 Parado (1) — R$ 1.234,50" in mensagem
    assert "Garrafa: 3 un. (avariado)" in mensagem
    assert "✅" not in mensagem
    assert mensagem.endswith("📊 https://exemplo.com/painel")


def test_bloco_mostra_no_maximo_cinco_itens():
    itens = [{"title": f"Item {n}", "avg_daily_sales": Decimal("1")} for n in range(8)]

    mensagem = notify.montar_mensagem({**VAZIO, "ruptura": itens})

    assert "🔴 Ruptura (8)" in mensagem
    assert "Item 4" in mensagem
    assert "Item 5" not in mensagem
    assert "+3 no dashboard" in mensagem


def test_erro_de_rede_nao_vaza_o_token(monkeypatch):
    def post_quebrado(url, **kwargs):
        raise requests.ConnectionError(f"falha em {url}")

    monkeypatch.setattr(notify, "load_dotenv", lambda: None)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-secreto")
    monkeypatch.setattr(notify.requests, "post", post_quebrado)

    with pytest.raises(RuntimeError) as erro:
        notify.enviar_mensagem("123", "oi")

    assert "token-secreto" not in str(erro.value)
    assert erro.value.__cause__ is None


def test_sem_token_falha_com_mensagem_clara(monkeypatch):
    monkeypatch.setattr(notify, "load_dotenv", lambda: None)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    with pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN"):
        notify.enviar_mensagem("123", "oi")
