import sqlite3
import subprocess
import sys

import pytest
from sqlalchemy import URL, select
from sqlalchemy.orm import Session

from ledger_fpa.domain.empresa import Empresa
from ledger_fpa.infra.banco import criar_engine
from ledger_fpa.infra.repositorio_empresa import RepositorioEmpresa
from ledger_fpa.infra.tabelas import EmpresaTabela
from ledger_fpa.ui.cli import ErroDeNegocio, main, sessao_do_banco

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


def _banco_iniciado(tmp_path):
    banco = tmp_path / "contabil.db"
    main(["--banco", str(banco), "iniciar"])
    return banco


def _empresas_do_arquivo(banco):
    conexao = sqlite3.connect(banco)
    try:
        consulta = "select razao_social, cnpj from empresa order by id"
        return [tuple(linha) for linha in conexao.execute(consulta)]
    finally:
        conexao.close()


def _criar_empresa(banco, nome="Exemplo Ltda", cnpj="12345678000195"):
    argumentos = ["--banco", str(banco), "empresa", "criar"]
    return main([*argumentos, "--nome", nome, "--cnpj", cnpj])


def test_empresa_criar_grava_a_empresa(tmp_path):
    banco = _banco_iniciado(tmp_path)

    codigo = _criar_empresa(banco)

    assert codigo == 0
    assert _empresas_do_arquivo(banco) == [("Exemplo Ltda", "12345678000195")]


def test_empresa_criar_informa_o_que_cadastrou(tmp_path, capsys):
    banco = _banco_iniciado(tmp_path)
    capsys.readouterr()

    _criar_empresa(banco)

    saida = capsys.readouterr().out
    assert "Exemplo Ltda" in saida
    assert "12345678000195" in saida


def test_empresa_criar_aceita_cnpj_com_pontuacao_e_grava_normalizado(tmp_path):
    banco = _banco_iniciado(tmp_path)

    _criar_empresa(banco, cnpj="12.345.678/0001-95")

    assert _empresas_do_arquivo(banco) == [("Exemplo Ltda", "12345678000195")]


def test_empresa_criar_recusa_cnpj_invalido(tmp_path, capsys):
    banco = _banco_iniciado(tmp_path)
    capsys.readouterr()

    codigo = _criar_empresa(banco, cnpj="12345678000196")

    assert codigo == 1
    assert "CNPJ" in capsys.readouterr().err
    assert _empresas_do_arquivo(banco) == []


def test_empresa_criar_recusa_razao_social_vazia(tmp_path, capsys):
    banco = _banco_iniciado(tmp_path)
    capsys.readouterr()

    codigo = _criar_empresa(banco, nome="   ")

    assert codigo == 1
    assert "razão social" in capsys.readouterr().err
    assert _empresas_do_arquivo(banco) == []


def test_empresa_criar_recusa_cnpj_repetido(tmp_path, capsys):
    banco = _banco_iniciado(tmp_path)
    _criar_empresa(banco)
    capsys.readouterr()

    codigo = _criar_empresa(banco, nome="Outra Ltda", cnpj="12.345.678/0001-95")

    assert codigo == 1
    assert "Já existe" in capsys.readouterr().err
    assert _empresas_do_arquivo(banco) == [("Exemplo Ltda", "12345678000195")]


def test_empresa_criar_recusa_banco_inexistente_sem_criar_o_arquivo(tmp_path, capsys):
    banco = tmp_path / "contabil.db"

    codigo = _criar_empresa(banco)

    assert codigo == 1
    assert "iniciar" in capsys.readouterr().err
    assert not banco.exists()


def test_empresa_criar_sem_cnpj_e_erro_de_uso(tmp_path):
    banco = _banco_iniciado(tmp_path)
    argumentos = ["--banco", str(banco), "empresa", "criar", "--nome", "Exemplo"]

    with pytest.raises(SystemExit) as erro:
        main(argumentos)

    assert erro.value.code == 2


def test_empresa_sem_acao_e_erro_de_uso():
    with pytest.raises(SystemExit) as erro:
        main(["empresa"])

    assert erro.value.code == 2


def test_a_ajuda_agrupa_os_comandos_em_portugues(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])

    saida = capsys.readouterr().out
    assert "comandos:" in saida
    assert "empresa" in saida


def test_sessao_do_banco_confirma_ao_sair_sem_erro(tmp_path):
    banco = _banco_iniciado(tmp_path)

    with sessao_do_banco(banco) as sessao:
        empresa = Empresa(razao_social="Exemplo Ltda", cnpj="12345678000195")
        RepositorioEmpresa(sessao).adicionar(empresa)

    assert _empresas_do_arquivo(banco) == [("Exemplo Ltda", "12345678000195")]


def test_sessao_do_banco_desfaz_tudo_diante_de_uma_excecao(tmp_path):
    banco = _banco_iniciado(tmp_path)

    with pytest.raises(RuntimeError), sessao_do_banco(banco) as sessao:
        empresa = Empresa(razao_social="Exemplo Ltda", cnpj="12345678000195")
        RepositorioEmpresa(sessao).adicionar(empresa)
        raise RuntimeError("falha no meio")

    assert _empresas_do_arquivo(banco) == []


def test_sessao_do_banco_recusa_um_banco_inexistente(tmp_path):
    banco = tmp_path / "contabil.db"

    with pytest.raises(ErroDeNegocio, match="iniciar"), sessao_do_banco(banco):
        pass

    assert not banco.exists()


def test_sessao_do_banco_fecha_o_engine_ao_sair(tmp_path, monkeypatch):
    banco = _banco_iniciado(tmp_path)
    engines = []

    def criar_e_guardar(url):
        engine = criar_engine(url)
        engines.append(engine)
        return engine

    monkeypatch.setattr("ledger_fpa.ui.cli.criar_engine", criar_e_guardar)

    with sessao_do_banco(banco):
        pool_em_uso = engines[0].pool

    assert engines[0].pool is not pool_em_uso
    banco.unlink()
