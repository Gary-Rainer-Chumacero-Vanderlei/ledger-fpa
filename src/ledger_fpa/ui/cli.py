import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import URL

from ledger_fpa.infra.banco import criar_engine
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
    comandos = parser.add_subparsers(dest="comando", required=True)

    iniciar = comandos.add_parser("iniciar", help="cria o banco de dados")
    iniciar.set_defaults(executar=_iniciar)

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
