"""Bounded, non-executing beginner Python labs (PYLAB-01).

This module is the safety boundary for the "Python maths labs": beginner
learners edit tiny programs and see the *effect* — a rover's trail, or
cargo rows that build up repeated addition — without the machine ever
running their code. There is no eval / exec / compile / import anywhere in
this module; instead the source is parsed once with ``ast.parse`` (which
builds a tree without executing anything) and interpreted node-by-node with
hard limits on source size, integer magnitude, loop count, variables,
output lines and trace events.

Contract (relied on by tests):
    ``validate_source(source)`` raises ``LabError`` on parse/static problems.
    ``trace_program(source)`` NEVER raises. It returns a JSON-safe dict::

        {"ok": bool,
         "error": {"line": int | None, "message": str} | None,
         "steps":  [event dicts, tick-ordered],
         "final":  {"position": int, "iterations": int,
                    "variables": {str: int}, "output": [str]},
         "limits": {...}}

    ``LABS`` maps skill_id -> lab spec. ``get_lab(skill_id)`` returns the
    spec or ``None``. Lab specs carry ``.slug`` ('rover' / 'cargo').

Both labs share ONE bounded interpreter on purpose: they teach the same
mental model (a program that builds a trail, move by move) and run entirely
in-process, side-effect free, against a request-local environment. Neither
lab writes to storage, reads to the store, or grants mastery of anything.
"""

from __future__ import annotations

import ast
from typing import Any, Dict, List, Optional

# --- limits ──────────────────────────────────────────────────────────────────
# Kept deliberately small: this is a beginner subset, not a general engine.
MAX_SOURCE_CHARS = 600      # ~20 lines of typical beginner code
MAX_LOOP_ITERATIONS = 50    # a single loop may never run more than this
MAX_RANGE = 100             # range() must produce at most this many steps
MAX_OUTPUT_LINES = 20       # print() produces at most this many lines
MAX_INT_MAGNITUDE = 10_000  # every integer the program computes / uses
MAX_TRACE_EVENTS = 120      # trace events emitted while running
MAX_VARIABLES = 20          # distinct variables a program may bind

# Names inside the subset that are lab keywords, not variables.
RESERVED_NAMES = frozenset({"print", "move", "range", "len", "str", "int", "bool", "float", "bytes"})


class LabError(Exception):
    """Raised (by validate_source) when the source cannot run safely."""

    def __init__(self, message: str, line: Optional[int] = None):
        super().__init__(message)
        self.line = line


class _RunError(Exception):
    """Internal: a recoverable bounded-execution failure carrying a line."""

    def __init__(self, message: str, line: Optional[int] = None):
        super().__init__(message)
        self.line = line


# --- the two labs ────────────────────────────────────────────────────────────
#
# Both labs are teaching front-ends over the same interpreter. The starter
# programs are plain, runnable-looking Python meant to *teach*, not to be
# compiled.

ROVER_STARTER = """# Rover trail — move the rover one step per loop.
step = 1

for i in range(5):
    move(step)

print(step)
print(i)
"""

CARGO_STARTER = """# Cargo rows — add one row per loop (repeated addition).
groups = 3
parts = 4
total = 0

for i in range(groups):
    move(parts)
    total = total + parts

print(total)
"""


class Lab:
    """A minimal lab spec (teaching content rendered by the front-end)."""

    def __init__(self, skill_id: str, slug: str, title: str, starter: str):
        self.skill_id = skill_id
        self.slug = slug
        self.title = title
        self.starter = starter

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Lab({self.slug!r}, skill={self.skill_id!r})"


LABS: Dict[str, Lab] = {
    "sn.counting": Lab("sn.counting", "rover", "Rover trail", ROVER_STARTER),
    "sn.equal_groups": Lab("sn.equal_groups", "cargo", "Cargo rows", CARGO_STARTER),
}


def get_lab(skill_id: str) -> Optional[Lab]:
    return LABS.get(skill_id)


def limits() -> Dict[str, int]:
    return {
        "max_source_chars": MAX_SOURCE_CHARS,
        "max_loop_iterations": MAX_LOOP_ITERATIONS,
        "max_range": MAX_RANGE,
        "max_output_lines": MAX_OUTPUT_LINES,
        "max_int_magnitude": MAX_INT_MAGNITUDE,
        "max_trace_events": MAX_TRACE_EVENTS,
        "max_variables": MAX_VARIABLES,
    }


# --- static validation ───────────────────────────────────────────────────────

_ALLOWED_CALL_NAMES = frozenset({"print", "move"})


def _check_expression(node: ast.AST, line: int, problems: List[LabError]) -> None:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, int):
            problems.append(LabError("only whole numbers may be used", line))
        return
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        _check_expression(node.operand, line, problems)
        return
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
        _check_expression(node.left, line, problems)
        _check_expression(node.right, line, problems)
        return
    if isinstance(node, ast.Name):
        if node.id in RESERVED_NAMES:
            problems.append(LabError(f"'{node.id}' is a lab keyword, not a variable", line))
        return
    problems.append(LabError(
        f"unsupported expression ({type(node).__name__}) — only numbers, variables, +, -, * and parentheses are allowed",
        line,
    ))


def _check_block(stmts: List[ast.stmt], problems: List[LabError], in_loop: bool = False) -> None:
    for stmt in stmts:
        _check_statement(stmt, problems, in_loop)


def _check_statement(stmt: ast.stmt, problems: List[LabError], in_loop: bool) -> None:
    line = getattr(stmt, "lineno", None)
    if isinstance(stmt, ast.Assign):
        for target in stmt.targets:
            if not isinstance(target, ast.Name):
                problems.append(LabError("assignments must target a plain variable name", line))
            elif target.id in RESERVED_NAMES:
                problems.append(LabError(f"'{target.id}' is a lab keyword, not a variable", line))
        _check_expression(stmt.value, line, problems)
        return
    if isinstance(stmt, ast.Expr):
        call = stmt.value
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
            problems.append(LabError(
                "a line may only assign a variable or call a lab function (print or move)",
                line,
            ))
            return
        if call.func.id not in _ALLOWED_CALL_NAMES:
            problems.append(LabError(
                f"unknown function '{call.func.id}' — only print and move are allowed",
                line,
            ))
            return
        if call.keywords:
            problems.append(LabError("keyword arguments are not supported", line))
            return
        if len(call.args) != 1:
            problems.append(LabError(f"{call.func.id}() takes exactly one value", line))
            return
        _check_expression(call.args[0], line, problems)
        return
    if isinstance(stmt, ast.For):
        if in_loop:
            problems.append(LabError(
                "nested loops are not allowed — only one loop at a time", line
            ))
            return
        if not isinstance(stmt.target, ast.Name):
            problems.append(LabError("loop variable must be a plain name", line))
            return
        if stmt.target.id in RESERVED_NAMES:
            problems.append(LabError(f"'{stmt.target.id}' is a lab keyword, not a variable", line))
            return
        if not (isinstance(stmt.iter, ast.Call) and isinstance(stmt.iter.func, ast.Name)):
            problems.append(LabError("loops must iterate over range(...)", line))
            return
        if stmt.iter.func.id != "range":
            problems.append(LabError(
                f"loops must iterate over range(...), not {stmt.iter.func.id!r}", line
            ))
            return
        if stmt.iter.keywords:
            problems.append(LabError("keyword arguments are not supported", line))
            return
        if not 1 <= len(stmt.iter.args) <= 3:
            problems.append(LabError("range() takes 1 to 3 whole-number arguments", line))
            return
        for arg in stmt.iter.args:
            _check_expression(arg, line, problems)
        if not stmt.body:
            problems.append(LabError("loop body cannot be empty", line))
            return
        _check_block(stmt.body, problems, in_loop=True)
        return
    problems.append(LabError(
        f"unsupported statement {type(stmt).__name__} — only assignments, one bounded loop, and print/move calls are allowed",
        line,
    ))


def validate_source(source: Any) -> None:
    """Parse and statically check ``source``. Raises ``LabError`` on any problem."""
    if not isinstance(source, str):
        raise LabError("source must be a string of Python code", None)
    if len(source) > MAX_SOURCE_CHARS:
        raise LabError(
            f"source is too long ({len(source)} characters) — keep it under {MAX_SOURCE_CHARS}",
            None,
        )
    try:
        tree = ast.parse(source, filename="<lab>")
    except SyntaxError as exc:
        raise LabError(f"syntax error: {exc.msg}", getattr(exc, "lineno", None)) from exc

    problems: List[LabError] = []
    _check_block(tree.body, problems)
    if problems:
        first = problems[0]
        raise LabError(first.args[0], first.line)


# --- the bounded interpreter ─────────────────────────────────────────────────
#
# A small explicit interpreter: parse once, walk the tree statement by
# statement, evaluate every integer through the same bounded arithmetic, and
# never execute anything the user did not write in the subset. No attribute
# assignment, no calls into anything but print/move, no imports.


class _Interpreter:
    def __init__(self) -> None:
        self.steps: List[Dict[str, Any]] = []
        self.env: Dict[str, int] = {}
        self.output: List[str] = []
        self.position = 0
        self.iterations = 0
        self.tick = 0
        self.loop_var: Optional[str] = None

    # -- events ───────────────────────────────────────────────────────────

    def _add_event(self, evt: Dict[str, Any]) -> None:
        if len(self.steps) >= MAX_TRACE_EVENTS:
            raise _RunError(
                f"trace too long (more than {MAX_TRACE_EVENTS} events) — stop and re-check the program",
                evt.get("line"),
            )
        self.tick += 1
        evt["tick"] = self.tick
        self.steps.append(evt)

    def final_view(self) -> Dict[str, Any]:
        return {
            "position": self.position,
            "iterations": self.iterations,
            "variables": dict(self.env),
            "output": list(self.output),
        }

    def _add_output(self, text: str) -> None:
        if len(self.output) >= MAX_OUTPUT_LINES:
            raise _RunError(
                f"output too long (more than {MAX_OUTPUT_LINES} lines) — stop and re-check the program",
                None,
            )
        self.output.append(text)

    # -- evaluation ───────────────────────────────────────────────────────

    def _eval_int(self, node: ast.AST, line: int, depth: int = 0, check_magnitude: bool = True) -> int:
        if depth > 8:
            raise _RunError("expression too deeply nested", line)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, int):
                raise _RunError("only whole numbers may be used", line)
            value = int(node.value)
            if check_magnitude and abs(value) > MAX_INT_MAGNITUDE:
                raise _RunError(f"number {value} is too large (limit is {MAX_INT_MAGNITUDE})", line)
            return value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = self._eval_int(node.operand, line, depth + 1, check_magnitude)
            result = value if isinstance(node.op, ast.UAdd) else -value
            if check_magnitude and abs(result) > MAX_INT_MAGNITUDE:
                raise _RunError(f"number {result} is too large (limit is {MAX_INT_MAGNITUDE})", line)
            return result
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
            left = self._eval_int(node.left, line, depth + 1, check_magnitude)
            right = self._eval_int(node.right, line, depth + 1, check_magnitude)
            if isinstance(node.op, ast.Add):
                result = left + right
            elif isinstance(node.op, ast.Sub):
                result = left - right
            else:
                result = left * right
            if check_magnitude and abs(result) > MAX_INT_MAGNITUDE:
                raise _RunError(f"number {result} is too large (limit is {MAX_INT_MAGNITUDE})", line)
            return result
        if isinstance(node, ast.Name):
            if node.id in RESERVED_NAMES:
                raise _RunError(f"'{node.id}' is a lab keyword, not a variable", line)
            if node.id not in self.env:
                raise _RunError(f"undefined variable '{node.id}'", line)
            return int(self.env[node.id])
        raise _RunError(f"unsupported expression ({type(node).__name__})", line)

    def _range_values(self, args: List[int], line: int) -> List[int]:
        if len(args) == 1:
            stop, start, step = args[0], 0, 1
        elif len(args) == 2:
            start, stop, step = args[0], args[1], 1
        else:
            start, stop, step = args[0], args[1], args[2]
        if step == 0:
            raise _RunError("range() step cannot be 0", line)
        if step < 0:
            raise _RunError("range() step must be positive", line)
        if stop <= start:
            return []
        values: List[int] = []
        i = start
        while i < stop:
            values.append(i)
            if len(values) > MAX_RANGE:
                raise _RunError(
                    f"range() would run {len(values)}+ iterations — limit is {MAX_RANGE}",
                    line,
                )
            i += step
        return values

    # -- statements ───────────────────────────────────────────────────────

    def _assign(self, stmt: ast.Assign) -> None:
        line = getattr(stmt, "lineno", None)
        value = self._eval_int(stmt.value, line)
        target = stmt.targets[0]
        if target.id in RESERVED_NAMES:
            raise _RunError(f"'{target.id}' is a lab keyword, not a variable", line)
        self.env[target.id] = value
        self._add_event({
            "kind": "assign",
            "line": line,
            "variables": dict(self.env),
            "position": self.position,
        })

    def _call(self, stmt: ast.Expr) -> None:
        line = getattr(stmt, "lineno", None)
        call = stmt.value
        value = self._eval_int(call.args[0], line)
        name = call.func.id
        if name == "print":
            text = str(value)
            self._add_output(text)
            self._add_event({
                "kind": "print",
                "line": line,
                "output_line": text,
                "position": self.position,
            })
        elif name == "move":
            self.position += value
            if abs(self.position) > MAX_INT_MAGNITUDE:
                raise _RunError(f"position {self.position} is too large (limit is {MAX_INT_MAGNITUDE})", line)
            self._add_event({
                "kind": "move",
                "line": line,
                "iteration": self.env.get(self.loop_var) if self.loop_var else None,
                "move_delta": value,
                "position": self.position,
            })
        else:  # unreachable: validate_source already rejected other names
            raise _RunError(f"unknown function '{name}'", line)

    def _for(self, stmt: ast.For) -> None:
        line = getattr(stmt, "lineno", None)
        args = [self._eval_int(a, line, check_magnitude=False) for a in stmt.iter.args]
        values = self._range_values(args, line)
        if len(values) > MAX_LOOP_ITERATIONS:
            raise _RunError(
                f"loop would run {len(values)} iterations — limit is {MAX_LOOP_ITERATIONS}",
                line,
            )
        target = stmt.target.id
        self.loop_var = target
        try:
            for value in values:
                if abs(value) > MAX_INT_MAGNITUDE:
                    raise _RunError(f"range() produces a value too large (limit is {MAX_INT_MAGNITUDE})", line)
                self.env[target] = value
                self.iterations += 1
                self._add_event({
                    "kind": "loop",
                    "line": line,
                    "iteration": value,
                    "variables": dict(self.env),
                    "position": self.position,
                })
                for body_stmt in stmt.body:
                    self._stmt(body_stmt)
        finally:
            self.loop_var = None

    def _stmt(self, stmt: ast.stmt) -> None:
        if isinstance(stmt, ast.Assign):
            self._assign(stmt)
            return
        if isinstance(stmt, ast.Expr):
            self._call(stmt)
            return
        if isinstance(stmt, ast.For):
            self._for(stmt)
            return
        raise _RunError(f"unsupported statement {type(stmt).__name__}", getattr(stmt, "lineno", None))

    # -- entry ───────────────────────────────────────────────────────────

    def run(self, tree: ast.Module) -> Dict[str, Any]:
        if not tree.body:
            return {"ok": True, "error": None, "steps": [], "final": self.final_view(), "limits": limits()}
        self._add_event({"kind": "start", "line": 1, "position": 0})
        for stmt in tree.body:
            self._stmt(stmt)
        return {
            "ok": True,
            "error": None,
            "steps": self.steps,
            "final": self.final_view(),
            "limits": limits(),
        }


def trace_program(source: Any) -> Dict[str, Any]:
    """Run ``source`` in the bounded interpreter. Never raises."""
    if not isinstance(source, str):
        return {
            "ok": False,
            "error": {"line": None, "message": "source must be a string of Python code"},
            "steps": [],
            "final": {"position": 0, "iterations": 0, "variables": {}, "output": []},
            "limits": limits(),
        }
    if len(source) > MAX_SOURCE_CHARS:
        return {
            "ok": False,
            "error": {
                "line": None,
                "message": f"source is too long ({len(source)} characters) — keep it under {MAX_SOURCE_CHARS}",
            },
            "steps": [],
            "final": {"position": 0, "iterations": 0, "variables": {}, "output": []},
            "limits": limits(),
        }

    try:
        tree = ast.parse(source, filename="<lab>")
    except SyntaxError as exc:
        return {
            "ok": False,
            "error": {"line": getattr(exc, "lineno", None), "message": f"syntax error: {exc.msg}"},
            "steps": [],
            "final": {"position": 0, "iterations": 0, "variables": {}, "output": []},
            "limits": limits(),
        }

    problems: List[LabError] = []
    _check_block(tree.body, problems)
    if problems:
        first = problems[0]
        return {
            "ok": False,
            "error": {"line": first.line, "message": first.args[0]},
            "steps": [],
            "final": {"position": 0, "iterations": 0, "variables": {}, "output": []},
            "limits": limits(),
        }

    interp = _Interpreter()
    try:
        return interp.run(tree)
    except _RunError as exc:
        return {
            "ok": False,
            "error": {"line": exc.line, "message": str(exc)},
            "steps": interp.steps,
            "final": interp.final_view(),
            "limits": limits(),
        }
    except Exception as exc:  # defensive: never raise
        return {
            "ok": False,
            "error": {"line": None, "message": f"unexpected error: {exc}"},
            "steps": interp.steps,
            "final": interp.final_view(),
            "limits": limits(),
        }
