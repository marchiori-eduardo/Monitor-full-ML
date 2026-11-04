"""Autorização inicial: roda uma vez por conta, para gerar o primeiro tokens.json.

Fluxo: o script monta uma URL -> você autoriza no navegador -> o Mercado Livre
redireciona com um code na URL -> o script troca esse code pelos tokens.
"""

import base64
import hashlib
import logging
import secrets
from urllib.parse import urlencode

from src.auth import (
    TOKENS_PATH,
    buscar_usuario,
    carregar_config,
    salvar_tokens,
    trocar_code_por_tokens,
)

logger = logging.getLogger(__name__)

AUTH_URL = "https://auth.mercadolivre.com.br/authorization"


def calcular_code_challenge(code_verifier: str) -> str:
    """PKCE: SHA-256 do verifier em base64url, sem o preenchimento '='."""
    # digest() devolve o hash em bytes; encode() converte o texto em bytes antes.
    resumo = hashlib.sha256(code_verifier.encode()).digest()
    # base64url transforma os bytes em texto seguro para usar em uma URL.
    return base64.urlsafe_b64encode(resumo).decode().rstrip("=")


def montar_url_autorizacao(client_id: str, redirect_uri: str, code_challenge: str) -> str:
    parametros = {
        "response_type": "code",  # Pede que a resposta traga um code.
        "client_id": client_id,
        "redirect_uri": redirect_uri,  # Para onde o navegador volta depois de autorizar.
        "code_challenge": code_challenge,  # Só o hash; o verifier fica em segredo.
        "code_challenge_method": "S256",  # Informa que o hash usado é o SHA-256.
    }
    # urlencode junta os pares com & e codifica caracteres especiais, como : e /.
    return f"{AUTH_URL}?{urlencode(parametros)}"


def extrair_code(texto: str) -> str:
    """Aceita a URL de retorno inteira ou só o code, e ignora parâmetros extras."""
    # Exemplo: "https://www.google.com/?code=TG-123&zx=9" vira "TG-123".
    # Pega o que vem depois de "code=" e descarta o que vier a partir do próximo &.
    return texto.strip().split("code=")[-1].split("&")[0]


def main() -> None:
    logging.basicConfig(level=logging.INFO)  # Faz as mensagens INFO aparecerem no terminal.
    config = carregar_config()

    # O mesmo verifier precisa valer nos dois passos, por isso cada execução usa um
    # novo: um code gerado em uma execução anterior não funciona nesta.
    # secrets gera valores imprevisíveis; o módulo random não serve para segurança.
    code_verifier = secrets.token_urlsafe(64)
    url = montar_url_autorizacao(
        config["ML_CLIENT_ID"],
        config["ML_REDIRECT_URI"],
        calcular_code_challenge(code_verifier),
    )

    # print/input são adequados aqui: este script é interativo e roda à mão.
    print("1. Abra no navegador e autorize:\n", url)
    code = extrair_code(input("2. Cole aqui a URL de retorno inteira: "))

    tokens = trocar_code_por_tokens(code, code_verifier, config)
    salvar_tokens(tokens)
    logger.info("Tokens salvos em %s", TOKENS_PATH)

    # Confirma que o token funciona com uma chamada real à API.
    usuario = buscar_usuario(tokens["access_token"])
    logger.info("Autorização OK. seller_id=%s", usuario["id"])


# Só roda com "python -m src.auth_inicial"; não roda se o arquivo for importado.
if __name__ == "__main__":
    main()
