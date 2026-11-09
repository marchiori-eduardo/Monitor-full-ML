import json

import pytest
import requests

from src import client


def criar_resposta(status: int, corpo: object = None, cabecalhos: dict | None = None) -> requests.Response:
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = json.dumps(corpo).encode()
    resposta.headers.update(cabecalhos or {})
    return resposta


@pytest.fixture
def esperas(monkeypatch):
    """Evita o token real e as pausas reais, e guarda as esperas pedidas."""
    pausas: list[int] = []
    monkeypatch.setattr(client, "obter_access_token", lambda: "token-falso")
    monkeypatch.setattr(client.time, "sleep", pausas.append)
    return pausas


def simular_respostas(monkeypatch, sequencia: list) -> list[dict]:
    """Faz o requests.get devolver a sequência dada; exceções são lançadas."""
    chamadas: list[dict] = []
    restantes = iter(sequencia)

    def get_falso(url, **kwargs):
        chamadas.append({"url": url, **kwargs})
        proximo = next(restantes)
        if isinstance(proximo, Exception):
            raise proximo
        return proximo

    monkeypatch.setattr(client.requests, "get", get_falso)
    return chamadas


def test_sucesso_envia_token_params_e_timeout(monkeypatch, esperas):
    chamadas = simular_respostas(monkeypatch, [criar_resposta(200, {"id": 1})])

    assert client.get("/users/me", {"a": 1}) == {"id": 1}
    assert chamadas[0]["url"] == "https://api.mercadolibre.com/users/me"
    assert chamadas[0]["headers"]["Authorization"] == "Bearer token-falso"
    assert chamadas[0]["params"] == {"a": 1}
    assert chamadas[0]["timeout"] > 0
    assert esperas == []


@pytest.mark.parametrize("status", [429, 500, 503])
def test_status_temporario_tenta_de_novo(monkeypatch, esperas, status):
    chamadas = simular_respostas(monkeypatch, [criar_resposta(status), criar_resposta(200, {"ok": True})])

    assert client.get("/x") == {"ok": True}
    assert len(chamadas) == 2
    assert esperas == [1]


def test_backoff_dobra_a_cada_tentativa(monkeypatch, esperas):
    falhas = [criar_resposta(503) for _ in range(3)]
    simular_respostas(monkeypatch, [*falhas, criar_resposta(200, {})])

    client.get("/x")
    assert esperas == [1, 2, 4]


def test_respeita_retry_after(monkeypatch, esperas):
    simular_respostas(
        monkeypatch,
        [criar_resposta(429, cabecalhos={"Retry-After": "30"}), criar_resposta(200, {})],
    )

    client.get("/x")
    assert esperas == [30]


def test_erro_definitivo_nao_tenta_de_novo(monkeypatch, esperas):
    chamadas = simular_respostas(monkeypatch, [criar_resposta(404, {"error": "not_found"})])

    with pytest.raises(requests.HTTPError):
        client.get("/x")
    assert len(chamadas) == 1
    assert esperas == []


def test_esgotar_tentativas_gera_erro(monkeypatch, esperas):
    chamadas = simular_respostas(monkeypatch, [criar_resposta(500) for _ in range(client.MAX_TENTATIVAS)])

    with pytest.raises(requests.HTTPError):
        client.get("/x")
    assert len(chamadas) == client.MAX_TENTATIVAS


@pytest.mark.parametrize("erro", [requests.Timeout(), requests.ConnectionError()])
def test_falha_de_rede_tenta_de_novo(monkeypatch, esperas, erro):
    chamadas = simular_respostas(monkeypatch, [erro, criar_resposta(200, {"ok": True})])

    assert client.get("/x") == {"ok": True}
    assert len(chamadas) == 2


def test_falha_de_rede_persistente_relanca_o_erro(monkeypatch, esperas):
    simular_respostas(monkeypatch, [requests.Timeout() for _ in range(client.MAX_TENTATIVAS)])

    with pytest.raises(requests.Timeout):
        client.get("/x")
