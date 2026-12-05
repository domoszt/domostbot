import asyncio
from types import SimpleNamespace

import pytest

from cogs.economia import DataManager
from cogs.mercado import ACOES_INICIAIS, Mercado, gerar_grafico_bytes


def make_fake_bot():
    return SimpleNamespace(economy_lock=asyncio.Lock(), get_cog=lambda name: None)


async def test_compra_venda_preco_medio_e_imposto(tmp_path):
    bot = make_fake_bot()
    dm = DataManager(bot, tmp_path / "economia.json")
    await dm.update_balance(1, 1500, "carteira")  # carteira = 2000

    # Primeira compra: 10 ações a R$ 50 = R$ 500
    ok, res = await dm.buy_stock(1, "DMS", 50.0, 10)
    assert ok is True
    assert res["custo_total"] == 500.0

    # Segunda compra: 10 ações a R$ 70 = R$ 700 -> preço médio = R$ 60
    ok, res = await dm.buy_stock(1, "DMS", 70.0, 10)
    assert ok is True
    user = await dm.get_user_data(1)
    assert user["carteira"] == 800.0
    assert user["acoes"]["DMS"]["quantidade"] == 20
    assert user["acoes"]["DMS"]["preco_medio_compra"] == 60.0

    # Venda parcial com lucro: 10 ações a R$ 80 -> bruto 800, lucro 200, imposto 5% = 10, líquido 790
    ok, res = await dm.sell_stock(1, "DMS", 80.0, "10")
    assert ok is True
    assert res["imposto"] == 10.0
    assert res["ganho_liquido"] == 790.0

    dados = await dm.get_all_data()
    assert dados["cofre_impostos"] == 10.0
    assert dados["impostos_diarios"]["mercado"] == 10.0

    # Venda total ('all') com prejuízo: 10 ações a R$ 50 -> imposto = 0, remove do portfólio
    ok, res = await dm.sell_stock(1, "DMS", 50.0, "all")
    assert ok is True
    assert res["imposto"] == 0.0
    assert res["ganho_liquido"] == 500.0
    assert "DMS" not in (await dm.get_user_data(1))["acoes"]


async def test_seed_e_ciclo_mercado(tmp_path):
    bot = make_fake_bot()
    mercado_file = tmp_path / "mercado.json"
    historico_file = tmp_path / "historico.json"

    cog = Mercado.__new__(Mercado)
    cog.bot = bot
    cog.mercado_path = mercado_file
    cog.historico_path = historico_file
    cog._garantir_arquivos()

    assert set(cog._ler_mercado().keys()) == set(ACOES_INICIAIS.keys())

    # Executa 12 ciclos -> histórico deve ficar limitado a 10 pontos e preço >= 1.0
    for _ in range(12):
        await cog.atualizar_precos_ciclo()

    mercado = cog._ler_mercado()
    historico = cog._ler_historico()
    for simbolo in ACOES_INICIAIS:
        assert mercado[simbolo]["preco"] >= 1.0
        assert len(historico[simbolo]) == 10


def test_gerar_grafico_bytes_em_memoria(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    png_bytes = gerar_grafico_bytes("Domost Dynamics", "DMS", [10.0, 12.5, 11.0, 15.0])
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png_bytes) > 1000
    # Garante que nenhum arquivo foi gravado em disco
    assert list(tmp_path.iterdir()) == []
