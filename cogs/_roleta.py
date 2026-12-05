# -*- coding: utf-8 -*-

"""
Motor e interface interativa da Roleta Europeia (0–36) com Número Relâmpago (50x)
e regra La Partage no Zero.
"""

from dataclasses import dataclass
import random
from typing import Any, Optional, Tuple

import discord

from cogs._utilidades import format_brl

# Ordem autêntica dos números na roda da Roleta Europeia
RODA_EUROPEIA: Tuple[int, ...] = (
    0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10,
    5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26,
)

NUMEROS_VERMELHOS = frozenset({
    1, 3, 5, 7, 9, 12, 14, 16, 18,
    19, 21, 23, 25, 27, 30, 32, 34, 36,
})

NUMEROS_PRETOS = frozenset({
    2, 4, 6, 8, 10, 11, 13, 15, 17,
    20, 22, 24, 26, 28, 29, 31, 33, 35,
})

EMOJI_COR = {
    "verde": "🟢",
    "vermelho": "🔴",
    "preto": "⚫",
}

NOME_COR = {
    "verde": "Verde",
    "vermelho": "Vermelho",
    "preto": "Preto",
}

MULTIPLICADOR_SIMPLES = 2.0
MULTIPLICADOR_DUZIA = 3.0
MULTIPLICADOR_NUMERO = 36.0
MULTIPLICADOR_RELAMPAGO = 50.0
LA_PARTAGE_FATOR = 0.5
TAXA_COFRE_DERROTA = 0.10


@dataclass(frozen=True)
class RouletteBet:
    kind: str  # "color", "number", "parity", "half", "dozen"
    value: Any
    label: str
    base_multiplier: float
    supports_la_partage: bool = False


@dataclass(frozen=True)
class RouletteSpinResult:
    bet: RouletteBet
    wager: float
    rolled_number: int
    rolled_color: str
    lightning_number: int
    outcome: str  # "win", "lightning_win", "la_partage", "loss"
    multiplier: float
    payout: float
    net_profit: float
    cofre_contribution: float


class RouletteEngine:
    """Lógica pura e determinística (testável) da Roleta Europeia."""

    @staticmethod
    def get_color(number: int) -> str:
        if number == 0:
            return "verde"
        if number in NUMEROS_VERMELHOS:
            return "vermelho"
        if number in NUMEROS_PRETOS:
            return "preto"
        raise ValueError(f"Número fora da roleta (0–36): {number}")

    @staticmethod
    def parse_bet(choice: str) -> RouletteBet:
        raw = choice.strip().lower()
        normalized = (
            raw.replace("í", "i")
            .replace("ú", "u")
            .replace("ª", "a")
            .replace(" ", "")
        )

        if normalized in ("vermelho", "red", "v"):
            return RouletteBet("color", "vermelho", "🔴 Vermelho", MULTIPLICADOR_SIMPLES, supports_la_partage=True)
        if normalized in ("preto", "black", "p"):
            return RouletteBet("color", "preto", "⚫ Preto", MULTIPLICADOR_SIMPLES, supports_la_partage=True)
        if normalized in ("verde", "green"):
            return RouletteBet("number", 0, "🟢 Verde (0)", MULTIPLICADOR_NUMERO)
        if normalized in ("par", "even"):
            return RouletteBet("parity", "par", "⚖️ Par (2–36)", MULTIPLICADOR_SIMPLES, supports_la_partage=True)
        if normalized in ("impar", "odd"):
            return RouletteBet("parity", "impar", "⚖️ Ímpar (1–35)", MULTIPLICADOR_SIMPLES, supports_la_partage=True)
        if normalized in ("baixo", "low", "1-18"):
            return RouletteBet("half", "baixo", "⬇️ Baixo (1–18)", MULTIPLICADOR_SIMPLES, supports_la_partage=True)
        if normalized in ("alto", "high", "19-36"):
            return RouletteBet("half", "alto", "⬆️ Alto (19–36)", MULTIPLICADOR_SIMPLES, supports_la_partage=True)
        if normalized in ("1d", "duzia1", "1duzia", "1aduzia", "1-12"):
            return RouletteBet("dozen", 1, "1️⃣ 1ª Dúzia (1–12)", MULTIPLICADOR_DUZIA)
        if normalized in ("2d", "duzia2", "2duzia", "2aduzia", "13-24"):
            return RouletteBet("dozen", 2, "2️⃣ 2ª Dúzia (13–24)", MULTIPLICADOR_DUZIA)
        if normalized in ("3d", "duzia3", "3duzia", "3aduzia", "25-36"):
            return RouletteBet("dozen", 3, "3️⃣ 3ª Dúzia (25–36)", MULTIPLICADOR_DUZIA)

        if normalized.isdigit():
            num = int(normalized)
            if 0 <= num <= 36:
                cor = RouletteEngine.get_color(num)
                return RouletteBet("number", num, f"{EMOJI_COR[cor]} Número {num}", MULTIPLICADOR_NUMERO)

        raise ValueError(
            "Palpite inválido! Use: `vermelho`, `preto`, `verde`, um número de `0` a `36`, "
            "`par`, `impar`, `baixo` (1-18), `alto` (19-36) ou dúzias (`1d`, `2d`, `3d`)."
        )

    @staticmethod
    def _is_win(bet: RouletteBet, rolled_number: int, rolled_color: str) -> bool:
        if bet.kind == "number":
            return rolled_number == bet.value
        if bet.kind == "color":
            return rolled_color == bet.value
        if bet.kind == "parity":
            if rolled_number == 0:
                return False
            return (rolled_number % 2 == 0) if bet.value == "par" else (rolled_number % 2 == 1)
        if bet.kind == "half":
            if bet.value == "baixo":
                return 1 <= rolled_number <= 18
            return 19 <= rolled_number <= 36
        if bet.kind == "dozen":
            if bet.value == 1:
                return 1 <= rolled_number <= 12
            if bet.value == 2:
                return 13 <= rolled_number <= 24
            return 25 <= rolled_number <= 36
        return False

    @classmethod
    def spin(
        cls,
        bet: RouletteBet,
        wager: float,
        rolled_number: Optional[int] = None,
        lightning_number: Optional[int] = None,
    ) -> RouletteSpinResult:
        if wager <= 0:
            raise ValueError("A aposta deve ser positiva.")

        wager = round(float(wager), 2)
        num = random.choice(RODA_EUROPEIA) if rolled_number is None else rolled_number
        lightning = random.choice(RODA_EUROPEIA) if lightning_number is None else lightning_number

        rolled_color = cls.get_color(num)
        cls.get_color(lightning)  # valida intervalo 0–36

        if cls._is_win(bet, num, rolled_color):
            if bet.kind == "number" and num == lightning:
                multiplier = MULTIPLICADOR_RELAMPAGO
                outcome = "lightning_win"
            else:
                multiplier = bet.base_multiplier
                outcome = "win"
            payout = round(wager * multiplier, 2)
            cofre = 0.0
        elif num == 0 and bet.supports_la_partage:
            multiplier = LA_PARTAGE_FATOR
            outcome = "la_partage"
            payout = round(wager * LA_PARTAGE_FATOR, 2)
            cofre = 0.0
        else:
            multiplier = 0.0
            outcome = "loss"
            payout = 0.0
            cofre = round(wager * TAXA_COFRE_DERROTA, 2)

        net_profit = round(payout - wager, 2)
        return RouletteSpinResult(
            bet=bet,
            wager=wager,
            rolled_number=num,
            rolled_color=rolled_color,
            lightning_number=lightning,
            outcome=outcome,
            multiplier=multiplier,
            payout=payout,
            net_profit=net_profit,
            cofre_contribution=cofre,
        )

    @classmethod
    def render_wheel_strip(cls, center_number: int, radius: int = 3) -> str:
        """Renderiza uma faixa visual da roda europeia centrada em `center_number`."""
        idx = RODA_EUROPEIA.index(center_number)
        total = len(RODA_EUROPEIA)
        partes = []
        for offset in range(-radius, radius + 1):
            num = RODA_EUROPEIA[(idx + offset) % total]
            emoji = EMOJI_COR[cls.get_color(num)]
            if offset == 0:
                partes.append(f"▸ **{emoji} `{num}`** ◂")
            else:
                partes.append(f"{emoji} `{num}`")
        return "  ".join(partes)


# --- Embeds da Roleta ---

def create_roulette_table_embed(player: discord.Member, wager: int, saldo: float) -> discord.Embed:
    embed = discord.Embed(
        title="🎡 Mesa de Roleta Europeia 🎡",
        description=(
            f"**Jogador:** {player.mention}\n"
            f"**Aposta selecionada:** `{format_brl(wager)}`\n"
            f"**Seu saldo:** `{format_brl(saldo)}`\n\n"
            "Escolha seu palpite nos botões ou no menu abaixo para girar a roleta!"
        ),
        color=discord.Color.gold(),
    )
    embed.add_field(
        name="💸 Tabela de Prêmios",
        value=(
            "• **Vermelho / Preto / Par / Ímpar / Baixo / Alto:** `2x` *(Zero devolve 50% — La Partage)*\n"
            "• **Dúzias (`1–12`, `13–24`, `25–36`):** `3x`\n"
            "• **Número Exato (`0–36`) / Verde (`0`):** `36x`\n"
            "• **⚡ Número Relâmpago (sorteado no giro):** `50x` em apostas de número exato!"
        ),
        inline=False,
    )
    embed.set_footer(text="A aposta só é debitada quando você gira a roleta. Timeout: 2 minutos.")
    return embed


def create_roulette_spinning_embed(
    player: discord.Member,
    bet: RouletteBet,
    wager: float,
    preview_number: int,
    lightning_number: Optional[int] = None,
) -> discord.Embed:
    strip = RouletteEngine.render_wheel_strip(preview_number)
    desc = (
        f"**Jogador:** {player.mention}\n"
        f"**Aposta:** `{format_brl(wager)}` em **{bet.label}**\n\n"
        f"🎯 **A bola está girando...**\n{strip}"
    )
    if lightning_number is not None:
        l_emoji = EMOJI_COR[RouletteEngine.get_color(lightning_number)]
        desc += f"\n\n⚡ **Relâmpago da Rodada:** {l_emoji} **`{lightning_number}`** *(paga **50x** no número exato!)*"

    return discord.Embed(
        title="🎡 Roleta Girando... 🎡",
        description=desc,
        color=discord.Color.blurple(),
    )


def create_roulette_result_embed(
    player: discord.Member,
    result: RouletteSpinResult,
    novo_saldo: float,
) -> discord.Embed:
    emoji_num = EMOJI_COR[result.rolled_color]
    nome_cor = NOME_COR[result.rolled_color]
    l_emoji = EMOJI_COR[RouletteEngine.get_color(result.lightning_number)]
    strip = RouletteEngine.render_wheel_strip(result.rolled_number)

    if result.outcome == "lightning_win":
        titulo = "⚡ JACKPOT RELÂMPAGO NA ROLETA! ⚡"
        cor = discord.Color.gold()
        resumo = (
            f"🔥 **INCRÍVEL!** A bola caiu no Número Relâmpago **{emoji_num} {result.rolled_number}**!\n"
            f"Prêmio turbinado (**50x**): **`{format_brl(result.payout)}`** "
            f"(Lucro: `+{format_brl(result.net_profit)}`)"
        )
    elif result.outcome == "win":
        titulo = "🎉 Vitória na Roleta!"
        cor = discord.Color.green()
        resumo = (
            f"✅ Você acertou (**{result.multiplier:g}x**)! "
            f"Recebeu **`{format_brl(result.payout)}`** "
            f"(Lucro: `+{format_brl(result.net_profit)}`)"
        )
    elif result.outcome == "la_partage":
        titulo = "🛡️ Zero — Regra La Partage!"
        cor = discord.Color.orange()
        resumo = (
            f"A bola parou no **🟢 0 (Verde)**! Pela regra *La Partage*, "
            f"você recuperou **50%** da aposta: **`{format_brl(result.payout)}`**."
        )
    else:
        titulo = "💀 Não foi dessa vez!"
        cor = discord.Color.red()
        resumo = f"❌ Você perdeu **`{format_brl(result.wager)}`**."

    embed = discord.Embed(
        title=titulo,
        description=(
            f"{strip}\n\n"
            f"**Resultado:** {emoji_num} **{result.rolled_number} ({nome_cor})**\n"
            f"**⚡ Número Relâmpago:** {l_emoji} `{result.lightning_number}`\n"
            f"**Seu Palpite:** {result.bet.label} | **Aposta:** `{format_brl(result.wager)}`\n\n"
            f"{resumo}"
        ),
        color=cor,
    )
    embed.add_field(name="💰 Saldo Atual (Carteira)", value=f"`{format_brl(novo_saldo)}`", inline=True)
    if result.cofre_contribution > 0:
        embed.set_footer(
            text=f"🏦 {format_brl(result.cofre_contribution)} da taxa da casa foi destinado ao Cofre Público."
        )
    else:
        embed.set_footer(text="Use os botões abaixo para jogar novamente ou trocar seu palpite!")
    return embed


# --- Views e Modals da Roleta ---

class RouletteNumberModal(discord.ui.Modal, title="Escolher Número da Roleta (0–36)"):
    numero_input = discord.ui.TextInput(
        label="Número exato (0 a 36)",
        placeholder="Ex: 17 (paga 36x, ou 50x se for o Relâmpago!)",
        min_length=1,
        max_length=2,
        required=True,
    )

    def __init__(self, table_view: "RouletteTableView"):
        super().__init__()
        self.table_view = table_view

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw = self.numero_input.value.strip()
        if not raw.isdigit() or not (0 <= int(raw) <= 36):
            return await interaction.response.send_message(
                "❌ Digite um número inteiro válido entre **0** e **36**.",
                ephemeral=True,
            )

        bet = RouletteEngine.parse_bet(raw)
        await self.table_view._trigger_spin(interaction, bet)


class RouletteSpecialSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(label="Par (2–36) — 2x", value="par", emoji="⚖️"),
            discord.SelectOption(label="Ímpar (1–35) — 2x", value="impar", emoji="⚖️"),
            discord.SelectOption(label="Baixo (1–18) — 2x", value="baixo", emoji="⬇️"),
            discord.SelectOption(label="Alto (19–36) — 2x", value="alto", emoji="⬆️"),
            discord.SelectOption(label="1ª Dúzia (1–12) — 3x", value="1d", emoji="1️⃣"),
            discord.SelectOption(label="2ª Dúzia (13–24) — 3x", value="2d", emoji="2️⃣"),
            discord.SelectOption(label="3ª Dúzia (25–36) — 3x", value="3d", emoji="3️⃣"),
        ]
        super().__init__(placeholder="🎲 Mais apostas (Par/Ímpar, Alto/Baixo, Dúzias 3x)...", options=options, row=1)

    async def callback(self, interaction: discord.Interaction) -> None:
        view: RouletteTableView = self.view
        bet = RouletteEngine.parse_bet(self.values[0])
        await view._trigger_spin(interaction, bet)


class RouletteTableView(discord.ui.View):
    """Mesa interativa onde o jogador escolhe cor, número ou aposta especial."""

    def __init__(self, cog: Any, player: discord.Member, wager: int):
        super().__init__(timeout=120.0)
        self.cog = cog
        self.player = player
        self.wager = wager
        self.message: Optional[discord.Message] = None
        self.started = False
        self.add_item(RouletteSpecialSelect())

    def disable_all(self) -> None:
        for item in self.children:
            item.disabled = True

    async def on_timeout(self) -> None:
        if self.started:
            return
        self.disable_all()
        if self.message:
            embed = discord.Embed(
                title="🎡 Mesa Encerrada",
                description="Tempo esgotado! Nenhuma aposta foi debitada.",
                color=discord.Color.dark_grey(),
            )
            try:
                await self.message.edit(embed=embed, view=self)
            except discord.HTTPException:
                pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "Esta mesa é de outro jogador! Use `!roleta <valor>` para abrir a sua.",
                ephemeral=True,
            )
            return False
        if self.started:
            await interaction.response.send_message("Esta rodada já foi iniciada!", ephemeral=True)
            return False
        return True

    async def _trigger_spin(self, interaction: discord.Interaction, bet: RouletteBet) -> None:
        if self.started:
            return await interaction.response.send_message("Esta rodada já foi iniciada!", ephemeral=True)

        self.started = True
        self.disable_all()
        self.stop()
        await interaction.response.defer()
        await self.cog.execute_roulette_spin(
            player=self.player,
            wager=self.wager,
            bet=bet,
            message=self.message or interaction.message,
        )

    @discord.ui.button(label="Vermelho (2x)", style=discord.ButtonStyle.danger, emoji="🔴", row=0)
    async def btn_red(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._trigger_spin(interaction, RouletteEngine.parse_bet("vermelho"))

    @discord.ui.button(label="Preto (2x)", style=discord.ButtonStyle.secondary, emoji="⚫", row=0)
    async def btn_black(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._trigger_spin(interaction, RouletteEngine.parse_bet("preto"))

    @discord.ui.button(label="Verde 0 (36x)", style=discord.ButtonStyle.success, emoji="🟢", row=0)
    async def btn_green(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._trigger_spin(interaction, RouletteEngine.parse_bet("verde"))

    @discord.ui.button(label="Número 0–36 (36x)", style=discord.ButtonStyle.primary, emoji="🔢", row=0)
    async def btn_number(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RouletteNumberModal(self))

    @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary, emoji="✖️", row=2)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.started = True
        self.disable_all()
        self.stop()
        embed = discord.Embed(
            title="🎡 Aposta Cancelada",
            description="Você saiu da mesa. Nenhum valor foi debitado.",
            color=discord.Color.dark_grey(),
        )
        await interaction.response.edit_message(embed=embed, view=self)


class RouletteReplayView(discord.ui.View):
    """Botões exibidos no resultado final para continuar jogando sem redigitar comandos."""

    def __init__(self, cog: Any, player: discord.Member, last_bet: RouletteBet, last_wager: int):
        super().__init__(timeout=90.0)
        self.cog = cog
        self.player = player
        self.last_bet = last_bet
        self.last_wager = last_wager
        self.message: Optional[discord.Message] = None
        self.used = False

    def disable_all(self) -> None:
        for item in self.children:
            item.disabled = True

    async def on_timeout(self) -> None:
        if self.used:
            return
        self.disable_all()
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.player.id:
            await interaction.response.send_message(
                "Use `!roleta <valor>` para abrir sua própria mesa!",
                ephemeral=True,
            )
            return False
        if self.used:
            await interaction.response.send_message("Ação já em andamento!", ephemeral=True)
            return False
        return True

    async def _replay(self, interaction: discord.Interaction, wager: int) -> None:
        if self.used:
            return
        if self.cog.game_manager.is_player_in_game(self.player.id):
            return await interaction.response.send_message("Você já está em uma partida!", ephemeral=True)

        dm = self.cog.data_manager
        if not dm:
            return await interaction.response.send_message("O sistema de economia está indisponível.", ephemeral=True)

        user_data = await dm.get_user_data(self.player.id)
        if float(user_data.get("carteira", 0.0)) < wager:
            return await interaction.response.send_message(
                f"Saldo insuficiente para apostar `{format_brl(wager)}`!",
                ephemeral=True,
            )

        self.used = True
        self.disable_all()
        self.stop()
        await interaction.response.defer()
        await self.cog.execute_roulette_spin(
            player=self.player,
            wager=wager,
            bet=self.last_bet,
            message=self.message or interaction.message,
        )

    @discord.ui.button(label="Girar Novamente", style=discord.ButtonStyle.success, emoji="🔁")
    async def btn_again(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._replay(interaction, self.last_wager)

    @discord.ui.button(label="Dobrar Aposta (2x)", style=discord.ButtonStyle.danger, emoji="🔥")
    async def btn_double(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._replay(interaction, self.last_wager * 2)

    @discord.ui.button(label="Trocar Palpite", style=discord.ButtonStyle.primary, emoji="🎰")
    async def btn_change(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.used:
            return
        dm = self.cog.data_manager
        if not dm:
            return await interaction.response.send_message("O sistema de economia está indisponível.", ephemeral=True)

        user_data = await dm.get_user_data(self.player.id)
        saldo = float(user_data.get("carteira", 0.0))
        if saldo < self.last_wager:
            return await interaction.response.send_message(
                f"Saldo insuficiente para manter a aposta de `{format_brl(self.last_wager)}`!",
                ephemeral=True,
            )

        self.used = True
        self.stop()
        new_view = RouletteTableView(self.cog, self.player, self.last_wager)
        new_view.message = self.message or interaction.message
        embed = create_roulette_table_embed(self.player, self.last_wager, saldo)
        await interaction.response.edit_message(embed=embed, view=new_view)
