"""Bounded, exact one-variable rational polynomial expression equivalence.

Design (task F3a):

* No ``sympify`` / ``parse_expr`` — every expression is built from a hand-written,
  allowlisted tokenizer and recursive-descent parser. SymPy is used for exact
  arithmetic only, with manually constructed ``sympy.Rational`` / ``sympy.Symbol``
  / ``sympy.Add`` / ``sympy.Mul`` / ``sympy.Pow`` nodes.
* One variable only: ``x``. Every input is bounded — character length, AST node
  count, polynomial degree, numeric literal digit count, exponent magnitude.
* Original denominators' exclusions are preserved: two expressions are declared
  equivalent only if they are identically equal as rational functions **and**
  carry the same set of real excluded points. Points where a denominator
  (including nested ones) vanishes, or where a denominator itself is undefined,
  are excluded — computed from the original structure, never after cancellation.
* Wrong vs unsupported are distinct outcomes (never the same):
    - ``wrong`` — both expressions parsed and graded; they genuinely differ
      (as functions, or in their exclusion sets).
    - ``unsupported`` — input failed validation/bounds (either side), a
      denominator is structurally degenerate (zero/undefined everywhere), or
      the comparison cannot be done honestly for this input.

Grammar (one variable, ``x``; whitespace is skipped between tokens):

    expression := term (('+' | '-') term)*
    term       := factor (('*' | '/') factor)*
    factor     := unary ('^' integer_literal)?     # exponent 0..MAX_EXPONENT, single application
    unary      := '-' unary | atom
    atom       := number | x | '(' expression ')'

Precedence: unary minus binds LOOSER than exponentiation (``-x^2`` == ``-(x^2)``),
matching the numeric grading engine. Multiplication is explicit (``*``).
Chained exponents (``x^2^3``) are rejected. No implicit multiplication,
no decimals beyond bounds, no functions, no other symbols, no free variables.

Never raises from ``compare_expressions`` for any string input — it returns a
structured ``SymbolicResult``. ``parse_expression`` is the strict, raising
entry point for trusted callers (raises ``ExpressionError``).
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import List, Tuple

import sympy

# ---- bounds ----------------------------------------------------------------
MAX_INPUT_CHARS = 200
MAX_AST_NODES = 64
MAX_POLY_DEGREE = 30
MAX_EXPONENT = 20
MAX_INT_DIGITS = 12
MAX_FRAC_DIGITS = 12

SUPPORTED_VARIABLE = "x"

EQUIVALENT = "equivalent"
WRONG = "wrong"
UNSUPPORTED = "unsupported"


class ExpressionError(ValueError):
    """Raised by the strict parser / validators for invalid input.

    Validation failures are never graded as "wrong" — they mean the
    expression cannot honestly be processed (out of bounds, unsupported
    construct). ``compare_expressions`` catches this and returns
    ``status == "unsupported"``.
    """


# ---- AST (frozen, hand-built) ----------------------------------------------
@dataclass(frozen=True)
class _Number:
    value: Fraction


@dataclass(frozen=True)
class _Variable:
    name: str = SUPPORTED_VARIABLE


@dataclass(frozen=True)
class _Neg:
    operand: object


@dataclass(frozen=True)
class _Add:
    terms: Tuple[object, ...]


@dataclass(frozen=True)
class _Mul:
    factors: Tuple[object, ...]


@dataclass(frozen=True)
class _Div:
    numerator: object
    denominator: object


@dataclass(frozen=True)
class _Pow:
    base: object
    exponent: int


def _degree(node: object) -> int:
    """Polynomial degree of a subtree over x (for bound enforcement)."""
    if isinstance(node, _Number):
        return 0
    if isinstance(node, _Variable):
        return 1
    if isinstance(node, _Neg):
        return _degree(node.operand)
    if isinstance(node, _Add):
        return max((_degree(t) for t in node.terms), default=0)
    if isinstance(node, _Mul):
        return sum(_degree(f) for f in node.factors)
    if isinstance(node, _Div):
        return max(_degree(node.numerator), _degree(node.denominator))
    if isinstance(node, _Pow):
        return _degree(node.base) * node.exponent
    raise TypeError(f"unknown AST node: {type(node).__name__}")


# ---- exact builders (AST -> sympy, manual construction) ---------------------
_SYMBOL = sympy.Symbol(SUPPORTED_VARIABLE)


def _build(node: object) -> object:
    """Convert the AST to a manually constructed sympy expression."""
    if isinstance(node, _Number):
        return sympy.Rational(node.value)
    if isinstance(node, _Variable):
        return _SYMBOL
    if isinstance(node, _Neg):
        return -_build(node.operand)
    if isinstance(node, _Add):
        if not node.terms:
            return sympy.Rational(0)
        return sympy.Add(*[_build(t) for t in node.terms])
    if isinstance(node, _Mul):
        if not node.factors:
            return sympy.Rational(1)
        return sympy.Mul(*[_build(f) for f in node.factors])
    if isinstance(node, _Div):
        return _build(node.numerator) / _build(node.denominator)
    if isinstance(node, _Pow):
        if node.exponent == 0:
            return sympy.Rational(1)
        return sympy.Pow(_build(node.base), node.exponent)
    raise TypeError(f"unknown AST node: {type(node).__name__}")


# ---- bounded tokenizer ------------------------------------------------------
def _tokenize(text: object) -> List[Tuple[str, object]]:
    """Split text into a strict token stream. Raises ``ExpressionError``."""
    if not isinstance(text, str):
        raise ExpressionError("expression must be a string")
    stripped = text.strip()
    if not stripped:
        raise ExpressionError("expression is empty")
    if len(stripped) > MAX_INPUT_CHARS:
        raise ExpressionError(
            f"expression too long ({len(stripped)} chars > {MAX_INPUT_CHARS})"
        )

    tokens: List[Tuple[str, object]] = []
    pos = 0
    n = len(stripped)
    while pos < n:
        ch = stripped[pos]
        if ch.isspace():
            pos += 1
            continue
        if ch.isdigit():
            start = pos
            while pos < n and stripped[pos].isdigit():
                pos += 1
            int_digits = stripped[start:pos]
            if len(int_digits) > MAX_INT_DIGITS:
                raise ExpressionError(
                    f"integer literal too large ({len(int_digits)} digits > {MAX_INT_DIGITS})"
                )
            value = Fraction(int(int_digits))
            if pos < n and stripped[pos] == ".":
                pos += 1
                first_frac = pos
                while pos < n and stripped[pos].isdigit():
                    pos += 1
                frac_digits = stripped[first_frac:pos]
                if not frac_digits:
                    raise ExpressionError("decimal point must be followed by digits")
                if len(frac_digits) > MAX_FRAC_DIGITS:
                    raise ExpressionError(
                        f"decimal literal too large ({len(frac_digits)} digits > {MAX_FRAC_DIGITS})"
                    )
                value += Fraction(int(frac_digits), 10 ** len(frac_digits))
            tokens.append(("number", value))
            continue
        if ch == SUPPORTED_VARIABLE:
            tokens.append(("x", None))
            pos += 1
            continue
        if ch in ("+", "-", "*", "/", "^", "(", ")"):
            tokens.append((ch, None))
            pos += 1
            continue
        raise ExpressionError(f"unexpected character '{ch}'")
    return tokens


# ---- bounded recursive-descent parser ----------------------------------------
class _Parser:
    def __init__(self, tokens: List[Tuple[str, object]]):
        self._toks = tokens
        self._pos = 0
        self._nodes = 0

    def _peek(self) -> object:
        if self._pos < len(self._toks):
            return self._toks[self._pos][0]
        return None

    def _next(self) -> Tuple[str, object]:
        tok = self._toks[self._pos]
        self._pos += 1
        return tok

    def _fail(self, message: str) -> None:
        raise ExpressionError(message)

    def _node(self, node: object) -> object:
        self._nodes += 1
        if self._nodes > MAX_AST_NODES:
            raise ExpressionError(
                f"expression too complex ({self._nodes} nodes > {MAX_AST_NODES})"
            )
        # Degree bound is checked on the fully assembled node.
        if _degree(node) > MAX_POLY_DEGREE:
            raise ExpressionError(
                f"polynomial degree too large (> {MAX_POLY_DEGREE})"
            )
        return node

    def parse(self) -> object:
        node = self._parse_expression()
        if self._pos < len(self._toks):
            self._fail("unexpected trailing input")
        return node

    def _parse_expression(self) -> object:
        node = self._parse_term()
        while self._peek() in ("+", "-"):
            op = self._next()[0]
            right = self._parse_term()
            if op == "+":
                node = self._node(_Add((node, right)))
            else:
                node = self._node(_Add((node, _Neg(right))))
        return node

    def _parse_term(self) -> object:
        node = self._parse_factor()
        while self._peek() in ("*", "/"):
            op = self._next()[0]
            right = self._parse_factor()
            if op == "*":
                node = self._node(_Mul((node, right)))
            else:
                node = self._node(_Div(node, right))
        return node

    def _parse_factor(self) -> object:
        # Unary minus binds LOOSER than exponentiation: ``-x^2`` == ``-(x^2)``.
        if self._peek() == "-":
            self._next()
            operand = self._parse_factor()
            return self._node(_Neg(operand))
        if self._peek() == "+":
            self._next()
            return self._parse_factor()
        return self._parse_postfix()

    def _parse_postfix(self) -> object:
        base = self._parse_atom()
        if self._peek() == "^":
            self._next()
            if self._peek() != "number":
                self._fail("'^' must be followed by an integer exponent literal")
            token = self._next()
            exponent = self._integer_exponent_value(token[1])
            node = self._node(_Pow(base, exponent))
            return node
        return base

    def _parse_atom(self) -> object:
        tok = self._peek()
        if tok == "number":
            token = self._next()
            return self._node(_Number(token[1]))
        if tok == "x":
            self._next()
            return self._node(_Variable())
        if tok == "(":
            self._next()
            node = self._parse_expression()
            if self._peek() != ")":
                self._fail("expected ')'")
            self._next()
            return node
        self._fail("expected a number, 'x' or '('")

    def _integer_exponent_value(self, value) -> int:
        # exponent must be an integer literal 0..MAX_EXPONENT
        if not isinstance(value, Fraction) or value.denominator != 1:
            raise ExpressionError("exponent must be an integer literal")
        exponent = value.numerator
        if exponent < 0:
            raise ExpressionError("exponent must be non-negative")
        if exponent > MAX_EXPONENT:
            raise ExpressionError(f"exponent too large (> {MAX_EXPONENT})")
        return exponent


def parse_expression(text: object) -> object:
    """Parse and structurally validate ``text`` into an AST node.

    Raises ``ExpressionError`` (a ``ValueError``) on any validation or
    bounds failure. Never returns a partially-built node.
    """
    if not isinstance(text, str):
        raise ExpressionError("expression must be a string")
    tokens = _tokenize(text)
    return _Parser(tokens).parse()


# ---- validation / exclusions helpers ------------------------------------------
def _check_degenerate_denominators(node: object) -> None:
    """Raise ``ExpressionError`` if any denominator subtree is structurally zero.

    Recurses into the whole AST so nested denominators are checked; a zero-
    denominator anywhere makes the expression undefined everywhere and is
    treated as unsupported, never as "wrong".
    """

    def visit(n: object) -> None:
        if isinstance(n, _Div):
            visit(n.numerator)
            visit(n.denominator)
            den = sympy.together(_build(n.denominator))
            if den == sympy.zoo:
                raise ExpressionError("degenerate denominator (zero or undefined)")
            if den.free_symbols == set() and den == 0:
                raise ExpressionError("degenerate denominator (zero or undefined)")
        elif isinstance(n, _Add):
            for term in n.terms:
                visit(term)
        elif isinstance(n, _Mul):
            for factor in n.factors:
                visit(factor)
        elif isinstance(n, _Neg):
            visit(n.operand)
        elif isinstance(n, _Pow):
            visit(n.base)
        # _Number / _Variable: nothing to check

    visit(node)


def _real_roots(poly_expr) -> set:
    """Real roots of a polynomial expression (exact).

    Raises ``ExpressionError`` when a root's reality cannot be determined
    honestly — exclusion computation must never guess.
    """
    if poly_expr is None:
        return set()
    poly_expr = sympy.expand(poly_expr)
    if not isinstance(poly_expr, sympy.Expr):
        return set()
    if poly_expr.free_symbols == set():
        return set()  # constant: never zero (degenerate case handled by caller)
    if poly_expr == 0:
        return set()
    poly = sympy.Poly(poly_expr, _SYMBOL)
    if poly.degree() == 0:
        return set()
    roots = poly.all_roots()
    out: set = set()
    for r in roots:
        if r.is_real is True:
            out.add(r)
        elif r.is_real is False:
            continue
        else:
            raise ExpressionError("cannot determine if denominator root is real")
    return out


def _excluded_points(node: object) -> set:
    """Real exclusion points of the expression as written (original structure).

    Points where the expression is undefined (a denominator subtree vanishes,
    is undefined, or itself becomes zero). Computed recursively over the AST —
    never on a simplified/cancelled form.
    """

    def visit(n: object, pts: set) -> None:
        if isinstance(n, _Div):
            # denominator subtree — collect points where it vanishes or is undefined
            den_expr = sympy.together(_build(n.denominator))
            den_num = sympy.fraction(den_expr)[0]
            pts |= _real_roots(den_num)
            visit(n.denominator, pts)
            visit(n.numerator, pts)
        elif isinstance(n, _Add):
            for term in n.terms:
                visit(term, pts)
        elif isinstance(n, _Mul):
            for factor in n.factors:
                visit(factor, pts)
        elif isinstance(n, _Neg):
            visit(n.operand, pts)
        elif isinstance(n, _Pow):
            visit(n.base, pts)

    pts: set = set()
    visit(node, pts)
    return pts


def _excluded_labels(nodes: set) -> Tuple[str, ...]:
    return tuple(str(r) for r in sorted(nodes, key=str))


def _functions_equal(a_ast: object, b_ast: object) -> bool:
    """Exact check: are the two rational functions identical?

    ``expand(fraction(together(a - b))[0])`` is 0 iff the functions are the
    same as rational functions.
    """
    a_expr = _build(a_ast)
    b_expr = _build(b_ast)
    diff = sympy.together(a_expr - b_expr)
    numerator = sympy.fraction(diff)[0]
    return sympy.expand(numerator) == sympy.Integer(0)


@dataclass(frozen=True)
class SymbolicResult:
    """Structured, deterministic verdict for one comparison."""

    status: str  # EQUIVALENT | WRONG | UNSUPPORTED
    correct: bool  # True iff status == EQUIVALENT
    expected: str
    answer: str
    message: str
    expected_exclusions: Tuple[str, ...] = ()
    answer_exclusions: Tuple[str, ...] = ()


def compare_expressions(expected: object, answer: object) -> SymbolicResult:
    """Compare two one-variable rational polynomial expressions.

    Never raises — returns a ``SymbolicResult``. ``expected`` and ``answer``
    are treated symmetrically: any validation failure on either side is
    ``unsupported``, never "wrong".
    """
    expected_text = expected if isinstance(expected, str) else ""
    answer_text = answer if isinstance(answer, str) else ""

    try:
        expected_ast = parse_expression(expected)
        answer_ast = parse_expression(answer)
        _check_degenerate_denominators(expected_ast)
        _check_degenerate_denominators(answer_ast)

        expected_exclusions = _excluded_points(expected_ast)
        answer_exclusions = _excluded_points(answer_ast)

        functions_equal = _functions_equal(expected_ast, answer_ast)

        if functions_equal and expected_exclusions == answer_exclusions:
            return SymbolicResult(
                status=EQUIVALENT,
                correct=True,
                expected=expected_text,
                answer=answer_text,
                message="Expressions are equivalent (same rational function and same exclusions).",
                expected_exclusions=_excluded_labels(expected_exclusions),
                answer_exclusions=_excluded_labels(answer_exclusions),
            )

        if not functions_equal:
            reason = "the expressions are different rational functions"
        else:
            reason = "the expressions carry different excluded points"
        return SymbolicResult(
            status=WRONG,
            correct=False,
            expected=expected_text,
            answer=answer_text,
            message=f"Expressions are not equivalent: {reason}.",
            expected_exclusions=_excluded_labels(expected_exclusions),
            answer_exclusions=_excluded_labels(answer_exclusions),
        )
    except ExpressionError as exc:
        return SymbolicResult(
            status=UNSUPPORTED,
            correct=False,
            expected=expected_text,
            answer=answer_text,
            message=f"Unsupported input: {exc}",
        )
    except Exception as exc:  # internal arithmetic failure — never a silent "wrong"
        message = "Unsupported input: the comparison could not be completed honestly"
        if isinstance(exc, ExpressionError):
            message = f"Unsupported input: {exc}"
        return SymbolicResult(
            status=UNSUPPORTED,
            correct=False,
            expected=expected_text,
            answer=answer_text,
            message=message,
        )



# ---- structural expanded-form check (ALG-04) -----------------------------------
# "Fully expanded" means a sum of monomial terms: a constant coefficient
# (rational or decimal) times an x-power, with benign parentheses/nesting
# inside the sum. This is a STRUCTURAL check on the bounded AST — it never
# rewrites texts, never uses heuristics on substrings, and never relies on a
# simplified/canonical string.


def _contains_x(node: object) -> bool:
    if isinstance(node, _Variable):
        return True
    if isinstance(node, _Add):
        return any(_contains_x(t) for t in node.terms)
    if isinstance(node, _Mul):
        return any(_contains_x(f) for f in node.factors)
    if isinstance(node, _Neg):
        return _contains_x(node.operand)
    if isinstance(node, _Pow):
        return _contains_x(node.base)
    if isinstance(node, _Div):
        return _contains_x(node.numerator) or _contains_x(node.denominator)
    return False


def _constant_value(node: object):
    """Exact rational value of an x-free subtree, or ``None`` if it cannot be
    evaluated honestly (e.g. a zero denominator inside the subtree)."""
    if _contains_x(node):
        return None
    if isinstance(node, _Number):
        return node.value
    if isinstance(node, _Neg):
        v = _constant_value(node.operand)
        return -v if v is not None else None
    if isinstance(node, _Add):
        total = Fraction(0)
        for term in node.terms:
            v = _constant_value(term)
            if v is None:
                return None
            total += v
        return total
    if isinstance(node, _Mul):
        total = Fraction(1)
        for factor in node.factors:
            v = _constant_value(factor)
            if v is None:
                return None
            total *= v
        return total
    if isinstance(node, _Div):
        numerator = _constant_value(node.numerator)
        denominator = _constant_value(node.denominator)
        if numerator is None or denominator is None or denominator == 0:
            return None
        return numerator / denominator
    if isinstance(node, _Pow):
        v = _constant_value(node.base)
        if v is None:
            return None
        try:
            return v ** node.exponent
        except Exception:
            return None
    return None


def _is_monomial_degree(node: object):
    """Return the power k of x if ``node`` is a monomial c*x^k (k >= 0), else None."""
    if isinstance(node, _Number):
        return 0
    if isinstance(node, _Variable):
        return 1
    if isinstance(node, _Neg):
        return _is_monomial_degree(node.operand)
    if isinstance(node, _Pow):
        if isinstance(node.base, _Variable):
            return node.exponent
        return None  # constant^k is benign; callers handle x-free factors
    if isinstance(node, _Mul):
        total = 0
        for factor in node.factors:
            if _contains_x(factor):
                deg = _is_monomial_degree(factor)
                if deg is None:
                    return None
                total += deg
            # else: x-free factor is part of the constant coefficient
        return total
    if isinstance(node, _Div):
        if not _contains_x(node):
            return 0  # benign constant fraction, e.g. 1/2
        denominator_value = _constant_value(node.denominator)
        if denominator_value is None or denominator_value == 0:
            return None  # variable or non-evaluable denominator is not expanded
        if not _contains_x(node.numerator):
            return 0  # constant numerator over a constant denominator is a coefficient
        deg = _is_monomial_degree(node.numerator)
        if deg is None:
            return None  # non-monomial numerator is not expanded
        return deg  # c/d * x^k: d is constant, so the coefficient folds away
    return None


def is_expanded_form(node: object) -> bool:
    """True iff ``node`` is structurally expanded: every (nested) additive term
    is a monomial (constant coefficient times a power of x), and no x-bearing
    division or unexpanded product remains.

    A division is expanded only when it is a scalar division: a monomial
    numerator over a constant, non-zero denominator (e.g. ``x/2``, ``x^2/2``).
    A variable-bearing denominator is never expanded. A negation is expanded
    only when it applies to a single monomial term — a minus distributed over
    a variable-bearing sum (e.g. ``-(x + 1)``) is not expanded.
    """
    if isinstance(node, _Number):
        return True
    if isinstance(node, _Variable):
        return True
    if isinstance(node, _Neg):
        if isinstance(node.operand, _Add) and _contains_x(node.operand):
            # an undistributed minus around a variable-bearing sum — the sum
            # is not a monomial and the minus has not been distributed
            return False
        return is_expanded_form(node.operand)
    if isinstance(node, _Add):
        return all(is_expanded_form(t) for t in node.terms)
    if isinstance(node, _Mul):
        return _is_monomial_degree(node) is not None
    if isinstance(node, _Pow):
        if isinstance(node.base, _Variable):
            return True
        return not _contains_x(node.base)  # constant^k: benign
    if isinstance(node, _Div):
        return _is_monomial_degree(node) is not None
    return False


def compare_expanded_expressions(expected: object, answer: object) -> SymbolicResult:
    """Compare two expressions under the authored **expanded-form** intent.

    The expected value is server-authored data: if it is invalid or not fully
    expanded, a ``ValueError`` is raised immediately (a misconfiguration, not
    a learner failure). The answer side is never fatal — any validation or
    bounds failure returns ``status == "unsupported"``, distinct from "wrong".

    Otherwise the same checks as :func:`compare_expressions` run (identical
    rational function, identical exclusions); only then is the answer's
    structure checked:

    * parsed + functions equal + exclusions equal + fully expanded
        -> equivalent (correct);
    * parsed + functions equal + exclusions equal + NOT fully expanded
        -> wrong (equivalent but the wrong form; the feedback says so);
    * parsed + different functions or different exclusions
        -> wrong ("different rational functions" / "different excluded points").
    """
    expected_text = expected if isinstance(expected, str) else ""
    answer_text = answer if isinstance(answer, str) else ""

    if not expected_text.strip():
        raise ValueError("expected expression must be a non-empty string")
    try:
        expected_ast = parse_expression(expected_text)
        _check_degenerate_denominators(expected_ast)
    except ExpressionError as exc:
        raise ValueError(f"expected expression is invalid: {exc}") from exc
    if not is_expanded_form(expected_ast):
        raise ValueError(
            "expected expression must be fully expanded (a sum of monomial terms)"
        )

    try:
        answer_ast = parse_expression(answer_text)
        _check_degenerate_denominators(answer_ast)

        expected_exclusions = _excluded_points(expected_ast)
        answer_exclusions = _excluded_points(answer_ast)
        functions_equal = _functions_equal(expected_ast, answer_ast)

        if not functions_equal:
            return SymbolicResult(
                status=WRONG,
                correct=False,
                expected=expected_text,
                answer=answer_text,
                message="Expressions are not equivalent: the expressions are different rational functions.",
                expected_exclusions=_excluded_labels(expected_exclusions),
                answer_exclusions=_excluded_labels(answer_exclusions),
            )
        if expected_exclusions != answer_exclusions:
            return SymbolicResult(
                status=WRONG,
                correct=False,
                expected=expected_text,
                answer=answer_text,
                message="Expressions are not equivalent: the expressions carry different excluded points.",
                expected_exclusions=_excluded_labels(expected_exclusions),
                answer_exclusions=_excluded_labels(answer_exclusions),
            )
        if not is_expanded_form(answer_ast):
            return SymbolicResult(
                status=WRONG,
                correct=False,
                expected=expected_text,
                answer=answer_text,
                message=(
                    "Expressions are equivalent, but the answer is not fully expanded — "
                    "expand the products and collect like terms (each term must be a "
                    "constant coefficient times a power of x)."
                ),
                expected_exclusions=_excluded_labels(expected_exclusions),
                answer_exclusions=_excluded_labels(answer_exclusions),
            )
        return SymbolicResult(
            status=EQUIVALENT,
            correct=True,
            expected=expected_text,
            answer=answer_text,
            message="Expressions are equivalent (same rational function, same exclusions) and the answer is fully expanded.",
            expected_exclusions=_excluded_labels(expected_exclusions),
            answer_exclusions=_excluded_labels(answer_exclusions),
        )
    except ExpressionError as exc:
        return SymbolicResult(
            status=UNSUPPORTED,
            correct=False,
            expected=expected_text,
            answer=answer_text,
            message=f"Unsupported input: {exc}",
        )
    except Exception:
        return SymbolicResult(
            status=UNSUPPORTED,
            correct=False,
            expected=expected_text,
            answer=answer_text,
            message="Unsupported input: the comparison could not be completed honestly",
        )


__all__ = [
    "EQUIVALENT",
    "WRONG",
    "UNSUPPORTED",
    "ExpressionError",
    "SymbolicResult",
    "compare_expressions",
    "compare_expanded_expressions",
    "is_expanded_form",
    "parse_expression",
    "MAX_INPUT_CHARS",
    "MAX_AST_NODES",
    "MAX_POLY_DEGREE",
    "MAX_EXPONENT",
    "MAX_INT_DIGITS",
    "MAX_FRAC_DIGITS",
]
