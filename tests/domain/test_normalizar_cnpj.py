import pytest

from ledger_fpa.domain.cnpj import normalizar_cnpj


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("12.345.678/0001-95", "12345678000195"),
        ("12345678000195", "12345678000195"),
        ("12.abc.345/01de-35", "12ABC34501DE35"),
        ("12abc34501de35", "12ABC34501DE35"),
    ],
)
def test_tira_a_pontuacao_e_poe_em_maiusculas(texto, esperado):
    assert normalizar_cnpj(texto) == esperado


def test_so_tira_ponto_barra_e_hifen():
    assert normalizar_cnpj(" 12.345 ") == " 12345 "


def test_nao_valida_o_cnpj():
    assert normalizar_cnpj("abc") == "ABC"


def test_texto_vazio_continua_vazio():
    assert normalizar_cnpj("") == ""
