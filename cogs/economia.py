# -*- coding: utf-8 -*-

"""
Cog para o sistema de economia do bot.
Arquitetura com transações atômicas, escrita segura em JSON e proteção contra concorrência.
"""

import copy
import logging
import os
import random
from datetime import time, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import discord
from discord.ext import commands, tasks

from cogs._utilidades import format_brl, ler_json_seguro, salvar_json_atomico

log = logging.getLogger(__name__)

DIRETORIO_RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO_ECONOMIA = DIRETORIO_RAIZ / "economia.json"

CANAL_ANUNCIOS_ID = int(os.getenv("CANAL_ANUNCIOS_ID", "1406712065061687447"))
TAXA_JUROS = 0.02
TAXA_IMPOSTO_RIQUEZA = 0.01
TAXA_IMPOSTO_LUCRO_MERCADO = 0.05


def _round_money(valor: float) -> float:
    return round(float(valor), 2)


# --- Camada de Acesso a Dados (Data Access Layer) ---

class DataManager:
    """Isola a lógica de I/O e garante que toda manipulação ocorra sob lock de concorrência."""

    def __init__(self, bot: commands.Bot, file_path: Path):
        self.bot = bot
        self.path = file_path
        self._ensure_file_exists()

    def _ensure_file_exists(self) -> None:
        if not self.path.exists():
            log.warning("Criando novo banco de dados de economia em: %s", self.path)
            salvar_json_atomico(self.path, {})

    def _default_user_schema(self) -> Dict[str, Any]:
        return {
            "carteira": 500.0,
            "banco": 0.0,
            "acoes": {},
        }

    def _ensure_user(self, dados: Dict[str, Any], user_id_str: str) -> Dict[str, Any]:
        if user_id_str not in dados:
            dados[user_id_str] = self._default_user_schema()
        return dados[user_id_str]

    async def _load_data(self) -> Dict[str, Any]:
        """Uso interno: carrega sem pedir lock (deve ser chamado sob self.bot.economy_lock)."""
        return ler_json_seguro(self.path, default={})

    async def _save_data(self, data: Dict[str, Any]) -> None:
        """Uso interno: salva de forma atômica sem pedir lock (deve ser chamado sob self.bot.economy_lock)."""
        salvar_json_atomico(self.path, data)

    async def get_user_data(self, user_id: int) -> Dict[str, Any]:
        user_id_str = str(user_id)
        async with self.bot.economy_lock:
            dados = await self._load_data()
            if user_id_str not in dados:
                dados[user_id_str] = self._default_user_schema()
                await self._save_data(dados)
            return copy.deepcopy(dados[user_id_str])

    async def update_balance(
        self,
        user_id: int,
        amount: float,
        account: str = "carteira",
        allow_negative: bool = False,
    ) -> bool:
        """Adiciona ou remove saldo de uma conta isolada de forma atômica."""
        user_id_str = str(user_id)
        async with self.bot.economy_lock:
            dados = await self._load_data()
            user = self._ensure_user(dados, user_id_str)

            if account not in ("carteira", "banco"):
                return False

            atual = float(user.get(account, 0.0))
            novo_saldo = _round_money(atual + amount)
            if not allow_negative and novo_saldo < 0:
                return False

            user[account] = novo_saldo
            await self._save_data(dados)
            return True

    async def deduct_up_to(self, user_id: int, amount: float, account: str = "carteira") -> float:
        """Deduz até `amount` da conta sem nunca deixá-la negativa. Retorna o valor efetivamente debitado."""
        if amount <= 0:
            return 0.0
        user_id_str = str(user_id)
        async with self.bot.economy_lock:
            dados = await self._load_data()
            user = self._ensure_user(dados, user_id_str)

            if account not in ("carteira", "banco"):
                return 0.0

            atual = max(0.0, float(user.get(account, 0.0)))
            debitado = _round_money(min(atual, amount))
            user[account] = _round_money(atual - debitado)
            await self._save_data(dados)
            return debitado

    async def transfer_internal(
        self,
        user_id: int,
        amount: float,
        from_account: str,
        to_account: str,
    ) -> bool:
        """Move dinheiro entre carteira e banco do mesmo usuário de forma atômica."""
        if amount <= 0 or from_account == to_account:
            return False
        if from_account not in ("carteira", "banco") or to_account not in ("carteira", "banco"):
            return False

        user_id_str = str(user_id)
        async with self.bot.economy_lock:
            dados = await self._load_data()
            user = self._ensure_user(dados, user_id_str)

            origem = float(user.get(from_account, 0.0))
            if origem < amount:
                return False

            user[from_account] = _round_money(origem - amount)
            user[to_account] = _round_money(float(user.get(to_account, 0.0)) + amount)
            await self._save_data(dados)
            return True

    async def execute_transaction(
        self,
        sender_id: int,
        receiver_id: int,
        amount: float,
        account: str = "carteira",
    ) -> bool:
        """Transfere saldo entre dois usuários diferentes de forma atômica."""
        if amount <= 0 or sender_id == receiver_id or account not in ("carteira", "banco"):
            return False

        sender_str, receiver_str = str(sender_id), str(receiver_id)
        async with self.bot.economy_lock:
            dados = await self._load_data()
            sender = self._ensure_user(dados, sender_str)
            receiver = self._ensure_user(dados, receiver_str)

            saldo_origem = float(sender.get(account, 0.0))
            if saldo_origem < amount:
                return False

            sender[account] = _round_money(saldo_origem - amount)
            receiver[account] = _round_money(float(receiver.get(account, 0.0)) + amount)
            await self._save_data(dados)
            return True

    async def charge_pvp_bet(
        self,
        player1_id: int,
        player2_id: int,
        amount: float,
    ) -> Tuple[bool, Optional[int]]:
        """
        Valida e debita atomicamente a aposta de dois jogadores em partidas PvP.
        Retorna (True, None) em sucesso ou (False, id_do_jogador_sem_saldo).
        """
        if amount <= 0 or player1_id == player2_id:
            return False, player1_id

        p1_str, p2_str = str(player1_id), str(player2_id)
        async with self.bot.economy_lock:
            dados = await self._load_data()
            p1 = self._ensure_user(dados, p1_str)
            p2 = self._ensure_user(dados, p2_str)

            if float(p1.get("carteira", 0.0)) < amount:
                return False, player1_id
            if float(p2.get("carteira", 0.0)) < amount:
                return False, player2_id

            p1["carteira"] = _round_money(float(p1["carteira"]) - amount)
            p2["carteira"] = _round_money(float(p2["carteira"]) - amount)
            await self._save_data(dados)
            return True, None

    async def add_to_cofre(self, amount: float, categoria: Optional[str] = None) -> float:
        """Adiciona um valor ao cofre público de forma atômica."""
        if amount <= 0:
            return 0.0
        async with self.bot.economy_lock:
            dados = await self._load_data()
            novo_cofre = _round_money(float(dados.get("cofre_impostos", 0.0)) + amount)
            dados["cofre_impostos"] = novo_cofre

            if categoria:
                impostos_diarios = dados.get("impostos_diarios", {"jogos": 0.0, "mercado": 0.0})
                impostos_diarios[categoria] = _round_money(
                    float(impostos_diarios.get(categoria, 0.0)) + amount
                )
                dados["impostos_diarios"] = impostos_diarios

            await self._save_data(dados)
            return novo_cofre

    async def buy_stock(
        self,
        user_id: int,
        simbolo: str,
        preco_por_acao: float,
        quantidade: int,
    ) -> Tuple[bool, Dict[str, Any]]:
        """Compra ações debitando da carteira e atualizando preço médio de forma atômica."""
        if quantidade <= 0 or preco_por_acao <= 0:
            return False, {"erro": "Quantidade ou preço inválido."}

        custo_total = _round_money(preco_por_acao * quantidade)
        user_id_str = str(user_id)

        async with self.bot.economy_lock:
            dados = await self._load_data()
            user = self._ensure_user(dados, user_id_str)
            carteira = float(user.get("carteira", 0.0))

            if carteira < custo_total:
                return False, {"erro": "saldo_insuficiente", "custo_total": custo_total, "saldo": carteira}

            user["carteira"] = _round_money(carteira - custo_total)
            portfolio = user.get("acoes", {})

            if simbolo in portfolio and isinstance(portfolio[simbolo], dict):
                qt_antiga = int(portfolio[simbolo]["quantidade"])
                preco_medio_antigo = float(portfolio[simbolo]["preco_medio_compra"])
                novo_preco_medio = (
                    (qt_antiga * preco_medio_antigo) + (quantidade * preco_por_acao)
                ) / (qt_antiga + quantidade)
                portfolio[simbolo]["quantidade"] = qt_antiga + quantidade
                portfolio[simbolo]["preco_medio_compra"] = _round_money(novo_preco_medio)
            else:
                portfolio[simbolo] = {
                    "quantidade": quantidade,
                    "preco_medio_compra": _round_money(preco_por_acao),
                }

            user["acoes"] = portfolio
            await self._save_data(dados)
            return True, {
                "quantidade": quantidade,
                "custo_total": custo_total,
                "preco_por_acao": _round_money(preco_por_acao),
            }

    async def sell_stock(
        self,
        user_id: int,
        simbolo: str,
        preco_por_acao: float,
        quantidade_str: str,
        taxa_imposto_lucro: float = TAXA_IMPOSTO_LUCRO_MERCADO,
    ) -> Tuple[bool, Dict[str, Any]]:
        """Vende ações, calcula imposto de lucro e credita valor líquido na carteira de forma atômica."""
        user_id_str = str(user_id)
        async with self.bot.economy_lock:
            dados = await self._load_data()
            user = dados.get(user_id_str)
            portfolio = user.get("acoes", {}) if isinstance(user, dict) else {}

            if simbolo not in portfolio:
                return False, {"erro": "sem_acao"}

            info_acao = portfolio[simbolo]
            if not isinstance(info_acao, dict):
                return False, {"erro": "corrompido"}

            acoes_possuidas = int(info_acao.get("quantidade", 0))
            if quantidade_str.lower() in ("tudo", "all"):
                quantidade_a_vender = acoes_possuidas
            else:
                try:
                    quantidade_a_vender = int(quantidade_str)
                except ValueError:
                    return False, {"erro": "quantidade_invalida"}

            if quantidade_a_vender <= 0:
                return False, {"erro": "quantidade_nao_positiva"}
            if acoes_possuidas < quantidade_a_vender:
                return False, {"erro": "acoes_insuficientes", "possuidas": acoes_possuidas}

            preco_medio_compra = float(info_acao["preco_medio_compra"])
            lucro_total = _round_money((preco_por_acao - preco_medio_compra) * quantidade_a_vender)
            ganho_bruto = _round_money(preco_por_acao * quantidade_a_vender)
            imposto = 0.0

            if lucro_total > 0:
                imposto = _round_money(lucro_total * taxa_imposto_lucro)
                dados["cofre_impostos"] = _round_money(float(dados.get("cofre_impostos", 0.0)) + imposto)
                impostos_diarios = dados.get("impostos_diarios", {"jogos": 0.0, "mercado": 0.0})
                impostos_diarios["mercado"] = _round_money(
                    float(impostos_diarios.get("mercado", 0.0)) + imposto
                )
                dados["impostos_diarios"] = impostos_diarios

            ganho_liquido = _round_money(ganho_bruto - imposto)
            user["carteira"] = _round_money(float(user.get("carteira", 0.0)) + ganho_liquido)
            portfolio[simbolo]["quantidade"] = acoes_possuidas - quantidade_a_vender

            if portfolio[simbolo]["quantidade"] <= 0:
                del portfolio[simbolo]

            await self._save_data(dados)
            return True, {
                "quantidade": quantidade_a_vender,
                "ganho_bruto": ganho_bruto,
                "ganho_liquido": ganho_liquido,
                "imposto": imposto,
                "lucro_total": lucro_total,
                "preco_por_acao": _round_money(preco_por_acao),
            }

    async def process_daily_event(self, taxa_juros: float, taxa_imposto: float) -> Tuple[float, float, float, float]:
        """Processa juros e impostos diários atomicamente, preservando centavos e impedindo saldo negativo."""
        async with self.bot.economy_lock:
            dados = await self._load_data()

            cofre_antes = float(dados.get("cofre_impostos", 0.0))
            impostos_dia = dados.get("impostos_diarios", {"jogos": 0.0, "mercado": 0.0})
            total_impostos_avulsos = _round_money(
                float(impostos_dia.get("jogos", 0.0)) + float(impostos_dia.get("mercado", 0.0))
            )

            total_juros_pagos = 0.0
            total_impostos_riqueza = 0.0

            for user_id, user in dados.items():
                if not user_id.isdigit() or not isinstance(user, dict):
                    continue

                banco = max(0.0, float(user.get("banco", 0.0)))
                carteira = max(0.0, float(user.get("carteira", 0.0)))

                juros = _round_money(banco * taxa_juros)
                banco = _round_money(banco + juros)
                total_juros_pagos = _round_money(total_juros_pagos + juros)

                riqueza_total = _round_money(banco + carteira)
                imposto = _round_money(riqueza_total * taxa_imposto)

                if carteira >= imposto:
                    carteira = _round_money(carteira - imposto)
                else:
                    imposto_restante = _round_money(imposto - carteira)
                    carteira = 0.0
                    banco = _round_money(max(0.0, banco - imposto_restante))

                total_impostos_riqueza = _round_money(total_impostos_riqueza + imposto)
                user["carteira"] = carteira
                user["banco"] = banco

            dados["cofre_impostos"] = _round_money(cofre_antes + total_impostos_riqueza)
            dados["impostos_diarios"] = {"jogos": 0.0, "mercado": 0.0}

            await self._save_data(dados)
            return total_juros_pagos, total_impostos_riqueza, total_impostos_avulsos, dados["cofre_impostos"]

    async def get_all_data(self) -> Dict[str, Any]:
        async with self.bot.economy_lock:
            return copy.deepcopy(await self._load_data())


# --- O Cog de Economia ---

class Economia(commands.Cog):
    """Sistema de economia, banco, transferências e ranking."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.data_manager = DataManager(bot, ARQUIVO_ECONOMIA)
        self.evento_economico_diario.start()

    async def cog_unload(self) -> None:
        self.evento_economico_diario.cancel()

    async def _parse_amount(self, ctx: commands.Context, balance: float, amount_str: str) -> Optional[float]:
        if amount_str.lower() in ("tudo", "all"):
            valor = _round_money(balance)
            if valor <= 0:
                await ctx.send("Você não tem saldo disponível para esta operação.")
                return None
            return valor
        try:
            amount = _round_money(float(amount_str.replace(",", ".")))
            if amount <= 0:
                await ctx.send("A quantia deve ser um número positivo!")
                return None
            return amount
        except ValueError:
            await ctx.send("Por favor, insira um número válido ou 'tudo'.")
            return None

    @tasks.loop(time=time(hour=18, minute=0, second=0, tzinfo=timezone(timedelta(hours=-3))))
    async def evento_economico_diario(self) -> None:
        log.info("[EVENTO DIÁRIO] Iniciando ciclo de juros e impostos...")
        juros, imp_riq, imp_avulso, cofre = await self.data_manager.process_daily_event(
            TAXA_JUROS, TAXA_IMPOSTO_RIQUEZA
        )
        log.info("[EVENTO DIÁRIO] Concluído. Juros: %.2f, Impostos: %.2f", juros, imp_riq)

        canal = self.bot.get_channel(CANAL_ANUNCIOS_ID)
        if canal:
            impostos_totais_dia = _round_money(imp_avulso + imp_riq)
            embed = discord.Embed(
                title="💰 Resumo Econômico Diário 💰",
                description="Juros foram pagos e os impostos do dia foram recolhidos!",
                color=discord.Color.gold(),
            )
            embed.add_field(name="Total de Juros Pagos", value=f"🟢 `{format_brl(juros)}`", inline=False)
            embed.add_field(
                name="Total de Impostos Arrecadados",
                value=f"🔴 `{format_brl(impostos_totais_dia)}`",
                inline=False,
            )
            embed.add_field(name="Saldo do Cofre Público", value=f"🏦 `{format_brl(cofre)}`", inline=False)
            try:
                await canal.send(embed=embed)
            except Exception as e:
                log.error("Erro ao enviar resumo econômico diário: %s", e)

    @evento_economico_diario.before_loop
    async def before_evento_economico_diario(self) -> None:
        await self.bot.wait_until_ready()

    @commands.command(name="saldo", aliases=["carteira", "bal"], help="Mostra o saldo na carteira e no banco.")
    async def saldo(self, ctx: commands.Context, membro: Optional[discord.Member] = None):
        membro = membro or ctx.author
        if membro.bot:
            return await ctx.send("Bots não possuem conta bancária.")

        user_data = await self.data_manager.get_user_data(membro.id)

        embed = discord.Embed(title=f"💰 Saldo de {membro.display_name}", color=discord.Color.green())
        embed.add_field(name="Carteira", value=f"`{format_brl(user_data['carteira'])}`", inline=True)
        embed.add_field(name="Banco", value=f"`{format_brl(user_data['banco'])}`", inline=True)
        embed.set_thumbnail(url=membro.display_avatar.url)
        await ctx.send(embed=embed)

    @commands.cooldown(1, 3600, commands.BucketType.user)
    @commands.command(name="trabalhar", aliases=["work"], help="Trabalha para ganhar dinheiro (cooldown de 1 hora).")
    async def trabalhar(self, ctx: commands.Context):
        ganhos = random.randint(100, 500)
        await self.data_manager.update_balance(ctx.author.id, ganhos, "carteira")

        embed = discord.Embed(
            title="👨‍💻 Hora do Trabalho!",
            description=f"Você trabalhou e ganhou **{format_brl(ganhos)}**!",
            color=discord.Color.blue(),
        )
        await ctx.send(embed=embed)

    @commands.command(name="depositar", aliases=["dep"], help="Deposita dinheiro da carteira no banco (aceita 'tudo').")
    async def depositar(self, ctx: commands.Context, quantia_str: str):
        user_data = await self.data_manager.get_user_data(ctx.author.id)
        quantia = await self._parse_amount(ctx, user_data.get("carteira", 0.0), quantia_str)
        if quantia is None:
            return

        sucesso = await self.data_manager.transfer_internal(ctx.author.id, quantia, "carteira", "banco")
        if not sucesso:
            return await ctx.send("Você não tem dinheiro suficiente na carteira para depositar essa quantia.")

        embed = discord.Embed(
            title="🏦 Depósito Realizado",
            description=f"Você depositou **{format_brl(quantia)}** no banco.",
            color=discord.Color.blurple(),
        )
        await ctx.send(embed=embed)

    @commands.command(name="sacar", aliases=["saque"], help="Saca dinheiro do banco para a carteira (aceita 'tudo').")
    async def sacar(self, ctx: commands.Context, quantia_str: str):
        user_data = await self.data_manager.get_user_data(ctx.author.id)
        quantia = await self._parse_amount(ctx, user_data.get("banco", 0.0), quantia_str)
        if quantia is None:
            return

        sucesso = await self.data_manager.transfer_internal(ctx.author.id, quantia, "banco", "carteira")
        if not sucesso:
            return await ctx.send("Você não tem dinheiro suficiente no banco para sacar essa quantia.")

        embed = discord.Embed(
            title="💵 Saque Realizado",
            description=f"Você sacou **{format_brl(quantia)}** do banco.",
            color=discord.Color.dark_teal(),
        )
        await ctx.send(embed=embed)

    @commands.command(name="pagar", aliases=["pay", "pix"], help="Transfere dinheiro da sua carteira para outro membro.")
    async def pagar(self, ctx: commands.Context, receptor: discord.Member, quantia: float):
        pagador = ctx.author
        if receptor.bot or pagador == receptor:
            return await ctx.send("Você não pode transferir dinheiro para si mesmo ou para um bot.")
        quantia = _round_money(quantia)
        if quantia <= 0:
            return await ctx.send("A quantia a ser paga deve ser positiva!")

        sucesso = await self.data_manager.execute_transaction(pagador.id, receptor.id, quantia, "carteira")
        if not sucesso:
            return await ctx.send("Você não tem dinheiro suficiente na carteira para fazer essa transferência!")

        embed = discord.Embed(
            title="💸 Transferência Realizada!",
            description=f"**{pagador.display_name}** transferiu **{format_brl(quantia)}** para **{receptor.display_name}**.",
            color=discord.Color.gold(),
        )
        await ctx.send(embed=embed)

    @commands.cooldown(1, 300, commands.BucketType.user)
    @commands.command(name="roubar", help="Tenta roubar dinheiro da carteira de outro membro (cooldown de 5 min).")
    async def roubar(self, ctx: commands.Context, alvo: discord.Member):
        autor = ctx.author
        if alvo.bot or alvo == autor:
            ctx.command.reset_cooldown(ctx)
            return await ctx.send("Você não pode roubar a si mesmo ou a um bot.")

        dados_autor = await self.data_manager.get_user_data(autor.id)
        dados_alvo = await self.data_manager.get_user_data(alvo.id)

        if dados_alvo.get("carteira", 0.0) < 200:
            ctx.command.reset_cooldown(ctx)
            return await ctx.send(
                f"{alvo.display_name} é pobre demais para valer o risco (mínimo de {format_brl(200)})."
            )
        if dados_autor.get("carteira", 0.0) < 100:
            ctx.command.reset_cooldown(ctx)
            return await ctx.send(
                f"Você precisa de pelo menos {format_brl(100)} na carteira para tentar um roubo."
            )

        if random.randint(1, 100) <= 40:
            quantia_roubada = _round_money(dados_alvo.get("carteira", 0.0) * random.uniform(0.10, 0.50))
            sucesso = await self.data_manager.execute_transaction(alvo.id, autor.id, quantia_roubada, "carteira")

            if sucesso:
                embed = discord.Embed(
                    title="🏴‍☠️ Roubo Bem-Sucedido!",
                    description=f"Você foi sorrateiro e roubou **{format_brl(quantia_roubada)}** de {alvo.mention}!",
                    color=discord.Color.dark_green(),
                )
            else:
                return await ctx.send(
                    f"Opa! {alvo.display_name} gastou o dinheiro antes de você conseguir roubar."
                )
        else:
            multa_calculada = _round_money(dados_autor.get("carteira", 0.0) * random.uniform(0.05, 0.20))
            multa = await self.data_manager.deduct_up_to(autor.id, multa_calculada, "carteira")
            embed = discord.Embed(
                title="🚨 Falha no Roubo!",
                description=f"Você foi apanhado! Pagou uma multa de **{format_brl(multa)}**.",
                color=discord.Color.dark_red(),
            )

        await ctx.send(embed=embed)

    @commands.command(name="topricos", aliases=["rank", "top"], help="Mostra o ranking dos membros mais ricos.")
    async def topricos(self, ctx: commands.Context):
        todos_os_dados = await self.data_manager.get_all_data()
        dados_usuarios = {k: v for k, v in todos_os_dados.items() if k.isdigit() and isinstance(v, dict)}

        if not dados_usuarios:
            return await ctx.send("Ainda não há ninguém no ranking para exibir!")

        ranking_ordenado = sorted(
            dados_usuarios.items(),
            key=lambda item: float(item[1].get("carteira", 0.0)) + float(item[1].get("banco", 0.0)),
            reverse=True,
        )

        linhas_do_ranking = []
        prefixos = ["🥇", "🥈", "🥉", "4º", "5º"]

        for id_usuario, dados_usuario in ranking_ordenado:
            if len(linhas_do_ranking) >= 5:
                break

            uid = int(id_usuario)
            membro = self.bot.get_user(uid)
            if membro is None:
                try:
                    membro = await self.bot.fetch_user(uid)
                except discord.NotFound:
                    membro = None

            if membro is not None and membro.bot:
                continue

            nome_membro = membro.name if membro else f"Ex-Membro ({id_usuario[-4:]})"
            carteira = float(dados_usuario.get("carteira", 0.0))
            banco = float(dados_usuario.get("banco", 0.0))
            total = _round_money(carteira + banco)
            prefixo = prefixos[len(linhas_do_ranking)]

            linhas_do_ranking.append(
                f"**{prefixo} {nome_membro}**\n"
                f"Total: `{format_brl(total)}`\n"
                f"└ Carteira: `{format_brl(carteira)}` | Banco: `{format_brl(banco)}`"
            )

        if not linhas_do_ranking:
            return await ctx.send("Ainda não há membros no ranking para exibir!")

        descricao_final = (
            f"Top {len(linhas_do_ranking)} membros com a maior riqueza (Carteira + Banco):\n\n"
            + "\n\n".join(linhas_do_ranking)
        )
        embed = discord.Embed(
            title="🏆 Ranking de Riqueza Total 🏆",
            description=descricao_final,
            color=discord.Color.gold(),
        )
        await ctx.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Economia(bot))
