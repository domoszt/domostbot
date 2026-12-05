# -*- coding: utf-8 -*-

"""
Módulo de utilidades compartilhadas entre os cogs do Domost Bot.
"""

import ast
import json
import operator as op
import os
from pathlib import Path
from typing import Any, Union

# Operadores seguros permitidos na calculadora
_BINARY_OPERATORS = {
    ast.Add: op.add,
    ast.Sub: op.sub,
    ast.Mult: op.mul,
    ast.Div: op.truediv,
    ast.FloorDiv: op.floordiv,
    ast.Mod: op.mod,
    ast.Pow: op.pow,
}

_UNARY_OPERATORS = {
    ast.UAdd: op.pos,
    ast.USub: op.neg,
}

MAX_EXPRESSION_LENGTH = 200
MAX_AST_NODES = 100
MAX_POWER_EXPONENT = 1000
MAX_POWER_BASE = 1_000_000


class SafeCalculator:
    """
    Avalia expressões matemáticas de forma segura via AST,
    com proteção contra tipos inválidos e ataques de DoS (exponenciação excessiva).
    """

    def _eval_node(self, node: ast.AST) -> Union[int, float]:
        if isinstance(node, ast.Constant):
            # Em Python, bool é subclasse de int; bloqueamos explicitamente bool e strings
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise TypeError(f"Tipo de constante não permitido: {type(node.value).__name__}")
            return node.value

        if isinstance(node, ast.BinOp):
            op_type = type(node.op)
            if op_type not in _BINARY_OPERATORS:
                raise TypeError(f"Operador binário não permitido: {op_type.__name__}")

            left = self._eval_node(node.left)
            right = self._eval_node(node.right)

            if op_type is ast.Pow:
                if abs(right) > MAX_POWER_EXPONENT:
                    raise OverflowError(f"Expoente muito grande (máximo permitido: {MAX_POWER_EXPONENT}).")
                if abs(left) > MAX_POWER_BASE and right > 10:
                    raise OverflowError("Operação de potência excede o limite seguro.")

            return _BINARY_OPERATORS[op_type](left, right)

        if isinstance(node, ast.UnaryOp):
            op_type = type(node.op)
            if op_type not in _UNARY_OPERATORS:
                raise TypeError(f"Operador unário não permitido: {op_type.__name__}")
            return _UNARY_OPERATORS[op_type](self._eval_node(node.operand))

        raise TypeError(f"Operação não permitida: {type(node).__name__}")

    def calculate(self, expression: str) -> Union[int, float]:
        expression = expression.strip()
        if not expression:
            raise ValueError("Expressão vazia.")
        if len(expression) > MAX_EXPRESSION_LENGTH:
            raise ValueError(f"Expressão muito longa (máximo de {MAX_EXPRESSION_LENGTH} caracteres).")

        normalized = expression.replace('^', '**')
        tree = ast.parse(normalized, mode='eval')

        if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
            raise ValueError("Expressão complexa demais para avaliação segura.")

        return self._eval_node(tree.body)


def format_brl(valor: Union[int, float]) -> str:
    """Formata um número para moeda brasileira (R$) de forma independente de locale."""
    try:
        numero = round(float(valor), 2)
        if numero == 0:
            numero = 0.0  # evita '-0.00'
        sinal = "-" if numero < 0 else ""
        formatado = f"{abs(numero):,.2f}".replace(",", "v").replace(".", ",").replace("v", ".")
        return f"{sinal}R$ {formatado}"
    except (ValueError, TypeError):
        return "R$ 0,00"


def ler_json_seguro(path: Path, default: Any = None) -> Any:
    """Lê um arquivo JSON retornando um valor padrão se não existir ou estiver corrompido."""
    fallback = {} if default is None else default
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (json.JSONDecodeError, FileNotFoundError):
        return fallback


def salvar_json_atomico(path: Path, data: Any) -> None:
    """Salva dados em JSON de forma atômica (arquivo temporário + os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=4, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)
