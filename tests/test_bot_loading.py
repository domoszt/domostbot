import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from discord.ext import commands

from main import DomostBot


async def test_setup_hook_carrega_todos_os_cogs_e_reload_funciona():
    async with DomostBot() as bot:
        await bot.setup_hook()

        expected_cogs = {"Admin", "Cassino", "Economia", "Geral", "Mercado"}
        assert set(bot.cogs.keys()) == expected_cogs

        # Todos os comandos públicos devem ter descrição de ajuda
        for cmd in bot.commands:
            assert cmd.help and cmd.help.strip(), f"Comando !{cmd.name} está sem help"

        # Integração dinâmica com DataManager (sem precisar de on_ready)
        economia_dm = bot.get_cog("Economia").data_manager
        assert bot.get_cog("Admin").economia_data_manager is economia_dm
        assert bot.get_cog("Cassino").data_manager is economia_dm
        assert bot.get_cog("Mercado").data_manager is economia_dm

        # Reload do cog Economia mantém os demais cogs apontando para o novo DataManager e cancela a task antiga
        task_economia_antiga = bot.get_cog("Economia").evento_economico_diario
        task_mercado_antiga = bot.get_cog("Mercado").update_prices

        await bot.reload_extension("cogs.economia")
        await bot.reload_extension("cogs.mercado")
        await asyncio.sleep(0)

        novo_dm = bot.get_cog("Economia").data_manager
        assert novo_dm is not economia_dm
        assert bot.get_cog("Admin").economia_data_manager is novo_dm
        assert bot.get_cog("Cassino").data_manager is novo_dm
        assert bot.get_cog("Mercado").data_manager is novo_dm
        assert not task_economia_antiga.is_running()
        assert not task_mercado_antiga.is_running()


async def test_on_command_error_trata_erros_de_uso():
    async with DomostBot() as bot:
        ctx = SimpleNamespace(
            send=AsyncMock(),
            author=SimpleNamespace(mention="<@1>"),
            command="comprar",
        )

        # CommandNotFound é ignorado silenciosamente
        await bot.on_command_error(ctx, commands.CommandNotFound())
        assert ctx.send.await_count == 0

        # BadArgument dá mensagem amigável (e não erro interno)
        await bot.on_command_error(ctx, commands.BadArgument("erro"))
        msg = ctx.send.call_args.args[0]
        assert "Argumento inválido" in msg

        # MemberNotFound dá mensagem amigável
        await bot.on_command_error(ctx, commands.MemberNotFound("!limpar"))
        msg = ctx.send.call_args.args[0]
        assert "!limpar" in msg
