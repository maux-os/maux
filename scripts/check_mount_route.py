#!/usr/bin/env python3
"""check_mount_route.py -- every swept emulator mount goes through
scripts/mcp_drive.py MCPClient.call_tool, and no host code opens a
frozen image for writing (SWEEP-PLAYSPLIT D1, review 1 B2/B3).

The frozen-image tripwire (mcp_drive.guard_mount_request/response) lives
in call_tool. It guards nothing if a script talks to the supervisor some
other way, so this row makes the route an enforced invariant. It is an
AST check over scripts/** (recursive) and site/demos/**, plus a text
check of non-Python files under scripts/. String expressions are
CONSTANT-FOLDED first (a + b, f-strings with constant parts, literal
''.join, names bound to module-level constants), so "tools/" + "call"
is the same string as "tools/call". Docstrings are exempt; comments are
not in the AST at all. Outside scripts/mcp_drive.py:

  R1. The string 'mount_disk' (exactly, or quoted inside a larger
      literal) may appear in code ONLY as the first argument of a
      .call_tool(...) call. A comparison, a set of tool names, a dict
      {"name": "mount_disk"} or an alternate method (send/invoke/rpc)
      passing it is a failure.
  R2. No folded string contains the JSON-RPC method name
      tools/call -- a raw request writer.
  R3. A class that defines call_tool/request/_send/send/invoke/rpc
      without delegating to super().<same method> REPLACES the guard.
      It is allowed only if the class body carries neither string above
      (what SynthClient in check_recorder.py is: screen_image only).
      This is a property of the class, not an allowlist of its name.
  R4. Non-Python files under scripts/ naming both tools/call and
      mount_disk (a shell client) fail.
  R5. HOST writers: an a2til Volume(...) / mount(...) / open(...) whose
      path folds statically to play.po, full.po or demo-*.po must be
      read-only (readonly=True, or an open mode with no w/a/+).

RESIDUAL, declared (docs/SWEEP-PLAYSPLIT-NOTES.md, TOOLCHAIN.md): a tool
name or a host path BUILT AT RUN TIME (getattr, a table lookup, a path
that arrives through a function argument or an imported module's
constant) is invisible to a static check. The backstops are the runtime
guard in call_tool for emulator mounts, and the sweep's exit sha256 for
host writers -- after the fact, and blind to write-then-restore.

Usage: check_mount_route.py [--root DIR]     scan DIR (default: the tree)
       check_mount_route.py --selftest       plant violations in a temp tree
"""
import ast
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WRAPPER = os.path.join('scripts', 'mcp_drive.py')
SELF = os.path.join('scripts', 'check_mount_route.py')
MOUNT = 'mount' + '_disk'            # split: this file does not match itself
RPC = 'tools' + '/call'
#: R1 exemptions, by FILE AND NODE, each with its reason. They compare
#: against or record the tool NAME and forward every call through
#: call_tool. Only the named nodes are exempt: the elements of a module
#: assignment to the listed name, and string operands of a comparison.
#: `client.send("mount_disk", ...)` added to either file still fails, and
#: R2/R3 apply to them in full. Nothing else is allowlisted.
ALLOW_R1 = {
    os.path.join('scripts', 'pace1_probe.py'): {
        'assign': 'MUTATING', 'compare': True,
        'why': 'MUTATING names the recorded inputs it replays via call_tool; '
               '`name == mount_disk` selects the one whose path it rewrites'},
    os.path.join('scripts', 'kcold_hook', 'sitecustomize.py'): {
        'assign': None, 'compare': True,
        'why': 'wraps MCPClient.call_tool: records the mount path, forwards '
               'via the original call_tool'},
}
REPLACERS = ('call_tool', 'request', '_send', 'send', 'invoke', 'rpc')
FROZEN_PAT = re.compile(r'(?:^|[/\\])(play\.po|full\.po|awk\.po|demo-[A-Za-z0-9_.-]*\.po)$')
UNKNOWN = '\x00'


def py_files(root):
    for top in ('scripts', os.path.join('site', 'demos')):
        base = os.path.join(root, top)
        for dp, dns, fns in os.walk(base):
            dns[:] = [d for d in dns if d != '__pycache__']
            for fn in sorted(fns):
                if fn.endswith('.py'):
                    yield os.path.relpath(os.path.join(dp, fn), root)


def module_consts(tree):
    env = {}
    for n in tree.body:
        if (isinstance(n, ast.Assign) and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name)):
            v = fold(n.value, env)
            if v is not None and UNKNOWN not in v:
                env[n.targets[0].id] = v
    return env


def fold(n, env):
    """Constant-fold a string expression; None if it is not a string
    expression. Unknown parts become UNKNOWN."""
    if isinstance(n, ast.Constant):
        return n.value if isinstance(n.value, str) else None
    if isinstance(n, ast.JoinedStr):
        out = ''
        for p in n.values:
            if isinstance(p, ast.Constant):
                out += str(p.value)
            else:
                out += UNKNOWN
        return out
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        a, b = fold(n.left, env), fold(n.right, env)
        if a is None and b is None:
            return None
        return (a if a is not None else UNKNOWN) + \
               (b if b is not None else UNKNOWN)
    if isinstance(n, ast.Name):
        return env.get(n.id)
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == 'join' and len(n.args) == 1):
        sep = fold(n.func.value, env)
        if sep is not None and isinstance(n.args[0], (ast.List, ast.Tuple)):
            parts = [fold(e, env) for e in n.args[0].elts]
            return sep.join(p if p is not None else UNKNOWN for p in parts)
        if (isinstance(n.func.value, ast.Attribute)
                and n.func.value.attr == 'path'):
            parts = [fold(e, env) for e in n.args]
            return '/'.join(p if p is not None else UNKNOWN for p in parts)
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == 'join' and isinstance(n.func.value, ast.Attribute)
            and n.func.value.attr == 'path'):
        parts = [fold(e, env) for e in n.args]
        return '/'.join(p if p is not None else UNKNOWN for p in parts)
    return None


def os_path_join(n, env):
    # os.path.join(a, b, ...) has several positional args
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == 'join' and isinstance(n.func.value, ast.Attribute)
            and n.func.value.attr == 'path' and len(n.args) >= 1):
        parts = [fold(e, env) or UNKNOWN for e in n.args]
        return '/'.join(parts)
    return None


def folded(n, env):
    return os_path_join(n, env) or fold(n, env)


def docstring_ids(tree):
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef,
                          ast.AsyncFunctionDef)):
            b = n.body
            if (b and isinstance(b[0], ast.Expr)
                    and isinstance(b[0].value, ast.Constant)
                    and isinstance(b[0].value.value, str)):
                ids.add(id(b[0].value))
    return ids


def allowed_r1_ids(tree, rel):
    """ids of the Constant nodes the per-file R1 exemption covers."""
    spec = ALLOW_R1.get(rel)
    ids = set()
    if not spec:
        return ids
    for n in ast.walk(tree):
        if (spec['assign'] and isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == spec['assign']
                        for t in n.targets)):
            for sub in ast.walk(n.value):
                ids.add(id(sub))
        if spec['compare'] and isinstance(n, ast.Compare):
            for sub in [n.left] + list(n.comparators):
                for x in ast.walk(sub):
                    ids.add(id(x))
    return ids


def first_arg_ids(tree):
    """ids of the expression passed as the first argument of a
    .call_tool(...) call -- the one place 'mount_disk' may appear."""
    ids = set()
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == 'call_tool' and n.args):
            for sub in ast.walk(n.args[0]):
                ids.add(id(sub))
    return ids


def mentions(s, needle):
    return needle in s


def class_text_hits(cls, env):
    for sub in ast.walk(cls):
        f = folded(sub, env) if isinstance(
            sub, (ast.Constant, ast.JoinedStr, ast.BinOp)) else None
        if f and (MOUNT in f or RPC in f):
            return True
    return False


def delegates(fn):
    for n in ast.walk(fn):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == fn.name
                and isinstance(n.func.value, ast.Call)
                and isinstance(n.func.value.func, ast.Name)
                and n.func.value.func.id == 'super'):
            return True
    return False


def mode_writes(mode):
    return any(c in mode for c in 'wa+x')


A2TIL_FUNCS = ('Volume', 'mount')


def a2til_aliases(tree):
    """(module aliases for a2til.prodos, {local name: Volume|mount})."""
    mods, funcs = {'prodos'}, {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module:
            if n.module.split('.')[-1] == 'prodos':
                for a in n.names:
                    if a.name in A2TIL_FUNCS:
                        funcs[a.asname or a.name] = a.name
            elif n.module == 'a2til':
                for a in n.names:
                    if a.name == 'prodos':
                        mods.add(a.asname or 'prodos')
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name.endswith('prodos') and a.asname:
                    mods.add(a.asname)
    return mods, funcs


def dotted(n):
    """'a2til.prodos' for the attribute chain a2til.prodos, else None."""
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
        return '.'.join(reversed(parts))
    return None


def host_writer_findings(rel, tree, env):
    mods, funcs = a2til_aliases(tree)
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        name = None
        if isinstance(f, ast.Name):
            if f.id == 'open':
                name = 'open'
            elif f.id in funcs:
                name = funcs[f.id]
        elif isinstance(f, ast.Attribute) and f.attr in A2TIL_FUNCS:
            if f.attr == 'Volume' or (isinstance(f.value, ast.Name)
                                      and f.value.id in mods):
                name = f.attr
            elif dotted(f.value) == 'a2til.prodos':
                # `import a2til.prodos` / `import a2til`, then the chain
                name = f.attr
        if name is None:
            continue
        kw = {k.arg: k.value for k in n.keywords}
        if n.args:
            first = n.args[0]
        else:
            first = next((kw[k] for k in ('source', 'file', 'path') if k in kw),
                         None)
        if first is None:
            continue
        path = folded(first, env)
        if not path or not FROZEN_PAT.search(path.replace(UNKNOWN, '?')):
            continue
        if name == 'open':
            mode = ''
            if len(n.args) > 1:
                mode = fold(n.args[1], env) or ''
            elif 'mode' in kw:
                mode = fold(kw['mode'], env) or ''
            if not mode_writes(mode):
                continue
            out.append(f'{rel}:{n.lineno}: open({path!r}, {mode!r}) writes '
                       f'a frozen image from the host')
        else:
            ro = kw.get('readonly')
            if isinstance(ro, ast.Constant) and ro.value is True:
                continue
            out.append(f'{rel}:{n.lineno}: a2til {name}({path!r}) of a frozen '
                       f'image without readonly=True')
    return out


def scan_py(root, rel):
    path = os.path.join(root, rel)
    src = open(path, errors='replace').read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    env = module_consts(tree)
    docs = docstring_ids(tree)
    okfirst = first_arg_ids(tree) | allowed_r1_ids(tree, rel)
    bad = []
    if rel != WRAPPER:
        for n in ast.walk(tree):
            if not isinstance(n, (ast.Constant, ast.JoinedStr, ast.BinOp)):
                continue
            if id(n) in docs:
                continue
            f = fold(n, env)
            if not f:
                continue
            if RPC in f:
                bad.append(f'{rel}:{n.lineno}: R2 raw {RPC} request outside '
                           f'{WRAPPER}')
            elif id(n) not in okfirst and re.search(
                    r'(^|[\'"])' + MOUNT + r'($|[\'"])', f):
                bad.append(f'{rel}:{n.lineno}: R1 {MOUNT} outside the first '
                           f'argument of a .call_tool(...) call')
        for c in ast.walk(tree):
            if not isinstance(c, ast.ClassDef):
                continue
            defs = [m for m in c.body
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and m.name in REPLACERS and not delegates(m)]
            if defs and class_text_hits(c, env):
                bad.append(f'{rel}:{c.lineno}: R3 class {c.name} replaces '
                           f'{defs[0].name} (no super() delegation) and '
                           f'carries a mount/{RPC} string')
        bad += host_writer_findings(rel, tree, env)
    # de-duplicate (BinOp nodes fold at every level): one per file:line:rule
    seen, out = set(), []
    for b in bad:
        key = ' '.join(b.split(' ')[:2])
        if key not in seen:
            seen.add(key)
            out.append(b)
    return out


def scan(root):
    bad = []
    for rel in py_files(root):
        if rel == SELF:
            continue
        bad += scan_py(root, rel)
    sdir = os.path.join(root, 'scripts')
    for dp, dns, fns in os.walk(sdir):
        for fn in sorted(fns):
            if fn.endswith('.py') or fn.endswith('.pyc'):
                continue
            rel = os.path.relpath(os.path.join(dp, fn), root)
            try:
                t = open(os.path.join(dp, fn), errors='replace').read()
            except OSError:
                continue
            if RPC in t and MOUNT in t:
                bad.append(f'{rel}: R4 a non-Python client names both {RPC} '
                           f'and {MOUNT}')
    return bad


CASES = {
    # name: (body, must be flagged)
    'raw_literal.py': ("import json\nr = json.dumps({'method': '%s'})\n" % RPC, True),
    'concat_mount.py': (
        "def mount(client, path):\n"
        "    client.request('tools/' + 'call',\n"
        "                   {'name': 'mount_' + 'disk', 'arguments': {'path': path}})\n", True),
    'fstring_rpc.py': ("A = 'tools'\nB = f'{A}/call'\nC = A + '/' + 'call'\n", True),
    'send_mount.py': (
        "class Alt:\n    def send(self, name, args):\n        pass\n"
        "    def go(self):\n        self.send('mount_disk', {})\n", True),
    'invoke_mount.py': ("def f(c):\n    c.invoke('mount_disk', {})\n", True),
    'cmp_mount.py': ("def f(name):\n    return name == 'mount_disk'\n", True),
    'dict_mount.py': ("X = {'name': 'mount_disk'}\n", True),
    'ok_call_tool.py': (
        "def f(c):\n    '''docstring says mount_disk and tools/call'''\n"
        "    # comment: mount_disk\n"
        "    c.call_tool('mount_disk', {'path': 'x', 'copy': True})\n"
        "    raise RuntimeError(f'mount_disk failed: {1}')\n", False),
    'ok_super.py': (
        "class Rec(Base):\n    def call_tool(self, n, a=None):\n"
        "        return super().call_tool(n, a)\n", False),
    'ok_synth.py': (
        "class SynthClient:\n    def call_tool(self, n, a):\n"
        "        return {}\n", False),
    'bad_synth.py': (
        "class SynthClient:\n    def call_tool(self, n, a):\n"
        "        if n == 'mount_disk':\n            return {}\n", True),
    'vol_rw.py': (
        "from a2til import prodos\n"
        "v = prodos.Volume('build/play.po')\n", True),
    'vol_ro.py': (
        "from a2til import prodos\n"
        "v = prodos.Volume('build/play.po', readonly=True)\n", False),
    'mount_rw.py': (
        "import os\nfrom a2til import prodos\n"
        "D = os.path.join('x', 'build', 'full.po')\n"
        "prodos.mount(D)\n", True),
    'awk_open_w.py': ("open('build/awk.po', 'r+b')\n", True),
    'awk_mount_rw.py': ("from a2til import prodos\nprodos.mount('build/awk.po')\n", True),
    'awk_mount_ro.py': (
        "from a2til import prodos\nprodos.mount('build/awk.po', readonly=True)\n", False),
    'open_w.py': ("open('build/demo-fed.po', 'r+b')\n", True),
    'open_r.py': ("open('build/demo-fed.po', 'rb')\n", False),
    'kw_mount.py': ("import prodos\nprodos.mount(source='build/play.po')\n", True),
    'kw_volume.py': ("from a2til import prodos\nprodos.Volume(source='build/full.po')\n", True),
    'kw_open.py': ("open(file='build/demo-fed.po', mode='r+b')\n", True),
    'kw_open_r.py': ("open(file='build/demo-fed.po', mode='rb')\n", False),
    'alias_from.py': (
        "from a2til.prodos import mount\nmount('build/play.po')\n", True),
    'alias_from_as.py': (
        "from a2til.prodos import Volume as V\nV('build/full.po')\n", True),
    'alias_mod.py': (
        "import a2til.prodos as p\np.mount('build/play.po')\n", True),
    'alias_mod_from.py': (
        "from a2til import prodos as pp\npp.Volume(path='build/play.po')\n", True),
    'alias_ro.py': (
        "from a2til.prodos import mount\nmount('build/play.po', readonly=True)\n", False),
    'chain_mount.py': (
        "import a2til.prodos\na2til.prodos.mount(source='build/play.po')\n", True),
    'chain_plain.py': (
        "import a2til\na2til.prodos.Volume('build/full.po')\n", True),
    'chain_ro.py': (
        "import a2til\na2til.prodos.mount('build/play.po', readonly=True)\n", False),
    'other_img.py': ("from a2til import prodos\nprodos.Volume('build/sh.po')\n", False),
}


def selftest():
    bad = []
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'scripts', 'sub'))
        os.makedirs(os.path.join(d, 'site', 'demos'))
        for fn, (body, _) in CASES.items():
            with open(os.path.join(d, 'scripts', fn), 'w') as f:
                f.write(body)
        # nested scripts and demos are scanned too
        with open(os.path.join(d, 'scripts', 'sub', 'nested.py'), 'w') as f:
            f.write("def f(c):\n    c.invoke('mount_disk')\n")
        # the exempt files stay exempt ONLY for their named nodes
        os.makedirs(os.path.join(d, 'scripts', 'kcold_hook'))
        with open(os.path.join(d, 'scripts', 'pace1_probe.py'), 'w') as f:
            f.write("MUTATING = {'reset', 'mount_disk'}\n"
                    "def f(name):\n    return name == 'mount_disk'\n")
        with open(os.path.join(d, 'scripts', 'kcold_hook',
                               'sitecustomize.py'), 'w') as f:
            f.write("def f(name):\n    return name == 'mount_disk'\n")
        with open(os.path.join(d, 'site', 'demos', 'demo.py'), 'w') as f:
            f.write("def f(c):\n    c.invoke('mount_disk')\n")
        with open(os.path.join(d, 'scripts', 'client.sh'), 'w') as f:
            f.write('echo \'{"method":"%s","name":"%s"}\'\n' % (RPC, MOUNT))
        got = scan(d)
        # now add the planted send() to each exempt file: both must go red
        planted = {}
        for rel in (os.path.join('scripts', 'pace1_probe.py'),
                    os.path.join('scripts', 'kcold_hook', 'sitecustomize.py')):
            with open(os.path.join(d, rel), 'a') as f:
                f.write("def g(client, path):\n"
                        "    client.send('mount_disk', {'path': path})\n")
        after = scan(d)
    hit = {g.split(':')[0] for g in got}
    for rel in (os.path.join('scripts', 'pace1_probe.py'),
                os.path.join('scripts', 'kcold_hook', 'sitecustomize.py')):
        if rel in hit:
            bad.append(f'{rel}: its own exempt nodes were flagged')
        if rel not in {g.split(':')[0] for g in after}:
            bad.append(f'{rel}: a planted send("mount_disk") was NOT flagged')
    for fn, (_, want) in CASES.items():
        flagged = os.path.join('scripts', fn) in hit
        if flagged != want:
            bad.append(f'{fn}: flagged={flagged}, want {want}')
    for extra in (os.path.join('scripts', 'sub', 'nested.py'),
                  os.path.join('site', 'demos', 'demo.py'),
                  os.path.join('scripts', 'client.sh')):
        if extra not in hit:
            bad.append(f'{extra}: not scanned/flagged')
    if bad:
        for b in bad:
            print(f'check-mount-route selftest FAIL: {b}', file=sys.stderr)
        return 1
    print(f'check-mount-route selftest: PASS ({len(CASES)} fixtures + nested, '
          'demos and shell client: bypasses flagged, legitimate forms pass)')
    return 0


def main():
    if '--selftest' in sys.argv:
        return selftest()
    root = ROOT
    if '--root' in sys.argv:
        root = sys.argv[sys.argv.index('--root') + 1]
    bad = scan(root)
    if bad:
        for b in bad:
            print(f'check-mount-route: FAIL {b}', file=sys.stderr)
        return 1
    print('check-mount-route: PASS (every mount goes through '
          f'{WRAPPER} call_tool; no host writer of a frozen image)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
