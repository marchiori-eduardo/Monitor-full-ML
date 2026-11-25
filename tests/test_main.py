from datetime import datetime, timezone

import pytest

from src import main

AGORA = datetime(2026, 11, 9, 11, 30, tzinfo=timezone.utc)
DADOS = {"items": [{"id": "MLB1"}], "stock": [], "operations": [], "orders": []}


@pytest.fixture
def registros(monkeypatch):
    """Troca banco, API e dbt por versões falsas e guarda o que foi registrado."""
    fins: list[tuple] = []
    monkeypatch.setattr(main.runs, "registrar_inicio", lambda agora, origem: 42)
    monkeypatch.setattr(main.runs, "registrar_fim", lambda *args: fins.append(args))
    monkeypatch.setattr(main.extract, "extrair_tudo", lambda get_api, agora: DADOS)
    monkeypatch.setattr(main.load, "salvar_backup", lambda dados, agora, pasta: pasta)
    monkeypatch.setattr(main.load, "carregar_raw", lambda dados, agora: None)
    monkeypatch.setattr(main.transform, "rodar_dbt", lambda *args: None)
    monkeypatch.setattr(main.notify, "enviar_resumo_diario", lambda origem: None)
    monkeypatch.setattr(main.notify, "enviar_falha", lambda run_id, erro: None)
    return fins


def test_execucao_com_sucesso_registra_as_contagens(registros):
    main.rodar_pipeline("mock", AGORA)

    assert registros == [(42, "success", {"items": 1, "stock": 0, "operations": 0, "orders": 0})]


def test_falha_e_registrada_e_o_erro_e_relancado(registros, monkeypatch):
    def carga_quebrada(dados, agora):
        raise RuntimeError("banco fora do ar")

    monkeypatch.setattr(main.load, "carregar_raw", carga_quebrada)

    with pytest.raises(RuntimeError):
        main.rodar_pipeline("mock", AGORA)

    run_id, status, linhas, erro = registros[0]
    assert (run_id, status) == (42, "failed")
    assert linhas["items"] == 1  # a extração já tinha terminado
    assert erro == "RuntimeError: banco fora do ar"


def test_erro_no_aviso_do_telegram_nao_esconde_a_falha_original(registros, monkeypatch):
    def carga_quebrada(dados, agora):
        raise RuntimeError("banco fora do ar")

    def telegram_quebrado(run_id, erro):
        raise ValueError("telegram fora do ar")

    monkeypatch.setattr(main.load, "carregar_raw", carga_quebrada)
    monkeypatch.setattr(main.notify, "enviar_falha", telegram_quebrado)

    with pytest.raises(RuntimeError, match="banco fora do ar"):
        main.rodar_pipeline("mock", AGORA)


def test_resumo_nao_enviado_conta_como_falha(registros, monkeypatch):
    def resumo_quebrado(origem):
        raise RuntimeError("Falha ao chamar o Telegram após 3 tentativas: ReadTimeout")

    avisos = []
    monkeypatch.setattr(main.notify, "enviar_resumo_diario", resumo_quebrado)
    monkeypatch.setattr(main.notify, "enviar_falha", lambda run_id, erro: avisos.append(erro))

    with pytest.raises(RuntimeError):
        main.rodar_pipeline("api", AGORA)

    assert len(registros) == 1  # só a falha, sem um success antes
    assert registros[0][1] == "failed"
    assert "ReadTimeout" in registros[0][3]
    assert len(avisos) == 1


def test_sem_alerta_nao_chama_o_telegram(registros, monkeypatch):
    def nao_deveria_enviar(origem):
        raise AssertionError("enviou mensagem com alertar=False")

    monkeypatch.setattr(main.notify, "enviar_resumo_diario", nao_deveria_enviar)

    main.rodar_pipeline("mock", AGORA, alertar=False)

    assert registros[0][1] == "success"
