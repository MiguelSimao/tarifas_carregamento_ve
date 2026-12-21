# tarifas_carregamento_ve

Dataset open-source e especificações para tarifas de carregamento de veículos elétricos (EVs).

---

## Visão Geral

Este repositório contém a definição de tarifários de CPOs (Charge Point Operators) e MSPs (Mobility Service Providers). Os dados são fornecidos em formato **YAML** e validados automaticamente com schemas em **Pydantic**. Os ficheiros são compilados num dataset central consolidado (`data/tariffs_main.json`).

---

## Arquitetura & Decisão de Design (DSL vs. OCPI)

O modelo de dados deste repositório foi desenhado como uma **DSL (Domain Specific Language) de alto nível** focada em **planos e tarifários comerciais B2C** de eMSPs e CPOs.

### Porque não usar a especificação OCPI pura?

- **Scope Comercial vs. Ponto de Carga**: OCPI (Open Charge Point Interface) é um protocolo B2B otimizado para tarifas por ponto de carga. Em contrapartida, os tarifários eMSP aplicam-se a **grupos de pontos de carregamento / redes integradas**, com regras como subscrições mensais, cashbacks, filtros de inclusão/exclusão de CPOs e variações por método de pagamento (`APP`, `RFID_CARD`, `ADHOC`).
- **Escrita Declarativa Humana**: A estrutura declarativa em YAML foi desenhada para ser intuitiva, concisa e fácil de manter, evitando a verbosidade do OCPI sem perder a capacidade de expressar regras complexas.

Apesar de ser uma DSL de alto nível, o modelo mantém **compatibilidade concetual com OCPI**.

---

## Estrutura do Repositório

```text
tarifas_carregamento_ve/
├── data/
│   ├── tariffs_schema.json    # Schema JSON
│   ├── tariffs_main.json      # Dataset consolidado
│   ├── raw/                   # Extrações brutas / intermédias (ignorado no git)
│   └── pt/                    # Tarifários (Portugal) em formato YAML
│       ├── continente.yaml
│       ├── galp.yaml
│       ├── tesla.yaml
│       └── ...
├── src/
│   └── tariffs/
│       ├── model.py           # Modelos Pydantic
│       ├── validate.py        # Validador de YAMLs
│       ├── compile.py         # Compilador para data/tariffs_main.json
│       ├── generate_schema.py # Gerador de schema JSON
│       ├── supercharger/      # Módulo e CLI de Superchargers (Tesla)
│       │   ├── cli.py         # Interface de linha de comandos
│       │   ├── extract.py     # Descarregamento e extração de tarifários
│       │   └── update.py      # Atualização declarativa de tesla.yaml
│       └── template.yaml      # Exemplo de referência
└── tests/                     # Conjunto de testes
```

---

## Utilização e Comandos CLI

Pré-requisitos:
- [`uv`](https://github.com/astral-sh/uv)


### 1. Instalar dependências
```bash
uv sync
```

### 2. Validar ficheiros YAML
```bash
uv run tariffs-validate
```

### 3. Compilar dataset
```bash
uv run tariffs-compile
```

### 4. Gerar schema JSON
```bash
uv run tariffs-generate-schema
```

### 5. Executar testes
```bash
uv run pytest
```
---


## Atualização de preços para Tesla Superchargers

O repositório inclui uma ferramenta CLI que obtém os tarifários mais recentes da rede Supercharger (via [suc-tracker.eu](https://suc-tracker.eu)) e atualiza automaticamente os planos `Member` e `Non-Member` no ficheiro `data/pt/tesla.yaml`.

- **Atualização automática** (descarrega tarifários e atualiza `data/pt/tesla.yaml`):
  ```bash
  uv run extract-supercharger-prices --update
  ```

- **Pipeline completo após atualização**:
  ```bash
  uv run extract-supercharger-prices --update
  uv run tariffs-validate
  uv run tariffs-compile
  ```


---

## Migrações

Para migrar consumidores de dados e ficheiros YAML da versão **1.0** para a **2.0**, consulte [docs/migrations/v1_to_v2.md](docs/migrations/v1_to_v2.md).


---

## Como Contribuir

Consulte o guia detalhado em [CONTRIBUTING.md](CONTRIBUTING.md) para adicionar novos tarifários ou atualizar tarifários existentes.

---

## Licença (Dual License)

- **Código & Ferramentas**: [Licença MIT](LICENSE.md#1-software-code--tooling-mit-license)
- **Datasets YAML & JSON**: [Creative Commons Attribution 4.0 International (CC-BY-4.0)](LICENSE.md#2-dataset-files--specifications-cc-by-40)
