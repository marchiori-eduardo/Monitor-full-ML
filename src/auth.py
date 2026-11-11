"""Cuida dos tokens do Mercado Livre: pede, renova, salva e lê de ops.ml_tokens.

Há dois tokens:
- access_token: vai em toda chamada à API e dura cerca de 6h.
- refresh_token: serve só para gerar um novo par de tokens quando o access expira.
"""

import logging
import os
import time
from datetime import datetime, timezone

import psycopg
import requests
from dotenv import load_dotenv

from src.load import obter_database_url

# Logger com o nome deste módulo, para o log mostrar de onde veio cada mensagem.
logger = logging.getLogger(__name__)

# Constantes ficam em MAIÚSCULAS, por convenção do Python.
API_URL = "https://api.mercadolibre.com"
TOKEN_URL = f"{API_URL}/oauth/token"
TIMEOUT_SEGUNDOS = 30  # Sem timeout, uma requisição pode ficar esperando para sempre.
# Renova um pouco antes de expirar, para o token não vencer no meio da execução.
MARGEM_EXPIRACAO_SEGUNDOS = 300
VARIAVEIS_OBRIGATORIAS = ("ML_CLIENT_ID", "ML_CLIENT_SECRET", "ML_REDIRECT_URI")

# A tabela tem uma linha só (id = 1): o upsert cria na primeira vez e depois substitui.
SQL_SALVAR_TOKENS = """
    INSERT INTO ops.ml_tokens (id, access_token, refresh_token, expires_at, updated_at)
    VALUES (1, %s, %s, %s, now())
    ON CONFLICT (id) DO UPDATE SET
        access_token = EXCLUDED.access_token,
        refresh_token = EXCLUDED.refresh_token,
        expires_at = EXCLUDED.expires_at,
        updated_at = EXCLUDED.updated_at
"""

SQL_CARREGAR_TOKENS = "SELECT access_token, refresh_token, expires_at FROM ops.ml_tokens WHERE id = 1"


def carregar_config() -> dict[str, str]:
    """Lê as credenciais do .env; falha logo se alguma estiver ausente ou vazia."""
    load_dotenv()  # Copia as linhas do .env para as variáveis de ambiente do processo.
    # O "" é o valor padrão quando a variável não existe. Assim, ausente e vazia
    # (uma linha "ML_CLIENT_ID=" no .env) caem no mesmo caso e são tratadas juntas.
    config = {nome: os.getenv(nome, "") for nome in VARIAVEIS_OBRIGATORIAS}

    # Lista por compreensão: guarda os nomes cujo valor é vazio ("" conta como False).
    faltando = [nome for nome, valor in config.items() if not valor]
    if faltando:
        # A mensagem mostra só os nomes, nunca os valores, que são segredos.
        raise ValueError(f"Variáveis ausentes ou vazias no .env: {', '.join(faltando)}")
    return config


def pedir_tokens(dados: dict[str, str]) -> dict:
    """Faz o POST em /oauth/token e devolve os tokens com o horário de expiração."""
    # data= envia como formulário, o formato que este endpoint espera.
    resposta = requests.post(TOKEN_URL, data=dados, timeout=TIMEOUT_SEGUNDOS)
    # resposta.ok é True para status abaixo de 400.
    if not resposta.ok:
        logger.error("Erro ao pedir tokens (%s): %s", resposta.status_code, resposta.text)
    # Gera uma exceção se o status for de erro (4xx ou 5xx).
    resposta.raise_for_status()

    # Converte o corpo JSON da resposta em um dict do Python.
    tokens = resposta.json()
    if "refresh_token" not in tokens:
        raise ValueError(
            "A resposta não trouxe refresh_token. Confira se o app tem o escopo offline_access."
        )
    # expires_in é relativo ("daqui a N segundos"); guardamos o momento absoluto.
    # time.time() é o agora em segundos desde 01/01/1970 (UTC).
    tokens["expira_em"] = int(time.time()) + tokens["expires_in"]
    return tokens


def trocar_code_por_tokens(code: str, code_verifier: str, config: dict[str, str]) -> dict:
    """Passo 3 do OAuth: troca o code de uso único pelos primeiros tokens."""
    return pedir_tokens(
        {
            "grant_type": "authorization_code",  # Diz à API qual fluxo estamos usando.
            "client_id": config["ML_CLIENT_ID"],
            "client_secret": config["ML_CLIENT_SECRET"],
            "code": code,
            # Precisa ser igual ao redirect_uri usado na URL de autorização.
            "redirect_uri": config["ML_REDIRECT_URI"],
            # PKCE: prova que este pedido veio de quem iniciou a autorização.
            "code_verifier": code_verifier,
        }
    )


def renovar_token(refresh_token: str, config: dict[str, str]) -> dict:
    """Passo 4 do OAuth: gera novos tokens. O refresh token antigo deixa de valer."""
    return pedir_tokens(
        {
            "grant_type": "refresh_token",
            "client_id": config["ML_CLIENT_ID"],
            "client_secret": config["ML_CLIENT_SECRET"],
            "refresh_token": refresh_token,
        }
    )


def salvar_tokens(tokens: dict) -> None:
    """Grava os tokens na linha única de ops.ml_tokens, substituindo os anteriores."""
    # O horário de expiração vira timestamptz, o tipo da coluna no banco.
    expira = datetime.fromtimestamp(tokens["expira_em"], tz=timezone.utc)
    with psycopg.connect(obter_database_url()) as conexao:
        conexao.execute(SQL_SALVAR_TOKENS, (tokens["access_token"], tokens["refresh_token"], expira))


def carregar_tokens() -> dict:
    with psycopg.connect(obter_database_url()) as conexao:
        linha = conexao.execute(SQL_CARREGAR_TOKENS).fetchone()
    if linha is None:  # fetchone devolve None quando a consulta não acha nada.
        raise ValueError("Nenhum token no banco. Rode: python -m src.auth_inicial")
    access_token, refresh_token, expira = linha
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expira_em": int(expira.timestamp()),
    }


def token_expirado(tokens: dict) -> bool:
    # Considera expirado já dentro da margem, alguns minutos antes do vencimento real.
    return time.time() >= tokens["expira_em"] - MARGEM_EXPIRACAO_SEGUNDOS


def obter_access_token() -> str:
    """Devolve um access token válido, renovando e salvando se for preciso."""
    tokens = carregar_tokens()
    if token_expirado(tokens):
        logger.info("Access token expirado; renovando.")
        tokens = renovar_token(tokens["refresh_token"], carregar_config())
        # Salva já: o refresh token mudou e o antigo não funciona mais.
        salvar_tokens(tokens)
    return tokens["access_token"]


def buscar_usuario(access_token: str) -> dict:
    """Chama GET /users/me, que confirma se o token funciona."""
    resposta = requests.get(
        f"{API_URL}/users/me",
        # É neste cabeçalho que a API recebe o token em cada chamada.
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=TIMEOUT_SEGUNDOS,
    )
    resposta.raise_for_status()
    return resposta.json()


def main() -> None:
    """Testa a renovação de ponta a ponta: renova, salva e chama /users/me."""
    logging.basicConfig(level=logging.INFO)  # Faz as mensagens INFO aparecerem no terminal.
    tokens = renovar_token(carregar_tokens()["refresh_token"], carregar_config())
    salvar_tokens(tokens)
    usuario = buscar_usuario(tokens["access_token"])
    # Mostra só o id: nunca registre tokens ou o client_secret no log.
    logger.info("Renovação OK. seller_id=%s", usuario["id"])


# Só roda com "python -m src.auth"; não roda quando outro arquivo importa este módulo.
if __name__ == "__main__":
    main()
