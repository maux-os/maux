"""sweep_rules.py -- helper for scripts/sweep_par.sh's make-database parsers.

sweep_par.sh reads `make -pn` and keys on the RECIPE text of a prerequisite
file (does its recipe run a check_X.py that a requested gate also runs?).
`make -pn` prints a recipe under the target that owns it. A file built by a
GROUPED PATTERN rule (SWEEP-FAST F1: the portable grouped target on make
3.81, e.g. `build/ascore-warm-as% build/ascore-warm-bank1%`) has only a
recipe-less explicit line, and its recipe sits under the pattern. This
module copies that recipe onto the explicit entry, so those files are
laned exactly as when they were explicit two-target rules.

Only MULTI-target pattern rules are used: a single-target generic pattern
(`%.bin: %.s`) matches every file and would change the lane analysis for
files nobody ever laned.
"""
import fnmatch
import re

# `a% b%: deps` -- a rule line (not a variable assignment) with a `%`
# in its target part
PAT_RE = re.compile(r'^([^\s:=#\t][^:=]*%[^:=]*):(?!=)')


def grouped_pattern_recipes(lines):
    """[(target patterns, recipe lines)] for every multi-target pattern rule."""
    out = []
    cur = None
    for line in lines:
        if line.startswith('\t') and cur is not None:
            cur[1].append(line)
            continue
        if line.startswith('#'):
            continue
        m = PAT_RE.match(line)
        if m and len(m.group(1).split()) > 1:
            cur = (m.group(1).split(), [])
            out.append(cur)
        else:
            cur = None
    return out


def fill(rules, lines):
    """For every explicit entry in `rules` ({target: [prereqs, recipe]})
    with no recipe, take the recipe of the grouped pattern rule that
    builds it (if any). Returns the number of entries filled."""
    pats = grouped_pattern_recipes(lines)
    n = 0
    for tgt, ent in rules.items():
        if ent[1]:
            continue
        for pats_t, recipe in pats:
            if any(fnmatch.fnmatchcase(tgt, p.replace('%', '*'))
                   for p in pats_t):
                ent[1].extend(recipe)
                n += 1
                break
    return n
