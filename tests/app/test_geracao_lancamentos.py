from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger_fpa.app.importacao_extrato import (
    GeracaoRecusada,
    SelecaoExtrato,
    gerar_lancamentos_do_extrato,
)
from ledger_fpa.domain.competencia import Competencia
from ledger_fpa.domain.conta_contabil import ContaContabil, Natureza, TipoConta
from ledger_fpa.domain.empresa import Empresa
from ledger_fpa.domain.partida_lancamento import TipoPartida
from ledger_fpa.domain.transacao_extrato import Sentido, TransacaoExtrato
from ledger_fpa.infra.banco import criar_engine
from ledger_fpa.infra.leitor_ofx import ler_extrato
from ledger_fpa.infra.repositorio_conta_contabil import RepositorioContaContabil
from ledger_fpa.infra.repositorio_empresa import RepositorioEmpresa
from ledger_fpa.infra.repositorio_fechamento import RepositorioFechamento
from ledger_fpa.infra.repositorio_lancamento import RepositorioLancamento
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

OFX = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:USASCII
CHARSET:1252
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE

<OFX>
<BANKMSGSRSV1><STMTTRNRS><STMTRS>
<BANKTRANLIST>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20171202000000[-3:BRT]
<TRNAMT>-83.93
<FITID>20171202001
<MEMO>COMPRA COM CARTÃO
</STMTTRN>
<STMTTRN>
<TRNTYPE>CREDIT
<DTPOSTED>20171210000000[-3:BRT]
<TRNAMT>11760.00
<FITID>20171210002
<MEMO>TRANSFERÊNCIA ON LINE
</STMTTRN>
<STMTTRN>
<TRNTYPE>DEBIT
<DTPOSTED>20171231220000[-3:BRT]
<TRNAMT>-36.00
<FITID>20171231003
<MEMO>TARIFA PACOTE DE SERVIÇOS
</STMTTRN>
</BANKTRANLIST>
</STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>
""".encode("cp1252")


@pytest.fixture
def sessao():
    engine = criar_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    with Session(engine) as sessao:
        yield sessao


def _conta(codigo, nome, natureza=Natureza.DEVEDORA):
    return ContaContabil(
        codigo=codigo, nome=nome, natureza=natureza, tipo=TipoConta.ANALITICA
    )


def _cenario(sessao):
    empresa = Empresa(razao_social="Exemplo Ltda", cnpj="12345678000195")
    empresa_id = RepositorioEmpresa(sessao).adicionar(empresa)
    contas = RepositorioContaContabil(sessao, empresa_id)
    banco_id = contas.adicionar(_conta(BANCO, "Banco"))
    contas.adicionar(_conta(DESPESA, "Despesas"))
    contas.adicionar(_conta(RECEITA, "Receitas", Natureza.CREDORA))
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


def _gerar(sessao, empresa_id, selecoes):
    return gerar_lancamentos_do_extrato(sessao, empresa_id, BANCO, selecoes)


def _partidas(lancamento):
    return [(p.conta.codigo, p.tipo, p.valor) for p in lancamento.partidas]


def _contar(sessao, tabela):
    return len(sessao.scalars(select(tabela)).all())


def _lancamento_existente(sessao, empresa_id, lote):
    sessao.add(
        LancamentoTabela(
            empresa_id=empresa_id,
            data=date(2026, 10, 1),
            lote=lote,
            historico="Já existia",
        )
    )
    sessao.flush()


def _selecoes_do_arquivo(tmp_path):
    caminho = tmp_path / "extrato.ofx"
    caminho.write_bytes(OFX)
    contrapartidas = {Sentido.SUBTRAI: DESPESA, Sentido.SOMA: RECEITA}
    return [
        SelecaoExtrato(transacao, contrapartidas[transacao.sentido])
        for transacao in ler_extrato(caminho)
    ]


def test_saida_vira_debito_na_contrapartida_e_credito_no_banco(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    _gerar(sessao, empresa_id, [_selecao("A1", DESPESA, sentido=Sentido.SUBTRAI)])

    lancamento = RepositorioLancamento(sessao, empresa_id).buscar_por_lote(1)
    assert lancamento is not None
    assert _partidas(lancamento) == [
        (DESPESA, TipoPartida.DEBITO, Decimal("83.93")),
        (BANCO, TipoPartida.CREDITO, Decimal("83.93")),
    ]


def test_entrada_vira_debito_no_banco_e_credito_na_contrapartida(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    _gerar(sessao, empresa_id, [_selecao("A1", RECEITA, sentido=Sentido.SOMA)])

    lancamento = RepositorioLancamento(sessao, empresa_id).buscar_por_lote(1)
    assert lancamento is not None
    assert _partidas(lancamento) == [
        (BANCO, TipoPartida.DEBITO, Decimal("83.93")),
        (RECEITA, TipoPartida.CREDITO, Decimal("83.93")),
    ]


def test_o_lancamento_leva_a_data_e_o_historico_da_transacao(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    selecao = _selecao("A1", data=date(2026, 3, 15), historico="TARIFA DO MÊS")

    _gerar(sessao, empresa_id, [selecao])

    lancamento = RepositorioLancamento(sessao, empresa_id).buscar_por_lote(1)
    assert lancamento is not None
    assert lancamento.data == date(2026, 3, 15)
    assert lancamento.historico == "TARIFA DO MÊS"


def test_lotes_sao_sequenciais_na_ordem_informada(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    resultado = _gerar(
        sessao, empresa_id, [_selecao("A3"), _selecao("A1"), _selecao("A2")]
    )

    assert [(g.identificador, g.lote) for g in resultado.lancamentos] == [
        ("A3", 1),
        ("A1", 2),
        ("A2", 3),
    ]


def test_lotes_comecam_depois_do_maior_lote_existente(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    _lancamento_existente(sessao, empresa_id, lote=7)

    resultado = _gerar(sessao, empresa_id, [_selecao("A1"), _selecao("A2")])

    assert [g.lote for g in resultado.lancamentos] == [8, 9]


def test_valores_sao_gravados_em_centavos(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    _gerar(sessao, empresa_id, [_selecao("A1", valor=Decimal("1234.56"))])

    valores = sessao.scalars(select(PartidaLancamentoTabela.valor_centavos)).all()
    assert valores == [123456, 123456]


def test_registra_cada_transacao_como_importada(sessao):
    empresa_id, banco_id = _cenario(sessao)

    _gerar(sessao, empresa_id, [_selecao("A1"), _selecao("A2")])

    repositorio = RepositorioTransacaoImportada(sessao, empresa_id, banco_id)
    assert repositorio.ja_importadas(["A1", "A2", "A3"]) == {"A1", "A2"}


def test_o_resultado_informa_id_lote_e_identificador(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    resultado = _gerar(sessao, empresa_id, [_selecao("A1")])

    gerado = resultado.lancamentos[0]
    tabela = sessao.scalars(select(LancamentoTabela)).one()
    assert (gerado.lancamento_id, gerado.lote, gerado.identificador) == (
        tabela.id,
        tabela.lote,
        "A1",
    )


def test_reimportar_pula_as_ja_importadas_e_gera_as_novas(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    _gerar(sessao, empresa_id, [_selecao("A1"), _selecao("A2")])

    resultado = _gerar(
        sessao, empresa_id, [_selecao("A1"), _selecao("A2"), _selecao("A3")]
    )

    assert [(g.identificador, g.lote) for g in resultado.lancamentos] == [("A3", 3)]
    assert resultado.ja_importadas == ("A1", "A2")
    assert _contar(sessao, LancamentoTabela) == 3


def test_reimportar_o_mesmo_extrato_nao_gera_nada(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    _gerar(sessao, empresa_id, [_selecao("A1"), _selecao("A2")])

    resultado = _gerar(sessao, empresa_id, [_selecao("A1"), _selecao("A2")])

    assert resultado.lancamentos == ()
    assert resultado.ja_importadas == ("A1", "A2")
    assert _contar(sessao, LancamentoTabela) == 2


def test_selecao_vazia_nao_gera_nada(sessao):
    empresa_id, _banco_id = _cenario(sessao)

    resultado = _gerar(sessao, empresa_id, [])

    assert resultado.lancamentos == ()
    assert resultado.ja_importadas == ()


def test_recusa_nao_grava_nada_nem_as_transacoes_validas(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    selecoes = [
        _selecao("A1"),
        _selecao("A2", contrapartida="9.9.99"),
        _selecao("A3"),
    ]

    with pytest.raises(GeracaoRecusada):
        _gerar(sessao, empresa_id, selecoes)

    assert _contar(sessao, LancamentoTabela) == 0
    assert _contar(sessao, PartidaLancamentoTabela) == 0
    assert _contar(sessao, TransacaoImportadaTabela) == 0


def test_recusa_por_periodo_fechado_nao_grava_nada(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    RepositorioFechamento(sessao, empresa_id).fechar(Competencia(2026, 10))
    selecoes = [
        _selecao("A1", data=date(2026, 11, 5)),
        _selecao("A2", data=date(2026, 10, 10)),
    ]

    with pytest.raises(GeracaoRecusada):
        _gerar(sessao, empresa_id, selecoes)

    assert _contar(sessao, LancamentoTabela) == 0
    assert _contar(sessao, TransacaoImportadaTabela) == 0


def test_a_recusa_traz_todos_os_problemas(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    selecoes = [
        _selecao("A1", contrapartida="9.9.99"),
        _selecao("A2", contrapartida="8.8.88"),
    ]

    with pytest.raises(GeracaoRecusada) as erro:
        _gerar(sessao, empresa_id, selecoes)

    assert [p.identificador for p in erro.value.problemas] == ["A1", "A2"]


def test_quem_chama_controla_a_transacao(sessao):
    empresa_id, _banco_id = _cenario(sessao)
    _gerar(sessao, empresa_id, [_selecao("A1")])

    sessao.rollback()

    assert _contar(sessao, LancamentoTabela) == 0


def test_do_arquivo_ofx_aos_lancamentos(sessao, tmp_path):
    empresa_id, _banco_id = _cenario(sessao)
    selecoes = _selecoes_do_arquivo(tmp_path)

    resultado = _gerar(sessao, empresa_id, selecoes)

    repositorio = RepositorioLancamento(sessao, empresa_id)
    gerados = [repositorio.buscar_por_lote(g.lote) for g in resultado.lancamentos]
    assert [(g.lote, g.data, g.historico, _partidas(g)) for g in gerados] == [
        (
            1,
            date(2017, 12, 2),
            "COMPRA COM CARTÃO",
            [
                (DESPESA, TipoPartida.DEBITO, Decimal("83.93")),
                (BANCO, TipoPartida.CREDITO, Decimal("83.93")),
            ],
        ),
        (
            2,
            date(2017, 12, 10),
            "TRANSFERÊNCIA ON LINE",
            [
                (BANCO, TipoPartida.DEBITO, Decimal("11760.00")),
                (RECEITA, TipoPartida.CREDITO, Decimal("11760.00")),
            ],
        ),
        (
            3,
            date(2017, 12, 31),
            "TARIFA PACOTE DE SERVIÇOS",
            [
                (DESPESA, TipoPartida.DEBITO, Decimal("36.00")),
                (BANCO, TipoPartida.CREDITO, Decimal("36.00")),
            ],
        ),
    ]


def test_importar_o_mesmo_arquivo_duas_vezes_nao_duplica(sessao, tmp_path):
    empresa_id, _banco_id = _cenario(sessao)
    _gerar(sessao, empresa_id, _selecoes_do_arquivo(tmp_path))

    de_novo = _gerar(sessao, empresa_id, _selecoes_do_arquivo(tmp_path))

    assert de_novo.lancamentos == ()
    assert de_novo.ja_importadas == ("20171202001", "20171210002", "20171231003")
    assert _contar(sessao, LancamentoTabela) == 3
