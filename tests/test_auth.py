import json
import time
from datetime import datetime, timezone

import pytest
import requests

from src import auth
from src.auth_inicial import calcular_code_challenge, extrair_code, montar_url_autorizacao

CONFIG = {
    "ML_CLIENT_ID": "id-falso",
    "ML_CLIENT_SECRET": "segredo-falso",
    "ML_REDIRECT_URI": "https://google.com",
}


def criar_resposta(status: int, corpo: dict) -> requests.Response:
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = json.dumps(corpo).encode()
    return resposta


@pytest.fixture
def banco_tokens(monkeypatch):
    """Troca a tabela ops.ml_tokens por um dict em memória."""
    guardado: dict = {}

    def salvar_falso(tokens):
        guardado.clear()
        guardado.update(tokens)

    monkeypatch.setattr(auth, "salvar_tokens", salvar_falso)
    monkeypatch.setattr(auth, "carregar_tokens", lambda: dict(guardado))
    return guardado


class ConexaoFalsa:
    """Imita a conexão do psycopg: guarda o que foi executado e devolve uma linha fixa."""

    def __init__(self, linha=None):
        self.linha = linha
        self.executados: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *erro):
        return False

    def execute(self, sql, parametros=None):
        self.executados.append((sql, parametros))
        return self

    def fetchone(self):
        return self.linha


@pytest.fixture
def conexao_falsa(monkeypatch):
    conexao = ConexaoFalsa()
    monkeypatch.setattr(auth, "obter_database_url", lambda: "url-falsa")
    monkeypatch.setattr(auth.psycopg, "connect", lambda url: conexao)
    return conexao


def test_salvar_tokens_faz_upsert_com_a_expiracao_em_utc(conexao_falsa):
    auth.salvar_tokens({"access_token": "a", "refresh_token": "r", "expira_em": 1_800_000_000})

    sql, (access, refresh, expira) = conexao_falsa.executados[0]
    assert "ON CONFLICT" in sql
    assert (access, refresh) == ("a", "r")
    assert expira == datetime(2027, 1, 15, 8, 0, tzinfo=timezone.utc)


def test_carregar_tokens_devolve_a_expiracao_em_segundos(conexao_falsa):
    conexao_falsa.linha = ("a", "r", datetime(2027, 1, 15, 8, 0, tzinfo=timezone.utc))

    assert auth.carregar_tokens() == {
        "access_token": "a",
        "refresh_token": "r",
        "expira_em": 1_800_000_000,
    }


def test_banco_sem_tokens_orienta_a_rodar_a_autorizacao(conexao_falsa):
    with pytest.raises(ValueError, match="auth_inicial"):
        auth.carregar_tokens()


@pytest.fixture
def api_falsa(monkeypatch):
    """Substitui o POST real e guarda o que foi enviado."""
    enviados = []

    def post_falso(url, data, timeout):
        enviados.append(data)
        return criar_resposta(
            200,
            {"access_token": "novo-access", "refresh_token": "novo-refresh", "expires_in": 21600},
        )

    monkeypatch.setattr(auth.requests, "post", post_falso)
    return enviados


def test_url_codifica_o_redirect_uri_e_envia_pkce():
    url = montar_url_autorizacao("123", "https://google.com", "desafio")
    assert "redirect_uri=https%3A%2F%2Fgoogle.com" in url
    assert "client_id=123" in url
    assert "response_type=code" in url
    assert "code_challenge=desafio" in url
    assert "code_challenge_method=S256" in url


@pytest.mark.parametrize(
    "colado",
    [
        "TG-123-456",
        "  TG-123-456\n",
        "TG-123-456&zx=999",
        "https://www.google.com/?code=TG-123-456",
        "https://www.google.com/?code=TG-123-456&zx=999",
        "https://www.google.com/?zx=999&code=TG-123-456",
    ],
)
def test_extrair_code_aceita_o_que_for_colado(colado):
    assert extrair_code(colado) == "TG-123-456"


def test_code_challenge_segue_exemplo_da_rfc_7636():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert calcular_code_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


@pytest.fixture
def env_completo(monkeypatch):
    """Preenche as variáveis com valores falsos e impede a leitura do .env real."""
    monkeypatch.setattr(auth, "load_dotenv", lambda: None)
    for nome, valor in CONFIG.items():
        monkeypatch.setenv(nome, valor)


def test_config_devolve_variaveis_preenchidas(env_completo):
    assert auth.carregar_config() == CONFIG


def test_config_falha_se_faltar_variavel(env_completo, monkeypatch):
    monkeypatch.delenv("ML_CLIENT_ID")
    with pytest.raises(ValueError, match="ML_CLIENT_ID"):
        auth.carregar_config()


def test_config_falha_se_variavel_estiver_vazia(env_completo, monkeypatch):
    monkeypatch.setenv("ML_CLIENT_SECRET", "")
    with pytest.raises(ValueError, match="ML_CLIENT_SECRET"):
        auth.carregar_config()


def test_erro_de_config_nao_mostra_valores_secretos(env_completo, monkeypatch):
    monkeypatch.setenv("ML_CLIENT_ID", "")
    with pytest.raises(ValueError) as erro:
        auth.carregar_config()
    assert CONFIG["ML_CLIENT_SECRET"] not in str(erro.value)


def test_troca_code_envia_campos_e_calcula_expiracao(api_falsa):
    tokens = auth.trocar_code_por_tokens("TG-123", "verificador", CONFIG)
    assert api_falsa[0]["grant_type"] == "authorization_code"
    assert api_falsa[0]["code"] == "TG-123"
    assert api_falsa[0]["code_verifier"] == "verificador"
    assert tokens["expira_em"] == pytest.approx(time.time() + 21600, abs=5)


def test_sem_refresh_token_gera_erro(monkeypatch):
    monkeypatch.setattr(
        auth.requests,
        "post",
        lambda url, data, timeout: criar_resposta(200, {"access_token": "a", "expires_in": 1}),
    )
    with pytest.raises(ValueError, match="offline_access"):
        auth.renovar_token("antigo", CONFIG)


def test_erro_http_e_propagado(monkeypatch):
    monkeypatch.setattr(
        auth.requests,
        "post",
        lambda url, data, timeout: criar_resposta(400, {"error": "invalid_grant"}),
    )
    with pytest.raises(requests.HTTPError):
        auth.renovar_token("antigo", CONFIG)


def test_token_valido_nao_renova(banco_tokens, api_falsa):
    auth.salvar_tokens({"access_token": "atual", "expira_em": int(time.time()) + 3600})
    assert auth.obter_access_token() == "atual"
    assert api_falsa == []


def test_token_expirado_renova_e_salva_novo_refresh(banco_tokens, api_falsa, monkeypatch):
    monkeypatch.setattr(auth, "carregar_config", lambda: CONFIG)
    auth.salvar_tokens(
        {"access_token": "velho", "refresh_token": "velho-refresh", "expira_em": 0}
    )

    assert auth.obter_access_token() == "novo-access"
    assert api_falsa[0]["refresh_token"] == "velho-refresh"
    assert auth.carregar_tokens()["refresh_token"] == "novo-refresh"
