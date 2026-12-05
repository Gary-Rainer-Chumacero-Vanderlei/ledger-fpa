from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ledger_fpa.domain.competencia import Competencia
from ledger_fpa.domain.conta_contabil import ContaContabil
from ledger_fpa.domain.lancamento import Lancamento
from ledger_fpa.domain.partida_lancamento import PartidaLancamento, TipoPartida
from ledger_fpa.domain.transacao_extrato import Sentido, TransacaoExtrato
from ledger_fpa.infra.repositorio_conta_contabil import RepositorioContaContabil
from ledger_fpa.infra.repositorio_fechamento import RepositorioFechamento
from ledger_fpa.infra.repositorio_lancamento import RepositorioLancamento
from ledger_fpa.infra.repositorio_transacao_importada import (
    RepositorioTransacaoImportada,
)


@dataclass(frozen=True)
class SelecaoExtrato:
    """Uma transação marcada para gerar lançamento, com a sua contrapartida."""

    transacao: TransacaoExtrato
    codigo_contrapartida: str


@dataclass(frozen=True)
class Problema:
    """Um motivo para recusar a geração. Sem identificador, vale para tudo."""

    mensagem: str
    identificador: str | None = None


class GeracaoRecusada(Exception):
    """A geração foi recusada. Guarda todos os problemas encontrados."""

    def __init__(self, problemas: tuple[Problema, ...]) -> None:
        super().__init__(f"{len(problemas)} problema(s) na geração dos lançamentos.")
        self.problemas = problemas


@dataclass(frozen=True)
class LancamentoPlanejado:
    """Uma transação nova, com as contas já resolvidas."""

    transacao: TransacaoExtrato
    conta_banco: ContaContabil
    contrapartida: ContaContabil


@dataclass(frozen=True)
class PlanoDeGeracao:
    """O que a verificação aprovou: transações novas e já importadas."""

    conta_banco_id: int
    novas: tuple[LancamentoPlanejado, ...]
    ja_importadas: tuple[str, ...]


@dataclass(frozen=True)
class LancamentoGerado:
    """Um lançamento criado a partir de uma transação do extrato."""

    lancamento_id: int
    lote: int
    identificador: str


@dataclass(frozen=True)
class ResultadoGeracao:
    """O que a geração fez: lançamentos criados e transações puladas."""

    lancamentos: tuple[LancamentoGerado, ...]
    ja_importadas: tuple[str, ...]


def verificar_geracao(
    sessao: Session,
    empresa_id: int,
    codigo_conta_banco: str,
    selecionadas: Sequence[SelecaoExtrato],
) -> PlanoDeGeracao:
    """Verifica a seleção inteira, sem gravar nada, e devolve o plano.

    Se houver qualquer problema, levanta `GeracaoRecusada` com todos eles.
    As transações já importadas são puladas e não são verificadas.
    """
    contas = RepositorioContaContabil(sessao, empresa_id)
    fechamento = RepositorioFechamento(sessao, empresa_id)
    problemas: list[Problema] = []

    conta_banco = contas.buscar_por_codigo(codigo_conta_banco)
    conta_banco_id = contas.buscar_id_por_codigo(codigo_conta_banco)
    if conta_banco is None or conta_banco_id is None:
        problemas.append(
            Problema(f"A conta do banco {codigo_conta_banco!r} não existe na empresa.")
        )
    elif not conta_banco.aceita_lancamento:
        problemas.append(
            Problema(f"A conta do banco {codigo_conta_banco!r} não é analítica.")
        )

    ja_importadas = _ja_importadas(sessao, empresa_id, conta_banco_id, selecionadas)

    novas: list[LancamentoPlanejado] = []
    vistos: set[str] = set()
    for selecao in selecionadas:
        identificador = selecao.transacao.identificador
        if identificador in ja_importadas:
            continue

        if identificador in vistos:
            problemas.append(
                Problema(
                    "O identificador aparece mais de uma vez na seleção.", identificador
                )
            )
            continue
        vistos.add(identificador)

        contrapartida, da_selecao = _verificar_selecao(
            selecao, codigo_conta_banco, contas, fechamento
        )
        problemas.extend(da_selecao)
        if conta_banco is not None and contrapartida is not None and not da_selecao:
            novas.append(
                LancamentoPlanejado(selecao.transacao, conta_banco, contrapartida)
            )

    if problemas or conta_banco_id is None:
        raise GeracaoRecusada(tuple(problemas))

    puladas = tuple(
        dict.fromkeys(
            s.transacao.identificador
            for s in selecionadas
            if s.transacao.identificador in ja_importadas
        )
    )
    return PlanoDeGeracao(conta_banco_id, tuple(novas), puladas)


def gerar_lancamentos_do_extrato(
    sessao: Session,
    empresa_id: int,
    codigo_conta_banco: str,
    selecionadas: Sequence[SelecaoExtrato],
) -> ResultadoGeracao:
    """Gera um lançamento por transação selecionada e as registra como importadas.

    Verifica tudo antes de gravar (`verificar_geracao`): se houver problema,
    nada é gravado. Não faz `commit` nem `rollback`: quem chama controla a
    transação e deve desfazê-la diante de qualquer exceção.
    """
    plano = verificar_geracao(sessao, empresa_id, codigo_conta_banco, selecionadas)

    lancamentos = RepositorioLancamento(sessao, empresa_id)
    importadas = RepositorioTransacaoImportada(sessao, empresa_id, plano.conta_banco_id)

    gerados: list[LancamentoGerado] = []
    lote = lancamentos.proximo_lote()
    for planejada in plano.novas:
        identificador = planejada.transacao.identificador
        lancamento_id = lancamentos.adicionar(_montar_lancamento(planejada, lote))
        importadas.registrar(identificador, lancamento_id)
        gerados.append(LancamentoGerado(lancamento_id, lote, identificador))
        lote += 1

    return ResultadoGeracao(tuple(gerados), plano.ja_importadas)


def _ja_importadas(
    sessao: Session,
    empresa_id: int,
    conta_banco_id: int | None,
    selecionadas: Sequence[SelecaoExtrato],
) -> set[str]:
    if conta_banco_id is None:
        return set()

    repositorio = RepositorioTransacaoImportada(sessao, empresa_id, conta_banco_id)
    return repositorio.ja_importadas(s.transacao.identificador for s in selecionadas)


def _verificar_selecao(
    selecao: SelecaoExtrato,
    codigo_conta_banco: str,
    contas: RepositorioContaContabil,
    fechamento: RepositorioFechamento,
) -> tuple[ContaContabil | None, list[Problema]]:
    codigo = selecao.codigo_contrapartida
    identificador = selecao.transacao.identificador
    problemas: list[Problema] = []

    contrapartida = contas.buscar_por_codigo(codigo)
    if contrapartida is None:
        problemas.append(
            Problema(
                f"A contrapartida {codigo!r} não existe na empresa.", identificador
            )
        )
    elif not contrapartida.aceita_lancamento:
        problemas.append(
            Problema(f"A contrapartida {codigo!r} não é analítica.", identificador)
        )
    elif codigo == codigo_conta_banco:
        problemas.append(
            Problema(
                f"A contrapartida não pode ser a própria conta do banco ({codigo!r}).",
                identificador,
            )
        )

    competencia = Competencia.de_data(selecao.transacao.data)
    if fechamento.esta_fechada(competencia):
        problemas.append(
            Problema(f"O período {competencia} está fechado.", identificador)
        )

    return contrapartida, problemas


def _montar_lancamento(planejada: LancamentoPlanejado, lote: int) -> Lancamento:
    transacao = planejada.transacao
    if transacao.sentido is Sentido.SOMA:
        debito, credito = planejada.conta_banco, planejada.contrapartida
    else:
        debito, credito = planejada.contrapartida, planejada.conta_banco

    return Lancamento(
        data=transacao.data,
        lote=lote,
        historico=transacao.historico,
        partidas=(
            PartidaLancamento(debito, TipoPartida.DEBITO, transacao.valor),
            PartidaLancamento(credito, TipoPartida.CREDITO, transacao.valor),
        ),
    )
