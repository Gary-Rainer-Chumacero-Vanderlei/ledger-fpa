# Modelo de dados

Modelo entidade-relacionamento do módulo de contabilidade (milestone M1 a M5). Os valores monetários usam `Decimal`, nunca `float`.

## Diagrama

```mermaid
erDiagram
    EMPRESA ||--o{ CONTA_CONTABIL : possui
    EMPRESA ||--o{ LANCAMENTO : possui
    LANCAMENTO ||--|{ PARTIDA_LANCAMENTO : contem
    CONTA_CONTABIL ||--o{ PARTIDA_LANCAMENTO : recebe
    CONTA_CONTABIL |o--o{ CONTA_CONTABIL : "e pai de"
    EMPRESA ||--o| FECHAMENTO : possui
    EMPRESA ||--o{ TRANSACAO_IMPORTADA : possui
    CONTA_CONTABIL ||--o{ TRANSACAO_IMPORTADA : "é o banco de"
    LANCAMENTO ||--o{ TRANSACAO_IMPORTADA : "originou"

    EMPRESA {
        int id PK
        string razao_social
        string cnpj
    }

    CONTA_CONTABIL {
        int id PK
        int empresa_id FK
        int conta_pai_id FK
        string codigo
        string nome
        string natureza
        string tipo
    }

    LANCAMENTO {
        int id PK
        int empresa_id FK
        date data
        int lote
        string historico
    }

    PARTIDA_LANCAMENTO {
        int id PK
        int lancamento_id FK
        int conta_id FK
        string tipo
        int valor_centavos
    }

    FECHAMENTO {
        int id PK
        int empresa_id FK
        int ano
        int mes
    }

    TRANSACAO_IMPORTADA {
        int id PK
        int empresa_id FK
        int conta_id FK
        int lancamento_id FK
        string identificador
    }
```

## Regras

- Toda tabela, exceto `EMPRESA`, tem `empresa_id`, para isolar os dados de cada empresa.
- Lançamentos só podem usar contas **analíticas**. Essa regra fica no domínio, com testes.
- Em cada lançamento, a soma dos débitos deve ser igual à soma dos créditos.
- Um lançamento tem ao menos uma partida de débito e uma de crédito.
- No domínio, valores monetários usam `Decimal`. No banco, são guardados em centavos (inteiro), conforme o [ADR 0002](adr/0002-guardar-valores-em-centavos.md).
- O CNPJ da empresa é único.
- O código da conta é único dentro de cada empresa.
- O lote do lançamento é único dentro de cada empresa.
- O valor da partida (`valor_centavos`) deve ser maior que zero.
- A regra de débitos iguais a créditos é verificada no domínio, e não no banco.
- O CNPJ deve ter dígitos verificadores corretos (módulo 11, inclusive no formato alfanumérico). A regra é verificada no domínio.
- O código da conta descende do código do pai (`1.1.01.001` sob `1.1.01`). A regra é verificada no domínio.
- O pai de uma conta deve ser sintético. A regra é verificada no repositório, que consulta o tipo do pai.
- A conta de cada partida deve existir na empresa do lançamento e ser analítica. A regra é verificada no repositório, lendo o banco.
- O lançamento é gravado por inteiro ou não é gravado: o repositório verifica todas as regras antes de gravar qualquer linha.
- A competência (ano e mês) é um objeto de domínio ordenável. No banco, o fechamento guarda `ano` (1 a 9999) e `mes` (1 a 12), com restrições de intervalo.
- Cada empresa tem no máximo um registro de fechamento, com a última competência fechada (`empresa_id` único). Sem registro, nenhum período está fechado.
- O primeiro fechamento da empresa pode ser de qualquer competência. Os seguintes só aceitam a competência imediatamente posterior. A regra é verificada no repositório de fechamento.
- Um lançamento com data em competência igual ou anterior à última fechada é recusado, antes de gravar qualquer linha. A regra é verificada no repositório de lançamentos (ADR 0004).
- A transação importada registra que uma transação de extrato bancário virou lançamento. Guarda a empresa, a conta contábil do banco, o identificador da transação no extrato (`FITID`) e o lançamento gerado. As transações não marcadas para gerar não são registradas e voltam a aparecer em uma nova importação.
- O identificador é único por empresa e conta do banco: o mesmo identificador pode existir em outra conta do banco ou em outra empresa, mas não repetido na mesma. Ele não pode ser vazio.
- A transação do extrato (`TransacaoExtrato`) existe só no domínio e não é gravada. A tabela guarda apenas o vínculo com o lançamento, que já tem a data, o histórico e os valores.
- Cada lançamento gerado vem de uma só transação, mas essa regra é da camada de aplicação: o banco não a impõe, porque `lancamento_id` não é único.
- A geração (`gerar_lancamentos_do_extrato`) verifica todas as transações antes de gravar a primeira. Se houver qualquer problema (conta inexistente ou sintética, contrapartida igual à conta do banco, período fechado ou identificador repetido), nada é gravado. As transações já importadas são puladas.
- Fora deste modelo: usuários (M8).
