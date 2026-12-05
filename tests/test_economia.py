import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cogs.economia import DataManager, Economia


def make_fake_bot():
    return SimpleNamespace(economy_lock=asyncio.Lock())


@pytest.fixture
def dm(tmp_path):
    return DataManager(make_fake_bot(), tmp_path / "economia.json")


async def test_usuario_padrao_e_update_balance(dm):
    dados = await dm.get_user_data(101)
    assert dados["carteira"] == 500.0
    assert dados["banco"] == 0.0

    assert await dm.update_balance(101, 250.335, "carteira") is True
    assert (await dm.get_user_data(101))["carteira"] == 750.34

    # Não permite saldo negativo por padrão
    assert await dm.update_balance(101, -9999, "carteira") is False
    assert (await dm.get_user_data(101))["carteira"] == 750.34


async def test_deduct_up_to_nunca_negativa(dm):
    await dm.get_user_data(102)
    debitado = await dm.deduct_up_to(102, 800, "carteira")
    assert debitado == 500.0
    assert (await dm.get_user_data(102))["carteira"] == 0.0


async def test_transfer_internal_e_execute_transaction(dm):
    assert await dm.transfer_internal(1, 200, "carteira", "banco") is True
    u1 = await dm.get_user_data(1)
    assert u1["carteira"] == 300.0
    assert u1["banco"] == 200.0

    # Saldo insuficiente
    assert await dm.transfer_internal(1, 500, "carteira", "banco") is False
    assert await dm.transfer_internal(1, 0, "carteira", "banco") is False

    # Transferência entre usuários
    assert await dm.execute_transaction(1, 2, 100, "carteira") is True
    assert (await dm.get_user_data(1))["carteira"] == 200.0
    assert (await dm.get_user_data(2))["carteira"] == 600.0

    # Auto-transferência rejeitada
    assert await dm.execute_transaction(1, 1, 50, "carteira") is False


async def test_charge_pvp_bet_atomico(dm):
    await dm.get_user_data(10)
    await dm.get_user_data(20)

    # Jogador 10 não tem 600 -> ninguém é debitado
    ok, quem = await dm.charge_pvp_bet(10, 20, 600)
    assert ok is False and quem == 10
    assert (await dm.get_user_data(10))["carteira"] == 500.0
    assert (await dm.get_user_data(20))["carteira"] == 500.0

    # Jogador 20 fica sem saldo suficiente -> ninguém é debitado
    await dm.update_balance(20, -400, "carteira")
    ok, quem = await dm.charge_pvp_bet(10, 20, 200)
    assert ok is False and quem == 20
    assert (await dm.get_user_data(10))["carteira"] == 500.0
    assert (await dm.get_user_data(20))["carteira"] == 100.0

    # Ambos têm 100 -> ambos debitados atomicamente
    ok, quem = await dm.charge_pvp_bet(10, 20, 100)
    assert ok is True and quem is None
    assert (await dm.get_user_data(10))["carteira"] == 400.0
    assert (await dm.get_user_data(20))["carteira"] == 0.0


async def test_process_daily_event_e_cofre(dm):
    await dm.update_balance(1, 500, "carteira")  # carteira = 1000
    await dm.transfer_internal(1, 1000, "carteira", "banco")  # carteira = 0, banco = 1000
    await dm.add_to_cofre(50, categoria="jogos")

    juros, imp_riq, imp_avulso, cofre = await dm.process_daily_event(0.02, 0.01)

    # Banco: 1000 + 20 = 1020; imposto riqueza = 1% de 1020 = 10.20 (sai do banco pois carteira = 0)
    assert juros == 20.0
    assert imp_riq == 10.2
    assert imp_avulso == 50.0
    assert cofre == 60.2

    u1 = await dm.get_user_data(1)
    assert u1["carteira"] == 0.0
    assert u1["banco"] == 1009.8


async def test_concorrencia_lock_economia(dm):
    await dm.get_user_data(999)
    await asyncio.gather(*(dm.update_balance(999, 10, "carteira") for _ in range(20)))
    assert (await dm.get_user_data(999))["carteira"] == 700.0


async def test_parse_amount_rejeita_zero_no_all(tmp_path):
    bot = make_fake_bot()
    cog = Economia.__new__(Economia)
    cog.bot = bot
    cog.data_manager = DataManager(bot, tmp_path / "eco.json")

    ctx = SimpleNamespace(send=AsyncMock())
    assert await cog._parse_amount(ctx, 0.0, "all") is None
    assert await cog._parse_amount(ctx, 150.5, "tudo") == 150.5
    assert await cog._parse_amount(ctx, 150.5, "25,50") == 25.5
    assert await cog._parse_amount(ctx, 150.5, "-10") is None
