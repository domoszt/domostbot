# -*- coding: utf-8 -*-

"""
Cog para comandos de administração e moderação.
"""

import logging

import discord
from discord.ext import commands

from cogs._utilidades import format_brl

log = logging.getLogger(__name__)

MAX_PURGE_LIMIT = 100


class Admin(commands.Cog):
    """Cog para comandos de administração e moderação."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @property
    def economia_data_manager(self):
        """Resolve o DataManager dinamicamente para sobreviver a reloads."""
        economia_cog = self.bot.get_cog("Economia")
        return getattr(economia_cog, "data_manager", None)

    @commands.command(name="addgrana", help="Adiciona dinheiro à carteira de um membro. (Admin)")
    @commands.has_permissions(manage_guild=True)
    async def addgrana(self, ctx: commands.Context, membro: discord.Member, quantia: int):
        dm = self.economia_data_manager
        if not dm:
            return await ctx.send("❌ Erro: O sistema de economia não está pronto ou não foi carregado.")

        if membro.bot:
            return await ctx.send("Não é possível adicionar dinheiro a um bot.")
        if quantia <= 0:
            return await ctx.send("A quantia deve ser um número positivo.")

        await dm.update_balance(membro.id, quantia, "carteira")
        await ctx.send(f"✅ Adicionado **{format_brl(quantia)}** à carteira de {membro.mention}.")

    @commands.command(name="limpar", aliases=["clear"], help="Limpa mensagens do canal (1 a 100). (Admin)")
    @commands.has_permissions(manage_messages=True)
    @commands.bot_has_permissions(manage_messages=True)
    async def limpar(self, ctx: commands.Context, limite: int):
        if limite <= 0 or limite > MAX_PURGE_LIMIT:
            return await ctx.send(f"Informe um número de mensagens entre 1 e {MAX_PURGE_LIMIT}.")

        apagadas = await ctx.channel.purge(limit=limite + 1)
        total = max(0, len(apagadas) - 1)
        await ctx.send(
            f"🗑️ `{total}` mensagens foram apagadas por {ctx.author.mention}.",
            delete_after=5,
        )

    @commands.command(name="reload", help="Recarrega um Cog em tempo real. (Apenas Dono)")
    @commands.is_owner()
    async def reload(self, ctx: commands.Context, cog_name: str):
        nome_limpo = cog_name.strip().lower()
        if not nome_limpo.isidentifier() or nome_limpo.startswith("_"):
            return await ctx.send(f"⚠️ Nome de Cog inválido: `{cog_name}`.")

        try:
            await self.bot.reload_extension(f"cogs.{nome_limpo}")
            await ctx.send(f"✅ O Cog `{nome_limpo}` foi recarregado com sucesso!")
        except commands.ExtensionNotFound:
            await ctx.send(f"⚠️ O Cog `{nome_limpo}` não foi encontrado.")
        except Exception as e:
            log.error("Erro ao recarregar o cog '%s':", nome_limpo, exc_info=True)
            await ctx.send(f"❌ Ocorreu um erro ao recarregar o Cog `{nome_limpo}`:\n```py\n{e}\n```")


async def setup(bot: commands.Bot):
    await bot.add_cog(Admin(bot))
