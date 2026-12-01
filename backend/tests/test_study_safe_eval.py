"""The arithmetic evaluator that re-computes numeric quiz answers (study/safe_eval.py).

The expressions come from a model that read an untrusted PDF, so the important
tests are the ones that feed it hostile input.
"""
import math
import time

import pytest

from studypartner.study import safe_eval as evaluator
from studypartner.study.safe_eval import UnsafeExpression, safe_eval


# --- what it must compute -------------------------------------------------------------

@pytest.mark.parametrize("expression, expected", [
    ("1 + 2", 3),
    ("7 - 10", -3),
    ("6 * 7", 42),
    ("1 / 4", 0.25),
    ("7 // 2", 3),
    ("-7 // 2", -4),
    ("7 % 3", 1),
    ("2 ** 10", 1024),
    ("2 ** -2", 0.25),
    ("2 ** 0.5", math.sqrt(2)),
    ("2 ** 3 ** 2", 512),                      # right-associative, like Python
    ("-2 ** 2", -4),
    ("(-2) ** 2", 4),
    ("(-8) ** 3", -512),
    ("+5", 5),
    ("--5", 5),
    ("(1 + 2) * (3 + 4)", 21),
    ("1e3 + .5", 1000.5),
    ("1_000 * 2", 2000),
    ("0.3*0.7**2 + comb(5,2)*0.1", 0.3 * 0.49 + 10 * 0.1),
    ("0.95*0.01 / (0.95*0.01 + 0.05*0.99)", 0.0095 / 0.059),
])
def test_arithmetic(expression, expected):
    assert safe_eval(expression) == pytest.approx(expected)


@pytest.mark.parametrize("expression, expected", [
    ("sqrt(16)", 4),
    ("exp(1)", math.e),
    ("exp(0)", 1),
    ("log(e)", 1),
    ("log(8, 2)", 3),
    ("log10(1000)", 3),
    ("factorial(5)", 120),
    ("factorial(0)", 1),
    ("factorial(5.0)", 120),
    ("comb(5, 2)", 10),
    ("comb(5, 7)", 0),
    ("perm(5, 2)", 20),
    ("sin(0)", 0),
    ("cos(0)", 1),
    ("tan(pi / 4)", 1),
    ("sin(pi / 2)", 1),
    ("pi", math.pi),
    ("e", math.e),
    ("2 * pi * 3", 6 * math.pi),
    ("abs(-3.5)", 3.5),
    ("round(2.567, 2)", 2.57),
    ("round(2.4)", 2),
    ("round(1234.5, -2)", 1200),
    ("min(3, 1, 2)", 1),
    ("max(3, 1, 2)", 3),
    ("min([3, 1, 2])", 1),
    ("max((3, 1, 2))", 3),
    ("sum([1, 2, 3])", 6),
    ("sum((0.1, 0.2, 0.3))", 0.6),
    ("sum([0.2*1, 0.5*2, 0.3*3])", 2.1),
    ("sum([1, 2, 3]) / 3", 2),
    ("math.sqrt(2) * math.pi", math.sqrt(2) * math.pi),
    ("math.comb(10, 3) * 0.5**10", 120 / 1024),
    ("comb(52, 5)", 2598960),
    ("1 - exp(-0.5 * 3)", 1 - math.exp(-1.5)),
])
def test_whitelisted_functions_and_constants(expression, expected):
    assert safe_eval(expression) == pytest.approx(expected)


def test_the_result_is_always_a_float():
    assert isinstance(safe_eval("2 + 2"), float)
    assert isinstance(safe_eval("factorial(20)"), float)


def test_common_ways_models_write_expressions():
    assert safe_eval("  3 × 4 ÷ 2  ") == 6            # unicode operators
    assert safe_eval("5 − 2") == 3                    # unicode minus
    assert safe_eval("`1 + 1`") == 2                  # wrapped in backticks
    assert safe_eval("2 * π") == pytest.approx(2 * math.pi)
    assert safe_eval("(\n 1 +\n 2\n)") == 3


# --- what it must refuse -------------------------------------------------------------------

@pytest.mark.parametrize("expression", [
    "__import__('os').system('echo pwned')",
    "__import__('os')",
    "open('/etc/passwd').read()",
    "eval('1+1')",
    "exec('x = 1')",
    "compile('1', 'x', 'eval')",
    "globals()",
    "locals()",
    "getattr(1, 'real')",
    "().__class__.__bases__[0].__subclasses__()",
    "(1).__class__",
    "(1).real",
    "''.join(['a'])",
    "math.__dict__",
    "math.inf",
    "math.pi.real",
    "os.system('ls')",
    "abs.__call__(1)",
    "sqrt.__globals__",
    "[1, 2, 3]",
    "[x for x in range(3)]",
    "sum(x for x in [1, 2])",
    "sum([x for x in [1, 2]])",
    "sum([[1, 2], [3]])",
    "max(*[1, 2])",
    "round(x=1.5)",
    "round(2.5, ndigits=1)",
    "lambda: 1",
    "(lambda: 1)()",
    "x",
    "x + 1",
    "True",
    "None",
    "True + 1",
    "'a' * 3",
    "b'a'",
    "f'{1}'",
    "1j",
    "1 if 1 else 2",
    "1 < 2",
    "1 == 1",
    "1 and 2",
    "not 1",
    "~1",
    "1 << 100",
    "1 | 2",
    "2 ^ 3",                                   # XOR in Python, not a power: refuse rather than guess
    "1; 2",
    "x = 1",
    "import os",
    "print(1)",
    "(yield)",
    "await x",
    "a.b.c",
    "{1: 2}",
    "{1, 2}",
    "1,2",
    "sqrt",
    "pow(2, 3)",
    "divmod(7, 2)",
    "int('5')",
    "float('inf')",
    "range(5)",
    "len([1])",
    "...",
    "",
    "   ",
    "5%",
    "2 +",
    "((1)",
])
def test_everything_that_is_not_plain_arithmetic_is_refused(expression):
    with pytest.raises(UnsafeExpression):
        safe_eval(expression)


@pytest.mark.parametrize("value", [None, 5, 1.5, ["1+1"], {"a": 1}, b"1+1", True])
def test_only_text_is_accepted(value):
    with pytest.raises(UnsafeExpression):
        safe_eval(value)


@pytest.mark.parametrize("expression", [
    "1 / 0",
    "1 // 0",
    "1 % 0",
    "0 ** -1",
    "sqrt(-1)",
    "log(0)",
    "log(-1)",
    "log(8, 1)",
    "log(8, 0)",
    "log10(0)",
    "(-8) ** (1 / 3)",                         # would be a complex number
    "(-2) ** 0.5",
    "factorial(-1)",
    "factorial(2.5)",
    "comb(-1, 2)",
    "comb(5, -2)",
    "comb(2.5, 1)",
    "perm(5)",
    "sqrt()",
    "sqrt(1, 2)",
    "round(1.5, 2, 3)",
    "round(1.5, 0.5)",
    "min()",
    "sum([])",
    "exp(1000)",                               # overflows a float
    "1e308 * 10",
    "1e999",
    "2.0 ** 5000",
    "tan(1e308) * 1e308 * 1e308",
])
def test_impossible_calculations_are_refused_not_crashed(expression):
    with pytest.raises(UnsafeExpression):
        safe_eval(expression)


# --- denial of service ------------------------------------------------------------------------

@pytest.mark.parametrize("expression", [
    "9 ** 9 ** 9",
    "10 ** 10 ** 10",
    "2 ** 100000",
    "2 ** 4097",
    "(2 ** 4000) * (2 ** 4000)",
    "10 ** 1000 * 10 ** 1000",
    "(10 ** 1000) ** 2",
    "factorial(171)",
    "factorial(100000)",
    "factorial(factorial(20))",
    "comb(100000, 50000)",
    "comb(5000, 2500)",                        # allowed arguments, but the result is too large
    "perm(100000, 50000)",
    "factorial(170) * factorial(170) * factorial(170) * factorial(170) * factorial(170)",
    "round(1.5, 100)",
    "sum([" + ", ".join(["1"] * 101) + "])",
    "1 + " * 250 + "1",                        # too many nodes
    "-(" * 60 + "1" + ")" * 60,                # nested too deeply
    "-" * 300 + "1",
    "1" * 501,                                 # longer than any real calculation
    "9" * 400 + " ** 2 ** 2",
])
def test_expensive_expressions_are_refused_quickly(expression):
    started = time.perf_counter()
    with pytest.raises(UnsafeExpression):
        safe_eval(expression)
    assert time.perf_counter() - started < 0.5


def test_limits_are_generous_enough_for_real_questions():
    assert safe_eval("2 ** 2000 / 2 ** 1990") == 1024
    assert safe_eval("(" * 60 + "1" + ")" * 60) == 1          # brackets alone are harmless
    assert safe_eval("factorial(170) / factorial(168)") == 170 * 169
    assert safe_eval("comb(1000, 3)") == 166167000
    assert safe_eval("sum([" + ", ".join([".1"] * 100) + "])") == pytest.approx(10.0)
    assert safe_eval("((((1 + 2) * 3) - 4) / 5) ** 2") == pytest.approx(1.0)
    assert evaluator.MAX_EXPRESSION_CHARS >= 300


def test_nothing_is_evaluated_with_side_effects(tmp_path):
    marker = tmp_path / "pwned.txt"
    path = str(marker).replace("\\", "/")
    for expression in (f"open('{path}', 'w').write('x')",
                       f"__import__('pathlib').Path('{path}').write_text('x')",
                       f"[c for c in ().__class__.__base__.__subclasses__()][0]('{path}')"):
        with pytest.raises(UnsafeExpression):
            safe_eval(expression)
    assert not marker.exists()


def test_error_messages_do_not_echo_the_expression():
    with pytest.raises(UnsafeExpression) as caught:
        safe_eval("__import__('os').system('secret-command')")
    assert "secret-command" not in str(caught.value)
