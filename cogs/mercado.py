# -*- coding: utf-8 -*-

"""
Cog para o sistema de bolsa de valores com tendências e gráficos em memória.
Totalmente integrado ao DataManager da Economia para transações atômicas.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import io
import logging
import os
from pathlib import Path
import random
from typing import Dict, List, Optional

import discord
from discord.ext import commands, tasks
import matplotlib
matplotlib.use("Agg")
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from cogs._utilidades import format_brl, ler_json_seguro, salvar_json_atomico

log = logging.getLogger(__name__)

DIRETORIO_RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO_MERCADO = DIRETORIO_RAIZ / "mercado.json"
ARQUIVO_HISTORICO = DIRETORIO_RAIZ / "historico_mercado.json"

CANAL_ANUNCIOS_MERCADO_ID = int(os.getenv("CANAL_ANUNCIOS_MERCADO_ID", "1407388860392144968"))

ACOES_INICIAIS: Dict[str, Dict] = {
    "DMS": {"nome": "Domost Dynamics", "preco": 50.0, "preco_anterior": 50.0, "tendencia": "estavel"},
    "VLI": {"nome": "Vale a Pena S.A.", "preco": 100.0, "preco_anterior": 100.0, "tendencia": "estavel"},
    "PTR": {"nome": "Petrobrásica", "preco": 25.0, "preco_anterior": 25.0, "tendencia": "estavel"},
    "ITU": {"nome": "Banco Itudo", "preco": 30.0, "preco_anterior": 30.0, "tendencia": "estavel"},
    "MGL": {"nome": "Magazine Luiza & Cia", "preco": 10.0, "preco_anterior": 10.0, "tendencia": "estavel"},
    "APPL": {"nome": "Maçã Inc.", "preco": 200.0, "preco_anterior": 200.0, "tendencia": "estavel"},
    "AMZN": {"nome": "Amazônia Prime", "preco": 150.0, "preco_anterior": 150.0, "tendencia": "estavel"},
    "TSL": {"nome": "Tesla Motors Corporation", "preco": 180.0, "preco_anterior": 180.0, "tendencia": "estavel"},
}


def gerar_grafico_bytes(nome_acao: str, simbolo: str, precos: List[float]) -> bytes:
    """Renderiza o gráfico de preços em memória usando a API orientada a objetos (thread-safe)."""
    fig = Figure(figsize=(10, 5), dpi=100, facecolor="#1e1f22")
    ax = fig.add_subplot(111)
    ax.set_facecolor("#2b2d31")

    cor_linha = "#57f287" if precos[-1] >= precos[0] else "#ed4245"
    ax.plot(precos, color=cor_linha, linewidth=2.5, marker="o", markersize=4)

    ax.set_title(f"Histórico de Preços de {nome_acao} ({simbolo})", color="white", fontsize=14, pad=12)
    ax.set_xlabel("Tempo (Atualizações a cada 5 min)", color="#b5bac1")
    ax.set_ylabel("Preço (R$)", color="#b5bac1")
    ax.tick_params(colors="#b5bac1")
    for spine in ax.spines.values():
        spine.set_color("#4e5058")
    ax.grid(True, color="#4e5058", linestyle="--", linewidth=0.5, alpha=0.6)

    buffer = io.BytesIO()
    FigureCanvasAgg(fig).print_png(buffer)
    buffer.seek(0)
    return buffer.getvalue()


class Mercado(commands.Cog):
    """Bolsa de valores simulada com compra, venda, portfólio e gráficos."""

    def __init__(
        self,
        bot: commands.Bot,
        mercado_path: Path = ARQUIVO_MERCADO,
        historico_path: Path = ARQUIVO_HISTORICO,
    ):
        self.bot = bot
        self.mercado_path = mercado_path
        self.historico_path = historico_path
        self._garantir_arquivos()
        self.update_prices.start()

    async def cog_unload(self) -> None:
        self.update_prices.cancel()

    @property
    def data_manager(self):
        """Resolve o DataManager dinamicamente para sobreviver a reloads."""
        economia_cog = self.bot.get_cog("Economia")
        return getattr(economia_cog, "data_manager", None)

    def _garantir_arquivos(self) -> None:
        """Garante que os arquivos do mercado existam e tenham ações padrão caso vazios."""
        mercado = ler_json_seguro(self.mercado_path, default={})
        if not mercado:
            salvar_json_atomico(self.mercado_path, ACOES_INICIAIS)

        if not self.historico_path.exists():
            historico_inicial = {
                simbolo: [info["preco"]] for simbolo, info in (mercado or ACOES_INICIAIS).items()
            }
            salvar_json_atomico(self.historico_path, historico_inicial)

    def _ler_mercado(self) -> dict:
        return ler_json_seguro(self.mercado_path, default={})

    def _salvar_mercado(self, dados: dict) -> None:
        salvar_json_atomico(self.mercado_path, dados)

    def _ler_historico(self) -> dict:
        return ler_json_seguro(self.historico_path, default={})

    def _salvar_historico(self, dados: dict) -> None:
        salvar_json_atomico(self.historico_path, dados)

    async def atualizar_precos_ciclo(self) -> None:
        """Executa um ciclo de atualização de preços e histórico sob lock."""
        async with self.bot.economy_lock:
            mercado = self._ler_mercado()
            historico = self._ler_historico()

            for simbolo, info in mercado.items():
                preco_atual = float(info["preco"])
                tendencia_atual = info.get("tendencia", "estavel")
                info["preco_anterior"] = preco_atual

                if tendencia_atual == "alta":
                    mudanca_percentual = random.uniform(-0.03, 0.10)
                elif tendencia_atual == "baixa":
                    mudanca_percentual = random.uniform(-0.10, 0.03)
                else:
                    mudanca_percentual = random.uniform(-0.05, 0.05)

                novo_preco = max(1.0, round(preco_atual * (1 + mudanca_percentual), 2))
                info["preco"] = novo_preco

                if random.randint(1, 4) == 1:
                    info["tendencia"] = random.choice(["alta", "baixa", "estavel"])

                hist = historico.setdefault(simbolo, [])
                hist.append(novo_preco)
                if len(hist) > 10:
                    historico[simbolo] = hist[-10:]

            self._salvar_mercado(mercado)
            self._salvar_historico(historico)

    @tasks.loop(minutes=5)
    async def update_prices(self) -> None:
        """Atualiza os preços das ações periodicamente."""
        await self.atualizar_precos_ciclo()

        fuso_horario_brasilia = timezone(timedelta(hours=-3))
        hora_formatada = datetime.now(fuso_horario_brasilia).strftime("%H:%M:%S")
        log.info("[Mercado] Preços e histórico atualizados às %s (BRT).", hora_formatada)

        canal = self.bot.get_channel(CANAL_ANUNCIOS_MERCADO_ID)
        if canal:
            embed = discord.Embed(
                title="🔔 Atualização do Mercado!",
                description="Os preços das ações foram atualizados!",
                color=discord.Color.blue(),
            )
            embed.set_footer(text=f"Última atualização às {hora_formatada} (Horário de Brasília)")
            try:
                await canal.send(embed=embed)
            except Exception as e:
                log.error("Erro ao enviar anúncio do mercado: %s", e)

    @update_prices.before_loop
    async def before_update_prices(self) -> None:
        await self.bot.wait_until_ready()

    # --- Comandos do Usuário ---

    @commands.command(name="mercado", aliases=["acoes", "bolsa"], help="Exibe as cotações atuais das ações.")
    async def mercado(self, ctx: commands.Context):
        async with self.bot.economy_lock:
            dados = self._ler_mercado()

        if not dados:
            return await ctx.send("Nenhuma ação disponível no mercado no momento.")

        embed = discord.Embed(
            title="📈 Mercado de Ações 📉",
            description="Cotações em tempo real com tendências.",
            color=discord.Color.dark_blue(),
        )

        for simbolo, info in list(dados.items())[:25]:
            preco = float(info["preco"])
            preco_ant = float(info.get("preco_anterior", preco))

            if preco > preco_ant:
                emoji = "🔺"
            elif preco < preco_ant:
                emoji = "🔻"
            else:
                emoji = "🔸"

            mudanca_pct = ((preco - preco_ant) / preco_ant * 100) if preco_ant > 0 else 0.0
            embed.add_field(
                name=f"{emoji} **{info['nome']} ({simbolo})**",
                value=f"`{format_brl(preco)}` (`{mudanca_pct:+.2f}%`)",
                inline=True,
            )

        embed.set_footer(text="Os preços são atualizados a cada 5 minutos.")
        await ctx.send(embed=embed)

    @commands.command(name="comprar", help="Compra ações da bolsa (aceita quantidade ou 'all'/'tudo').")
    async def comprar(self, ctx: commands.Context, simbolo: str, quantidade_str: str):
        simbolo_upper = simbolo.upper()
        dm = self.data_manager
        if not dm:
            return await ctx.send("O sistema financeiro está indisponível.")

        async with self.bot.economy_lock:
            mercado = self._ler_mercado()
        if simbolo_upper not in mercado:
            return await ctx.send(f"A ação `{simbolo_upper}` não existe.")

        preco_por_acao = float(mercado[simbolo_upper]["preco"])
        nome_acao = mercado[simbolo_upper]["nome"]

        if quantidade_str.lower() in ("all", "tudo"):
            user_data = await dm.get_user_data(ctx.author.id)
            carteira = float(user_data.get("carteira", 0.0))
            quantidade = int(carteira // preco_por_acao)
            if quantidade <= 0:
                return await ctx.send(
                    f"Dinheiro insuficiente para comprar sequer 1 ação de `{simbolo_upper}` (`{format_brl(preco_por_acao)}`)."
                )
        else:
            try:
                quantidade = int(quantidade_str)
            except ValueError:
                return await ctx.send("Insira uma quantidade inteira válida ou 'tudo'.")
            if quantidade <= 0:
                return await ctx.send("A quantidade deve ser positiva.")

        sucesso, resultado = await dm.buy_stock(ctx.author.id, simbolo_upper, preco_por_acao, quantidade)
        if not sucesso:
            if resultado.get("erro") == "saldo_insuficiente":
                return await ctx.send(
                    f"Dinheiro insuficiente! Custo: `{format_brl(resultado['custo_total'])}`."
                )
            return await ctx.send("Não foi possível concluir a compra.")

        embed = discord.Embed(
            title="✅ Compra Realizada!",
            description=f"Você comprou **{quantidade}** ações de **{nome_acao}**.",
            color=discord.Color.brand_green(),
        )
        embed.add_field(name="Custo Total", value=f"`{format_brl(resultado['custo_total'])}`")
        embed.set_footer(text=f"Preço por ação: {format_brl(preco_por_acao)}")
        await ctx.send(embed=embed)

    @commands.command(name="vender", help="Vende ações da sua carteira (aceita quantidade ou 'all'/'tudo').")
    async def vender(self, ctx: commands.Context, simbolo: str, quantidade_str: str):
        simbolo_upper = simbolo.upper()
        dm = self.data_manager
        if not dm:
            return await ctx.send("O sistema financeiro está indisponível.")

        async with self.bot.economy_lock:
            mercado = self._ler_mercado()
        if simbolo_upper not in mercado:
            return await ctx.send(f"A ação `{simbolo_upper}` não existe.")

        preco_venda = float(mercado[simbolo_upper]["preco"])
        nome_acao = mercado[simbolo_upper]["nome"]

        sucesso, resultado = await dm.sell_stock(ctx.author.id, simbolo_upper, preco_venda, quantidade_str)
        if not sucesso:
            erro = resultado.get("erro")
            mensagens = {
                "sem_acao": f"Você não possui ações da `{simbolo_upper}`.",
                "corrompido": f"Seus dados para a ação `{simbolo_upper}` estão corrompidos.",
                "quantidade_invalida": "Insira um número válido ou 'tudo'.",
                "quantidade_nao_positiva": "A quantidade deve ser positiva.",
                "acoes_insuficientes": f"Você só possui {resultado.get('possuidas', 0)} ações.",
            }
            return await ctx.send(mensagens.get(erro, "Não foi possível concluir a venda."))

        embed = discord.Embed(
            title="💰 Venda Realizada!",
            description=f"Você vendeu **{resultado['quantidade']}** ações de **{nome_acao}**.",
            color=discord.Color.from_rgb(20, 150, 40),
        )
        footer_text = f"Preço por ação: {format_brl(preco_venda)}"

        if resultado["imposto"] > 0:
            embed.add_field(
                name="Total Recebido (Líquido)",
                value=f"`{format_brl(resultado['ganho_liquido'])}`",
            )
            embed.set_footer(text=f"{footer_text} | Imposto retido: {format_brl(resultado['imposto'])}")
        else:
            embed.add_field(
                name="Total Recebido",
                value=f"`{format_brl(resultado['ganho_liquido'])}`",
            )
            embed.set_footer(text=footer_text)

        await ctx.send(embed=embed)

    @commands.command(name="portfolio", aliases=["ptf"], help="Exibe seu portfólio de ações e lucro/prejuízo.")
    async def portfolio(self, ctx: commands.Context, membro: Optional[discord.Member] = None):
        membro = membro or ctx.author
        if membro.bot:
            return await ctx.send("Bots não possuem portfólio de ações.")

        dm = self.data_manager
        if not dm:
            return await ctx.send("O sistema financeiro está indisponível.")

        user_data = await dm.get_user_data(membro.id)
        async with self.bot.economy_lock:
            mercado = self._ler_mercado()

        portfolio_usuario = user_data.get("acoes", {})
        if not portfolio_usuario:
            return await ctx.send(f"{membro.display_name} ainda não possui ações.")

        embed = discord.Embed(title=f"💼 Portfólio de Ações de {membro.display_name}", color=membro.color)
        embed.set_thumbnail(url=membro.display_avatar.url)

        valor_total_portfolio = 0.0
        investimento_total = 0.0
        acoes_invalidas = 0

        for simbolo, info_acao in portfolio_usuario.items():
            if simbolo in mercado and isinstance(info_acao, dict):
                quantidade = int(info_acao["quantidade"])
                preco_compra_medio = float(info_acao["preco_medio_compra"])
                preco_atual = float(mercado[simbolo]["preco"])

                valor_investido = quantidade * preco_compra_medio
                valor_atual_holding = quantidade * preco_atual
                lucro_prejuizo = valor_atual_holding - valor_investido

                investimento_total += valor_investido
                valor_total_portfolio += valor_atual_holding

                emoji_lucro = "🟢" if lucro_prejuizo >= 0 else "🔴"
                embed.add_field(
                    name=f"{mercado[simbolo]['nome']} ({simbolo})",
                    value=(
                        f"**Qt:** `{quantidade}` | **Valor:** `{format_brl(valor_atual_holding)}`\n"
                        f"{emoji_lucro} **L/P:** `{format_brl(lucro_prejuizo)}`"
                    ),
                    inline=True,
                )
            else:
                acoes_invalidas += 1

        lucro_total_portfolio = valor_total_portfolio - investimento_total
        emoji_total = "🟢" if lucro_total_portfolio >= 0 else "🔴"

        embed.description = (
            f"**Valor Total Estimado:** `{format_brl(valor_total_portfolio)}`\n"
            f"{emoji_total} **Lucro/Prejuízo Total:** `{format_brl(lucro_total_portfolio)}`"
        )

        if acoes_invalidas > 0:
            embed.set_footer(text=f"Aviso: {acoes_invalidas} tipo(s) de ação estão com dados desatualizados.")

        await ctx.send(embed=embed)

    @commands.command(name="grafico", help="Gera o gráfico de histórico de preços de uma ação.")
    async def grafico(self, ctx: commands.Context, simbolo: str):
        simbolo_upper = simbolo.upper()

        async with self.bot.economy_lock:
            mercado = self._ler_mercado()
            historico = self._ler_historico()

        if simbolo_upper not in mercado:
            return await ctx.send(f"A ação `{simbolo_upper}` não existe.")
        if simbolo_upper not in historico or len(historico[simbolo_upper]) < 2:
            return await ctx.send("Ainda não há dados históricos suficientes para gerar um gráfico.")

        precos = [float(p) for p in historico[simbolo_upper]]
        nome_acao = mercado[simbolo_upper]["nome"]

        imagem_bytes = await asyncio.to_thread(gerar_grafico_bytes, nome_acao, simbolo_upper, precos)
        buffer = io.BytesIO(imagem_bytes)
        file = discord.File(buffer, filename="grafico.png")

        em_alta = precos[-1] >= precos[0]
        embed = discord.Embed(
            title=f"Análise Gráfica de {simbolo_upper}",
            description=f"Histórico das últimas **{len(precos)}** atualizações.",
            color=discord.Color.green() if em_alta else discord.Color.red(),
        )
        embed.set_image(url="attachment://grafico.png")

        await ctx.send(embed=embed, file=file)


async def setup(bot: commands.Bot):
    await bot.add_cog(Mercado(bot))
