# -*- coding: utf-8 -*-

"""
Ponto de entrada principal para o Domost Bot.

Este script é responsável por:
1. Configurar o logging global (bot e todos os cogs) com rotação de arquivo.
2. Carregar variáveis de ambiente.
3. Definir as intenções (Intents) e inicializar o cliente.
4. Carregar todas as extensões (cogs) da pasta /cogs, ignorando scripts internos.
5. Implementar o manipulador de erros global.
6. Iniciar a conexão do bot com a API do Discord.
"""

import asyncio
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path

import discord
from discord.ext import commands
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
COGS_DIR = BASE_DIR / "cogs"
LOG_FILE = BASE_DIR / "domostbot.log"

logger = logging.getLogger("domostbot")


def configure_logging() -> None:
    """Configura o root logger para capturar logs do discord.py e de todos os cogs."""
    root_logger = logging.getLogger()
    if root_logger.handlers:
        return

    log_formatter = logging.Formatter("%(asctime)s:%(levelname)s:%(name)s: %(message)s")

    file_handler = RotatingFileHandler(
        filename=LOG_FILE,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setFormatter(log_formatter)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(log_formatter)

    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(stream_handler)

    # Mantém o logger interno do discord.py em INFO sem duplicar handlers
    logging.getLogger("discord").setLevel(logging.INFO)


def create_intents() -> discord.Intents:
    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    return intents


class DomostBot(commands.Bot):
    """Subclasse de commands.Bot com carregamento automático de cogs e tratamento global de erros."""

    def __init__(self, command_prefix: str = "!"):
        super().__init__(
            command_prefix=command_prefix,
            intents=create_intents(),
            help_command=None,
        )
        # Lock de concorrência para operações de economia/mercado
        self.economy_lock = asyncio.Lock()

    async def setup_hook(self) -> None:
        """
        Executado antes da conexão WebSocket.
        Varre a pasta /cogs e carrega apenas extensões válidas (ignorando prefixo '_').
        """
        logger.info("Carregando extensões (cogs)...")

        if not COGS_DIR.exists():
            logger.error("Diretório de cogs não encontrado: %s", COGS_DIR)
            return

        for filepath in sorted(COGS_DIR.iterdir()):
            if filepath.suffix == ".py" and not filepath.name.startswith("_"):
                cog_name = f"cogs.{filepath.stem}"
                try:
                    await self.load_extension(cog_name)
                    logger.info('Cog "%s" carregado com sucesso.', cog_name)
                except Exception:
                    logger.error('Erro ao carregar o Cog "%s".', cog_name, exc_info=True)

    async def on_ready(self) -> None:
        if self.user:
            logger.info("Login efetuado com sucesso como %s (ID: %s)", self.user, self.user.id)
        logger.info("Bot está online e pronto.")
        logger.info("-----------------------------------------")

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        """Captura exceções disparadas em qualquer comando e devolve feedback claro ao usuário."""
        if isinstance(error, commands.CommandNotFound):
            return

        causa_original = getattr(error, "original", error)

        if isinstance(causa_original, commands.CommandOnCooldown):
            minutos, segundos = divmod(causa_original.retry_after, 60)
            tempo_restante = f"{int(minutos)}m {int(segundos)}s"
            embed = discord.Embed(
                title="✋ Calma aí!",
                description=f"Você precisa esperar mais **{tempo_restante}**.",
                color=discord.Color.orange(),
            )
            await ctx.send(embed=embed, delete_after=10)

        elif isinstance(causa_original, commands.MissingPermissions):
            await ctx.send(
                f"❌ {ctx.author.mention}, você não tem permissão para usar este comando!",
                delete_after=10,
            )

        elif isinstance(causa_original, commands.BotMissingPermissions):
            perms = ", ".join(causa_original.missing_permissions)
            await ctx.send(
                f"❌ Não tenho permissão suficiente para executar este comando (`{perms}`).",
                delete_after=10,
            )

        elif isinstance(causa_original, commands.NotOwner):
            await ctx.send(
                "❌ Este comando é restrito ao desenvolvedor da aplicação.",
                delete_after=10,
            )

        elif isinstance(causa_original, commands.NoPrivateMessage):
            await ctx.send("❌ Este comando só pode ser usado dentro de um servidor.")

        elif isinstance(causa_original, commands.MissingRequiredArgument):
            await ctx.send(
                f"⚠️ Falta o argumento obrigatório `{causa_original.param.name}`. Use `!ajuda` para ver os comandos.",
                delete_after=12,
            )

        elif isinstance(causa_original, commands.MemberNotFound):
            await ctx.send(
                f"⚠️ Membro `{causa_original.argument}` não encontrado neste servidor.",
                delete_after=10,
            )

        elif isinstance(causa_original, commands.BadArgument):
            await ctx.send(
                "⚠️ Argumento inválido! Verifique os parâmetros do comando e tente novamente.",
                delete_after=10,
            )

        else:
            logger.error(
                "Erro inesperado no comando '%s' invocado por '%s':",
                ctx.command,
                ctx.author,
                exc_info=causa_original,
            )
            await ctx.send("😵 Ocorreu um erro interno na execução deste comando.")


async def main() -> None:
    configure_logging()
    load_dotenv(BASE_DIR / ".env")
    discord_token = os.getenv("DISCORD_TOKEN")

    if not discord_token:
        logger.critical("ERRO CRÍTICO: O 'DISCORD_TOKEN' não foi encontrado no ambiente.")
        raise SystemExit("Token não configurado. O bot não pode iniciar.")

    bot = DomostBot()
    async with bot:
        await bot.start(discord_token)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Encerramento solicitado pelo usuário (Ctrl+C).")
    except SystemExit:
        raise
    except Exception:
        logger.critical("Falha irrecuperável durante a inicialização:", exc_info=True)
