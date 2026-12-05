import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cogs._roleta import (
    NUMEROS_PRETOS,
    NUMEROS_VERMELHOS,
    RODA_EUROPEIA,
    RouletteEngine,
    create_roulette_result_embed,
    create_roulette_spinning_embed,
    create_roulette_table_embed,
)
from cogs.cassino import Cassino
from cogs.economia import DataManager


def make_member(uid: int, name: str):
    return SimpleNamespace(id=uid, name=name, display_name=name, mention=f"<@{uid}>", bot=False)


def test_integridade_roda_europeia():
    assert len(RODA_EUROPEIA) == 37
    assert set(RODA_EUROPEIA) == set(range(37))
    assert len(NUMEROS_VERMELHOS) == 18
    assert len(NUMEROS_PRETOS) == 18
    assert NUMEROS_VERMELHOS.isdisjoint(NUMEROS_PRETOS)
    assert 0 not in NUMEROS_VERMELHOS and 0 not in NUMEROS_PRETOS


def test_parse_bet_todos_os_formatos_e_invalidos():
    assert RouletteEngine.parse_bet("vermelho").kind == "color"
    assert RouletteEngine.parse_bet("RED").value == "vermelho"
    assert RouletteEngine.parse_bet("p").value == "preto"
    assert RouletteEngine.parse_bet("verde").value == 0
    assert RouletteEngine.parse_bet("0").value == 0
    assert RouletteEngine.parse_bet("36").value == 36
    assert RouletteEngine.parse_bet("ímpar").value == "impar"
    assert RouletteEngine.parse_bet("even").value == "par"
    assert RouletteEngine.parse_bet("1-18").value == "baixo"
    assert RouletteEngine.parse_bet("alto").value == "alto"
    assert RouletteEngine.parse_bet("1d").value == 1
    assert RouletteEngine.parse_bet("13-24").value == 2
    assert RouletteEngine.parse_bet("3ªduzia").value == 3

    for invalido in ("37", "-1", "+5", "azul", "", "   ", "4d"):
        with pytest.raises(ValueError):
            RouletteEngine.parse_bet(invalido)


def test_premiacoes_cores_duzias_paridade_e_la_partage():
    # Vermelho vence no 1 (vermelho) -> 2x
    res = RouletteEngine.spin(RouletteEngine.parse_bet("vermelho"), 100, rolled_number=1, lightning_number=1)
    assert res.outcome == "win"
    assert res.multiplier == 2.0
    assert res.payout == 200.0
    assert res.net_profit == 100.0
    assert res.cofre_contribution == 0.0

    # Vermelho no 0 -> La Partage devolve 50%
    res_zero = RouletteEngine.spin(RouletteEngine.parse_bet("vermelho"), 100, rolled_number=0, lightning_number=7)
    assert res_zero.outcome == "la_partage"
    assert res_zero.multiplier == 0.5
    assert res_zero.payout == 50.0
    assert res_zero.net_profit == -50.0
    assert res_zero.cofre_contribution == 0.0

    # Dúzia 2 (13-24) -> 3x na vitória, perde 100% no 0 (sem La Partage) com 10% ao cofre
    bet_d2 = RouletteEngine.parse_bet("2d")
    res_d2_win = RouletteEngine.spin(bet_d2, 100, rolled_number=24, lightning_number=24)
    assert res_d2_win.outcome == "win"
    assert res_d2_win.payout == 300.0

    res_d2_zero = RouletteEngine.spin(bet_d2, 100, rolled_number=0, lightning_number=5)
    assert res_d2_zero.outcome == "loss"
    assert res_d2_zero.payout == 0.0
    assert res_d2_zero.cofre_contribution == 10.0

    # Paridade e metades
    assert RouletteEngine.spin(RouletteEngine.parse_bet("par"), 50, rolled_number=20, lightning_number=3).payout == 100.0
    assert RouletteEngine.spin(RouletteEngine.parse_bet("impar"), 50, rolled_number=20, lightning_number=3).payout == 0.0
    assert RouletteEngine.spin(RouletteEngine.parse_bet("baixo"), 50, rolled_number=18, lightning_number=3).payout == 100.0
    assert RouletteEngine.spin(RouletteEngine.parse_bet("alto"), 50, rolled_number=19, lightning_number=3).payout == 100.0


def test_numero_exato_36x_e_relampago_50x():
    bet_17 = RouletteEngine.parse_bet("17")

    # Vitória normal de número exato -> 36x
    normal = RouletteEngine.spin(bet_17, 100, rolled_number=17, lightning_number=22)
    assert normal.outcome == "win"
    assert normal.multiplier == 36.0
    assert normal.payout == 3600.0

    # Vitória no Número Relâmpago -> 50x!
    lightning = RouletteEngine.spin(bet_17, 100, rolled_number=17, lightning_number=17)
    assert lightning.outcome == "lightning_win"
    assert lightning.multiplier == 50.0
    assert lightning.payout == 5000.0
    assert lightning.net_profit == 4900.0

    # Verde (0) com relâmpago no 0 -> 50x!
    verde_relampago = RouletteEngine.spin(RouletteEngine.parse_bet("verde"), 10, rolled_number=0, lightning_number=0)
    assert verde_relampago.outcome == "lightning_win"
    assert verde_relampago.payout == 500.0


def test_faixa_visual_circular_da_roda():
    strip = RouletteEngine.render_wheel_strip(0, radius=1)
    # Na roda europeia, 26 vem antes do 0 e 32 vem depois do 0
    assert "26" in strip
    assert "▸ **🟢 `0`** ◂" in strip
    assert "32" in strip


def test_embeds_todos_os_estados():
    player = make_member(1, "Alice")
    bet = RouletteEngine.parse_bet("17")

    assert create_roulette_table_embed(player, 100, 500).title
    assert create_roulette_spinning_embed(player, bet, 100, 17, lightning_number=17).description

    for rolled, lightning in [(17, 17), (17, 5), (0, 5), (20, 5)]:
        target_bet = RouletteEngine.parse_bet("vermelho") if rolled == 0 else bet
        res = RouletteEngine.spin(target_bet, 100, rolled_number=rolled, lightning_number=lightning)
        embed = create_roulette_result_embed(player, res, 400.0)
        assert embed.title and embed.description


async def test_integracao_roleta_vitoria_derrota_relampago_e_cofre(tmp_path):
    fake_bot = SimpleNamespace(economy_lock=asyncio.Lock(), get_cog=lambda name: None)
    dm = DataManager(fake_bot, tmp_path / "economia.json")
    economia_stub = SimpleNamespace(data_manager=dm)
    fake_bot.get_cog = lambda name: economia_stub if name == "Economia" else None

    cassino = Cassino(fake_bot)
    player = make_member(7, "Jogador")
    msg = SimpleNamespace(edit=AsyncMock())

    # 1. Derrota no preto (sai 1 vermelho) -> perde 100, saldo 400, 10 vai pro cofre
    res1 = await cassino.execute_roulette_spin(
        player, 100, RouletteEngine.parse_bet("preto"), message=msg, animate=False, rolled_number=1, lightning_number=9
    )
    assert res1.outcome == "loss"
    assert (await dm.get_user_data(7))["carteira"] == 400.0
    dados = await dm.get_all_data()
    assert dados["cofre_impostos"] == 10.0
    assert dados["impostos_diarios"]["jogos"] == 10.0
    assert cassino.game_manager.is_player_in_game(7) is False

    # 2. Vitória Relâmpago no número 17 -> aposta 100, ganha 5000 -> saldo = 400 - 100 + 5000 = 5300
    res2 = await cassino.execute_roulette_spin(
        player, 100, RouletteEngine.parse_bet("17"), message=msg, animate=False, rolled_number=17, lightning_number=17
    )
    assert res2.outcome == "lightning_win"
    assert (await dm.get_user_data(7))["carteira"] == 5300.0
    assert cassino.game_manager.is_player_in_game(7) is False

    # 3. Saldo insuficiente -> retorna None e não mexe no saldo
    res3 = await cassino.execute_roulette_spin(
        player, 999999, RouletteEngine.parse_bet("vermelho"), message=msg, animate=False
    )
    assert res3 is None
    assert (await dm.get_user_data(7))["carteira"] == 5300.0
    assert cassino.game_manager.is_player_in_game(7) is False


async def test_integracao_roleta_estorna_aposta_em_falha_inesperada(tmp_path, monkeypatch):
    fake_bot = SimpleNamespace(economy_lock=asyncio.Lock(), get_cog=lambda name: None)
    dm = DataManager(fake_bot, tmp_path / "economia.json")
    economia_stub = SimpleNamespace(data_manager=dm)
    fake_bot.get_cog = lambda name: economia_stub if name == "Economia" else None

    cassino = Cassino(fake_bot)
    player = make_member(88, "TesteFalha")

    def boom(*args, **kwargs):
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(RouletteEngine, "spin", boom)

    with pytest.raises(RuntimeError):
        await cassino.execute_roulette_spin(
            player, 200, RouletteEngine.parse_bet("vermelho"), message=None, animate=False
        )

    # Aposta de 200 deve ter sido estornada (volta para 500) e jogador liberado
    assert (await dm.get_user_data(88))["carteira"] == 500.0
    assert cassino.game_manager.is_player_in_game(88) is False
