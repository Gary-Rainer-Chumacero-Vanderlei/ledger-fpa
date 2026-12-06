# ADR 0007: Interface de linha de comando

## Status

Aceito

## Contexto

O núcleo contábil e a importação de extrato estão prontos e testados, mas nada ainda pode ser usado por uma pessoa. Os ADRs 0003 e 0006 deixaram para "quem chama" o controle da transação (`commit` e `rollback`), e essa decisão cabe à interface. O destino do primeiro release (`v0.1.0`) é um executável gerado com o PyInstaller.

Medições feitas antes desta decisão, com o mesmo programa de dois comandos escrito das duas formas (Linux, Python 3.12, PyInstaller 6.22.3):

- O Typer 0.29.3 exige Python 3.11 ou superior e instala mais 11 pacotes (entre eles `pydantic`, que tem uma parte compilada, `rich` e `pygments`), cerca de 24 MB em disco. O `argparse` é da biblioteca padrão.
- Tempo para importar: 18 ms com `argparse` e 63 ms com o Typer.
- Executável de arquivo único: 7,1 MB com `argparse` e 17,4 MB com o Typer.
- Tempo por execução do executável: 143 ms com `argparse` e 428 ms com o Typer.
- Os dois passaram nos mesmos três testes e no `mypy` estrito. As mensagens de erro padrão são em inglês nas duas bibliotecas.
- Com um banco SQLite em arquivo, `with Session(engine) as sessao, sessao.begin():` confirma a transação ao sair do bloco e a desfaz quando há exceção.
- `create_all` pode ser repetido sem apagar dados, mas não acrescenta colunas a uma tabela que já existe.

## Decisão

**Biblioteca**

- A interface é uma linha de comando feita com o `argparse`, sem dependência nova.

**Estrutura**

- O código fica em `ledger_fpa.ui.cli`, com `construir_parser()` e `main(argv)` que devolve o código de saída. Assim os testes chamam `main([...])` direto, sem iniciar um processo.
- O comando é `ledger-fpa` (ponto de entrada no `pyproject.toml`), e `python -m ledger_fpa` também funciona.
- Códigos de saída: 0 para sucesso, 1 para erro de negócio (as exceções do projeto, com mensagem em português na saída de erro) e 2 para erro de uso (o `argparse`).
- A camada `ui` só traduz os argumentos, abre a sessão, chama os casos de uso e imprime. As regras continuam em `app`, `domain` e `infra`.

**Banco**

- O banco é um arquivo SQLite, indicado pela opção `--banco` (padrão `ledger-fpa.db` na pasta atual).
- O comando `iniciar` cria o arquivo e as tabelas. Os demais comandos recusam um arquivo que não existe, para que um erro de digitação no caminho não crie um banco vazio.
- Arquivos `*.db` entram no `.gitignore`.
- Não há migrações no `v0.1.0`. O banco criado por essa versão é de demonstração e pode não funcionar com versões futuras que mudem o esquema. Migrações (Alembic) serão decididas antes da primeira mudança de esquema depois do `v0.1.0`.

**Transação**

- Cada comando abre uma sessão e executa dentro de `with Session(engine) as sessao, sessao.begin():`. A transação é confirmada ao final e desfeita diante de qualquer exceção.

**Empresa**

- Os comandos que trabalham sobre uma empresa a identificam pelo CNPJ (`--cnpj`). O `RepositorioEmpresa` ganha uma busca do `id` pelo CNPJ.

**Comandos do `v0.1.0`**

- `iniciar`: cria o banco.
- `empresa criar`: cadastra a empresa.
- `contas importar`: importa o plano de contas de um arquivo CSV.
- `extrato preparar`: lê um OFX e grava um arquivo CSV de revisão, com uma linha por transação.
- `extrato gerar`: lê o arquivo de revisão e gera os lançamentos das linhas que tiverem a contrapartida preenchida (preencher a contrapartida equivale a marcar a transação).
- `periodo fechar`: fecha a competência seguinte.
- `lancamentos listar`: lista os lançamentos.

**Idioma**

- Ajudas e mensagens do projeto são em português. As mensagens padrão do `argparse` (por exemplo, argumento obrigatório ausente) continuam em inglês.

## Alternativas consideradas

- **Typer:** tem a saída mais bonita e o autocompletar automático, e é tão testável e tipável quanto o `argparse`. Foi descartado pelo custo medido: executável 2,4 vezes maior, partida 3 vezes mais lenta e uma árvore de dependências maior que a do projeto inteiro.
- **Interface gráfica ou web:** mais pesada e sem necessidade agora. A camada `app` permite acrescentá-la depois sem mudar as regras.
- **Criar o banco implicitamente em qualquer comando:** descartado, porque um caminho digitado errado criaria um banco vazio sem avisar.
- **SAVEPOINT para o tudo-ou-nada:** continua descartado, pelo motivo do ADR 0006.

## Consequências

**Positivas**

- Nenhuma dependência nova, e o executável do PyInstaller fica menor e inicia mais rápido.
- Os comandos são testáveis chamando `main([...])`.
- As regras seguem fora da interface, e uma interface diferente poderá reutilizá-las.

**Negativas**

- O `argparse` pede mais código de montagem dos subcomandos e tem saída simples, sem cores e sem autocompletar.
- As mensagens padrão de erro de uso ficam em inglês.
- O banco do `v0.1.0` não é atualizável entre versões.
- Cada execução abre e fecha o banco, o que é aceitável para uso interativo.

## Pontos em aberto

- O formato exato dos arquivos CSV (plano de contas e revisão do extrato): separador, codificação (aceitar UTF-8 com BOM, como o Excel grava) e colunas. Será decidido nos PRs correspondentes.
- Como a opção `--banco` se combina com uma variável de ambiente, se isso for necessário.
