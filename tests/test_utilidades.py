import pytest

from cogs._utilidades import SafeCalculator, format_brl, ler_json_seguro, salvar_json_atomico


class TestSafeCalculator:
    def setup_method(self):
        self.calc = SafeCalculator()

    def test_operacoes_basicas_e_precedencia(self):
        assert self.calc.calculate("2 + 3 * 4") == 14
        assert self.calc.calculate("(2 + 3) * 4") == 20
        assert self.calc.calculate("-5 + 10") == 5
        assert self.calc.calculate("+5 + 2") == 7
        assert self.calc.calculate("10 / 4") == 2.5
        assert self.calc.calculate("10 // 3") == 3
        assert self.calc.calculate("10 % 3") == 1
        assert self.calc.calculate("2 ^ 8") == 256

    def test_divisao_por_zero(self):
        with pytest.raises(ZeroDivisionError):
            self.calc.calculate("10 / 0")

    def test_expressao_vazia_ou_muito_longa(self):
        with pytest.raises(ValueError):
            self.calc.calculate("   ")
        with pytest.raises(ValueError):
            self.calc.calculate("1+" * 150 + "1")

    def test_bloqueia_tipos_e_codigo_malicioso(self):
        for expr in [
            '"a" * 10000000',
            "True + 1",
            "None",
            "__import__('os').system('echo oi')",
            "[1, 2, 3]",
            "abs(-5)",
        ]:
            with pytest.raises((TypeError, SyntaxError)):
                self.calc.calculate(expr)

    def test_bloqueia_dos_exponenciacao(self):
        with pytest.raises(OverflowError):
            self.calc.calculate("9 ** 9 ** 9")
        with pytest.raises(OverflowError):
            self.calc.calculate("2 ** 1001")


class TestFormatBRL:
    def test_formatacao_valores(self):
        assert format_brl(0) == "R$ 0,00"
        assert format_brl(-0.0) == "R$ 0,00"
        assert format_brl(1234.5) == "R$ 1.234,50"
        assert format_brl(1000000) == "R$ 1.000.000,00"
        assert format_brl(-42.75) == "-R$ 42,75"
        assert format_brl("invalido") == "R$ 0,00"


class TestJsonAtomico:
    def test_salvar_e_ler_utf8(self, tmp_path):
        arquivo = tmp_path / "dados.json"
        payload = {"acao": "Petrobrásica", "valor": 123.45}
        salvar_json_atomico(arquivo, payload)

        assert arquivo.exists()
        assert not (tmp_path / "dados.json.tmp").exists()
        assert ler_json_seguro(arquivo) == payload

    def test_ler_arquivo_ausente_ou_corrompido(self, tmp_path):
        assert ler_json_seguro(tmp_path / "nao_existe.json") == {}
        corrompido = tmp_path / "quebrado.json"
        corrompido.write_text("{json invalido", encoding="utf-8")
        assert ler_json_seguro(corrompido, default={"ok": False}) == {"ok": False}
