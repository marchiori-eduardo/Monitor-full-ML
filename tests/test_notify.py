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


class RespostaFalsa:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


@pytest.fixture
def telegram(monkeypatch):
    """Prepara o envio sem rede e sem esperar as pausas entre tentativas."""
    monkeypatch.setattr(notify, "load_dotenv", lambda: None)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-secreto")
    monkeypatch.setattr(notify.time, "sleep", lambda segundos: None)


def test_erro_de_rede_nao_vaza_o_token(telegram, monkeypatch):
    def post_quebrado(url, **kwargs):
        raise requests.ConnectionError(f"falha em {url}")

    monkeypatch.setattr(notify.requests, "post", post_quebrado)

    with pytest.raises(RuntimeError) as erro:
        notify.enviar_mensagem("123", "oi")

    assert "token-secreto" not in str(erro.value)
    assert erro.value.__cause__ is None
    assert erro.value.__context__ is None


def test_timeout_tenta_de_novo_e_envia(telegram, monkeypatch):
    respostas = [requests.ReadTimeout(), requests.ReadTimeout(), RespostaFalsa(200)]

    def post(url, **kwargs):
        resposta = respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    monkeypatch.setattr(notify.requests, "post", post)

    notify.enviar_mensagem("123", "oi")

    assert respostas == []  # usou as três tentativas


def test_desiste_depois_de_tres_tentativas(telegram, monkeypatch):
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(1)
        return RespostaFalsa(502)

    monkeypatch.setattr(notify.requests, "post", post)

    with pytest.raises(RuntimeError, match="3 tentativas: status 502"):
        notify.enviar_mensagem("123", "oi")
    assert len(chamadas) == 3


def test_erro_do_pedido_nao_tenta_de_novo(telegram, monkeypatch):
    chamadas = []

    def post(url, **kwargs):
        chamadas.append(1)
        return RespostaFalsa(400, "chat not found")

    monkeypatch.setattr(notify.requests, "post", post)

    with pytest.raises(RuntimeError, match="400: chat not found"):
        notify.enviar_mensagem("123", "oi")
    assert len(chamadas) == 1


def test_sem_token_falha_com_mensagem_clara(monkeypatch):
    monkeypatch.setattr(notify, "load_dotenv", lambda: None)
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    with pytest.raises(ValueError, match="TELEGRAM_BOT_TOKEN"):
        notify.enviar_mensagem("123", "oi")
