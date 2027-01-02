"""Pure-Python LaTeX math parser and native Word OMML (Office Math Markup Language) builder.

Zero external binary dependencies (no pandoc, no TeX Live/MiKTeX):
- Tokenizer + recursive-descent parser with strict nesting depth and token limits
- Generates ECMA-376 OMML XML (`http://schemas.openxmlformats.org/officeDocument/2006/math`)
  supporting fractions (`<m:f>`), superscripts/subscripts (`<m:sSup>`, `<m:sSub>`,
  `<m:sSubSup>`), radicals (`<m:rad>`), n-ary operators (`<m:nary>`), delimiters
  (`<m:d>`), accents (`<m:acc>`), limits (`<m:limLow>`), matrices (`<m:m>`),
  Greek letters, scientific symbols, and text/font styling (`<m:rPr>`)
- Safe `python-docx` paragraph injection (`append_omml_to_paragraph`) with honest
  plain-text fallback and warning logging on excessive nesting or malformed math
- Accurate `extract_math_segments` splitter for inline (`$...$`, `\\(...\\)`) and
  display (`$$...$$`, `\\[...\\]`) math that respects escaped `\\$` and code blocks
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import logging
import re
from typing import Any
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)

MATH_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"

ET.register_namespace("m", MATH_NS)
ET.register_namespace("w", WORD_NS)

MAX_MATH_DEPTH = 48
MAX_MATH_LENGTH = 20000
MAX_MATH_TOKENS = 8000

# Strip control characters disallowed in XML 1.0 (keep tab \t, LF \n, CR \r)
_INVALID_XML_10_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


class OmmlMathError(ValueError):
    """Base error raised when LaTeX math cannot be converted safely to OMML."""


class OmmlDepthError(OmmlMathError):
    """Raised when formula nesting exceeds ``max_depth``."""


class OmmlSyntaxError(OmmlMathError):
    """Raised when LaTeX math exceeds safety bounds or is syntactically invalid."""


def _strip_invalid_xml_chars(text: str) -> str:
    return _INVALID_XML_10_RE.sub("", str(text or ""))


def _m_tag(local: str) -> str:
    return f"{{{MATH_NS}}}{local}"


def _w_tag(local: str) -> str:
    return f"{{{WORD_NS}}}{local}"


# ---------------------------------------------------------------------------
# Symbol tables
# ---------------------------------------------------------------------------

_SYMBOL_COMMANDS: dict[str, str] = {
    # Lowercase Greek
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "epsilon": "ϵ",
    "varepsilon": "ε",
    "zeta": "ζ",
    "eta": "η",
    "theta": "θ",
    "vartheta": "ϑ",
    "iota": "ι",
    "kappa": "κ",
    "varkappa": "ϰ",
    "lambda": "λ",
    "mu": "μ",
    "nu": "ν",
    "xi": "ξ",
    "omicron": "ο",
    "pi": "π",
    "varpi": "ϖ",
    "rho": "ρ",
    "varrho": "ϱ",
    "sigma": "σ",
    "varsigma": "ς",
    "tau": "τ",
    "upsilon": "υ",
    "phi": "ϕ",
    "varphi": "φ",
    "chi": "χ",
    "psi": "ψ",
    "omega": "ω",
    # Uppercase Greek
    "Gamma": "Γ",
    "Delta": "Δ",
    "Theta": "Θ",
    "Lambda": "Λ",
    "Xi": "Ξ",
    "Pi": "Π",
    "Sigma": "Σ",
    "Upsilon": "Υ",
    "Phi": "Φ",
    "Psi": "Ψ",
    "Omega": "Ω",
    # Arithmetic & binary operators
    "pm": "±",
    "mp": "∓",
    "times": "×",
    "cdot": "·",
    "centerdot": "·",
    "div": "÷",
    "ast": "∗",
    "star": "⋆",
    "circ": "∘",
    "degree": "°",
    "bullet": "•",
    "oplus": "⊕",
    "ominus": "⊖",
    "otimes": "⊗",
    "oslash": "⊘",
    "odot": "⊙",
    "dagger": "†",
    "ddagger": "‡",
    "amalg": "⨿",
    "wedge": "∧",
    "vee": "∨",
    "cap": "∩",
    "cup": "∪",
    "setminus": "∖",
    "wr": "≀",
    # Relations
    "leq": "≤",
    "le": "≤",
    "geq": "≥",
    "ge": "≥",
    "neq": "≠",
    "ne": "≠",
    "approx": "≈",
    "equiv": "≡",
    "sim": "∼",
    "simeq": "≃",
    "cong": "≅",
    "propto": "∝",
    "ll": "≪",
    "gg": "≫",
    "prec": "≺",
    "succ": "≻",
    "preceq": "⪯",
    "succeq": "⪰",
    "parallel": "∥",
    "perp": "⊥",
    "mid": "∣",
    "asymp": "≍",
    "doteq": "≐",
    "in": "∈",
    "notin": "∉",
    "ni": "∋",
    "subset": "⊂",
    "subseteq": "⊆",
    "supset": "⊃",
    "supseteq": "⊇",
    "subsetneq": "⊊",
    "supsetneq": "⊋",
    # Arrows
    "rightarrow": "→",
    "to": "→",
    "leftarrow": "←",
    "gets": "←",
    "leftrightarrow": "↔",
    "Rightarrow": "⇒",
    "Leftarrow": "⇐",
    "Leftrightarrow": "⇔",
    "iff": "⇔",
    "implies": "⇒",
    "mapsto": "↦",
    "uparrow": "↑",
    "downarrow": "↓",
    "updownarrow": "↕",
    "nearrow": "↗",
    "searrow": "↘",
    "rightleftharpoons": "⇌",
    "longleftarrow": "⟵",
    "longrightarrow": "⟶",
    "longleftrightarrow": "⟷",
    # Misc math & physical constants/symbols
    "infty": "∞",
    "partial": "∂",
    "nabla": "∇",
    "forall": "∀",
    "exists": "∃",
    "nexists": "∄",
    "neg": "¬",
    "lnot": "¬",
    "emptyset": "∅",
    "varnothing": "∅",
    "hbar": "ℏ",
    "ell": "ℓ",
    "Re": "ℜ",
    "Im": "ℑ",
    "aleph": "ℵ",
    "wp": "℘",
    "angle": "∠",
    "triangle": "△",
    "square": "□",
    "therefore": "∴",
    "because": "∵",
    "prime": "′",
    "backslash": "\\",
    "ldots": "…",
    "cdots": "⋯",
    "vdots": "⋮",
    "ddots": "⋱",
    "dots": "…",
    "angstrom": "Å",
    "AA": "Å",
    "checkmark": "✓",
}

_NARY_COMMANDS: dict[str, tuple[str, str]] = {
    # command: (unicode_char, default_lim_loc)
    "sum": ("∑", "undOvr"),
    "prod": ("∏", "undOvr"),
    "coprod": ("∐", "undOvr"),
    "int": ("∫", "subSup"),
    "iint": ("∬", "subSup"),
    "iiint": ("∭", "subSup"),
    "oint": ("∮", "subSup"),
    "bigcup": ("⋃", "undOvr"),
    "bigcap": ("⋂", "undOvr"),
    "bigvee": ("⋁", "undOvr"),
    "bigwedge": ("⋀", "undOvr"),
    "bigoplus": ("⨁", "undOvr"),
    "bigotimes": ("⨂", "undOvr"),
}

_FUNCTION_COMMANDS: frozenset[str] = frozenset({
    "sin", "cos", "tan", "cot", "sec", "csc",
    "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "coth",
    "log", "ln", "lg", "exp",
    "det", "dim", "ker", "hom", "deg", "gcd", "lcm",
    "arg", "mod", "Pr",
})

_LIMIT_COMMANDS: frozenset[str] = frozenset({
    "lim", "limsup", "liminf", "max", "min", "sup", "inf", "argmax", "argmin",
})

_ACCENT_COMMANDS: dict[str, str] = {
    "hat": "\u0302",
    "widehat": "\u0302",
    "tilde": "\u0303",
    "widetilde": "\u0303",
    "bar": "\u0304",
    "vec": "\u20d7",
    "dot": "\u0307",
    "ddot": "\u0308",
    "acute": "\u0301",
    "grave": "\u0300",
    "breve": "\u0306",
    "check": "\u030c",
}

_FONT_STYLE_COMMANDS: dict[str, str] = {
    "mathrm": "plain",
    "operatorname": "plain",
    "textrm": "plain",
    "mathbf": "bold",
    "textbf": "bold",
    "boldsymbol": "bold",
    "bm": "bold",
    "mathit": "italic",
    "textit": "italic",
    "emph": "italic",
    "mathcal": "script",
    "mathscr": "script",
    "mathbb": "double-struck",
    "mathfrak": "fraktur",
    "mathsf": "sans-serif",
    "textsf": "sans-serif",
    "mathtt": "monospace",
    "texttt": "monospace",
}

_TEXT_COMMANDS: frozenset[str] = frozenset({"text", "mbox", "hbox"})

_NOOP_COMMANDS: frozenset[str] = frozenset({
    "displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle",
    "nolimits", "limits", "nonumber", "notag", "allowbreak",
    "big", "Big", "bigg", "Bigg",
    "bigl", "Bigl", "biggl", "Biggl",
    "bigr", "Bigr", "biggr", "Biggr",
    "bigm", "Bigm", "biggm", "Biggm",
})

_SPACE_COMMANDS: dict[str, str] = {
    ",": "\u2009",
    ":": "\u2005",
    ";": "\u2004",
    " ": " ",
    "quad": "\u2003",
    "qquad": "\u2003\u2003",
    "enspace": "\u2002",
    "thinspace": "\u2009",
    "medspace": "\u2005",
    "thickspace": "\u2004",
}

_DELIM_MAP: dict[str, str] = {
    "(": "(",
    ")": ")",
    "[": "[",
    "]": "]",
    "{": "{",
    "}": "}",
    "|": "|",
    ".": "",
    "lbrace": "{",
    "rbrace": "}",
    "lvert": "|",
    "rvert": "|",
    "lVert": "‖",
    "rVert": "‖",
    "Vert": "‖",
    "langle": "⟨",
    "rangle": "⟩",
    "lceil": "⌈",
    "rceil": "⌉",
    "lfloor": "⌊",
    "rfloor": "⌋",
    "/": "/",
    "backslash": "\\",
}

_ENV_DELIMS: dict[str, tuple[str, str]] = {
    "pmatrix": ("(", ")"),
    "bmatrix": ("[", "]"),
    "Bmatrix": ("{", "}"),
    "vmatrix": ("|", "|"),
    "Vmatrix": ("‖", "‖"),
    "cases": ("{", ""),
}


# ---------------------------------------------------------------------------
# AST nodes
# ---------------------------------------------------------------------------

class MathNode:
    """Base class for parsed math AST nodes."""


@dataclass(frozen=True)
class SeqNode(MathNode):
    items: tuple[MathNode, ...]


@dataclass(frozen=True)
class RunNode(MathNode):
    text: str
    style: str = "default"


@dataclass(frozen=True)
class FracNode(MathNode):
    num: MathNode
    den: MathNode
    bar: bool = True


@dataclass(frozen=True)
class ScriptNode(MathNode):
    base: MathNode
    sub: MathNode | None = None
    sup: MathNode | None = None


@dataclass(frozen=True)
class RadNode(MathNode):
    radicand: MathNode
    deg: MathNode | None = None


@dataclass(frozen=True)
class NaryNode(MathNode):
    op_char: str
    sub: MathNode | None
    sup: MathNode | None
    body: MathNode
    lim_loc: str = "undOvr"


@dataclass(frozen=True)
class DelimNode(MathNode):
    beg: str
    end: str
    body: MathNode


@dataclass(frozen=True)
class AccentNode(MathNode):
    chr_val: str
    body: MathNode


@dataclass(frozen=True)
class BarNode(MathNode):
    pos: str
    body: MathNode


@dataclass(frozen=True)
class LimNode(MathNode):
    base: MathNode
    lim: MathNode
    upper: bool = False


@dataclass(frozen=True)
class MatrixNode(MathNode):
    rows: tuple[tuple[MathNode, ...], ...]


# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Token:
    kind: str  # CMD, TEXT_RAW, NUM, CHAR, LBRACE, RBRACE, LBRACK, RBRACK, SUB, SUP, AMP, NEWLINE, TILDE, EOF
    val: str


def _read_braced_raw(src: str, open_pos: int, max_depth: int) -> tuple[str, int]:
    """Read raw text inside balanced ``{...}`` with explicit depth guard."""
    n = len(src)
    if open_pos >= n or src[open_pos] != "{":
        return "", open_pos
    depth = 1
    i = open_pos + 1
    while i < n and depth > 0:
        ch = src[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch == "{":
            depth += 1
            if depth > max_depth:
                raise OmmlDepthError(f"LaTeX 公式花括号嵌套超过安全上限 ({max_depth})")
        elif ch == "}":
            depth -= 1
        i += 1
    if depth != 0:
        raise OmmlSyntaxError("LaTeX 公式存在未闭合的花括号 `{`。")
    return src[open_pos + 1 : i - 1], i


def _unescape_text_arg(raw: str) -> str:
    """Convert escaped punctuation inside ``\\text{...}`` into plain text."""
    out: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == "\\" and i + 1 < n:
            nxt = raw[i + 1]
            if nxt in "%_&#${}":
                out.append(nxt)
                i += 2
                continue
            if nxt == " ":
                out.append(" ")
                i += 2
                continue
            if nxt == "\\":
                out.append(" ")
                i += 2
                continue
        if ch in "{}" and (i == 0 or raw[i - 1] != "\\"):
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _tokenize_latex(src: str, *, max_depth: int = MAX_MATH_DEPTH) -> list[_Token]:
    if len(src) > MAX_MATH_LENGTH:
        raise OmmlSyntaxError(f"LaTeX 公式长度超过安全上限 ({MAX_MATH_LENGTH} 字符)")

    tokens: list[_Token] = []
    n = len(src)
    i = 0
    brace_depth = 0

    while i < n:
        if len(tokens) >= MAX_MATH_TOKENS:
            raise OmmlSyntaxError(f"LaTeX 公式 Token 数超过安全上限 ({MAX_MATH_TOKENS})")

        ch = src[i]
        if ch.isspace():
            i += 1
            continue

        if ch == "\\":
            if i + 1 >= n:
                i += 1
                continue
            nxt = src[i + 1]
            if nxt == "\\":
                tokens.append(_Token("NEWLINE", "\\\\"))
                i += 2
                continue
            if nxt in ",:;! ":
                tokens.append(_Token("CMD", nxt))
                i += 2
                continue
            if nxt in "{}%&#$_|":
                if nxt == "|":
                    tokens.append(_Token("CMD", "Vert"))
                else:
                    tokens.append(_Token("CHAR", nxt))
                i += 2
                continue
            if nxt.isalpha():
                j = i + 1
                while j < n and src[j].isalpha():
                    j += 1
                cmd = src[i + 1 : j]
                # Optional trailing * (e.g., \operatorname*, \begin{align*})
                if j < n and src[j] == "*" and cmd in {"operatorname", "section", "frac"}:
                    j += 1
                i = j
                if cmd in _TEXT_COMMANDS:
                    k = i
                    while k < n and src[k].isspace():
                        k += 1
                    if k < n and src[k] == "{":
                        raw_inner, end_pos = _read_braced_raw(src, k, max_depth)
                        tokens.append(_Token("TEXT_RAW", _unescape_text_arg(raw_inner)))
                        i = end_pos
                        continue
                tokens.append(_Token("CMD", cmd))
                continue
            # Other escaped char like \* or \-
            tokens.append(_Token("CHAR", nxt))
            i += 2
            continue

        if ch == "{":
            brace_depth += 1
            if brace_depth > max_depth:
                raise OmmlDepthError(f"LaTeX 公式嵌套深度超过安全上限 ({max_depth})")
            tokens.append(_Token("LBRACE", "{"))
            i += 1
        elif ch == "}":
            brace_depth = max(0, brace_depth - 1)
            tokens.append(_Token("RBRACE", "}"))
            i += 1
        elif ch == "[":
            tokens.append(_Token("LBRACK", "["))
            i += 1
        elif ch == "]":
            tokens.append(_Token("RBRACK", "]"))
            i += 1
        elif ch == "^":
            tokens.append(_Token("SUP", "^"))
            i += 1
        elif ch == "_":
            tokens.append(_Token("SUB", "_"))
            i += 1
        elif ch == "&":
            tokens.append(_Token("AMP", "&"))
            i += 1
        elif ch == "~":
            tokens.append(_Token("TILDE", "~"))
            i += 1
        elif ch == "'":
            tokens.append(_Token("CHAR", "′"))
            i += 1
        elif ch.isdigit():
            j = i + 1
            while j < n and src[j].isdigit():
                j += 1
            if j + 1 < n and src[j] == "." and src[j + 1].isdigit():
                j += 1
                while j < n and src[j].isdigit():
                    j += 1
            tokens.append(_Token("NUM", src[i:j]))
            i = j
        else:
            tokens.append(_Token("CHAR", ch))
            i += 1

    tokens.append(_Token("EOF", ""))
    return tokens


# ---------------------------------------------------------------------------
# Recursive Descent Parser
# ---------------------------------------------------------------------------

_BINARY_STOP_CMDS: frozenset[str] = frozenset({
    "leq", "le", "geq", "ge", "neq", "ne", "approx", "equiv", "sim", "simeq",
    "cong", "propto", "ll", "gg", "rightarrow", "to", "leftarrow", "gets",
    "leftrightarrow", "Rightarrow", "Leftarrow", "Leftrightarrow", "iff", "implies",
    "mapsto", "in", "notin", "subset", "subseteq", "supset", "supseteq",
    "pm", "mp", "rightleftharpoons",
})


class _MathParser:
    def __init__(self, tokens: list[_Token], *, max_depth: int = MAX_MATH_DEPTH) -> None:
        self.tokens = tokens
        self.pos = 0
        self.max_depth = max_depth

    def _peek(self, offset: int = 0) -> _Token:
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return self.tokens[-1]

    def _advance(self) -> _Token:
        tok = self._peek()
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def _check_depth(self, depth: int) -> None:
        if depth > self.max_depth:
            raise OmmlDepthError(f"LaTeX 公式递归嵌套深度超过安全上限 ({self.max_depth})")

    def parse(self) -> tuple[list[MathNode], bool]:
        """Parse top-level expression. Returns ``(line_nodes, had_multiline)``."""
        lines = self._parse_lines(depth=0, stop_on_rbrace=False, stop_on_end_env=None)
        if len(lines) <= 1:
            return [lines[0] if lines else SeqNode(())], False
        return lines, True

    def _parse_lines(
        self,
        *,
        depth: int,
        stop_on_rbrace: bool,
        stop_on_end_env: str | None,
    ) -> list[MathNode]:
        self._check_depth(depth)
        rows = self._parse_grid_rows(
            depth=depth,
            stop_on_rbrace=stop_on_rbrace,
            stop_on_end_env=stop_on_end_env,
        )
        out: list[MathNode] = []
        for cells in rows:
            if len(cells) == 1:
                out.append(cells[0])
            else:
                items: list[MathNode] = []
                for idx, cell in enumerate(cells):
                    if idx > 0:
                        items.append(RunNode(" "))
                    items.append(cell)
                out.append(SeqNode(tuple(items)))
        return out or [SeqNode(())]

    def _parse_grid_rows(
        self,
        *,
        depth: int,
        stop_on_rbrace: bool,
        stop_on_end_env: str | None,
    ) -> list[list[MathNode]]:
        """Parse rows separated by ``\\\\`` and cells separated by ``&`` (used inside environments)."""
        self._check_depth(depth)
        rows: list[list[MathNode]] = []
        cur_row: list[MathNode] = []

        while True:
            tok = self._peek()
            if tok.kind == "EOF":
                break
            if stop_on_rbrace and tok.kind == "RBRACE":
                break
            if stop_on_end_env is not None and tok.kind == "CMD" and tok.val == "end":
                if self._peek_env_name() == stop_on_end_env:
                    break

            cell = self._parse_expr(
                depth=depth + 1,
                stop_on_rbrace=stop_on_rbrace,
                stop_on_right=False,
                stop_on_rbrack=False,
                stop_on_amp=stop_on_end_env is not None,
                stop_on_newline=stop_on_end_env is not None,
                stop_on_end_env=stop_on_end_env,
            )
            cur_row.append(cell)

            nxt = self._peek()
            if stop_on_end_env is not None and nxt.kind == "AMP":
                self._advance()
                continue
            if stop_on_end_env is not None and nxt.kind == "NEWLINE":
                self._advance()
                # Optional [spacing] after \\
                if self._peek().kind == "LBRACK":
                    self._consume_bracket_raw(depth + 1)
                rows.append(cur_row)
                cur_row = []
                continue
            break

        if cur_row or not rows:
            rows.append(cur_row)
        return rows

    def _peek_env_name(self) -> str | None:
        if self._peek(1).kind != "LBRACE":
            return None
        parts: list[str] = []
        idx = 2
        while True:
            t = self._peek(idx)
            if t.kind in ("EOF", "RBRACE"):
                break
            parts.append(t.val)
            idx += 1
        return "".join(parts).strip()

    def _consume_env_name(self, depth: int) -> str:
        self._check_depth(depth)
        if self._peek().kind != "LBRACE":
            return ""
        self._advance()
        parts: list[str] = []
        while self._peek().kind not in ("RBRACE", "EOF"):
            parts.append(self._advance().val)
        if self._peek().kind == "RBRACE":
            self._advance()
        return "".join(parts).strip()

    def _consume_bracket_raw(self, depth: int) -> None:
        self._check_depth(depth)
        if self._peek().kind != "LBRACK":
            return
        self._advance()
        while self._peek().kind not in ("RBRACK", "EOF"):
            if self._peek().kind == "LBRACE":
                self._parse_braced_group(depth + 1, style="default")
            else:
                self._advance()
        if self._peek().kind == "RBRACK":
            self._advance()

    def _parse_expr(
        self,
        *,
        depth: int,
        style: str = "default",
        stop_on_rbrace: bool = False,
        stop_on_right: bool = False,
        stop_on_rbrack: bool = False,
        stop_on_amp: bool = False,
        stop_on_newline: bool = False,
        stop_on_end_env: str | None = None,
    ) -> MathNode:
        self._check_depth(depth)
        items: list[MathNode] = []

        while True:
            tok = self._peek()
            if tok.kind == "EOF":
                break
            if stop_on_rbrace and tok.kind == "RBRACE":
                break
            if stop_on_rbrack and tok.kind == "RBRACK":
                break
            if stop_on_right and tok.kind == "CMD" and tok.val == "right":
                break
            if stop_on_amp and tok.kind == "AMP":
                break
            if stop_on_newline and tok.kind == "NEWLINE":
                break
            if stop_on_end_env is not None and tok.kind == "CMD" and tok.val == "end":
                if self._peek_env_name() == stop_on_end_env:
                    break
            if tok.kind == "RBRACE":
                # Stray closing brace at top-level: skip safely
                self._advance()
                continue

            node = self._parse_scripted_atom(
                depth=depth + 1,
                style=style,
                stop_on_rbrace=stop_on_rbrace,
                stop_on_right=stop_on_right,
                stop_on_rbrack=stop_on_rbrack,
                stop_on_amp=stop_on_amp,
                stop_on_newline=stop_on_newline,
                stop_on_end_env=stop_on_end_env,
            )
            if node is not None:
                items.append(node)

        if len(items) == 1:
            return items[0]
        return SeqNode(tuple(items))

    def _parse_braced_group(self, depth: int, *, style: str = "default") -> MathNode:
        self._check_depth(depth)
        if self._peek().kind == "LBRACE":
            self._advance()
            inner = self._parse_expr(
                depth=depth + 1,
                style=style,
                stop_on_rbrace=True,
            )
            if self._peek().kind == "RBRACE":
                self._advance()
            return inner
        return self._parse_atom(depth=depth + 1, style=style) or SeqNode(())

    def _parse_script_arg(self, depth: int, *, style: str = "default") -> MathNode:
        self._check_depth(depth)
        if self._peek().kind == "LBRACE":
            return self._parse_braced_group(depth + 1, style=style)
        node = self._parse_atom(depth=depth + 1, style=style)
        return node if node is not None else SeqNode(())

    def _parse_scripted_atom(
        self,
        *,
        depth: int,
        style: str = "default",
        stop_on_rbrace: bool = False,
        stop_on_right: bool = False,
        stop_on_rbrack: bool = False,
        stop_on_amp: bool = False,
        stop_on_newline: bool = False,
        stop_on_end_env: str | None = None,
    ) -> MathNode | None:
        self._check_depth(depth)
        tok = self._peek()

        # Leading ^ or _ with implicit empty base (e.g. ^\circ)
        if tok.kind in ("SUB", "SUP"):
            base: MathNode = RunNode("", style=style)
        else:
            base = self._parse_atom(depth=depth + 1, style=style)
            if base is None:
                return None

        # N-ary operator (\sum, \int, \prod...) consumes scripts + operand body
        if isinstance(base, NaryNode):
            sub, sup, lim_loc = self._parse_scripts_pair(depth + 1, style=style, default_lim=base.lim_loc)
            body = self._parse_nary_body(
                depth=depth + 1,
                style=style,
                stop_on_rbrace=stop_on_rbrace,
                stop_on_right=stop_on_right,
                stop_on_rbrack=stop_on_rbrack,
                stop_on_amp=stop_on_amp,
                stop_on_newline=stop_on_newline,
                stop_on_end_env=stop_on_end_env,
            )
            return NaryNode(
                op_char=base.op_char,
                sub=sub,
                sup=sup,
                body=body,
                lim_loc=lim_loc,
            )

        sub, sup, _ = self._parse_scripts_pair(depth + 1, style=style, default_lim="subSup")
        if sub is None and sup is None:
            return base

        # Limit operators (\lim_{x -> 0}, \max_i, \min_x) use <m:limLow> when subscripted
        if isinstance(base, _LimitPlaceholderNode):
            base_run = RunNode(base.name, style="plain")
            if sub is not None and sup is None:
                return LimNode(base=base_run, lim=sub, upper=False)
            return ScriptNode(base=base_run, sub=sub, sup=sup)

        return ScriptNode(base=base, sub=sub, sup=sup)

    def _parse_scripts_pair(
        self,
        depth: int,
        *,
        style: str,
        default_lim: str,
    ) -> tuple[MathNode | None, MathNode | None, str]:
        self._check_depth(depth)
        sub: MathNode | None = None
        sup: MathNode | None = None
        lim_loc = default_lim

        while True:
            tok = self._peek()
            if tok.kind == "CMD" and tok.val in {"limits", "nolimits"}:
                lim_loc = "undOvr" if tok.val == "limits" else "subSup"
                self._advance()
                continue
            if tok.kind == "SUB" and sub is None:
                self._advance()
                sub = self._parse_script_arg(depth + 1, style=style)
                continue
            if tok.kind == "SUP" and sup is None:
                self._advance()
                sup = self._parse_script_arg(depth + 1, style=style)
                continue
            break

        return sub, sup, lim_loc

    def _parse_nary_body(
        self,
        *,
        depth: int,
        style: str,
        stop_on_rbrace: bool,
        stop_on_right: bool,
        stop_on_rbrack: bool,
        stop_on_amp: bool,
        stop_on_newline: bool,
        stop_on_end_env: str | None,
    ) -> MathNode:
        self._check_depth(depth)
        items: list[MathNode] = []
        while True:
            tok = self._peek()
            if tok.kind == "EOF":
                break
            if stop_on_rbrace and tok.kind == "RBRACE":
                break
            if stop_on_rbrack and tok.kind == "RBRACK":
                break
            if stop_on_right and tok.kind == "CMD" and tok.val == "right":
                break
            if stop_on_amp and tok.kind == "AMP":
                break
            if stop_on_newline and tok.kind == "NEWLINE":
                break
            if stop_on_end_env is not None and tok.kind == "CMD" and tok.val == "end":
                if self._peek_env_name() == stop_on_end_env:
                    break
            # Stop n-ary operand before top-level additive/relational/punctuation separators
            if tok.kind == "CHAR" and tok.val in {"+", "-", "=", "<", ">", ",", ";", ")", "]"}:
                break
            if tok.kind == "CMD" and tok.val in _BINARY_STOP_CMDS:
                break

            node = self._parse_scripted_atom(
                depth=depth + 1,
                style=style,
                stop_on_rbrace=stop_on_rbrace,
                stop_on_right=stop_on_right,
                stop_on_rbrack=stop_on_rbrack,
                stop_on_amp=stop_on_amp,
                stop_on_newline=stop_on_newline,
                stop_on_end_env=stop_on_end_env,
            )
            if node is None:
                break
            items.append(node)

        if len(items) == 1:
            return items[0]
        return SeqNode(tuple(items))

    def _read_delim_char(self) -> str:
        tok = self._peek()
        if tok.kind == "EOF":
            return ""
        if tok.kind == "CHAR" and tok.val in _DELIM_MAP:
            self._advance()
            return _DELIM_MAP[tok.val]
        if tok.kind == "CMD" and tok.val in _DELIM_MAP:
            self._advance()
            return _DELIM_MAP[tok.val]
        if tok.kind in ("LBRACK", "RBRACK"):
            self._advance()
            return tok.val
        return ""

    def _parse_atom(self, *, depth: int, style: str = "default") -> MathNode | None:
        self._check_depth(depth)
        tok = self._peek()

        if tok.kind == "EOF":
            return None

        if tok.kind == "LBRACE":
            return self._parse_braced_group(depth + 1, style=style)

        if tok.kind == "TEXT_RAW":
            self._advance()
            return RunNode(tok.val, style="normal")

        if tok.kind in ("NUM", "CHAR", "LBRACK", "RBRACK"):
            self._advance()
            return RunNode(tok.val, style=style)

        if tok.kind == "AMP":
            self._advance()
            return RunNode("&", style=style)

        if tok.kind == "TILDE":
            self._advance()
            return RunNode(" ", style=style)

        if tok.kind == "NEWLINE":
            self._advance()
            return RunNode(" ", style=style)

        if tok.kind != "CMD":
            self._advance()
            return None

        cmd = self._advance().val

        if cmd in _NOOP_COMMANDS:
            # Recurse into next atom if present so sizing prefixes like \bigl( stay intact
            return self._parse_atom(depth=depth + 1, style=style)

        if cmd in _SPACE_COMMANDS:
            return RunNode(_SPACE_COMMANDS[cmd], style="default")

        if cmd == "!":
            return RunNode("", style="default")

        if cmd == "label":
            if self._peek().kind == "LBRACE":
                self._parse_braced_group(depth + 1, style=style)
            return RunNode("", style="default")

        if cmd in {"frac", "dfrac", "tfrac", "cfrac"}:
            num = self._parse_script_arg(depth + 1, style=style)
            den = self._parse_script_arg(depth + 1, style=style)
            return FracNode(num=num, den=den, bar=True)

        if cmd in {"binom", "dbinom", "tbinom"}:
            num = self._parse_script_arg(depth + 1, style=style)
            den = self._parse_script_arg(depth + 1, style=style)
            return DelimNode(beg="(", end=")", body=FracNode(num=num, den=den, bar=False))

        if cmd == "sqrt":
            deg: MathNode | None = None
            if self._peek().kind == "LBRACK":
                self._advance()
                deg = self._parse_expr(depth=depth + 1, style=style, stop_on_rbrack=True)
                if self._peek().kind == "RBRACK":
                    self._advance()
            radicand = self._parse_script_arg(depth + 1, style=style)
            return RadNode(radicand=radicand, deg=deg)

        if cmd in _NARY_COMMANDS:
            op_char, default_lim = _NARY_COMMANDS[cmd]
            return NaryNode(op_char=op_char, sub=None, sup=None, body=SeqNode(()), lim_loc=default_lim)

        if cmd == "left":
            beg = self._read_delim_char()
            body = self._parse_expr(depth=depth + 1, style=style, stop_on_right=True)
            end = ""
            if self._peek().kind == "CMD" and self._peek().val == "right":
                self._advance()
                end = self._read_delim_char()
            return DelimNode(beg=beg, end=end, body=body)

        if cmd == "right":
            # Unmatched \right delimiter: consume delimiter char safely as plain run
            end_ch = self._read_delim_char()
            return RunNode(end_ch, style=style)

        if cmd in _ACCENT_COMMANDS:
            body = self._parse_script_arg(depth + 1, style=style)
            return AccentNode(chr_val=_ACCENT_COMMANDS[cmd], body=body)

        if cmd in {"overline", "underline"}:
            body = self._parse_script_arg(depth + 1, style=style)
            return BarNode(pos="top" if cmd == "overline" else "bot", body=body)

        if cmd in {"underset", "overset"}:
            script_arg = self._parse_script_arg(depth + 1, style=style)
            base_arg = self._parse_script_arg(depth + 1, style=style)
            return LimNode(base=base_arg, lim=script_arg, upper=(cmd == "overset"))

        if cmd in _FONT_STYLE_COMMANDS:
            target_style = _FONT_STYLE_COMMANDS[cmd]
            return self._parse_script_arg(depth + 1, style=target_style)

        if cmd in _LIMIT_COMMANDS:
            return _LimitPlaceholderNode(name=cmd)

        if cmd in _FUNCTION_COMMANDS:
            return RunNode(cmd, style="plain")

        if cmd in _SYMBOL_COMMANDS:
            return RunNode(_SYMBOL_COMMANDS[cmd], style=style)

        if cmd == "begin":
            env_name = self._consume_env_name(depth + 1)
            if env_name == "array":
                # Consume column alignment specification {c|c}
                if self._peek().kind == "LBRACE":
                    self._parse_braced_group(depth + 1, style=style)
            rows = self._parse_grid_rows(
                depth=depth + 1,
                stop_on_rbrace=False,
                stop_on_end_env=env_name,
            )
            if self._peek().kind == "CMD" and self._peek().val == "end":
                self._advance()
                self._consume_env_name(depth + 1)
            matrix = MatrixNode(rows=tuple(tuple(r) for r in rows))
            if env_name in _ENV_DELIMS:
                beg, end = _ENV_DELIMS[env_name]
                return DelimNode(beg=beg, end=end, body=matrix)
            return matrix

        # Fallback for unknown LaTeX commands: emit readable command name
        return RunNode(cmd, style="plain")


@dataclass(frozen=True)
class _LimitPlaceholderNode(MathNode):
    name: str


# ---------------------------------------------------------------------------
# AST -> OMML ElementTree builder
# ---------------------------------------------------------------------------

def _append_run_pr(r_el: ET.Element, style: str) -> None:
    if style == "normal":
        rpr = ET.SubElement(r_el, _m_tag("rPr"))
        ET.SubElement(rpr, _m_tag("nor"))
    elif style == "plain":
        rpr = ET.SubElement(r_el, _m_tag("rPr"))
        ET.SubElement(rpr, _m_tag("sty"), {_m_tag("val"): "p"})
    elif style == "bold":
        rpr = ET.SubElement(r_el, _m_tag("rPr"))
        ET.SubElement(rpr, _m_tag("sty"), {_m_tag("val"): "b"})
    elif style == "italic":
        rpr = ET.SubElement(r_el, _m_tag("rPr"))
        ET.SubElement(rpr, _m_tag("sty"), {_m_tag("val"): "i"})
    elif style in {"script", "double-struck", "fraktur", "sans-serif", "monospace"}:
        rpr = ET.SubElement(r_el, _m_tag("rPr"))
        ET.SubElement(rpr, _m_tag("scr"), {_m_tag("val"): style})

    w_rpr = ET.SubElement(r_el, _w_tag("rPr"))
    ET.SubElement(
        w_rpr,
        _w_tag("rFonts"),
        {_w_tag("ascii"): "Cambria Math", _w_tag("hAnsi"): "Cambria Math"},
    )


def _emit_run(parent: ET.Element, text: str, style: str) -> None:
    clean = _strip_invalid_xml_chars(text)
    r_el = ET.SubElement(parent, _m_tag("r"))
    _append_run_pr(r_el, style)
    t_el = ET.SubElement(r_el, _m_tag("t"))
    t_el.set(f"{{{XML_NS}}}space", "preserve")
    t_el.text = clean


def _emit_node_into(parent: ET.Element, node: MathNode, *, depth: int, max_depth: int) -> None:
    if depth > max_depth:
        raise OmmlDepthError(f"OMML XML 树深度超过安全上限 ({max_depth})")

    if isinstance(node, SeqNode):
        # Coalesce adjacent RunNodes of identical style for compact, readable OMML
        pending_text: list[str] = []
        pending_style: str | None = None

        def _flush() -> None:
            nonlocal pending_text, pending_style
            if pending_style is not None:
                joined = "".join(pending_text)
                if joined:
                    _emit_run(parent, joined, pending_style)
                pending_text = []
                pending_style = None

        for child in node.items:
            if isinstance(child, RunNode):
                if not child.text:
                    continue
                if pending_style == child.style:
                    pending_text.append(child.text)
                else:
                    _flush()
                    pending_style = child.style
                    pending_text = [child.text]
            else:
                _flush()
                _emit_node_into(parent, child, depth=depth + 1, max_depth=max_depth)
        _flush()
        return

    if isinstance(node, RunNode):
        _emit_run(parent, node.text, node.style)
        return

    if isinstance(node, _LimitPlaceholderNode):
        _emit_run(parent, node.name, "plain")
        return

    if isinstance(node, FracNode):
        f_el = ET.SubElement(parent, _m_tag("f"))
        fpr = ET.SubElement(f_el, _m_tag("fPr"))
        ET.SubElement(fpr, _m_tag("type"), {_m_tag("val"): "bar" if node.bar else "noBar"})
        num_el = ET.SubElement(f_el, _m_tag("num"))
        _emit_node_into(num_el, node.num, depth=depth + 1, max_depth=max_depth)
        den_el = ET.SubElement(f_el, _m_tag("den"))
        _emit_node_into(den_el, node.den, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, ScriptNode):
        if node.sub is not None and node.sup is not None:
            el = ET.SubElement(parent, _m_tag("sSubSup"))
            ET.SubElement(el, _m_tag("sSubSupPr"))
            e_el = ET.SubElement(el, _m_tag("e"))
            _emit_node_into(e_el, node.base, depth=depth + 1, max_depth=max_depth)
            sub_el = ET.SubElement(el, _m_tag("sub"))
            _emit_node_into(sub_el, node.sub, depth=depth + 1, max_depth=max_depth)
            sup_el = ET.SubElement(el, _m_tag("sup"))
            _emit_node_into(sup_el, node.sup, depth=depth + 1, max_depth=max_depth)
        elif node.sup is not None:
            el = ET.SubElement(parent, _m_tag("sSup"))
            ET.SubElement(el, _m_tag("sSupPr"))
            e_el = ET.SubElement(el, _m_tag("e"))
            _emit_node_into(e_el, node.base, depth=depth + 1, max_depth=max_depth)
            sup_el = ET.SubElement(el, _m_tag("sup"))
            _emit_node_into(sup_el, node.sup, depth=depth + 1, max_depth=max_depth)
        elif node.sub is not None:
            el = ET.SubElement(parent, _m_tag("sSub"))
            ET.SubElement(el, _m_tag("sSubPr"))
            e_el = ET.SubElement(el, _m_tag("e"))
            _emit_node_into(e_el, node.base, depth=depth + 1, max_depth=max_depth)
            sub_el = ET.SubElement(el, _m_tag("sub"))
            _emit_node_into(sub_el, node.sub, depth=depth + 1, max_depth=max_depth)
        else:
            _emit_node_into(parent, node.base, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, RadNode):
        rad_el = ET.SubElement(parent, _m_tag("rad"))
        rad_pr = ET.SubElement(rad_el, _m_tag("radPr"))
        deg_hide = "0" if node.deg is not None else "1"
        ET.SubElement(rad_pr, _m_tag("degHide"), {_m_tag("val"): deg_hide})
        deg_el = ET.SubElement(rad_el, _m_tag("deg"))
        if node.deg is not None:
            _emit_node_into(deg_el, node.deg, depth=depth + 1, max_depth=max_depth)
        e_el = ET.SubElement(rad_el, _m_tag("e"))
        _emit_node_into(e_el, node.radicand, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, NaryNode):
        nary_el = ET.SubElement(parent, _m_tag("nary"))
        nary_pr = ET.SubElement(nary_el, _m_tag("naryPr"))
        ET.SubElement(nary_pr, _m_tag("chr"), {_m_tag("val"): node.op_char})
        ET.SubElement(nary_pr, _m_tag("limLoc"), {_m_tag("val"): node.lim_loc})
        ET.SubElement(nary_pr, _m_tag("subHide"), {_m_tag("val"): "0" if node.sub is not None else "1"})
        ET.SubElement(nary_pr, _m_tag("supHide"), {_m_tag("val"): "0" if node.sup is not None else "1"})
        sub_el = ET.SubElement(nary_el, _m_tag("sub"))
        if node.sub is not None:
            _emit_node_into(sub_el, node.sub, depth=depth + 1, max_depth=max_depth)
        sup_el = ET.SubElement(nary_el, _m_tag("sup"))
        if node.sup is not None:
            _emit_node_into(sup_el, node.sup, depth=depth + 1, max_depth=max_depth)
        e_el = ET.SubElement(nary_el, _m_tag("e"))
        _emit_node_into(e_el, node.body, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, DelimNode):
        d_el = ET.SubElement(parent, _m_tag("d"))
        d_pr = ET.SubElement(d_el, _m_tag("dPr"))
        ET.SubElement(d_pr, _m_tag("begChr"), {_m_tag("val"): node.beg})
        ET.SubElement(d_pr, _m_tag("endChr"), {_m_tag("val"): node.end})
        e_el = ET.SubElement(d_el, _m_tag("e"))
        _emit_node_into(e_el, node.body, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, AccentNode):
        acc_el = ET.SubElement(parent, _m_tag("acc"))
        acc_pr = ET.SubElement(acc_el, _m_tag("accPr"))
        ET.SubElement(acc_pr, _m_tag("chr"), {_m_tag("val"): node.chr_val})
        e_el = ET.SubElement(acc_el, _m_tag("e"))
        _emit_node_into(e_el, node.body, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, BarNode):
        bar_el = ET.SubElement(parent, _m_tag("bar"))
        bar_pr = ET.SubElement(bar_el, _m_tag("barPr"))
        ET.SubElement(bar_pr, _m_tag("pos"), {_m_tag("val"): node.pos})
        e_el = ET.SubElement(bar_el, _m_tag("e"))
        _emit_node_into(e_el, node.body, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, LimNode):
        tag_name = "limUpp" if node.upper else "limLow"
        lim_el = ET.SubElement(parent, _m_tag(tag_name))
        e_el = ET.SubElement(lim_el, _m_tag("e"))
        _emit_node_into(e_el, node.base, depth=depth + 1, max_depth=max_depth)
        l_el = ET.SubElement(lim_el, _m_tag("lim"))
        _emit_node_into(l_el, node.lim, depth=depth + 1, max_depth=max_depth)
        return

    if isinstance(node, MatrixNode):
        m_el = ET.SubElement(parent, _m_tag("m"))
        ET.SubElement(m_el, _m_tag("mPr"))
        for row in node.rows:
            mr_el = ET.SubElement(m_el, _m_tag("mr"))
            for cell in row:
                e_el = ET.SubElement(mr_el, _m_tag("e"))
                _emit_node_into(e_el, cell, depth=depth + 1, max_depth=max_depth)


def _strip_outer_math_wrappers(latex: str) -> str:
    s = _strip_invalid_xml_chars(latex).strip()
    if not s:
        return ""
    if s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
        s = s[2:-2].strip()
    elif s.startswith("$") and s.endswith("$") and len(s) >= 2:
        s = s[1:-1].strip()
    elif s.startswith(r"\[") and s.endswith(r"\]") and len(s) >= 4:
        s = s[2:-2].strip()
    elif s.startswith(r"\(") and s.endswith(r"\)") and len(s) >= 4:
        s = s[2:-2].strip()
    m_env = re.match(
        r"^\\begin\{(equation|align|gather|multline)\*?\}([\s\S]*)\\end\{\1\*?\}$",
        s,
    )
    if m_env:
        s = m_env.group(2).strip()
    return s


def latex_to_readable_text(latex: str) -> str:
    """Produce a safe, readable Unicode plain-text representation as fallback."""
    s = _strip_outer_math_wrappers(latex)
    if not s:
        return ""
    if len(s) > MAX_MATH_LENGTH:
        s = s[:MAX_MATH_LENGTH] + "..."
    for cmd, sym in _SYMBOL_COMMANDS.items():
        s = re.sub(rf"\\{re.escape(cmd)}(?![A-Za-z])", lambda _m, rep=sym: rep, s)
    for cmd, (sym, _) in _NARY_COMMANDS.items():
        s = re.sub(rf"\\{re.escape(cmd)}(?![A-Za-z])", lambda _m, rep=sym: rep, s)
    for _ in range(10):
        new_s = re.sub(r"\\(?:d|t|c)?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}", r"(\1)/(\2)", s)
        new_s = re.sub(r"\\sqrt(?:\[([^\[\]]*)\])?\s*\{([^{}]*)\}", r"√(\2)", new_s)
        if new_s == s:
            break
        s = new_s
    for _ in range(6):
        new_s = re.sub(
            r"\\(?:text|mathrm|textrm|mathbf|textbf|mathit|textit|emph|operatorname)\s*\{([^{}]*)\}",
            r"\1",
            s,
        )
        if new_s == s:
            break
        s = new_s
    s = re.sub(r"\\(?:left|right|displaystyle|limits|nolimits)\b", "", s)
    s = s.replace("{", "").replace("}", "")
    return " ".join(s.split())


def latex_to_omml_xml(
    latex: str,
    display: bool = False,
    *,
    max_depth: int = MAX_MATH_DEPTH,
) -> str:
    """Convert a LaTeX math expression into a standalone well-formed OMML XML string.

    - ``display=False`` returns ``<m:oMath xmlns:m=... xmlns:w=...>...</m:oMath>``
    - ``display=True`` returns ``<m:oMathPara xmlns:m=... xmlns:w=...><m:oMath>...</m:oMath></m:oMathPara>``
    - Raises ``OmmlDepthError`` if nesting depth exceeds ``max_depth`` and
      ``OmmlSyntaxError`` if input exceeds length/token limits or cannot be parsed.
    """
    inner = _strip_outer_math_wrappers(latex)
    if not inner:
        return ""

    tokens = _tokenize_latex(inner, max_depth=max_depth)
    parser = _MathParser(tokens, max_depth=max_depth)
    line_nodes, _ = parser.parse()

    if display:
        root = ET.Element(_m_tag("oMathPara"))
        para_pr = ET.SubElement(root, _m_tag("oMathParaPr"))
        ET.SubElement(para_pr, _m_tag("jc"), {_m_tag("val"): "center"})
        for line_node in line_nodes:
            omath = ET.SubElement(root, _m_tag("oMath"))
            _emit_node_into(omath, line_node, depth=0, max_depth=max_depth)
            if len(omath) == 0:
                _emit_run(omath, "", "default")
    else:
        combined = line_nodes[0] if len(line_nodes) == 1 else SeqNode(tuple(line_nodes))
        root = ET.Element(_m_tag("oMath"))
        _emit_node_into(root, combined, depth=0, max_depth=max_depth)
        if len(root) == 0:
            _emit_run(root, "", "default")

    xml_str = ET.tostring(root, encoding="unicode")
    # Guarantee xmlns:w is present even on structurally empty root edge cases
    if "xmlns:w=" not in xml_str and "xmlns:m=" in xml_str:
        xml_str = xml_str.replace(
            f'xmlns:m="{MATH_NS}"',
            f'xmlns:m="{MATH_NS}" xmlns:w="{WORD_NS}"',
            1,
        )
    return xml_str


def append_omml_to_paragraph(
    paragraph: Any,
    latex: str,
    display: bool = False,
    *,
    max_depth: int = MAX_MATH_DEPTH,
) -> bool:
    """Safely inject native OMML into a ``python-docx`` paragraph.

    Returns ``True`` when native OMML was injected. On nesting overflow, syntax
    failure, or XML parsing error, logs a warning, appends readable plain text
    as a fallback run, and returns ``False`` without raising.
    """
    raw = str(latex or "")
    if not raw.strip():
        return False
    try:
        omml_xml = latex_to_omml_xml(raw, display=display, max_depth=max_depth)
        if not omml_xml:
            return False
        from docx.oxml import parse_xml

        omml_el = parse_xml(omml_xml)
        paragraph._p.append(omml_el)
        return True
    except (OmmlMathError, ValueError, TypeError, ET.ParseError) as exc:
        logger.warning("OMML 公式转换失败，已降级为纯文本：%s", exc)
    except Exception as exc:
        logger.warning("OMML 注入段落失败，已降级为纯文本 (%s): %s", type(exc).__name__, exc)

    fallback = latex_to_readable_text(raw)
    if fallback:
        run = paragraph.add_run(fallback)
        run.italic = True
    return False


# ---------------------------------------------------------------------------
# Mixed prose + math segment splitter
# ---------------------------------------------------------------------------

def _is_escaped(text: str, pos: int) -> bool:
    backslashes = 0
    i = pos - 1
    while i >= 0 and text[i] == "\\":
        backslashes += 1
        i -= 1
    return (backslashes % 2) == 1


def _find_code_spans(text: str) -> list[tuple[int, int]]:
    """Locate markdown fenced/inline code and LaTeX verbatim/verb spans in linear/near-linear time."""
    spans: list[tuple[int, int]] = []
    n = len(text)
    i = 0

    # LaTeX verbatim environments (avoid regex [\s\S]*? backtracking on unclosed environments)
    verb_open_re = re.compile(r"\\begin\{((?:verbatim|lstlisting|minted|Verbatim)\*?)\}")
    unclosed_envs: set[str] = set()
    cursor = 0
    while cursor < n:
        m = verb_open_re.search(text, cursor)
        if not m:
            break
        if _is_escaped(text, m.start()):
            cursor = m.start() + 1
            continue
        env_tag = m.group(1)
        if env_tag in unclosed_envs:
            cursor = m.end()
            continue
        close_marker = f"\\end{{{env_tag}}}"
        close_idx = text.find(close_marker, m.end())
        if close_idx == -1:
            unclosed_envs.add(env_tag)
            cursor = m.end()
            continue
        end_pos = close_idx + len(close_marker)
        spans.append((m.start(), end_pos))
        cursor = end_pos

    # LaTeX \verb|...| (track unclosed delimiters to avoid repeated full scans)
    verb_inline_re = re.compile(r"\\verb\*?(.)")
    unclosed_verb_delims: set[str] = set()
    cursor = 0
    while cursor < n:
        m = verb_inline_re.search(text, cursor)
        if not m:
            break
        if _is_escaped(text, m.start()):
            cursor = m.start() + 1
            continue
        delim = m.group(1)
        if delim in unclosed_verb_delims:
            cursor = m.end()
            continue
        end = text.find(delim, m.end())
        if end == -1:
            unclosed_verb_delims.add(delim)
            cursor = m.end()
            continue
        spans.append((m.start(), end + 1))
        cursor = end + 1

    # Lazy index of exact-length backtick runs so unmatched inline code stays O(n log n)
    tick_runs_by_len: dict[int, list[int]] | None = None

    def _get_tick_runs() -> dict[int, list[int]]:
        nonlocal tick_runs_by_len
        if tick_runs_by_len is not None:
            return tick_runs_by_len
        runs: dict[int, list[int]] = {}
        p = 0
        while p < n:
            if text[p] == "`":
                q = p
                while q < n and text[q] == "`":
                    q += 1
                runs.setdefault(q - p, []).append(p)
                p = q
            else:
                p += 1
        tick_runs_by_len = runs
        return runs

    # Markdown fenced blocks & inline backticks
    while i < n:
        ch = text[i]
        is_line_start = i == 0 or text[i - 1] == "\n"
        if is_line_start and (text.startswith("```", i) or text.startswith("~~~", i)):
            fence_char = text[i]
            j = i
            while j < n and text[j] == fence_char:
                j += 1
            fence_len = j - i
            line_end = text.find("\n", j)
            search_pos = (line_end + 1) if line_end != -1 else n
            close_pat = re.compile(rf"(?m)^[ \t]*{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
            close_m = close_pat.search(text, search_pos)
            end_pos = close_m.end() if close_m else n
            spans.append((i, end_pos))
            i = end_pos
            continue

        if ch == "`" and not _is_escaped(text, i):
            j = i
            while j < n and text[j] == "`":
                j += 1
            tick_len = j - i
            starts = _get_tick_runs().get(tick_len)
            if starts:
                pos_idx = bisect_right(starts, j - 1)
                if pos_idx < len(starts):
                    found_close = starts[pos_idx] + tick_len
                    spans.append((i, found_close))
                    i = found_close
                    continue
            i = j
            continue
        i += 1

    if not spans:
        return []
    spans.sort()
    merged: list[tuple[int, int]] = [spans[0]]
    for s, e in spans[1:]:
        if s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def _pos_in_spans(
    pos: int,
    spans: list[tuple[int, int]],
    span_starts: list[int] | None = None,
) -> tuple[bool, int]:
    if not spans:
        return False, pos
    starts = span_starts if span_starts is not None else [s for s, _ in spans]
    idx = bisect_right(starts, pos) - 1
    if idx >= 0:
        s, e = spans[idx]
        if s <= pos < e:
            return True, e
    return False, pos


def extract_math_segments(text: str) -> list[dict[str, Any]]:
    """Split text into ``text``, ``inline_math`` (``$...$``, ``\\(...\\)``), and
    ``display_math`` (``$$...$$``, ``\\[...\\]``) segments.

    Preserves escaped ``\\$``, currency expressions like ``$5 and $10``, and code
    spans (Markdown backticks/fences and LaTeX ``verbatim``/``\\verb``).
    """
    src = str(text or "")
    if not src:
        return []

    code_spans = _find_code_spans(src)
    code_span_starts = [s for s, _ in code_spans]
    n_spans = len(code_spans)
    span_idx = 0
    raw_segments: list[dict[str, Any]] = []
    n = len(src)
    i = 0
    text_start = 0

    # Monotonic dead-zone boundaries eliminate quadratic rescans on unclosed delimiters
    dead_bracket_until = -1
    dead_paren_until = -1
    dead_ddollar_until = -1
    dead_dollar_until = -1
    next_para_pos = -2  # -2 = uninitialized, -1 = none remaining

    def _flush_text(end_pos: int) -> None:
        if end_pos > text_start:
            chunk = src[text_start:end_pos]
            if raw_segments and raw_segments[-1]["kind"] == "text":
                raw_segments[-1]["content"] += chunk
                raw_segments[-1]["raw"] += chunk
                raw_segments[-1]["end"] = end_pos
            else:
                raw_segments.append(
                    {
                        "kind": "text",
                        "content": chunk,
                        "raw": chunk,
                        "display": False,
                        "start": text_start,
                        "end": end_pos,
                    }
                )

    while i < n:
        while span_idx < n_spans and code_spans[span_idx][1] <= i:
            span_idx += 1
        if span_idx < n_spans and code_spans[span_idx][0] <= i < code_spans[span_idx][1]:
            i = code_spans[span_idx][1]
            continue

        # 1. \[ ... \] display math
        if i >= dead_bracket_until and src.startswith(r"\[", i) and not _is_escaped(src, i):
            k = i + 2
            close_pos = -1
            while k < n:
                idx = src.find(r"\]", k)
                if idx == -1:
                    dead_bracket_until = n
                    break
                if _pos_in_spans(idx, code_spans, code_span_starts)[0]:
                    dead_bracket_until = idx
                    break
                if not _is_escaped(src, idx):
                    close_pos = idx
                    break
                k = idx + 2
            if close_pos != -1:
                _flush_text(i)
                end_pos = close_pos + 2
                raw_segments.append(
                    {
                        "kind": "display_math",
                        "content": src[i + 2 : close_pos].strip(),
                        "raw": src[i:end_pos],
                        "display": True,
                        "start": i,
                        "end": end_pos,
                    }
                )
                i = end_pos
                text_start = end_pos
                continue

        # 2. \( ... \) inline math
        if i >= dead_paren_until and src.startswith(r"\(", i) and not _is_escaped(src, i):
            k = i + 2
            close_pos = -1
            while k < n:
                idx = src.find(r"\)", k)
                if idx == -1:
                    dead_paren_until = n
                    break
                if _pos_in_spans(idx, code_spans, code_span_starts)[0]:
                    dead_paren_until = idx
                    break
                if not _is_escaped(src, idx):
                    close_pos = idx
                    break
                k = idx + 2
            if close_pos != -1:
                _flush_text(i)
                end_pos = close_pos + 2
                raw_segments.append(
                    {
                        "kind": "inline_math",
                        "content": src[i + 2 : close_pos].strip(),
                        "raw": src[i:end_pos],
                        "display": False,
                        "start": i,
                        "end": end_pos,
                    }
                )
                i = end_pos
                text_start = end_pos
                continue

        # 3. $$ ... $$ display math
        if i >= dead_ddollar_until and src.startswith("$$", i) and not _is_escaped(src, i):
            k = i + 2
            close_pos = -1
            while k < n:
                idx = src.find("$$", k)
                if idx == -1:
                    dead_ddollar_until = n
                    break
                if _pos_in_spans(idx, code_spans, code_span_starts)[0]:
                    dead_ddollar_until = idx
                    break
                if not _is_escaped(src, idx):
                    close_pos = idx
                    break
                k = idx + 2
            if close_pos != -1:
                _flush_text(i)
                end_pos = close_pos + 2
                raw_segments.append(
                    {
                        "kind": "display_math",
                        "content": src[i + 2 : close_pos].strip(),
                        "raw": src[i:end_pos],
                        "display": True,
                        "start": i,
                        "end": end_pos,
                    }
                )
                i = end_pos
                text_start = end_pos
                continue

        # 4. $ ... $ inline math
        if i >= dead_dollar_until and src[i] == "$" and not _is_escaped(src, i):
            after_open = src[i + 1] if i + 1 < n else ""
            if next_para_pos == -2 or (next_para_pos != -1 and next_para_pos < i + 1):
                next_para_pos = src.find("\n\n", i + 1)
            next_code_start = code_spans[span_idx][0] if span_idx < n_spans else n
            limit = min(n, next_para_pos if next_para_pos != -1 else n, next_code_start)
            k = i + 1
            close_pos = -1
            while k < limit:
                idx = src.find("$", k, limit)
                if idx == -1:
                    dead_dollar_until = limit
                    break
                if _is_escaped(src, idx):
                    k = idx + 1
                    continue
                if idx + 1 < n and src[idx + 1] == "$":
                    # Do not pair single $ with $$
                    k = idx + 2
                    continue
                inner = src[i + 1 : idx]
                # Guard against currency ranges like "$5 and $10" or "$5-$10"
                next_after_close = src[idx + 1] if idx + 1 < n else ""
                starts_currency = after_open.isdigit() and inner.endswith((" ", "\t"))
                ends_currency_digit = next_after_close.isdigit()
                plain_spaced = (
                    inner.startswith((" ", "\t"))
                    and inner.endswith((" ", "\t"))
                    and not re.search(r"[\\^_=+\-*/<>]", inner)
                )
                if not inner.strip() or ends_currency_digit or starts_currency or plain_spaced:
                    close_pos = -1
                    break
                close_pos = idx
                break
            else:
                if k >= limit and close_pos == -1:
                    dead_dollar_until = limit
            if close_pos != -1:
                _flush_text(i)
                end_pos = close_pos + 1
                raw_segments.append(
                    {
                        "kind": "inline_math",
                        "content": src[i + 1 : close_pos].strip(),
                        "raw": src[i:end_pos],
                        "display": False,
                        "start": i,
                        "end": end_pos,
                    }
                )
                i = end_pos
                text_start = end_pos
                continue

        i += 1

    _flush_text(n)
    return raw_segments


def append_mixed_text_and_math(
    paragraph: Any,
    text: str,
    *,
    max_depth: int = MAX_MATH_DEPTH,
) -> dict[str, int]:
    """Render mixed prose and inline/display LaTeX math into a ``python-docx`` paragraph."""
    counts = {"text_segments": 0, "omml_ok": 0, "omml_fallback": 0}
    for seg in extract_math_segments(text):
        if seg["kind"] == "text":
            clean_txt = _strip_invalid_xml_chars(seg["content"])
            if clean_txt:
                paragraph.add_run(clean_txt)
                counts["text_segments"] += 1
        else:
            ok = append_omml_to_paragraph(
                paragraph,
                seg["content"],
                display=bool(seg["display"]),
                max_depth=max_depth,
            )
            if ok:
                counts["omml_ok"] += 1
            else:
                counts["omml_fallback"] += 1
    return counts
