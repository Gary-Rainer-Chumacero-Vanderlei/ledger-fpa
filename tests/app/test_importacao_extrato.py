from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger_fpa.app.importacao_extrato import (
    GeracaoRecusada,
    SelecaoExtrato,
    verificar_geracao,
)
from ledger_fpa.domain.competencia import Competencia
from ledger_fpa.domain.conta_contabil import ContaContabil, Natureza, TipoConta
from ledger_fpa.domain.empresa import Empresa
from ledger_fpa.domain.transacao_extrato import Sentido, TransacaoExtrato
from ledger_fpa.infra.banco import criar_engine
from ledger_fpa.infra.repositorio_conta_contabil import RepositorioContaContabil
from ledger_fpa.infra.repositorio_empresa import RepositorioEmpresa
from ledger_fpa.infra.repositorio_fechamento import RepositorioFechamento
from ledger_fpa.infra.repositorio_transacao_importada import (
    RepositorioTransacaoImportada,
)
from ledger_fpa.infra.tabelas import (
    Base,
    LancamentoTabela,
    PartidaLancamentoTabela,
    TransacaoImportadaTabela,
)

BANCO = "1.1.01.001"
DESPESA = "4.1.01.001"
RECEITA = "3.1.01.001"
GRUPO_SINTETICO = "4.1"


@pytest.fixture
def sessao():
    engine = criar_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as sessao:
        yield sessao


def _conta(codigo, nome, natureza=Natureza.DEVEDORA, tipo=TipoConta.ANALITICA):
    return ContaContabil(codigo=codigo, nome=nome, natureza=natureza, tipo=tipo)


def _cenario(sessao, cnpj="12345678000195"):
    empresa = Empresa(razao_social="Exemplo Ltda", cnpj=cnpj)
    empresa_id = RepositorioEmpresa(sessao).adicionar(empresa)
    contas = RepositorioContaContabil(sessao, empresa_id)
    banco_id = contas.adicionar(_conta(BANCO, "Banco"))
    contas.adicionar(_conta(DESPESA, "Despesas"))
    contas.adicionar(_conta(RECEITA, "Receitas", Natureza.CREDORA))
    contas.adicionar(_conta(GRUPO_SINTETICO, "Grupo", tipo=TipoConta.SINTETICA))
    return empresa_id, banco_id


def _selecao(identificador="A1", contrapartida=DESPESA, **campos):
    dados = {
        "data": date(2026, 10, 10),
        "historico": "COMPRA COM CARTÃO",
        "valor": Decimal("83.93"),
        "sentido": Sentido.SUBTRAI,
        "identificador": identificador,
    }
    dados.update(campos)
    return SelecaoExtrato(TransacaoExtrato(**dados), contrapartida)


def _importar(sessao, empresa_id, banco_id, identificador, lote=1):
    lancamento = LancamentoTabela(
        empresa_id=empresa_id,
        data=date(2026, 10, 1),
        lote=lote,
        historico="Já importado",
    )
    sessao.add(lancamento)
    sessao.flush()
    repositorio = RepositorioTransacaoImportada(sessao, empresa_id, banco_id)
    repositorio.registrar(identificador, lancamento.id)


def _recusa(sessao, empresa_id, codigo_banco, selecoes):
    with pytest.raises(GeracaoRecusada) as erro:
        verificar_geracao(sessao, empresa_id, codigo_banco, selecoes)
    return erro.value.problemas


def _nada_foi_gravado(sessao):
    return (
        sessao.scalars(select(LancamentoTabela)).all() == []
        and sessao.scalars(select(PartidaLancamentoTabela)).all() == []
        and sessao.scalars(select(TransacaoImportadaTabela)).all() == []
    )


def test_selecao_valida_gera_o_plano(sessao):
    empresa_id, banco_id = _cenario(sessao)
    selecoes = [
        _selecao("A1"),
        _selecao("A2", contrapartida=RECEITA, sentido=Sentido.SOMA),
    ]

    plano = verificar_geracao(sessao, empresa_id, BANCO, selecoes)

    assert plano.conta_banco_id == banco_id
    assert plano.ja_importadas == ()
    assert [
        (p.transacao.identificador, p.conta_banco.codigo, p.contrapartida.codigo)
        for p in plano.novas
    ] == [("A1", BANCO, DESPESA), ("A2", BANCO, RECEITA)]


def test_selecao_vazia_gera_plano_vazio(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    plano = verificar_geracao(sessao, empresa_id, BANCO, [])

    assert plano.novas == ()
    assert plano.ja_importadas == ()


def test_separa_as_ja_importadas(sessao):
    empresa_id, banco_id = _cenario(sessao)
    _importar(sessao, empresa_id, banco_id, "A1")

    plano = verificar_geracao(
        sessao, empresa_id, BANCO, [_selecao("A1"), _selecao("A2")]
    )

    assert [p.transacao.identificador for p in plano.novas] == ["A2"]
    assert plano.ja_importadas == ("A1",)


def test_ja_importadas_nao_sao_verificadas(sessao):
    empresa_id, banco_id = _cenario(sessao)
    _importar(sessao, empresa_id, banco_id, "A1")
    RepositorioFechamento(sessao, empresa_id).fechar(Competencia(2026, 10))

    plano = verificar_geracao(sessao, empresa_id, BANCO, [_selecao("A1")])

    assert plano.novas == ()
    assert plano.ja_importadas == ("A1",)


def test_rejeita_empresa_inexistente(sessao):
    _cenario(sessao)

    problemas = _recusa(sessao, 999, BANCO, [_selecao()])

    assert problemas[0].identificador is None
    assert BANCO in problemas[0].mensagem


def test_rejeita_conta_do_banco_inexistente(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    problemas = _recusa(sessao, empresa_id, "9.9.99", [_selecao()])

    assert len(problemas) == 1
    assert problemas[0].identificador is None
    assert "9.9.99" in problemas[0].mensagem


def test_rejeita_conta_do_banco_sintetica(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    problemas = _recusa(sessao, empresa_id, GRUPO_SINTETICO, [_selecao()])

    assert len(problemas) == 1
    assert "analítica" in problemas[0].mensagem


def test_rejeita_contrapartida_inexistente(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    problemas = _recusa(
        sessao, empresa_id, BANCO, [_selecao("A1", contrapartida="9.9.99")]
    )

    assert [p.identificador for p in problemas] == ["A1"]
    assert "9.9.99" in problemas[0].mensagem


def test_rejeita_contrapartida_sintetica(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    problemas = _recusa(
        sessao, empresa_id, BANCO, [_selecao("A1", contrapartida=GRUPO_SINTETICO)]
    )

    assert [p.identificador for p in problemas] == ["A1"]
    assert "analítica" in problemas[0].mensagem


def test_rejeita_contrapartida_igual_a_conta_do_banco(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    problemas = _recusa(
        sessao, empresa_id, BANCO, [_selecao("A1", contrapartida=BANCO)]
    )

    assert [p.identificador for p in problemas] == ["A1"]
    assert "própria conta do banco" in problemas[0].mensagem


def test_contrapartida_de_outra_empresa_nao_existe(sessao):
    empresa_a, _banco_a = _cenario(sessao)
    empresa_b, _banco_b = _cenario(sessao, cnpj="98765432000198")
    RepositorioContaContabil(sessao, empresa_b).adicionar(_conta("5.1.01.001", "Outra"))

    problemas = _recusa(
        sessao, empresa_a, BANCO, [_selecao("A1", contrapartida="5.1.01.001")]
    )

    assert [p.identificador for p in problemas] == ["A1"]


@pytest.mark.parametrize(
    ("data", "periodo"),
    [
        (date(2026, 10, 1), "10/2026"),
        (date(2026, 10, 31), "10/2026"),
        (date(2026, 9, 30), "09/2026"),
    ],
)
def test_rejeita_transacao_em_periodo_fechado(sessao, data, periodo):
    empresa_id, _banco_id = _cenario(sessao)
    RepositorioFechamento(sessao, empresa_id).fechar(Competencia(2026, 10))

    problemas = _recusa(sessao, empresa_id, BANCO, [_selecao("A1", data=data)])

    assert [p.identificador for p in problemas] == ["A1"]
    assert periodo in problemas[0].mensagem


def test_aceita_transacao_depois_do_periodo_fechado(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    RepositorioFechamento(sessao, empresa_id).fechar(Competencia(2026, 10))

    plano = verificar_geracao(
        sessao, empresa_id, BANCO, [_selecao("A1", data=date(2026, 11, 1))]
    )

    assert len(plano.novas) == 1


def test_rejeita_identificador_repetido_na_selecao(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    problemas = _recusa(sessao, empresa_id, BANCO, [_selecao("A1"), _selecao("A1")])

    assert [p.identificador for p in problemas] == ["A1"]
    assert "mais de uma vez" in problemas[0].mensagem


def test_lista_todos_os_problemas_de_uma_vez(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    RepositorioFechamento(sessao, empresa_id).fechar(Competencia(2026, 10))
    selecoes = [
        _selecao("A1", contrapartida="9.9.99", data=date(2026, 11, 5)),
        _selecao("A2", contrapartida=GRUPO_SINTETICO, data=date(2026, 11, 5)),
        _selecao("A3", data=date(2026, 10, 10)),
    ]

    with pytest.raises(GeracaoRecusada) as erro:
        verificar_geracao(sessao, empresa_id, BANCO, selecoes)

    assert [p.identificador for p in erro.value.problemas] == ["A1", "A2", "A3"]
    assert isinstance(erro.value.problemas, tuple)
    assert "3" in str(erro.value)


def test_lista_varios_problemas_da_mesma_transacao(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    RepositorioFechamento(sessao, empresa_id).fechar(Competencia(2026, 10))

    problemas = _recusa(
        sessao,
        empresa_id,
        BANCO,
        [_selecao("A1", contrapartida="9.9.99", data=date(2026, 10, 10))],
    )

    assert [p.identificador for p in problemas] == ["A1", "A1"]


def test_problema_na_conta_do_banco_nao_esconde_os_das_transacoes(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    problemas = _recusa(
        sessao, empresa_id, "9.9.99", [_selecao("A1", contrapartida="8.8.88")]
    )

    assert [p.identificador for p in problemas] == [None, "A1"]


def test_verificacao_aprovada_nao_grava_nada(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    verificar_geracao(sessao, empresa_id, BANCO, [_selecao("A1"), _selecao("A2")])

    assert _nada_foi_gravado(sessao)


def test_verificacao_recusada_nao_grava_nada(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    _recusa(sessao, empresa_id, BANCO, [_selecao("A1", contrapartida="9.9.99")])

    assert _nada_foi_gravado(sessao)
