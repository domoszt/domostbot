# -*- coding: utf-8 -*-

"""
Cog para os jogos de Cassino.
Integrado ao DataManager da Economia para garantir transações seguras e idempotentes.
"""

import asyncio
import logging
import random
from typing import Any, Dict, List, Optional, Set

import discord
from discord.ext import commands

from cogs._roleta import (
    RODA_EUROPEIA,
    RouletteBet,
    RouletteEngine,
    RouletteReplayView,
    RouletteSpinResult,
    RouletteTableView,
    create_roulette_result_embed,
    create_roulette_spinning_embed,
    create_roulette_table_embed,
)
from cogs._utilidades import format_brl

log = logging.getLogger(__name__)


# --- Classes de Lógica Pura do Jogo ---

class Card:
    def __init__(self, rank: str, suit: str):
        self.rank = rank
        self.suit = suit
        self.value = self._get_value()

    def _get_value(self) -> int:
        if self.rank in ("J", "Q", "K"):
            return 10
        if self.rank == "A":
            return 11
        return int(self.rank)

    def __str__(self) -> str:
        emojis = {"Paus": "♣️", "Ouros": "♦️", "Copas": "♥️", "Espadas": "♠️"}
        return f"[`{self.rank}{emojis[self.suit]}`]"


class Deck:
    def __init__(self):
        suits = ["Paus", "Ouros", "Copas", "Espadas"]
        ranks = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K", "A"]
        self.cards = [Card(rank, suit) for rank in ranks for suit in suits]
        self.shuffle()

    def shuffle(self) -> None:
        random.shuffle(self.cards)

    def deal(self) -> Card:
        return self.cards.pop()


class Hand:
    def __init__(self):
        self.cards: List[Card] = []

    @property
    def points(self) -> int:
        total = sum(card.value for card in self.cards)
        num_aces = sum(1 for card in self.cards if card.rank == "A")
        while total > 21 and num_aces > 0:
            total -= 10
            num_aces -= 1
        return total

    def add_card(self, card: Card) -> None:
        self.cards.append(card)

    def __str__(self) -> str:
        return " ".join(str(card) for card in self.cards)


class BlackjackPvEGame:
    def __init__(self, player: discord.Member, bet: int):
        self.player = player
        self.bet = bet
        self.deck = Deck()
        self.player_hand = Hand()
        self.dealer_hand = Hand()
        self.is_finished = False
        self.settled = False
        self.status = ""
        self.payout = 0
        for _ in range(2):
            self.player_hand.add_card(self.deck.deal())
            self.dealer_hand.add_card(self.deck.deal())

    def hit(self) -> None:
        if self.is_finished:
            return
        self.player_hand.add_card(self.deck.deal())
        if self.player_hand.points >= 21:
            self.stand()

    def stand(self) -> None:
        if self.is_finished:
            return
        # A Casa só compra cartas se o jogador não tiver estourado
        if self.player_hand.points <= 21:
            while self.dealer_hand.points < 17:
                self.dealer_hand.add_card(self.deck.deal())
        self._determine_winner()

    def _determine_winner(self) -> None:
        p_pts, d_pts = self.player_hand.points, self.dealer_hand.points
        p_bj = p_pts == 21 and len(self.player_hand.cards) == 2
        d_bj = d_pts == 21 and len(self.dealer_hand.cards) == 2

        if p_bj and not d_bj:
            self.status, self.payout = "Blackjack! Você ganhou!", int(self.bet * 2.5)
        elif p_pts > 21:
            self.status, self.payout = f"Você estourou com {p_pts} pontos! Você perdeu.", 0
        elif d_bj and not p_bj:
            self.status, self.payout = "A Casa fez um Blackjack! Você perdeu.", 0
        elif d_pts > 21:
            self.status, self.payout = f"A Casa estourou com {d_pts} pontos! Você ganhou!", self.bet * 2
        elif p_pts > d_pts:
            self.status, self.payout = f"Você ganhou com {p_pts} contra {d_pts}!", self.bet * 2
        elif d_pts > p_pts:
            self.status, self.payout = f"Você perdeu com {p_pts} contra {d_pts}!", 0
        else:
            self.status, self.payout = f"Empate com {p_pts} pontos! Aposta devolvida.", self.bet

        self.is_finished = True


class BlackjackPvPGame:
    def __init__(self, player1: discord.Member, player2: discord.Member, bet: int):
        self.players = {player1.id: player1, player2.id: player2}
        self.bet = bet
        self.pot = bet * 2
        self.deck = Deck()
        self.hands = {p_id: Hand() for p_id in self.players}
        self.turn_of = player1.id
        self.players_who_stood: List[int] = []
        self.is_finished = False
        self.settled = False
        self.status = ""
        self.winner_id: Optional[int] = None
        for _ in range(2):
            for p_id in self.players:
                self.hands[p_id].add_card(self.deck.deal())

    def get_opponent_id(self, p_id: int) -> int:
        return [pid for pid in self.players if pid != p_id][0]

    def hit(self, p_id: int) -> None:
        if self.is_finished or p_id != self.turn_of:
            return
        self.hands[p_id].add_card(self.deck.deal())
        if self.hands[p_id].points >= 21:
            self.stand(p_id)

    def stand(self, p_id: int) -> None:
        if self.is_finished or p_id != self.turn_of:
            return
        if p_id not in self.players_who_stood:
            self.players_who_stood.append(p_id)
        opponent_id = self.get_opponent_id(p_id)

        if opponent_id not in self.players_who_stood:
            self.turn_of = opponent_id
        else:
            self._determine_winner()

    def _determine_winner(self) -> None:
        p1_id, p2_id = list(self.players.keys())
        p1, p2 = self.players[p1_id], self.players[p2_id]
        p1_pts, p2_pts = self.hands[p1_id].points, self.hands[p2_id].points

        if p1_pts > 21 and p2_pts > 21:
            self.status, self.winner_id = "Ambos estouraram! A aposta vai para o cofre.", None
        elif p1_pts > 21:
            self.status, self.winner_id = f"{p1.display_name} estourou! **{p2.display_name} ganhou!**", p2_id
        elif p2_pts > 21:
            self.status, self.winner_id = f"{p2.display_name} estourou! **{p1.display_name} ganhou!**", p1_id
        elif p1_pts > p2_pts:
            self.status, self.winner_id = f"**{p1.display_name} ganhou** com {p1_pts} contra {p2_pts}!", p1_id
        elif p2_pts > p1_pts:
            self.status, self.winner_id = f"**{p2.display_name} ganhou** com {p2_pts} contra {p1_pts}!", p2_id
        else:
            self.status, self.winner_id = f"Empate com {p1_pts} pontos! O dinheiro foi devolvido.", 0

        self.is_finished = True


class GameManager:
    """Controla partidas ativas e impede jogadores de entrarem em jogos simultâneos."""

    def __init__(self):
        self.active_games: Dict[int, Any] = {}
        self.active_players: Set[int] = set()

    def is_player_in_game(self, player_id: int) -> bool:
        return player_id in self.active_players

    def reserve_player(self, player_id: int) -> None:
        self.active_players.add(player_id)

    def release_player(self, player_id: int) -> None:
        self.active_players.discard(player_id)

    def start_pve_game(self, player: discord.Member, bet: int) -> BlackjackPvEGame:
        game = BlackjackPvEGame(player, bet)
        self.active_games[player.id] = game
        self.active_players.add(player.id)
        return game

    def start_pvp_game(
        self,
        player1: discord.Member,
        player2: discord.Member,
        bet: int,
        msg_id: int,
    ) -> BlackjackPvPGame:
        game = BlackjackPvPGame(player1, player2, bet)
        self.active_games[msg_id] = game
        self.active_players.add(player1.id)
        self.active_players.add(player2.id)
        return game

    def get_game(self, game_id: int) -> Any:
        return self.active_games.get(game_id)

    def end_game(self, game_id: int) -> None:
        game = self.active_games.pop(game_id, None)
        if isinstance(game, BlackjackPvEGame):
            self.active_players.discard(game.player.id)
        elif isinstance(game, BlackjackPvPGame):
            for p_id in game.players:
                self.active_players.discard(p_id)


# --- Views (Interface do Usuário) ---

class BlackjackView_PvE(discord.ui.View):
    def __init__(self, game: BlackjackPvEGame, cog: "Cassino"):
        super().__init__(timeout=120.0)
        self.game = game
        self.cog = cog
        self.message: Optional[discord.Message] = None

    async def on_timeout(self) -> None:
        if not self.game.is_finished and not self.game.settled:
            await self.cog.handle_timeout_pve(self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.game.player.id:
            await interaction.response.send_message("Este não é o seu jogo!", ephemeral=True)
            return False
        if self.game.settled:
            await interaction.response.send_message("Esta partida já foi finalizada.", ephemeral=True)
            return False
        return True

    def disable_buttons(self) -> None:
        for item in self.children:
            item.disabled = True

    async def update_message(self, interaction: discord.Interaction) -> None:
        embed = self.cog.create_embed_pve(self.game)
        await interaction.response.edit_message(embed=embed, view=self)

    @discord.ui.button(label="Pedir Carta", style=discord.ButtonStyle.primary, emoji="➕")
    async def hit_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.game.hit()
        if self.game.is_finished:
            await self.cog.finalize_game_pve(self, interaction=interaction)
        else:
            await self.update_message(interaction)

    @discord.ui.button(label="Parar", style=discord.ButtonStyle.success, emoji="✋")
    async def stand_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.game.stand()
        await self.cog.finalize_game_pve(self, interaction=interaction)


class ChallengeView(discord.ui.View):
    def __init__(self, desafiado_id: int):
        super().__init__(timeout=180.0)
        self.desafiado_id = desafiado_id
        self.accepted: Optional[bool] = None

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.desafiado_id:
            await interaction.response.send_message("Este desafio não é para você!", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Aceitar", style=discord.ButtonStyle.success, emoji="✅")
    async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = True
        await interaction.response.defer()
        self.stop()

    @discord.ui.button(label="Recusar", style=discord.ButtonStyle.danger, emoji="✖️")
    async def decline(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.accepted = False
        await interaction.response.defer()
        self.stop()


class PVPBlackjackView(discord.ui.View):
    def __init__(self, game: BlackjackPvPGame, cog: "Cassino"):
        super().__init__(timeout=180.0)
        self.game = game
        self.cog = cog
        self.message: Optional[discord.Message] = None

    async def on_timeout(self) -> None:
        if not self.game.is_finished and not self.game.settled:
            await self.cog.handle_timeout_pvp(self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id not in self.game.players:
            await interaction.response.send_message("Este não é o seu jogo!", ephemeral=True)
            return False
        if self.game.settled:
            await interaction.response.send_message("Esta partida já foi finalizada.", ephemeral=True)
            return False
        if interaction.user.id != self.game.turn_of:
            await interaction.response.send_message("Não é a sua vez de jogar!", ephemeral=True)
            return False
        return True

    def disable_buttons(self) -> None:
        for item in self.children:
            item.disabled = True

    async def update_message(self, interaction: discord.Interaction, content: Optional[str] = None) -> None:
        embed = self.cog.create_embed_pvp(self.game)
        await interaction.response.edit_message(content=content, embed=embed, view=self)

    @discord.ui.button(label="Pedir Carta", style=discord.ButtonStyle.primary, emoji="➕")
    async def hit(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.game.hit(interaction.user.id)
        if self.game.is_finished:
            await self.cog.finalize_game_pvp(self, interaction=interaction)
        else:
            await self.update_message(
                interaction,
                content=f"É a vez de {self.game.players[self.game.turn_of].mention}!",
            )

    @discord.ui.button(label="Parar", style=discord.ButtonStyle.success, emoji="✋")
    async def stand(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.game.stand(interaction.user.id)
        if self.game.is_finished:
            await self.cog.finalize_game_pvp(self, interaction=interaction)
        else:
            await self.update_message(
                interaction,
                content=f"É a vez de {self.game.players[self.game.turn_of].mention}!",
            )


# --- O Cog Principal ---

class Cassino(commands.Cog):
    """Jogos de cassino (Blackjack PvE e 1v1 PvP)."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.game_manager = GameManager()

    @property
    def data_manager(self):
        """Resolve o DataManager dinamicamente para sobreviver a reloads do cog Economia."""
        economia_cog = self.bot.get_cog("Economia")
        return getattr(economia_cog, "data_manager", None)

    # --- Lógica de Finalização e Timeouts ---

    async def finalize_game_pve(
        self,
        view: BlackjackView_PvE,
        interaction: Optional[discord.Interaction] = None,
    ) -> None:
        game = view.game
        if game.settled:
            return
        game.settled = True

        view.disable_buttons()
        view.stop()

        if game.payout > 0 and self.data_manager:
            await self.data_manager.update_balance(game.player.id, game.payout, "carteira")

        self.game_manager.end_game(game.player.id)

        embed = self.create_embed_pve(game)
        if interaction is not None:
            await interaction.response.edit_message(embed=embed, view=view)
        elif view.message is not None:
            await view.message.edit(embed=embed, view=view)

        log.info("Jogo de Blackjack PvE finalizado para %s. Resultado: %s", game.player.name, game.status)

    async def finalize_game_pvp(
        self,
        view: PVPBlackjackView,
        interaction: Optional[discord.Interaction] = None,
    ) -> None:
        game = view.game
        if game.settled:
            return
        game.settled = True

        view.disable_buttons()
        view.stop()

        if self.data_manager:
            if game.winner_id is not None and game.winner_id != 0:
                await self.data_manager.update_balance(game.winner_id, game.pot, "carteira")
            elif game.winner_id == 0:
                for p_id in game.players:
                    await self.data_manager.update_balance(p_id, game.bet, "carteira")
            elif game.winner_id is None:
                await self.data_manager.add_to_cofre(game.pot, categoria="jogos")

        if view.message is not None:
            self.game_manager.end_game(view.message.id)

        embed = self.create_embed_pvp(game)
        if interaction is not None:
            await interaction.response.edit_message(content="**Fim de Jogo!**", embed=embed, view=view)
        elif view.message is not None:
            await view.message.edit(content="**Fim de Jogo!**", embed=embed, view=view)

        log.info("Jogo de Blackjack PvP finalizado. Vencedor ID: %s", game.winner_id)

    async def handle_timeout_pve(self, view: BlackjackView_PvE) -> None:
        game = view.game
        if game.settled:
            return
        game.settled = True
        game.is_finished = True

        view.disable_buttons()
        view.stop()
        log.warning("Jogo de Blackjack PvE para %s expirou (timeout).", game.player.name)

        embed = discord.Embed(
            title="🎲 Jogo Terminado 🎲",
            description=f"Jogo cancelado por inatividade. A aposta de {format_brl(game.bet)} foi perdida.",
            color=discord.Color.dark_grey(),
        )
        if view.message:
            try:
                await view.message.edit(embed=embed, view=view)
            except discord.HTTPException:
                pass
        self.game_manager.end_game(game.player.id)

    async def handle_timeout_pvp(self, view: PVPBlackjackView) -> None:
        game = view.game
        if game.settled:
            return
        game.settled = True
        game.is_finished = True

        view.disable_buttons()
        view.stop()
        log.warning("Jogo de Blackjack PvP expirou (timeout).")

        if self.data_manager:
            for p_id in game.players:
                await self.data_manager.update_balance(p_id, game.bet, "carteira")

        embed = self.create_embed_pvp(
            game, status_override="Jogo cancelado por inatividade. As apostas foram devolvidas."
        )
        if view.message:
            try:
                await view.message.edit(content=None, embed=embed, view=view)
            except discord.HTTPException:
                pass
            self.game_manager.end_game(view.message.id)

    # --- Métodos para Criar Embeds ---

    def create_embed_pve(self, game: BlackjackPvEGame) -> discord.Embed:
        status = game.status or "É a sua vez de jogar!"
        cor = discord.Color.dark_green()

        if game.is_finished:
            if game.payout > game.bet:
                cor = discord.Color.green()
            elif game.payout == 0:
                cor = discord.Color.red()
            elif game.payout == game.bet:
                cor = discord.Color.light_grey()
            if "Blackjack" in game.status:
                cor = discord.Color.gold()

        embed = discord.Embed(
            title="🎲 Jogo de Blackjack 🎲",
            description=f"**Aposta:** {format_brl(game.bet)}\n**Status:** {status}",
            color=cor,
        )
        embed.add_field(
            name=f"{game.player.display_name} ({game.player_hand.points} pontos)",
            value=str(game.player_hand),
            inline=False,
        )

        if game.is_finished:
            embed.add_field(
                name=f"Casa ({game.dealer_hand.points} pontos)",
                value=str(game.dealer_hand),
                inline=False,
            )
        else:
            embed.add_field(
                name=f"Casa ({game.dealer_hand.cards[0].value}+ pontos)",
                value=f"{str(game.dealer_hand.cards[0])} [`?`]",
                inline=False,
            )

        return embed

    def create_embed_pvp(self, game: BlackjackPvPGame, status_override: Optional[str] = None) -> discord.Embed:
        desc = f"**Pote Total:** {format_brl(game.pot)}\n\n"
        if status_override:
            desc += f"**Resultado:** {status_override}"
        elif game.is_finished:
            desc += f"**Resultado:** {game.status}"
        else:
            desc += f"É a vez de **{game.players[game.turn_of].mention}** jogar."

        embed = discord.Embed(title="⚔️ Blackjack 1 vs 1 ⚔️", description=desc, color=discord.Color.blurple())

        for p_id, p_obj in game.players.items():
            mao, pontos = game.hands[p_id], game.hands[p_id].points
            if game.is_finished or p_id == game.turn_of or p_id in game.players_who_stood:
                val, nome = str(mao), f"{p_obj.display_name} ({pontos} pontos)"
            else:
                val, nome = f"{str(mao.cards[0])} [`?`]", f"{p_obj.display_name} ({mao.cards[0].value}+ pontos)"
            embed.add_field(name=nome, value=val, inline=False)

        return embed

    # --- Comandos do Cog ---

    @commands.command(name="blackjack", aliases=["bj"], help="Joga Blackjack contra a Casa (aceita valor ou 'all').")
    async def blackjack(self, ctx: commands.Context, aposta_str: str):
        if self.game_manager.is_player_in_game(ctx.author.id):
            return await ctx.send("Você já está em uma partida!", delete_after=10)

        dm = self.data_manager
        if not dm:
            return await ctx.send("O sistema de economia não está disponível no momento.")

        user_data = await dm.get_user_data(ctx.author.id)
        saldo_carteira = float(user_data.get("carteira", 0.0))

        try:
            aposta = int(saldo_carteira) if aposta_str.lower() in ("all", "tudo") else int(aposta_str)
        except ValueError:
            return await ctx.send("❌ Aposta inválida. Use um número inteiro ou 'all'.")

        if aposta <= 0:
            return await ctx.send("A aposta deve ser positiva.")

        debitou = await dm.update_balance(ctx.author.id, -aposta, "carteira")
        if not debitou:
            return await ctx.send(
                f"Você não tem dinheiro suficiente! Saldo: {format_brl(saldo_carteira)}"
            )

        game = self.game_manager.start_pve_game(ctx.author, aposta)
        view = BlackjackView_PvE(game, self)
        embed = self.create_embed_pve(game)

        msg = await ctx.send(embed=embed, view=view)
        view.message = msg

        if game.player_hand.points == 21:
            game.stand()
            await self.finalize_game_pve(view, interaction=None)

    @commands.command(name="bjdesafio", help="Desafia outro membro para um Blackjack 1 vs 1.")
    async def bjdesafio(self, ctx: commands.Context, oponente: discord.Member, aposta_str: str):
        desafiante = ctx.author
        if oponente.bot or oponente == desafiante:
            return await ctx.send("Desafio inválido.")
        if self.game_manager.is_player_in_game(desafiante.id) or self.game_manager.is_player_in_game(oponente.id):
            return await ctx.send("Um dos jogadores já está numa partida.")

        dm = self.data_manager
        if not dm:
            return await ctx.send("O sistema de economia não está disponível no momento.")

        dados_desafiante = await dm.get_user_data(desafiante.id)
        saldo_desafiante = float(dados_desafiante.get("carteira", 0.0))

        try:
            aposta = int(saldo_desafiante) if aposta_str.lower() in ("all", "tudo") else int(aposta_str)
        except ValueError:
            return await ctx.send("❌ Aposta inválida. Use um número inteiro ou 'all'.")

        if aposta <= 0:
            return await ctx.send("A aposta deve ser positiva.")
        if saldo_desafiante < aposta:
            return await ctx.send(f"Você não tem {format_brl(aposta)} para apostar!")

        view_desafio = ChallengeView(oponente.id)
        embed_desafio = discord.Embed(
            title="⚔️ Desafio de Blackjack! ⚔️",
            description=f"{desafiante.mention} desafiou {oponente.mention} para uma partida valendo **{format_brl(aposta)}**!",
            color=discord.Color.orange(),
        )
        embed_desafio.set_footer(text=f"{oponente.display_name}, você tem 3 minutos para responder.")

        msg_desafio = await ctx.send(content=oponente.mention, embed=embed_desafio, view=view_desafio)
        await view_desafio.wait()

        if view_desafio.accepted is None:
            embed_desafio.description = "O desafio expirou."
            embed_desafio.color = discord.Color.dark_grey()
            return await msg_desafio.edit(content=None, embed=embed_desafio, view=None)
        if not view_desafio.accepted:
            embed_desafio.description = f"✖️ {oponente.mention} **RECUSOU** o desafio."
            embed_desafio.color = discord.Color.red()
            return await msg_desafio.edit(content=None, embed=embed_desafio, view=None)

        if self.game_manager.is_player_in_game(desafiante.id) or self.game_manager.is_player_in_game(oponente.id):
            embed_desafio.description = "Um dos jogadores entrou em outra partida antes do início."
            embed_desafio.color = discord.Color.red()
            return await msg_desafio.edit(content=None, embed=embed_desafio, view=None)

        debitou, sem_saldo_id = await dm.charge_pvp_bet(desafiante.id, oponente.id, aposta)
        if not debitou:
            quem = desafiante.mention if sem_saldo_id == desafiante.id else oponente.mention
            embed_desafio.description = f"{quem} não tem dinheiro suficiente para cobrir a aposta."
            embed_desafio.color = discord.Color.red()
            return await msg_desafio.edit(content=None, embed=embed_desafio, view=None)

        game = self.game_manager.start_pvp_game(desafiante, oponente, aposta, msg_desafio.id)
        view_pvp = PVPBlackjackView(game, self)
        view_pvp.message = msg_desafio

        embed_jogo = self.create_embed_pvp(game)
        await msg_desafio.edit(
            content=f"Desafio aceito! É a vez de {desafiante.mention}!",
            embed=embed_jogo,
            view=view_pvp,
        )

    # --- Roleta Europeia ---

    async def execute_roulette_spin(
        self,
        player: discord.Member,
        wager: int,
        bet: RouletteBet,
        message: Optional[discord.Message] = None,
        *,
        animate: bool = True,
        rolled_number: Optional[int] = None,
        lightning_number: Optional[int] = None,
    ) -> Optional[RouletteSpinResult]:
        """Executa uma rodada da roleta com débito atômico, animação segura e estorno em falha."""
        dm = self.data_manager
        if not dm:
            if message:
                await message.edit(content="❌ O sistema de economia não está disponível no momento.", embed=None, view=None)
            return None

        if self.game_manager.is_player_in_game(player.id):
            if message:
                await message.edit(content="⚠️ Você já está em uma partida ativa!", embed=None, view=None)
            return None

        self.game_manager.reserve_player(player.id)
        debited = False
        settled = False

        try:
            debited = await dm.update_balance(player.id, -wager, "carteira")
            if not debited:
                saldo = float((await dm.get_user_data(player.id)).get("carteira", 0.0))
                if message:
                    embed_erro = discord.Embed(
                        title="❌ Saldo Insuficiente",
                        description=f"Você não tem `{format_brl(wager)}` na carteira. Saldo atual: `{format_brl(saldo)}`.",
                        color=discord.Color.red(),
                    )
                    await message.edit(embed=embed_erro, view=None)
                return None

            result = RouletteEngine.spin(
                bet,
                wager,
                rolled_number=rolled_number,
                lightning_number=lightning_number,
            )

            if animate and message is not None:
                try:
                    # Frame 1: bola girando + revelação do Número Relâmpago após fechar apostas
                    preview_1 = random.choice(RODA_EUROPEIA)
                    embed_spin_1 = create_roulette_spinning_embed(
                        player, bet, wager, preview_1, lightning_number=result.lightning_number
                    )
                    await message.edit(embed=embed_spin_1, view=None)
                    await asyncio.sleep(0.65)

                    # Frame 2: bola desacelerando próximo ao resultado
                    idx_final = RODA_EUROPEIA.index(result.rolled_number)
                    preview_2 = RODA_EUROPEIA[(idx_final - 2) % len(RODA_EUROPEIA)]
                    embed_spin_2 = create_roulette_spinning_embed(
                        player, bet, wager, preview_2, lightning_number=result.lightning_number
                    )
                    await message.edit(embed=embed_spin_2, view=None)
                    await asyncio.sleep(0.65)
                except discord.HTTPException:
                    pass

            # Liquidação financeira idempotente
            if result.payout > 0:
                await dm.update_balance(player.id, result.payout, "carteira")
            if result.cofre_contribution > 0:
                await dm.add_to_cofre(result.cofre_contribution, categoria="jogos")
            settled = True

            novo_saldo = float((await dm.get_user_data(player.id)).get("carteira", 0.0))
            embed_final = create_roulette_result_embed(player, result, novo_saldo)

            replay_view = RouletteReplayView(self, player, bet, wager)
            replay_view.message = message
            if message is not None:
                try:
                    await message.edit(embed=embed_final, view=replay_view)
                except discord.HTTPException:
                    pass

            log.info(
                "Roleta finalizada para %s: aposta=%s palpite=%s resultado=%s (%s) payout=%.2f",
                player.name,
                wager,
                bet.label,
                result.rolled_number,
                result.outcome,
                result.payout,
            )
            return result
        except Exception:
            if debited and not settled:
                await dm.update_balance(player.id, wager, "carteira")
                log.error("Falha inesperada na roleta; aposta de %s estornada para %s.", wager, player.id, exc_info=True)
            raise
        finally:
            self.game_manager.release_player(player.id)

    @commands.command(
        name="roleta",
        aliases=["roulette", "rol"],
        help="Joga Roleta Europeia (0–36, cores, dúzias, par/ímpar). Uso: !roleta <valor> [palpite]",
    )
    async def roleta(self, ctx: commands.Context, aposta_str: str, palpite: Optional[str] = None):
        if self.game_manager.is_player_in_game(ctx.author.id):
            return await ctx.send("Você já está em uma partida!", delete_after=10)

        dm = self.data_manager
        if not dm:
            return await ctx.send("O sistema de economia não está disponível no momento.")

        user_data = await dm.get_user_data(ctx.author.id)
        saldo_carteira = float(user_data.get("carteira", 0.0))

        try:
            aposta = int(saldo_carteira) if aposta_str.lower() in ("all", "tudo") else int(aposta_str)
        except ValueError:
            return await ctx.send("❌ Aposta inválida. Use um número inteiro ou `'all'`.")

        if aposta <= 0:
            return await ctx.send("A aposta deve ser um valor positivo.")
        if saldo_carteira < aposta:
            return await ctx.send(f"Você não tem dinheiro suficiente! Saldo: `{format_brl(saldo_carteira)}`")

        # Modo interativo: abre a mesa de cassino quando nenhum palpite é informado
        if palpite is None:
            view = RouletteTableView(self, ctx.author, aposta)
            embed = create_roulette_table_embed(ctx.author, aposta, saldo_carteira)
            msg = await ctx.send(embed=embed, view=view)
            view.message = msg
            return

        # Modo rápido: valida o palpite antes de debitar e gira direto
        try:
            bet = RouletteEngine.parse_bet(palpite)
        except ValueError as e:
            return await ctx.send(f"❌ {e}")

        embed_inicial = create_roulette_spinning_embed(ctx.author, bet, aposta, random.choice(RODA_EUROPEIA))
        msg = await ctx.send(embed=embed_inicial)
        await self.execute_roulette_spin(ctx.author, aposta, bet, message=msg)


async def setup(bot: commands.Bot):
    await bot.add_cog(Cassino(bot))
