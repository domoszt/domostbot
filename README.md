# Domost Bot

Bot multifuncional para Discord desenvolvido em Python (`discord.py` 2.x), com sistema de economia, bolsa de valores com gráficos, jogos de cassino (Blackjack PvE/PvP), utilidades e moderação.

## Funcionalidades

- **Geral**: `!ping`, `!ajuda` (menu interativo paginado), `!calcular` (calculadora segura via AST).
- **Economia**: `!saldo`, `!trabalhar`, `!depositar`, `!sacar`, `!pagar`, `!roubar`, `!topricos`, além de ciclo automático diário de juros (2%) e imposto sobre riqueza (1%).
- **Cassino**: `!blackjack` (contra a Casa), `!bjdesafio` (1 vs 1 com botões interativos) e `!roleta` (Roleta Europeia `0–36` com mesa interativa, cores, dúzias, regra *La Partage* no Zero e Número Relâmpago de `50x`).
- **Mercado de Ações**: `!mercado`, `!comprar`, `!vender`, `!portfolio`, `!grafico` (gerado em memória com Matplotlib) e atualização automática de cotações a cada 5 minutos.
- **Administração**: `!addgrana`, `!limpar` (1–100 mensagens), `!reload` (recarregamento de cogs em tempo real).

## Requisitos

- Python 3.12+
- Um bot criado no [Discord Developer Portal](https://discord.com/developers/applications) com as Privileged Gateway Intents ativadas:
  - **Message Content Intent**
  - **Server Members Intent**

## Instalação e Execução

```powershell
# 1. Criar e ativar o ambiente virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Instalar dependências
pip install -r requirements.txt

# 3. Configurar variáveis de ambiente
Copy-Item .env.example .env
# Edite o arquivo .env e preencha DISCORD_TOKEN

# 4. Executar o bot
python main.py
```

## Executando os Testes

```powershell
pip install -r requirements-dev.txt
pytest -v
```

## Estrutura do Projeto

```text
domostbot/
├── main.py                  # Ponto de entrada, logging global e carregamento de cogs
├── cogs/
│   ├── _roleta.py           # Motor, embeds e views interativas da Roleta Europeia
│   ├── _utilidades.py       # SafeCalculator, format_brl e I/O atômico em JSON
│   ├── admin.py             # Comandos administrativos
│   ├── cassino.py           # Blackjack PvE e PvP
│   ├── economia.py          # DataManager e comandos financeiros
│   ├── geral.py             # Ajuda paginada, ping e calculadora
│   └── mercado.py           # Bolsa de valores e geração de gráficos
├── tests/                   # Suíte de testes automatizados (pytest)
├── requirements.txt         # Dependências de produção
├── requirements-dev.txt     # Dependências de desenvolvimento e testes
└── .env.example             # Modelo de configuração de variáveis de ambiente
```
