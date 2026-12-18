"""Read explicit UTF-8 text files without running TeX or following embedded paths."""
from __future__ import annotations

from bisect import bisect_right
import os
from pathlib import Path
import re


def blank(match):
    return re.sub(r"[^\n]", " ", match.group())


HIDDEN = re.compile(
    r"\\begin\{(verbatim\*?|lstlisting|minted|comment)\}.*?\\end\{\1\}"
    r"|\\verb\*?([^\w\s])[^\n]*?\2|\\[%\\]|%[^\n]*", re.S)
CITE = re.compile(
    r"\\(?P<cmd>nocite|bstctlcite|cite[tp]|cite(?:alt|alp|num|yearpar|author|year|title|url|date)|"
    r"(?:auto|text|paren|foot|smart|super|full)?cite)\*?(?![a-zA-Z])"
    r"\s*(?:\[[^\]]*\]\s*){0,2}\{(?P<keys>[^{}]*)\}", re.I)
SPECIAL = re.compile(r"\\([a-zA-Z]*cite[a-zA-Z]*|include|input|subfile|import|"
                     r"verbatiminput|lstinputlisting|bibliography|addbibresource)\b", re.I)
BOUNDARY = re.compile(r"\n[ \t]*\n(?:[ \t]*\n)*|\\par\b|\\(?:sub)*section\*?\s*\{")
STOP = re.compile(r"[。！？!?]|(?<!\.)\.(?=\s|$)")


def read(path):
    content = Path(path).read_text(encoding="utf-8-sig")
    if not content.strip() or "\x00" in content:
        raise ValueError(f"Empty or binary input: {path}")
    return content


def visible(value):
    # An escaped percent is data. Keep its length and conceal literal double slashes.
    def mask(m):
        return m.group() if m.group() == r"\%" else blank(m)
    value = HIDDEN.sub(mask, value)
    body = re.search(r"\\begin\s*\{document\}", value)
    if body:
        value = re.sub(r"[^\n]", " ", value[:body.end()]) + value[body.end():]
    end = re.search(r"\\end\s*\{document\}|\\begin\s*\{thebibliography\}", value)
    return value[:end.start()] if end else value


def scan(path, supplied=()):
    """Return visible text, one row per citation key, and explicit coverage gaps."""
    raw = read(path)
    text = visible(raw)
    if not text.strip():
        raise ValueError(f"No manuscript text: {path}")
    lines = [m.start() for m in re.finditer("\n", text)]
    paras = [m.start() for m in BOUNDARY.finditer(text)]
    without = CITE.sub(blank, text)
    stops = [m.start() for m in STOP.finditer(without)]
    matched, rows, gaps = set(), [], []
    for m in CITE.finditer(text):
        i = m.start()
        matched.add(i)
        para = bisect_right(paras, i)
        sentence = bisect_right(stops, i)
        if para:
            sentence -= bisect_right(stops, paras[para - 1])
        for key in m["keys"].split(","):
            key = key.strip()
            line = bisect_right(lines, i) + 1
            nocite = m["cmd"].lower() in ("nocite", "bstctlcite")
            if not key or re.search(r"[\s\\#]", key) or (key == "*" and not nocite):
                gaps.append(dict(file=str(path), line=line, reason="unresolved_key"))
                continue
            rows.append(dict(key=key, file=str(path), line=line, paragraph=para + 1,
                             sentence=sentence + 1, nocite=nocite))
    for m in SPECIAL.finditer(text):
        if m.start() in matched or m[1].lower() in ("bibliography", "addbibresource"):
            continue
        if supplied and m[1] in ("input", "include", "subfile"):
            inc = re.match(r"\s*\{([^{}\\]+)\}", text[m.end():])
            name = inc[1].strip() if inc else ""
            # Only compare names. Resolving an embedded path could contact a network share.
            if (not name.startswith("/") and ":" not in name
                    and name.rpartition("/")[-1] not in ("", ".", "..")):
                target = Path(path).absolute().parent / name
                target = target if target.suffix else target.with_suffix(".tex")
                if Path(os.path.normpath(target)) in supplied:
                    continue
        gaps.append(dict(file=str(path), line=bisect_right(lines, m.start()) + 1,
                         reason="unchecked_command", command=m.group()))
    if re.search(r"\\begin\{(?:verbatim\*?|comment|minted|lstlisting)\}", text):
        gaps.append(dict(file=str(path), reason="unterminated_environment"))
    return without, rows, gaps
