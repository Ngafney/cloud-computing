"""A safe evaluator for the arithmetic expressions the model writes for computational questions.

SPEC 2.6: "use deterministic Python calculations to validate numerical answers".
The model returns, next to its answer, a Python-like expression such as
`0.3*0.7**2 + comb(5,2)*0.1`. That text is UNTRUSTED (it comes from a model
that read an uploaded PDF), so it is never passed to `eval`. Instead it is
parsed into a syntax tree and only a small whitelist is evaluated:

    numbers            int and float literals
    operators          + - * / // % **, unary + and -, parentheses
    functions          sqrt exp log log10 factorial comb perm sin cos tan abs round min max sum
    constants          pi e
    lists              only as the argument of sum / min / max, e.g. sum([1, 2, 3])

`math.sqrt(2)` is accepted as a spelling of `sqrt(2)`. Everything else (names,
attributes, calls, strings, comparisons, lambdas, comprehensions, ...) is rejected.

Work is bounded so a hostile expression cannot burn CPU or memory: the text
length, the number of syntax nodes, the nesting depth, the size of every
integer, exponents, and the arguments of factorial / comb / perm are limited.
"""
from __future__ import annotations

import ast
import math
from typing import Any, Callable, Dict, List, Union

Number = Union[int, float]

MAX_EXPRESSION_CHARS = 500
MAX_NODES = 200
MAX_DEPTH = 40
MAX_INT_BITS = 4096              # integers stay below 2**4096 (about 1,230 digits)
MAX_FACTORIAL = 170              # 171! no longer fits in a float
MAX_COMBINATORIC_N = 5000
MAX_SEQUENCE_ITEMS = 100
MAX_ROUND_DIGITS = 15

# Characters models like to use that Python does not know.
_TRANSLATE = str.maketrans({"×": "*", "·": "*", "÷": "/", "−": "-", "–": "-", "π": "pi"})


class UnsafeExpression(ValueError):
    """The text is not plain arithmetic, or it cannot be computed within the limits."""


def _check(value: Any) -> Number:
    """Every intermediate result must be a finite real number of bounded size."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise UnsafeExpression("not a real number")
    if isinstance(value, int):
        if value.bit_length() > MAX_INT_BITS:
            raise UnsafeExpression("integer too large")
    elif not math.isfinite(value):
        raise UnsafeExpression("result is not finite")
    return value


def _as_int(value: Number, what: str) -> int:
    if isinstance(value, float):
        if not value.is_integer() or abs(value) > 2 ** 53:
            raise UnsafeExpression(f"{what} needs a whole number")
        value = int(value)
    return value


# --- operators ---------------------------------------------------------------

def _multiply(left: Number, right: Number) -> Number:
    if isinstance(left, int) and isinstance(right, int) \
            and left.bit_length() + right.bit_length() > MAX_INT_BITS:
        raise UnsafeExpression("integer too large")
    return left * right


def _power(base: Number, exponent: Number) -> Number:
    if isinstance(base, int) and isinstance(exponent, int) and exponent >= 0:
        # The result has about exponent * bits(base) bits: refuse before computing it.
        if abs(base) > 1 and exponent * abs(base).bit_length() > MAX_INT_BITS:
            raise UnsafeExpression("power too large")
        return base ** exponent
    if base == 0 and exponent < 0:
        raise UnsafeExpression("division by zero")
    if base < 0 and not float(exponent).is_integer():
        raise UnsafeExpression("negative number to a fractional power")   # would be complex
    return float(base) ** float(exponent)


_BINARY: Dict[type, Callable[[Number, Number], Number]] = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: _multiply,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.Pow: _power,
}
_UNARY: Dict[type, Callable[[Number], Number]] = {
    ast.USub: lambda a: -a,
    ast.UAdd: lambda a: +a,
}


# --- functions ---------------------------------------------------------------

def _sqrt(x: Number) -> Number:
    if x < 0:
        raise UnsafeExpression("square root of a negative number")
    return math.sqrt(x)


def _log(x: Number, base: Any = None) -> Number:
    if x <= 0 or (base is not None and (base <= 0 or base == 1)):
        raise UnsafeExpression("logarithm outside its domain")
    return math.log(x) if base is None else math.log(x, base)


def _log10(x: Number) -> Number:
    if x <= 0:
        raise UnsafeExpression("logarithm outside its domain")
    return math.log10(x)


def _factorial(n: Number) -> Number:
    n = _as_int(n, "factorial")
    if n < 0 or n > MAX_FACTORIAL:
        raise UnsafeExpression(f"factorial argument must be between 0 and {MAX_FACTORIAL}")
    return math.factorial(n)


def _counting(function: Callable[[int, int], int], name: str) -> Callable[[Number, Number], Number]:
    def call(n: Number, k: Number) -> Number:
        n, k = _as_int(n, name), _as_int(k, name)
        if n < 0 or k < 0 or n > MAX_COMBINATORIC_N:
            raise UnsafeExpression(f"{name} arguments must be between 0 and {MAX_COMBINATORIC_N}")
        return function(n, k)

    return call


def _round(x: Number, digits: Number = 0) -> Number:
    digits = _as_int(digits, "round")
    if abs(digits) > MAX_ROUND_DIGITS:
        raise UnsafeExpression("too many digits for round")
    return round(x, digits) if digits else round(x)


# name -> (function, minimum number of arguments, maximum number of arguments)
_FUNCTIONS: Dict[str, tuple] = {
    "sqrt": (_sqrt, 1, 1),
    "exp": (math.exp, 1, 1),
    "log": (_log, 1, 2),
    "log10": (_log10, 1, 1),
    "factorial": (_factorial, 1, 1),
    "comb": (_counting(math.comb, "comb"), 2, 2),
    "perm": (_counting(math.perm, "perm"), 2, 2),
    "sin": (math.sin, 1, 1),
    "cos": (math.cos, 1, 1),
    "tan": (math.tan, 1, 1),
    "abs": (abs, 1, 1),
    "round": (_round, 1, 2),
}
_AGGREGATES: Dict[str, Callable[[List[Number]], Number]] = {
    "min": min,
    "max": max,
    "sum": lambda values: math.fsum(values) if any(isinstance(v, float) for v in values) else sum(values),
}
_CONSTANTS: Dict[str, float] = {"pi": math.pi, "e": math.e}
# The names that may also be written as math.<name>.
_MATH_MODULE_NAMES = frozenset(
    {"sqrt", "exp", "log", "log10", "factorial", "comb", "perm", "sin", "cos", "tan", "pi", "e"})


def _name_of(node: ast.AST) -> str:
    """'sqrt' for `sqrt` and for `math.sqrt`; '' for anything else."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
            and node.value.id == "math" and node.attr in _MATH_MODULE_NAMES:
        return node.attr
    return ""


def _evaluate(node: ast.AST, depth: int) -> Number:
    if depth > MAX_DEPTH:
        raise UnsafeExpression("expression is nested too deeply")

    if isinstance(node, ast.Constant):
        if type(node.value) not in (int, float):          # no bool, str, bytes, complex, None, ...
            raise UnsafeExpression("only numbers are allowed")
        return _check(node.value)

    if isinstance(node, (ast.Name, ast.Attribute)):
        name = _name_of(node)
        if name in _CONSTANTS:
            return _CONSTANTS[name]
        raise UnsafeExpression("unknown name")

    if isinstance(node, ast.UnaryOp):
        operation = _UNARY.get(type(node.op))
        if operation is None:
            raise UnsafeExpression("operator not allowed")
        return _check(operation(_evaluate(node.operand, depth + 1)))

    if isinstance(node, ast.BinOp):
        operation = _BINARY.get(type(node.op))
        if operation is None:
            raise UnsafeExpression("operator not allowed")
        left = _evaluate(node.left, depth + 1)
        right = _evaluate(node.right, depth + 1)
        return _check(operation(left, right))

    if isinstance(node, ast.Call):
        name = _name_of(node.func)
        if node.keywords:
            raise UnsafeExpression("keyword arguments are not allowed")
        if name in _AGGREGATES and isinstance(node.func, ast.Name):
            return _check(_AGGREGATES[name](_sequence(node.args, depth)))
        if name in _FUNCTIONS:
            function, fewest, most = _FUNCTIONS[name]
            if not fewest <= len(node.args) <= most:
                raise UnsafeExpression(f"wrong number of arguments for {name}")
            return _check(function(*[_evaluate(argument, depth + 1) for argument in node.args]))
        raise UnsafeExpression("function not allowed")

    raise UnsafeExpression("only arithmetic is allowed")


def _sequence(arguments: List[ast.expr], depth: int) -> List[Number]:
    """The numbers given to sum / min / max: one literal list or tuple, or (min / max) several numbers."""
    if len(arguments) == 1 and isinstance(arguments[0], (ast.List, ast.Tuple)):
        items = arguments[0].elts
    else:
        items = arguments
    if not items or len(items) > MAX_SEQUENCE_ITEMS:
        raise UnsafeExpression("a list needs between 1 and 100 numbers")
    return [_evaluate(item, depth + 1) for item in items]


def safe_eval(expression: Any) -> float:
    """Compute a Python-like arithmetic expression. Raises UnsafeExpression for anything else."""
    if not isinstance(expression, str):
        raise UnsafeExpression("the expression must be text")
    text = expression.strip().strip("`").strip().translate(_TRANSLATE)
    if not text or len(text) > MAX_EXPRESSION_CHARS:
        raise UnsafeExpression("the expression is empty or too long")
    try:
        tree = ast.parse(text, mode="eval")
        if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
            raise UnsafeExpression("the expression is too large")
        value = _evaluate(tree.body, 0)
        result = float(value)
    except UnsafeExpression:
        raise
    except (SyntaxError, ValueError, TypeError, ArithmeticError, RecursionError, MemoryError) as exc:
        # ArithmeticError covers ZeroDivisionError and OverflowError.
        raise UnsafeExpression(f"cannot be computed ({type(exc).__name__})") from None
    if not math.isfinite(result):
        raise UnsafeExpression("result is not finite")
    return result
