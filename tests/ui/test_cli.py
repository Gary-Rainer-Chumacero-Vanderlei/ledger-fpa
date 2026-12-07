import sqlite3
import subprocess
import sys

import pytest
from ledger_fpa.ui.cli import main
from sqlalchemy import URL, select
from sqlalchemy.orm import Session

from ledger_fpa.domain.empresa import Empresa
from ledger_fpa.infra.banco import criar_engine
from ledger_fpa.infra.repositorio_empresa import RepositorioEmpresa
from ledger_fpa.infra.tabelas import EmpresaTabela

TABELAS = {
    "empresa",
    "conta_contabil",
    "lancamento",
    "partida_lancamento",
    "fechamento",
    "transacao_importada",
}


def _tabelas_do_arquivo(banco):
    conexao = sqlite3.connect(banco)
    try:
        consulta = "select name from sqlite_master where type = 'table'"
        return {linha[0] for linha in conexao.execute(consulta)}
    finally:
        conexao.close()


def test_iniciar_cria_o_banco_com_as_tabelas(tmp_path):
    banco = tmp_path / "contabil.db"

    codigo = main(["--banco", str(banco), "iniciar"])

    assert codigo == 0
    assert TABELAS <= _tabelas_do_arquivo(banco)


def test_iniciar_informa_o_caminho_do_banco(tmp_path, capsys):
    banco = tmp_path / "contabil.db"

    main(["--banco", str(banco), "iniciar"])

    assert str(banco) in capsys.readouterr().out


def test_o_banco_padrao_e_ledger_fpa_db_na_pasta_atual(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    main(["iniciar"])

    assert (tmp_path / "ledger-fpa.db").exists()


def test_iniciar_recusa_um_banco_que_ja_existe(tmp_path, capsys):
    banco = tmp_path / "contabil.db"
    main(["--banco", str(banco), "iniciar"])
    antes = banco.read_bytes()
    capsys.readouterr()

    codigo = main(["--banco", str(banco), "iniciar"])

    assert codigo == 1
    assert "já existe" in capsys.readouterr().err
    assert banco.read_bytes() == antes


def test_iniciar_recusa_pasta_que_nao_existe(tmp_path, capsys):
    banco = tmp_path / "nao_existe" / "contabil.db"

    codigo = main(["--banco", str(banco), "iniciar"])

    assert codigo == 1
    assert "pasta" in capsys.readouterr().err
    assert not banco.parent.exists()


def test_o_banco_criado_aceita_gravacao(tmp_path):
    banco = tmp_path / "contabil.db"
    main(["--banco", str(banco), "iniciar"])
    engine = criar_engine(URL.create("sqlite", database=str(banco)))

    with Session(engine) as sessao, sessao.begin():
        empresa = Empresa(razao_social="Exemplo Ltda", cnpj="12345678000195")
        RepositorioEmpresa(sessao).adicionar(empresa)

    with Session(engine) as sessao:
        assert len(sessao.scalars(select(EmpresaTabela)).all()) == 1
    engine.dispose()


def test_sem_subcomando_e_erro_de_uso():
    with pytest.raises(SystemExit) as erro:
        main([])

    assert erro.value.code == 2


def test_subcomando_desconhecido_e_erro_de_uso():
    with pytest.raises(SystemExit) as erro:
        main(["xyz"])

    assert erro.value.code == 2


def test_ajuda_lista_os_comandos(capsys):
    with pytest.raises(SystemExit) as erro:
        main(["--help"])

    saida = capsys.readouterr().out
    assert erro.value.code == 0
    assert "ledger-fpa" in saida
    assert "iniciar" in saida


def test_o_modulo_pode_ser_executado(tmp_path):
    banco = tmp_path / "contabil.db"

    resultado = subprocess.run(
        [sys.executable, "-m", "ledger_fpa", "--banco", str(banco), "iniciar"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert resultado.returncode == 0
    assert banco.exists()
