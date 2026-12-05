import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cogs.cassino import (
    BlackjackPvEGame,
    BlackjackPvPGame,
    BlackjackView_PvE,
    Card,
    Cassino,
    Deck,
    GameManager,
    Hand,
    PVPBlackjackView,
)
from cogs.economia import DataManager


def make_member(uid: int, name: str):
    return SimpleNamespace(id=uid, name=name, display_name=name, mention=f"<@{uid}>", bot=False)


def test_deck_e_hand_com_ases():
    deck = Deck()
    assert len(deck.cards) == 52

    hand = Hand()
    hand.add_card(Card("A", "Espadas"))
    hand.add_card(Card("A", "Copas"))
    assert hand.points == 12

    hand.add_card(Card("9", "Ouros"))
    assert hand.points == 21

    hand.add_card(Card("5", "Paus"))
    assert hand.points == 16


def test_pve_regras_vitoria_blackjack_e_estouro():
    player = make_member(1, "Alice")

    # Blackjack natural paga 2.5x
    game = BlackjackPvEGame(player, 100)
    game.player_hand.cards = [Card("A", "Espadas"), Card("K", "Copas")]
    game.dealer_hand.cards = [Card("10", "Paus"), Card("7", "Ouros")]
    game.stand()
    assert game.is_finished is True
    assert game.payout == 250

    # Jogador estourou -> dealer não compra cartas extras e payout = 0
    game2 = BlackjackPvEGame(player, 100)
    game2.player_hand.cards = [Card("10", "Espadas"), Card("8", "Copas"), Card("5", "Paus")]
    game2.dealer_hand.cards = [Card("2", "Paus"), Card("3", "Ouros")]
    game2.stand()
    assert game2.payout == 0
    assert len(game2.dealer_hand.cards) == 2


def test_pvp_regras_e_ambos_estouram():
    p1, p2 = make_member(1, "Alice"), make_member(2, "Bob")

    game = BlackjackPvPGame(p1, p2, 100)
    game.hands[1].cards = [Card("10", "Espadas"), Card("10", "Copas"), Card("5", "Paus")]
    game.hands[2].cards = [Card("10", "Ouros"), Card("9", "Paus"), Card("6", "Copas")]
    game.stand(1)
    game.stand(2)
    assert game.is_finished is True
    assert game.winner_id is None  # ambos estouraram -> vai para o cofre

    # Empate
    game_tie = BlackjackPvPGame(p1, p2, 100)
    game_tie.hands[1].cards = [Card("10", "Espadas"), Card("9", "Copas")]
    game_tie.hands[2].cards = [Card("10", "Ouros"), Card("9", "Paus")]
    game_tie.stand(1)
    game_tie.stand(2)
    assert game_tie.winner_id == 0


def test_game_manager_rastreia_jogadores_pve_e_pvp():
    gm = GameManager()
    p1, p2 = make_member(1, "Alice"), make_member(2, "Bob")

    gm.start_pvp_game(p1, p2, 100, msg_id=9999)
    assert gm.is_player_in_game(1) is True
    assert gm.is_player_in_game(2) is True

    gm.end_game(9999)
    assert gm.is_player_in_game(1) is False
    assert gm.is_player_in_game(2) is False


async def test_regressao_blackjack_natural_nao_quebra_nem_paga_duas_vezes(tmp_path):
    """Regressão dos bugs #1 (AttributeError no 21 natural) e exploit de duplo pagamento."""
    fake_bot = SimpleNamespace(economy_lock=asyncio.Lock(), get_cog=lambda name: None)
    dm = DataManager(fake_bot, tmp_path / "economia.json")
    economia_stub = SimpleNamespace(data_manager=dm)
    fake_bot.get_cog = lambda name: economia_stub if name == "Economia" else None

    cassino = Cassino(fake_bot)
    player = make_member(42, "Jogador")
    await dm.update_balance(42, -100, "carteira")  # carteira = 400

    game = cassino.game_manager.start_pve_game(player, 100)
    game.player_hand.cards = [Card("A", "Espadas"), Card("K", "Copas")]
    game.dealer_hand.cards = [Card("10", "Paus"), Card("8", "Ouros")]
    game.stand()

    view = BlackjackView_PvE(game, cassino)
    view.message = SimpleNamespace(edit=AsyncMock())

    # Finalização sem interaction (caso do 21 natural no comando !blackjack)
    await cassino.finalize_game_pve(view, interaction=None)
    assert (await dm.get_user_data(42))["carteira"] == 650.0  # 400 + 250
    assert view.message.edit.await_count == 1
    assert cassino.game_manager.is_player_in_game(42) is False

    # Tentativa de chamar finalize novamente (exploit de clique duplo) -> deve ser ignorada
    fake_interaction = SimpleNamespace(response=SimpleNamespace(edit_message=AsyncMock()))
    await cassino.finalize_game_pve(view, interaction=fake_interaction)
    assert (await dm.get_user_data(42))["carteira"] == 650.0
    assert fake_interaction.response.edit_message.await_count == 0


async def test_regressao_pvp_ambos_estouram_envia_para_cofre(tmp_path):
    """Regressão do bug #2 (save_all_data inexistente no DataManager)."""
    fake_bot = SimpleNamespace(economy_lock=asyncio.Lock(), get_cog=lambda name: None)
    dm = DataManager(fake_bot, tmp_path / "economia.json")
    economia_stub = SimpleNamespace(data_manager=dm)
    fake_bot.get_cog = lambda name: economia_stub if name == "Economia" else None

    cassino = Cassino(fake_bot)
    p1, p2 = make_member(1, "Alice"), make_member(2, "Bob")
    await dm.charge_pvp_bet(1, 2, 100)

    game = cassino.game_manager.start_pvp_game(p1, p2, 100, msg_id=777)
    game.hands[1].cards = [Card("10", "Espadas"), Card("10", "Copas"), Card("5", "Paus")]
    game.hands[2].cards = [Card("10", "Ouros"), Card("10", "Paus"), Card("5", "Copas")]
    game.stand(1)
    game.stand(2)

    view = PVPBlackjackView(game, cassino)
    view.message = SimpleNamespace(id=777, edit=AsyncMock())
    fake_interaction = SimpleNamespace(response=SimpleNamespace(edit_message=AsyncMock()))

    await cassino.finalize_game_pvp(view, interaction=fake_interaction)

    dados = await dm.get_all_data()
    assert dados["cofre_impostos"] == 200.0
    assert dados["impostos_diarios"]["jogos"] == 200.0
    assert cassino.game_manager.is_player_in_game(1) is False
    assert cassino.game_manager.is_player_in_game(2) is False
