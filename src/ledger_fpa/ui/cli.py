import argparse
import sys
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import URL
from sqlalchemy.orm import Session

from ledger_fpa.domain.empresa import Empresa
from ledger_fpa.infra.banco import criar_engine
from ledger_fpa.infra.repositorio_empresa import CnpjJaCadastrado, RepositorioEmpresa
from ledger_fpa.infra.tabelas import Base

BANCO_PADRAO = Path("ledger-fpa.db")


class ErroDeNegocio(Exception):
    """Falha esperada de um comando. A mensagem é mostrada ao usuário."""


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ledger-fpa",
        description="Contabilidade e FP&A pela linha de comando.",
    )
    parser.add_argument(
        "--banco",
        type=Path,
        default=BANCO_PADRAO,
        help=f"arquivo do banco de dados (padrão: {BANCO_PADRAO})",
    )
    comandos = parser.add_subparsers(dest="comando", title="comandos", required=True)

    iniciar = comandos.add_parser("iniciar", help="cria o banco de dados")
    iniciar.set_defaults(executar=_iniciar)

    empresa = comandos.add_parser("empresa", help="cadastra empresas")
    acoes = empresa.add_subparsers(dest="acao", title="ações", required=True)
    criar = acoes.add_parser("criar", help="cadastra uma empresa")
    criar.add_argument("--nome", required=True, help="razão social da empresa")
    criar.add_argument("--cnpj", required=True, help="CNPJ (aceita pontuação)")
    criar.set_defaults(executar=_empresa_criar)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Executa a linha de comando e devolve o código de saída.

    0 para sucesso, 1 para erro de negócio e 2 para erro de uso (argparse).
    """
    args = construir_parser().parse_args(argv)

    try:
        args.executar(args)
    except ErroDeNegocio as erro:
        print(f"erro: {erro}", file=sys.stderr)
        return 1

    return 0


@contextmanager
def sessao_do_banco(banco: Path) -> Iterator[Session]:
    """Abre o banco e uma sessão dentro de uma transação.

    Confirma a transação ao sair do bloco sem erro e a desfaz diante de qualquer
    exceção. O banco precisa existir: quem o cria é o comando `iniciar`.
    """
    if not banco.exists():
        raise ErroDeNegocio(f"O banco {banco} não existe. Use 'iniciar' para criá-lo.")

    engine = criar_engine(URL.create("sqlite", database=str(banco)))
    try:
        with Session(engine) as sessao, sessao.begin():
            yield sessao
    finally:
        engine.dispose()


def _iniciar(args: argparse.Namespace) -> None:
    banco: Path = args.banco

    if banco.exists():
        raise ErroDeNegocio(f"O banco {banco} já existe.")
    if not banco.parent.exists():
        raise ErroDeNegocio(f"A pasta {banco.parent} não existe.")

    engine = criar_engine(URL.create("sqlite", database=str(banco)))
    try:
        Base.metadata.create_all(engine)
    finally:
        engine.dispose()

    print(f"Banco criado em {banco}")


def _empresa_criar(args: argparse.Namespace) -> None:
    try:
        empresa = Empresa(razao_social=args.nome, cnpj=args.cnpj)
    except ValueError as erro:
        raise ErroDeNegocio(str(erro)) from erro

    with sessao_do_banco(args.banco) as sessao:
        try:
            RepositorioEmpresa(sessao).adicionar(empresa)
        except CnpjJaCadastrado as erro:
            raise ErroDeNegocio(
                f"Já existe uma empresa com o CNPJ {empresa.cnpj}."
            ) from erro

    print(f"Empresa cadastrada: {empresa.razao_social} ({empresa.cnpj})")
