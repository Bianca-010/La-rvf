#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tracer.py : suit l'exécution d'un script Python, ligne par ligne.

    python tracer.py mon_script.py

Le script est lancé normalement, sur cet ordinateur, avec ses vrais fichiers et ses vraies bibliothèques.
Pendant qu'il tourne, ce programme note, après chaque ligne, ce qui a changé : variables, listes, dictionnaires,
tableaux pandas (avant et après), tableaux NumPy, objets, textes affichés, page Streamlit.
Le tout est écrit dans un fichier, trace.json, à ouvrir dans l'onglet « Lecteur » du Décodeur (fichier HTML).

Ce que ce programme fait, et ne fait pas :
  - il n'ouvre aucune connexion : ni internet, ni réseau. Aucun module de réseau n'est importé ici ;
  - il n'écrit qu'un seul fichier : la trace (trace.json, ou le nom donné avec --sortie) ;
  - il ne modifie ni le script suivi, ni le projet ;
  - il exécute réellement le script : si celui-ci lit une base, écrit un fichier ou envoie quelque chose,
    cela se produit comme d'habitude. Les options --simuler et --sans remplacent des bibliothèques par des doublures ;
  - Streamlit n'est jamais lancé : il est remplacé par un faux module qui note ce que la page afficherait.

Il a besoin de : Python 3.9 ou plus récent, pandas, numpy. Rien d'autre.

La trace contient le code suivi et des extraits des données (les premières lignes des tableaux) : elle est aussi
confidentielle que le code et les données eux-mêmes. L'option --sans-valeurs masque toutes les valeurs.

Aide complète : python tracer.py --help

Plan du fichier :
  1. Les explications   : ce que fait chaque instruction, en français
  2. Le moteur de suivi : exécution surveillée, aperçus, différences avant / après
  3. La base d'explications des fonctions connues
  4. La ligne de commande
"""
import sys

if sys.version_info < (3, 9):
    sys.exit("tracer.py a besoin de Python 3.9 ou plus recent (ici : Python %d.%d)." % sys.version_info[:2])
try:
    import numpy
    import pandas
except ImportError as _erreur:
    sys.exit("tracer.py a besoin de pandas et de numpy dans ce Python (pip install pandas numpy). Detail : %s" % _erreur)


# ==========================================================================
# 1. LES EXPLICATIONS
#    Lit le code sans l'exécuter et dit, en français, ce que fait chaque instruction.
# ==========================================================================
# -*- coding: utf-8 -*-
"""Explications en français d'un code Python ou SQL, à partir de sa structure (AST)."""
import ast
import re
import sys
import textwrap

ACCESSORS = ('str', 'dt', 'cat', 'plot', 'sparse')
CANON = {'pandas': 'pd', 'numpy': 'np', 'streamlit': 'st', 'matplotlib.pyplot': 'plt',
         'plotly.express': 'px', 'plotly.graph_objects': 'go', 'seaborn': 'sns'}
COMPOUND = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try,
            ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ExceptHandler)
if hasattr(ast, 'TryStar'):
    COMPOUND = COMPOUND + (ast.TryStar,)
if hasattr(ast, 'Match'):
    COMPOUND = COMPOUND + (ast.Match,)

_MISSING = object()


def bt(s):
    return '`' + str(s).replace('`', "'") + '`'


def code_of(node, maxlen=80):
    try:
        s = ast.unparse(node)
    except Exception:
        s = '…'
    s = ' '.join(s.split())
    if len(s) > maxlen:
        s = s[:maxlen - 1] + '…'
    return s


def join_fr(items):
    items = [i for i in items if i]
    if not items:
        return ''
    if len(items) == 1:
        return items[0]
    return ', '.join(items[:-1]) + ' et ' + items[-1]


def cap(s):
    return s[:1].upper() + s[1:] if s else s


def low(s):
    if not s:
        return s
    if len(s) > 1 and s[1].isupper():
        return s
    return s[:1].lower() + s[1:]


_FIX = [(re.compile(r'\bde les\b'), 'des'), (re.compile(r'\bde le\b'), 'du'), (re.compile(r'\bà les\b'), 'aux'),
        (re.compile(r'\bà le\b'), 'au'), (re.compile(r"\bde (?=[aeiouyéèêhAEIOUYÉ]\w)(?!un|une)"), "d'"),
        (re.compile(r'\bDe les\b'), 'Des'), (re.compile(r'\bDe le\b'), 'Du')]


def fr_fix(t):
    if not t:
        return t
    parts = t.split('`')
    for i in range(0, len(parts), 2):
        for rx, rep in _FIX[:4] + _FIX[5:]:
            parts[i] = rx.sub(rep, parts[i])
    return '`'.join(parts)


def kbkey(q):
    for mod in sorted(CANON, key=len, reverse=True):
        if q == mod or q.startswith(mod + '.'):
            return CANON[mod] + q[len(mod):]
    return q


# --------------------------------------------------------------------------
# Découpage du code en instructions
# --------------------------------------------------------------------------
def _first_line(node):
    l = node.lineno
    for d in getattr(node, 'decorator_list', None) or []:
        l = min(l, d.lineno)
    return l


def index_statements(tree, src_lines):
    out = []

    def add(node, depth, parent, container, pos):
        sid = len(out)
        l1 = _first_line(node)
        compound = isinstance(node, COMPOUND)
        if compound:
            body = getattr(node, 'body', None)
            if body is None and hasattr(node, 'cases'):
                body = node.cases[0].body if node.cases else []
            fl = _first_line(body[0]) if body else node.lineno + 1
            if hasattr(node, 'cases') and node.cases:
                fl = node.cases[0].pattern.lineno
            l2 = fl - 1 if fl > node.lineno else node.lineno
            while l2 > node.lineno and (not src_lines[l2 - 1].strip() or src_lines[l2 - 1].strip().startswith('#')):
                l2 -= 1
            l2 = max(l2, node.lineno)
        else:
            l2 = getattr(node, 'end_lineno', node.lineno) or node.lineno
        info = {'id': sid, 'l1': l1, 'l2': l2, 'depth': depth, 'parent': parent, 'node': node,
                'compound': compound, 'container': container, 'pos': pos}
        out.append(info)
        node._dk = sid
        if not compound:
            return
        if hasattr(node, 'cases'):
            for c in node.cases:
                visit(c.body, depth + 1, sid)
            return
        visit(node.body, depth + 1, sid)
        for h in getattr(node, 'handlers', None) or []:
            add(h, depth, parent, None, None)
        orelse = getattr(node, 'orelse', None) or []
        if isinstance(node, ast.If) and len(orelse) == 1 and isinstance(orelse[0], ast.If) \
                and orelse[0].col_offset == node.col_offset:
            orelse[0]._dk_elif = True
            add(orelse[0], depth, parent, orelse, 0)
        else:
            visit(orelse, depth + 1, sid)
        visit(getattr(node, 'finalbody', None) or [], depth + 1, sid)

    def visit(body, depth, parent):
        for i, n in enumerate(body):
            add(n, depth, parent, body, i)

    visit(tree.body, 0, None)
    return out


def line_map(stmts):
    m = {}
    for s in stmts:
        for l in range(s['l1'], s['l2'] + 1):
            m[l] = s['id']
    return m


def snippet(src_lines, l1, l2, maxlines=40):
    lines = src_lines[l1 - 1:l2]
    txt = textwrap.dedent('\n'.join(lines))
    parts = txt.split('\n')
    if len(parts) > maxlines:
        parts = parts[:maxlines] + ['…']
    return '\n'.join(parts)


def collect_aliases(tree):
    alias = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.asname:
                    alias[a.asname] = a.name
                else:
                    top = a.name.split('.')[0]
                    alias[top] = top
        elif isinstance(n, ast.ImportFrom):
            mod = ('.' * (n.level or 0)) + (n.module or '')
            for a in n.names:
                if a.name != '*':
                    alias[a.asname or a.name] = mod + '.' + a.name if mod else a.name
    return alias


def qual_of(node, alias):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name) and node.id in alias:
        return '.'.join([alias[node.id]] + parts[::-1])
    return None


# --------------------------------------------------------------------------
# Projets à plusieurs fichiers
# --------------------------------------------------------------------------
FILE_OFF = 100000      # les numéros d'instruction du k-ième fichier commencent à k × FILE_OFF


def dir_of(path):
    return path.rsplit('/', 1)[0] if '/' in path else ''


def base_of(path):
    return path.rsplit('/', 1)[-1]


def path_join(d, rel):
    return (d + '/' + rel) if d and rel else (d or rel)


def mod_name(file):
    """Le nom de module d'un fichier : calculs/prix.py -> calculs.prix ; calculs/__init__.py -> calculs."""
    n = file[:-3] if file.endswith('.py') else file
    if n.endswith('/__init__'):
        n = n[:-9]
    elif n == '__init__':
        n = ''
    return n.replace('/', '.')


def canon_module(file, main):
    """Le nom de module sous lequel Python connaît un fichier du projet : compté depuis le dossier du fichier de départ
    s'il s'y trouve (comme quand on lance ce fichier), sinon depuis la racine du projet."""
    if file.startswith('dir:'):
        file = file[4:] + '/__init__.py'
    d = dir_of(main) if main else ''
    if d and file.startswith(d + '/'):
        return mod_name(file[len(d) + 1:])
    return mod_name(file)


def resolve_module(names, importer, module, level):
    """Le fichier du projet que désigne « import module » écrit dans le fichier `importer`.
    names : tous les fichiers du projet. Renvoie un nom de fichier, 'dir:dossier' (dossier sans __init__.py) ou None.
    Comme Python : on cherche à côté du fichier qui importe, puis à la racine ; un point devant = le même dossier."""
    rel = module.replace('.', '/') if module else ''
    d = dir_of(importer)
    if level and level > 0:
        k = level - 1
        while k > 0:
            d = dir_of(d)
            k -= 1
        bases = [d]
    elif d == '':
        bases = ['']
    else:
        bases = [d, '']
    for b in bases:
        base = path_join(b, rel)
        if rel and (base + '.py') in names:
            return base + '.py'
        if base and (base + '/__init__.py') in names:
            return base + '/__init__.py'
        if base and any(n.startswith(base + '/') and n.endswith('.py') for n in names):
            return 'dir:' + base
    return None


def file_offsets(files, main):
    """Le décalage des numéros d'instruction de chaque fichier Python : le fichier de départ d'abord, puis les autres dans l'ordre."""
    out = {}
    k = 0
    for f in files:
        if f[0] == main:
            out[f[0]] = 0
            k = 1
    for f in files:
        if f[0] != main and f[0].endswith('.py'):
            out[f[0]] = k * FILE_OFF
            k += 1
    return out


def project_index(files):
    """Pour chaque fichier Python du projet : ce qu'il définit et ce qu'il va chercher dans les autres fichiers.
    files : [[nom, texte], …]"""
    names = [f[0] for f in files]
    out = {}
    for f in files:
        name = f[0]
        if not name.endswith('.py'):
            continue
        info = {'file': name, 'mod': mod_name(name), 'funcs': {}, 'classes': {}, 'consts': [], 'imports': [], 'reads': [], 'ok': True}
        out[name] = info
        try:
            tree = ast.parse(f[1])
        except Exception:
            info['ok'] = False
            continue
        ex = Explainer(tree, {}, {}, {})
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                info['funcs'][n.name] = n.lineno
            elif isinstance(n, ast.ClassDef):
                c = ex.cinfo.get(n.name)
                if c is not None:
                    c['file'] = name
                    info['classes'][n.name] = c
            elif isinstance(n, ast.Assign):
                for t in n.targets:
                    if isinstance(t, ast.Name) and t.id not in info['consts']:
                        info['consts'].append(t.id)
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id not in info['consts']:
                info['consts'].append(n.target.id)
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    r = resolve_module(names, name, a.name, 0)
                    if r is not None:
                        info['imports'].append({'file': r, 'names': [], 'line': n.lineno, 'as': a.asname or a.name})
            elif isinstance(n, ast.ImportFrom):
                r = resolve_module(names, name, n.module or '', n.level or 0)
                got = [a.name for a in n.names]
                if r is None or r.startswith('dir:'):
                    for a in n.names:
                        sub = resolve_module(names, name, ((n.module + '.') if n.module else '') + a.name, n.level or 0)
                        if sub is not None:
                            info['imports'].append({'file': sub, 'names': [], 'line': n.lineno, 'as': a.asname or a.name})
                elif r is not None:
                    info['imports'].append({'file': r, 'names': got, 'line': n.lineno, 'as': ''})
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and 2 < len(n.value) < 200:
                v = n.value.replace('\\', '/')
                for other in names:
                    if not other.endswith('.py') and (v == other or v.endswith('/' + other) or base_of(v) == base_of(other)):
                        if not any(r['file'] == other for r in info['reads']):
                            info['reads'].append({'file': other, 'line': n.lineno})
    return out


# --------------------------------------------------------------------------
# Chaînes d'opérations : df.a(...).b(...)[...].c()
# --------------------------------------------------------------------------
def _spine_has_call(n):
    while True:
        if isinstance(n, ast.Call):
            return True
        if isinstance(n, (ast.Subscript, ast.Attribute)):
            n = n.value
            continue
        return False


def chain_links(node, alias):
    """Liste de maillons, de la base vers le dernier appel : (genre, noeud, nom)."""
    out = []
    cur = node
    while True:
        if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute) and qual_of(cur.func, alias) is None:
            recv = cur.func.value
            name = cur.func.attr
            if isinstance(recv, ast.Attribute) and recv.attr in ACCESSORS:
                name = recv.attr + '.' + name
                recv = recv.value
            out.append(('method', cur, name))
            cur = recv
        elif isinstance(cur, (ast.Subscript, ast.Attribute)) and _spine_has_call(cur.value) \
                and qual_of(cur, alias) is None:
            out.append(('sub' if isinstance(cur, ast.Subscript) else 'attr', cur, None))
            cur = cur.value
        else:
            out.append(('base', cur, None))
            break
    return out[::-1]


# --------------------------------------------------------------------------
# Lignes complexes : les morceaux d'une instruction, dans l'ordre où Python les calcule
# --------------------------------------------------------------------------
PART_BASE = 100
MAX_PARTS = 14


def _simple_key(k):
    if isinstance(k, (ast.Constant, ast.Name)):
        return True
    if isinstance(k, ast.UnaryOp):
        return _simple_key(k.operand)
    if isinstance(k, (ast.List, ast.Tuple)):
        return all(_simple_key(e) for e in k.elts)
    if isinstance(k, ast.Slice):
        return all(x is None or _simple_key(x) for x in (k.lower, k.upper, k.step))
    return False


def _trivial(n):
    """Une expression qui se lit d'un coup d'œil : un nom, une valeur, une colonne, un attribut."""
    if n is None or isinstance(n, (ast.Name, ast.Constant, ast.JoinedStr, ast.Slice, ast.Lambda)):
        return True
    if isinstance(n, ast.Attribute):
        return _trivial(n.value)
    if isinstance(n, ast.Subscript):
        return _trivial(n.value) and _simple_key(n.slice)
    if isinstance(n, ast.UnaryOp):
        return _trivial(n.operand)
    if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
        return all(_trivial(e) for e in n.elts)
    if isinstance(n, ast.Dict):
        return all(_trivial(v) for v in n.values)
    if isinstance(n, ast.Starred):
        return _trivial(n.value)
    return False


def _is_mask_op(n):
    return isinstance(n, ast.BinOp) and isinstance(n.op, (ast.BitAnd, ast.BitOr, ast.BitXor))


def _operands(n):
    """a & b & c : les trois conditions à plat (Python les range deux par deux)."""
    if _is_mask_op(n):
        out = []
        cur = n
        while _is_mask_op(cur) and type(cur.op) == type(n.op):
            out.append(cur.right)
            cur = cur.left
        out.append(cur)
        return out[::-1]
    return list(n.values)


def _n_ops(n):
    if isinstance(n, ast.BinOp):
        return 1 + _n_ops(n.left) + _n_ops(n.right)
    return 0


LAZY_CALLS = ('super', 'zip', 'map', 'filter', 'enumerate', 'reversed', 'iter', 'range', 'type', 'open')
LAZY_METHODS = ('items', 'keys', 'values')


def _piece_kind(n):
    if isinstance(n, ast.Call):
        # ces appels rendent un objet « à parcourir », sans valeur à montrer : pas un morceau
        if isinstance(n.func, ast.Name) and n.func.id in LAZY_CALLS:
            return None
        if isinstance(n.func, ast.Attribute) and n.func.attr in LAZY_METHODS and len(n.args) == 0:
            return None
        if isinstance(n.func, ast.Attribute) and n.func.attr in ('itertuples', 'iterrows', 'iteritems', 'finditer', 'walk', 'glob', 'iterdir'):
            return None
        return 'call'
    if isinstance(n, (ast.Compare, ast.BoolOp)) or _is_mask_op(n):
        return 'cond'
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.Invert, ast.Not)) and not _trivial(n.operand):
        return 'not'
    if isinstance(n, ast.BinOp):
        return 'calc' if _n_ops(n) >= 2 or not (_trivial(n.left) and _trivial(n.right)) else None
    if isinstance(n, ast.Subscript):
        return 'sub'
    if isinstance(n, ast.IfExp):
        return 'choice'
    if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp)):
        return 'comp'
    return None


def _call_kids(n, alias):
    f = n.func
    name = code_of(f, 40)
    if isinstance(f, ast.Attribute) and qual_of(f, alias) is None:
        name = '.' + f.attr
    out = []
    for a in n.args:
        out.append((a, f"donné à {bt(name + '(…)')}"))
    for k in n.keywords:
        out.append((k.value, f"paramètre {bt(k.arg)} de {bt(name + '(…)')}" if k.arg else f"donné à {bt(name + '(…)')}"))
    return out


def _kids(n, alias):
    """Les sous-expressions d'un nœud, avec le rôle qu'elles y jouent, dans l'ordre où Python les calcule."""
    if isinstance(n, ast.Call):
        out = []
        f = n.func
        if isinstance(f, ast.Attribute) and qual_of(f, alias) is None:
            recv = f.value
            if isinstance(recv, ast.Attribute) and recv.attr in ACCESSORS:
                recv = recv.value
            out.append((recv, f"ce sur quoi on appelle {bt('.' + f.attr + '()')}"))
        return out + _call_kids(n, alias)
    if isinstance(n, ast.BoolOp) or _is_mask_op(n):
        ops = _operands(n)
        return [(o, f"condition {i + 1} sur {len(ops)}") for i, o in enumerate(ops)]
    if isinstance(n, ast.Compare):
        return [(n.left, "la valeur comparée")] + [(c, "la valeur comparée") for c in n.comparators]
    if isinstance(n, ast.BinOp):
        return [(n.left, "un terme du calcul"), (n.right, "un terme du calcul")]
    if isinstance(n, ast.UnaryOp):
        return [(n.operand, "ce qu'on inverse" if isinstance(n.op, (ast.Invert, ast.Not)) else "la valeur")]
    if isinstance(n, ast.Subscript):
        key = n.slice
        ks = [(e, "entre les crochets") for e in key.elts] if isinstance(key, ast.Tuple) else [(key, "le filtre, entre les crochets")]
        return [(n.value, "le tableau de départ")] + ks
    if isinstance(n, ast.IfExp):
        return [(n.test, "le test"), (n.body, "la valeur si le test est vrai"), (n.orelse, "la valeur sinon")]
    if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
        return [(e, "un élément") for e in n.elts]
    if isinstance(n, ast.Dict):
        return [(v, "une valeur du dictionnaire") for v in n.values]
    if isinstance(n, ast.Attribute):
        return [(n.value, f"ce dont on prend {bt('.' + n.attr)}")]
    if isinstance(n, ast.Starred):
        return [(n.value, "les éléments")]
    if isinstance(n, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        return [(n.generators[0].iter, "ce qu'on parcourt")]
    if isinstance(n, ast.NamedExpr):
        return [(n.value, "la valeur")]
    return []


def part_root(node):
    """L'expression d'une instruction qu'on peut découper : sa valeur, ou son test."""
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Return, ast.Expr)):
        return node.value
    if isinstance(node, ast.If):
        return node.test
    return None


def stmt_parts(node, alias):
    """Les morceaux d'une instruction complexe : [(nœud, rôle, profondeur, maillon de la chaîne ou None)].
    Dans l'ordre où Python les calcule (l'intérieur d'abord). Vide si la ligne se lit d'un coup."""
    value = part_root(node)
    if value is None or isinstance(value, (ast.Constant, ast.Lambda, ast.Yield, ast.YieldFrom, ast.Await)):
        return []
    out = []

    def visit(n, role, depth, at):
        if depth > 5 or len(out) > 60 or isinstance(n, ast.Lambda):
            return
        for c, r in _kids(n, alias):
            if not _trivial(c):
                visit(c, r, depth + 1, at)
        if _piece_kind(n) is not None:
            out.append((n, role, depth, at))

    links = chain_links(value, alias)
    if len(links) >= 3:
        # une chaîne a.b().c() : chaque morceau est rangé sous le maillon qui s'en sert
        k = 0
        for kind, nd, name in links:
            kids = []
            if kind == 'base':
                kids = _kids(nd, alias)
            elif kind == 'method':
                kids = _call_kids(nd, alias)
            elif kind == 'sub':
                key = nd.slice
                kids = [(e, "entre les crochets") for e in key.elts] if isinstance(key, ast.Tuple) else [(key, "le filtre, entre les crochets")]
            for c, r in kids:
                if not _trivial(c):
                    visit(c, r, 1, k)
            k += 1
    else:
        for c, r in _kids(value, alias):
            if not _trivial(c):
                visit(c, r, 1, None)
    # trop de morceaux : on garde les plus extérieurs
    deepest = 5
    while len(out) > MAX_PARTS and deepest > 1:
        out = [x for x in out if x[2] < deepest]
        deepest -= 1
    out = out[:MAX_PARTS]
    return out if len(out) >= 2 else []


def link_code(kind, node, name):
    if kind == 'method':
        args = ', '.join([code_of(a, 60) for a in node.args] +
                         [(k.arg + '=' if k.arg else '**') + code_of(k.value, 50) for k in node.keywords])
        s = '.' + name + '(' + args + ')'
    elif kind == 'sub':
        s = '[' + code_of(node.slice, 70) + ']'
    elif kind == 'attr':
        s = '.' + node.attr
    else:
        s = code_of(node, 90)
    return s if len(s) <= 110 else s[:109] + '…'


# --------------------------------------------------------------------------
# Vocabulaire
# --------------------------------------------------------------------------
OPS = {ast.Add: '+', ast.Sub: '−', ast.Mult: '×', ast.Div: '÷', ast.FloorDiv: '// (division entière)',
       ast.Mod: '% (reste de la division)', ast.Pow: 'puissance', ast.MatMult: '@ (produit matriciel)',
       ast.BitAnd: 'ET', ast.BitOr: 'OU', ast.BitXor: 'OU exclusif', ast.LShift: '<<', ast.RShift: '>>'}
CMP = {ast.Gt: 'dépasse', ast.GtE: 'atteint ou dépasse', ast.Lt: 'est en dessous de',
       ast.LtE: 'ne dépasse pas', ast.Eq: 'vaut', ast.NotEq: 'ne vaut pas',
       ast.In: 'fait partie de', ast.NotIn: 'ne fait pas partie de', ast.Is: 'est', ast.IsNot: "n'est pas"}
AUG = {ast.Add: 'Ajoute {v} à {t}', ast.Sub: 'Retire {v} de {t}', ast.Mult: 'Multiplie {t} par {v}',
       ast.Div: 'Divise {t} par {v}'}
AGG = {'sum': 'la somme', 'mean': 'la moyenne', 'average': 'la moyenne', 'median': 'la médiane',
       'min': 'le minimum', 'max': 'le maximum', 'count': 'le nombre de valeurs', 'size': 'le nombre de lignes',
       'std': "l'écart-type", 'var': 'la variance', 'nunique': 'le nombre de valeurs distinctes',
       'first': 'la première valeur', 'last': 'la dernière valeur', 'prod': 'le produit',
       'cumsum': 'le cumul', 'nansum': 'la somme', 'nanmean': 'la moyenne', 'nanmax': 'le maximum',
       'nanmin': 'le minimum', 'nanstd': "l'écart-type", 'nanmedian': 'la médiane'}
ELEM = {'log': 'le logarithme', 'log10': 'le logarithme en base 10', 'log1p': 'log(1 + x)', 'exp': "l'exponentielle",
        'sqrt': 'la racine carrée', 'abs': 'la valeur absolue', 'absolute': 'la valeur absolue',
        'floor': "l'arrondi à l'entier inférieur", 'ceil': "l'arrondi à l'entier supérieur", 'sign': 'le signe',
        'square': 'le carré', 'cumsum': 'le cumul', 'cumprod': 'le produit cumulé', 'isnan': 'le test « est vide »'}
DT_ATTR = {'year': "l'année", 'month': 'le mois', 'day': 'le jour', 'days': 'le nombre de jours',
           'date': "la date (sans l'heure)", 'dayofweek': 'le jour de la semaine (0 = lundi)',
           'weekday': 'le jour de la semaine (0 = lundi)', 'quarter': 'le trimestre', 'hour': "l'heure",
           'minute': 'la minute', 'seconds': 'le nombre de secondes', 'time': "l'heure (sans la date)",
           'is_month_end': 'le test « dernier jour du mois »', 'dayofyear': "le numéro du jour dans l'année"}
OBJ_ATTR = {'shape': 'les dimensions (lignes, colonnes) de {x}', 'columns': 'la liste des noms de colonnes de {x}',
            'index': "l'index (les étiquettes de lignes) de {x}", 'values': 'les valeurs brutes de {x} (tableau NumPy)',
            'T': '{x} retourné (lignes ↔ colonnes)', 'dtypes': 'le type de chaque colonne de {x}',
            'size': "le nombre total de cases de {x}", 'empty': '{x} est vide (aucune ligne)',
            'dtype': 'le type des valeurs de {x}', 'iloc': '{x} (accès par position)', 'loc': '{x} (accès par étiquette)',
            'ndim': 'le nombre de dimensions de {x}', 'name': 'le nom de {x}'}
TYPES = {'float': 'nombres décimaux', 'int': 'nombres entiers', 'str': 'texte', 'bool': 'vrai/faux',
         'datetime64[ns]': 'dates', 'category': 'catégories', 'object': 'objets génériques', 'float64': 'nombres décimaux',
         'int64': 'nombres entiers', 'string': 'texte', 'Int64': 'nombres entiers (vides autorisés)'}
FREQ = {'D': 'jour', 'B': 'jour ouvré', 'W': 'semaine', 'M': 'mois', 'ME': 'mois', 'MS': 'mois', 'Q': 'trimestre',
        'QE': 'trimestre', 'Y': 'année', 'A': 'année', 'YE': 'année', 'H': 'heure', 'h': 'heure', 'T': 'minute',
        'min': 'minute', 'BM': 'mois (dernier jour ouvré)', 'BME': 'mois (dernier jour ouvré)'}
DICTISH = re.compile(r'^(cfg|conf|config|params?|settings|opts|options|kwargs|row|r|d|dic|dict\w*|mapping|\w*_map|'
                     r'\w*_dict|env|environ|session_state|secrets|headers|payload|json\w*|resp\w*|meta\w*|item|rec|record)$')
CONDM = ('isin', 'isna', 'isnull', 'notna', 'notnull', 'between', 'duplicated', 'str.contains', 'str.startswith',
         'str.endswith', 'str.match', 'str.fullmatch', 'str.isnumeric', 'str.isdigit', 'eq', 'ne', 'gt', 'lt', 'ge', 'le')

DUNDER = {
    '__repr__': "le texte qui représente l'objet quand on l'affiche (dans la console, dans une liste, au débogage)",
    '__str__': "le texte obtenu par `print(objet)` ou `str(objet)`",
    '__len__': "ce que répond `len(objet)`",
    '__eq__': "quand deux objets comptent comme égaux (`a == b`)",
    '__ne__': "quand deux objets comptent comme différents (`a != b`)",
    '__lt__': "quand un objet passe avant un autre (`a < b`) ; c'est ce qui permet de les trier",
    '__le__': "le sens de `a <= b` entre deux objets",
    '__gt__': "le sens de `a > b` entre deux objets",
    '__ge__': "le sens de `a >= b` entre deux objets",
    '__add__': "ce que fait `a + b` entre deux objets",
    '__radd__': "ce que fait `autre + objet` quand l'objet est à droite du `+`",
    '__sub__': "ce que fait `a - b` entre deux objets",
    '__mul__': "ce que fait `a * b`",
    '__truediv__': "ce que fait `a / b`",
    '__neg__': "ce que fait `-objet`",
    '__iter__': "comment parcourir l'objet dans une boucle `for`",
    '__next__': "l'élément suivant, quand on parcourt l'objet",
    '__getitem__': "ce que renvoie `objet[clé]`",
    '__setitem__': "ce que fait `objet[clé] = valeur`",
    '__delitem__': "ce que fait `del objet[clé]`",
    '__contains__': "ce que répond `x in objet`",
    '__call__': "ce qui se passe quand on appelle l'objet comme une fonction : `objet(…)`",
    '__enter__': "ce qui se passe à l'entrée d'un bloc `with`",
    '__exit__': "ce qui se passe à la sortie d'un bloc `with`, même en cas d'erreur",
    '__post_init__': "ce qui s'exécute juste après le constructeur que `@dataclass` a écrit tout seul",
    '__bool__': "si l'objet compte comme vrai ou comme faux dans un `if`",
    '__hash__': "le numéro qui permet de ranger l'objet dans un dictionnaire ou un ensemble",
    '__getattr__': "ce qui est renvoyé quand on demande un attribut qui n'existe pas",
    '__setattr__': "ce qui se passe à chaque `objet.attribut = valeur`",
    '__del__': "ce qui s'exécute quand l'objet est détruit",
    '__new__': "la toute première étape de la fabrication d'un objet, avant `__init__`",
    '__format__': "comment l'objet s'écrit dans un texte à trous (`f\"{objet:…}\"`)",
}
BASE_FR = {
    'Enum': "C'est une énumération : une liste fermée de valeurs qui ont chacune un nom.",
    'IntEnum': "C'est une énumération de nombres entiers : une liste fermée de valeurs qui ont chacune un nom.",
    'StrEnum': "C'est une énumération de textes : une liste fermée de valeurs qui ont chacune un nom.",
    'Flag': "C'est une énumération d'options combinables.",
    'ABC': "C'est une classe abstraite : elle fixe ce que ses classes filles doivent savoir faire, mais on ne fabrique pas d'objet directement avec elle.",
    'NamedTuple': "C'est un tuple nommé : un petit groupe de valeurs figées, qu'on lit par leur nom (`p.x`) ou par leur position (`p[0]`).",
    'Protocol': "C'est un « protocole » : la liste des méthodes qu'un objet doit avoir pour être accepté, sans avoir besoin d'en hériter.",
    'TypedDict': "C'est la description d'un dictionnaire : le nom et le type de chaque clé attendue.",
    'BaseModel': "C'est un modèle de données (pydantic) : les champs annotés sont vérifiés et convertis quand on fabrique l'objet.",
}

KW = {
    'inplace': lambda v: "`inplace=True` : modifie le tableau lui-même au lieu d'en renvoyer un nouveau." if v is True else None,
    'axis': lambda v: {0: "`axis=0` : l'opération se fait ligne par ligne, le long des lignes (par colonne).",
                       1: "`axis=1` : l'opération se fait en travers, le long des colonnes (ligne par ligne).",
                       'columns': "`axis='columns'` : on travaille sur les colonnes.",
                       'index': "`axis='index'` : on travaille sur les lignes."}.get(v),
    'ascending': lambda v: "`ascending=False` : du plus grand au plus petit." if v is False else None,
    'how': lambda v: {'left': "`how='left'` : on garde toutes les lignes du tableau de gauche, même sans correspondance.",
                      'right': "`how='right'` : on garde toutes les lignes du tableau de droite.",
                      'inner': "`how='inner'` : on ne garde que les lignes présentes des deux côtés.",
                      'outer': "`how='outer'` : on garde toutes les lignes des deux tableaux.",
                      'cross': "`how='cross'` : chaque ligne de gauche est combinée avec chaque ligne de droite.",
                      'any': "`how='any'` : une seule valeur vide suffit pour supprimer la ligne.",
                      'all': "`how='all'` : la ligne n'est supprimée que si tout est vide."}.get(v),
    'index': lambda v: "`index=False` : la colonne d'index (0, 1, 2…) n'est pas écrite dans le fichier." if v is False else None,
    'sep': lambda v: f"`sep={v!r}` : les colonnes du fichier sont séparées par ce caractère." if isinstance(v, str) else None,
    'delimiter': lambda v: f"`delimiter={v!r}` : séparateur des colonnes dans le fichier." if isinstance(v, str) else None,
    'decimal': lambda v: f"`decimal={v!r}` : caractère utilisé pour les décimales dans le fichier." if isinstance(v, str) else None,
    'parse_dates': lambda v: "`parse_dates` : ces colonnes sont lues comme de vraies dates, pas comme du texte.",
    'index_col': lambda v: "`index_col` : cette colonne sert d'étiquette de lignes (index).",
    'usecols': lambda v: "`usecols` : seules ces colonnes du fichier sont lues.",
    'sheet_name': lambda v: "`sheet_name` : l'onglet du classeur Excel à lire ou à écrire.",
    'skiprows': lambda v: "`skiprows` : nombre de lignes à sauter en haut du fichier.",
    'nrows': lambda v: "`nrows` : nombre maximum de lignes à lire.",
    'header': lambda v: "`header=None` : le fichier n'a pas de ligne de titres." if v is None else "`header` : numéro de la ligne qui contient les titres de colonnes.",
    'dtype': lambda v: "`dtype` : impose le type des valeurs (texte, entier, décimal…).",
    'encoding': lambda v: "`encoding` : façon dont les accents sont codés dans le fichier.",
    'na_values': lambda v: "`na_values` : textes à considérer comme des cases vides.",
    'errors': lambda v: {'coerce': "`errors='coerce'` : ce qui ne peut pas être converti devient vide (NaN) au lieu de planter.",
                         'ignore': "`errors='ignore'` : en cas de problème, on laisse la valeur telle quelle."}.get(v),
    'subset': lambda v: "`subset` : seules ces colonnes sont regardées.",
    'keep': lambda v: {'first': "`keep='first'` : parmi les doublons, on garde le premier.",
                       'last': "`keep='last'` : parmi les doublons, on garde le dernier.",
                       False: "`keep=False` : tous les doublons sont supprimés."}.get(v),
    'fill_value': lambda v: "`fill_value` : valeur mise dans les cases qui seraient vides.",
    'periods': lambda v: "`periods` : de combien de lignes on se décale (ou combien d'éléments on crée).",
    'min_periods': lambda v: "`min_periods` : nombre minimum de valeurs dans la fenêtre pour calculer un résultat.",
    'numeric_only': lambda v: "`numeric_only=True` : seules les colonnes de nombres sont prises en compte." if v is True else None,
    'as_index': lambda v: "`as_index=False` : les colonnes de regroupement restent des colonnes normales (pas un index)." if v is False else None,
    'ignore_index': lambda v: "`ignore_index=True` : les lignes sont renumérotées 0, 1, 2…" if v is True else None,
    'drop': lambda v: "`drop=True` : l'ancien index est jeté au lieu de devenir une colonne." if v is True else None,
    'suffixes': lambda v: "`suffixes` : terminaisons ajoutées aux colonnes qui portent le même nom des deux côtés.",
    'if_exists': lambda v: {'replace': "`if_exists='replace'` : si la table existe déjà, elle est remplacée.",
                            'append': "`if_exists='append'` : les lignes sont ajoutées à la suite de la table existante.",
                            'fail': "`if_exists='fail'` : erreur si la table existe déjà."}.get(v),
    'use_container_width': lambda v: "`use_container_width=True` : l'élément prend toute la largeur disponible." if v is True else None,
    'weights': lambda v: "`weights` : les poids utilisés pour la moyenne pondérée.",
    'date_format': lambda v: "`date_format` : la façon dont les dates sont écrites dans le fichier (%d jour, %m mois, %Y année).",
    'dayfirst': lambda v: "`dayfirst=True` : les dates sont écrites jour/mois/année." if v is True else None,
    'format': lambda v: f"`format={v!r}` : modèle d'écriture de la date (%Y année, %m mois, %d jour)." if isinstance(v, str) and '%' in v else None,
    'pct': lambda v: "`pct=True` : le rang est exprimé en pourcentage." if v is True else None,
    'normalize': lambda v: "`normalize=True` : résultat en proportions (entre 0 et 1) plutôt qu'en nombres." if v is True else None,
    'right': lambda v: "`right=False` : la borne haute de chaque tranche est exclue." if v is False else None,
    'labels': lambda v: "`labels` : les noms donnés aux tranches (ou les étiquettes à traiter).",
    'bins': lambda v: "`bins` : les bornes (ou le nombre) des tranches.",
    'key': lambda v: None,
}

# --------------------------------------------------------------------------
# Modèles de phrases : méthodes (sur un objet) et fonctions (d'une bibliothèque)
# --------------------------------------------------------------------------
M = {}
F = {}


def _m(*names):
    def deco(f):
        for n in names:
            M[n] = f
        return f
    return deco


def _f(*names):
    def deco(f):
        for n in names:
            F[n] = f
        return f
    return deco


class Args:
    def __init__(self, ex, call, prev=()):
        self.ex = ex
        self.call = call
        self.prev = prev

    def node(self, i=None, kw=None):
        if kw is not None:
            for k in self.call.keywords:
                if k.arg == kw:
                    return k.value
        if i is not None and i < len(self.call.args) and not isinstance(self.call.args[i], ast.Starred):
            return self.call.args[i]
        return None

    def has(self, i=None, kw=None):
        return self.node(i, kw) is not None

    def n(self, i=None, kw=None, default='…'):
        nd = self.node(i, kw)
        return self.ex.noun(nd, True) if nd is not None else default

    def lit(self, i=None, kw=None, default=None):
        nd = self.node(i, kw)
        if nd is None:
            return default
        try:
            return ast.literal_eval(nd)
        except Exception:
            return default

    def cols(self, i=None, kw=None, default='…'):
        nd = self.node(i, kw)
        if nd is None:
            return default
        v = self.lit(i, kw, _MISSING)
        if isinstance(v, str):
            return bt(v)
        if isinstance(v, (list, tuple)) and v and all(isinstance(x, str) for x in v):
            return join_fr([bt(x) for x in v])
        return self.ex.noun(nd, True)

    def fn(self, i=None, kw=None):
        nd = self.node(i, kw)
        return self.ex.fn(nd) if nd is not None else '…'

    @property
    def grp(self):
        if any(p in ('groupby', 'resample') for p in self.prev):
            return ' dans chaque groupe'
        if any(p in ('rolling', 'expanding', 'ewm') for p in self.prev):
            return ' sur chaque fenêtre glissante'
        return ''

    def all_args(self):
        parts = [self.ex.noun(a, True) for a in self.call.args if not isinstance(a, ast.Starred)]
        return join_fr(parts)


def _agg_item(ex, node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return AGG.get(node.value, bt(node.value))
    if isinstance(node, (ast.List, ast.Tuple)):
        return join_fr([_agg_item(ex, e) for e in node.elts])
    c = code_of(node, 40)
    last = c.split('.')[-1]
    return AGG.get(last, bt(c))


def _colref(ex, node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return bt(node.value)
    if isinstance(node, (ast.List, ast.Tuple)) and node.elts and all(isinstance(e, ast.Constant) for e in node.elts):
        return join_fr([bt(e.value) for e in node.elts])
    return ex.noun(node, True)


@_m('agg', 'aggregate')
def m_agg(a):
    nd = a.node(0, 'func')
    if nd is None and a.call.keywords:
        parts = []
        for k in a.call.keywords:
            v = k.value
            if isinstance(v, ast.Tuple) and len(v.elts) == 2:
                parts.append(f"{bt(k.arg)} = {_agg_item(a.ex, v.elts[1])} de {_colref(a.ex, v.elts[0])}")
            elif isinstance(v, ast.Call) and len(v.args) + len(v.keywords) == 2:
                col = v.args[0] if v.args else v.keywords[0].value
                fn = v.args[1] if len(v.args) > 1 else v.keywords[-1].value
                parts.append(f"{bt(k.arg)} = {_agg_item(a.ex, fn)} de {_colref(a.ex, col)}")
            else:
                parts.append(f"{bt(k.arg)} = {a.ex.noun(v, True)}")
        return "calcule" + a.grp + " : " + ' ; '.join(parts)
    if isinstance(nd, ast.Dict):
        parts = [f"{_agg_item(a.ex, v)} de {_colref(a.ex, k)}" for k, v in zip(nd.keys, nd.values) if k is not None]
        return "calcule " + join_fr(parts) + a.grp
    if isinstance(nd, (ast.List, ast.Tuple)):
        return "calcule plusieurs statistiques (" + _agg_item(a.ex, nd) + ")" + a.grp
    if nd is not None:
        return "calcule " + _agg_item(a.ex, nd) + a.grp
    return None


def _mk_agg(name):
    def f(a):
        return f"calcule {AGG[name]}{a.grp}"
    return f


for _n in ('sum', 'mean', 'median', 'min', 'max', 'std', 'var', 'nunique', 'first', 'last', 'prod'):
    M[_n] = _mk_agg(_n)
M['count'] = lambda a: (f"compte combien de fois {a.n(0)} apparaît" if a.has(0) else f"compte les valeurs non vides{a.grp}")
M['size'] = lambda a: f"compte le nombre de lignes{a.grp}"
M['head'] = lambda a: f"garde les {a.n(0, 'n', '5')} premières lignes"
M['tail'] = lambda a: f"garde les {a.n(0, 'n', '5')} dernières lignes"
M['sample'] = lambda a: f"tire {a.n(0, 'n', 'des')} lignes au hasard"
M['copy'] = lambda a: "en fait une copie indépendante (modifier la copie ne touchera pas l'original)"


@_m('sort_values')
def m_sort_values(a):
    by = a.cols(0, 'by', None)
    asc = a.lit(None, 'ascending', True)
    sens = ', du plus grand au plus petit' if asc is False else ', du plus petit au plus grand' if asc is True else ''
    return (f"trie les lignes par {by}" if by else "trie les valeurs") + sens


M['sort_index'] = lambda a: "trie les lignes selon leur index (leurs étiquettes)"
M['groupby'] = lambda a: (f"regroupe les lignes qui ont la même valeur de {a.cols(0, 'by')} "
                          "(rien n'est calculé à ce stade : il faut ensuite dire quoi faire par groupe)")


def _how(a):
    h = a.lit(None, 'how', None)
    return {'left': " — toutes les lignes du tableau de départ sont gardées",
            'inner': " — seules les lignes trouvées des deux côtés sont gardées",
            'outer': " — toutes les lignes des deux tableaux sont gardées",
            'right': " — toutes les lignes du tableau ajouté sont gardées"}.get(h, '')


@_m('merge')
def m_merge(a):
    other = a.n(0, 'right')
    if a.has(None, 'on'):
        key = f"qui ont le même {a.cols(None, 'on')}"
    elif a.has(None, 'left_on'):
        key = f"où {a.cols(None, 'left_on')} (à gauche) correspond à {a.cols(None, 'right_on')} (à droite)"
    else:
        key = "sur leurs colonnes de même nom"
    what = other if other.startswith('les colonnes') else f"les colonnes de {other}"
    return f"colle en face de chaque ligne {what}, en associant les lignes {key}{_how(a)}"


@_m('join')
def m_join(a):
    recv = a.call.func.value
    if isinstance(recv, ast.Constant) and isinstance(recv.value, str):
        return f"colle bout à bout les éléments de {a.n(0)} en un seul texte, séparés par {bt(repr(recv.value))}"
    return f"ajoute les colonnes de {a.n(0, 'other')} en associant les lignes par leur index{_how(a)}"


@_m('drop')
def m_drop(a):
    if a.has(None, 'columns'):
        return f"supprime les colonnes {a.cols(None, 'columns')}"
    if a.lit(None, 'axis') in (1, 'columns') or a.lit(1) == 1:
        return f"supprime les colonnes {a.cols(0, 'labels')}"
    return f"supprime les lignes d'étiquette {a.cols(0, 'index')}"


M['drop_duplicates'] = lambda a: "supprime les lignes en double" + (
    f" (en ne comparant que {a.cols(0, 'subset')})" if a.has(0, 'subset') else '')
M['dropna'] = lambda a: "supprime les lignes qui contiennent des cases vides" + (
    f" dans {a.cols(None, 'subset')}" if a.has(None, 'subset') else '')
M['fillna'] = lambda a: f"remplace les cases vides par {a.n(0, 'value')}"
M['ffill'] = lambda a: "remplit chaque case vide avec la dernière valeur connue au-dessus"
M['bfill'] = lambda a: "remplit chaque case vide avec la prochaine valeur connue en dessous"
M['isna'] = M['isnull'] = lambda a: "repère les cases vides (vrai/faux pour chaque case)"
M['notna'] = M['notnull'] = lambda a: "repère les cases remplies (vrai/faux pour chaque case)"


@_m('rename')
def m_rename(a):
    nd = a.node(None, 'columns') or (a.node(0) if a.lit(None, 'axis') in (1, 'columns') else None)
    if isinstance(nd, ast.Dict):
        parts = [f"{_colref(a.ex, k)} → {_colref(a.ex, v)}" for k, v in zip(nd.keys, nd.values) if k is not None]
        return "renomme les colonnes : " + ', '.join(parts[:6]) + ('…' if len(parts) > 6 else '')
    if nd is not None:
        return f"renomme les colonnes selon {a.ex.noun(nd, True)}"
    return "renomme des lignes ou des colonnes"


M['reset_index'] = lambda a: "renumérote les lignes 0, 1, 2…" + (
    " (l'ancien index est jeté)" if a.lit(None, 'drop') is True else " et transforme l'ancien index en colonne normale")
M['set_index'] = lambda a: f"utilise {a.cols(0, 'keys')} comme étiquette des lignes (index)"


@_m('astype')
def m_astype(a):
    v = a.lit(0, 'dtype', None)
    if isinstance(v, str):
        return f"convertit les valeurs en {TYPES.get(v, bt(v))}"
    nd = a.node(0, 'dtype')
    c = code_of(nd, 30) if nd is not None else '…'
    return f"convertit les valeurs en {TYPES.get(c, bt(c))}"


@_m('apply')
def m_apply(a):
    f = a.fn(0, 'func')
    if a.lit(None, 'axis') in (1, 'columns') or a.lit(1) == 1:
        return f"applique {f} à chaque ligne, une par une (pratique mais lent sur un gros tableau)"
    return f"applique {f} à chaque {'groupe' if 'groupby' in a.prev else 'valeur (ou à chaque colonne)'}"


@_m('map')
def m_map(a):
    nd = a.node(0, 'arg')
    if isinstance(nd, ast.Dict):
        return "remplace chaque valeur selon la table de correspondance " + bt(code_of(nd, 50))
    return f"transforme chaque valeur avec {a.fn(0, 'arg')}"


M['applymap'] = lambda a: f"applique {a.fn(0)} à chaque case du tableau"
M['transform'] = lambda a: (f"calcule {_agg_item(a.ex, a.node(0, 'func')) if a.has(0, 'func') else '…'}{a.grp}, "
                            "puis recopie le résultat sur chaque ligne (le tableau garde sa taille)")
M['query'] = lambda a: f"garde les lignes qui vérifient la condition {a.n(0, 'expr')}"
M['isin'] = lambda a: f"teste, pour chaque valeur, si elle fait partie de {a.n(0, 'values')}"
M['between'] = lambda a: f"teste, pour chaque valeur, si elle est entre {a.n(0, 'left')} et {a.n(1, 'right')}"
M['to_csv'] = lambda a: (f"enregistre le tableau dans le fichier CSV {a.n(0, 'path_or_buf')}" if a.has(0, 'path_or_buf')
                         else "transforme le tableau en texte CSV")
M['to_excel'] = lambda a: f"enregistre le tableau dans le fichier Excel {a.n(0, 'excel_writer')}" + (
    f", onglet {a.n(None, 'sheet_name')}" if a.has(None, 'sheet_name') else '')
M['to_sql'] = lambda a: f"écrit le tableau dans la table SQL {a.n(0, 'name')} de la base {a.n(1, 'con')}"
M['to_parquet'] = lambda a: f"enregistre le tableau dans le fichier Parquet {a.n(0, 'path')}"
M['to_pickle'] = lambda a: f"enregistre l'objet tel quel dans le fichier {a.n(0, 'path')}"
M['to_dict'] = lambda a: "transforme le tableau en dictionnaire Python"
M['to_numpy'] = lambda a: "récupère les valeurs brutes sous forme de tableau NumPy"
M['tolist'] = M['to_list'] = lambda a: "transforme en liste Python"
M['to_frame'] = lambda a: "transforme la colonne en tableau (DataFrame) à une colonne"
M['value_counts'] = lambda a: "compte combien de fois chaque valeur apparaît (la plus fréquente en premier)"
M['unique'] = lambda a: "liste les valeurs distinctes"
M['describe'] = lambda a: "calcule les statistiques de base (nombre, moyenne, écart-type, min, quartiles, max)"
M['info'] = lambda a: "affiche un résumé du tableau : colonnes, types, nombre de valeurs non vides"
M['round'] = lambda a: f"arrondit à {a.n(0, 'decimals', '0')} décimale(s)"
M['abs'] = lambda a: "prend la valeur absolue (enlève le signe)"
M['clip'] = lambda a: f"borne les valeurs entre {a.n(0, 'lower', 'pas de minimum')} et {a.n(1, 'upper', 'pas de maximum')}"
M['cumsum'] = lambda a: f"calcule le cumul ligne après ligne{a.grp}"
M['cumprod'] = lambda a: f"calcule le produit cumulé ligne après ligne{a.grp}"
M['cummax'] = lambda a: f"calcule le plus haut atteint jusqu'à chaque ligne{a.grp}"
M['pct_change'] = lambda a: f"calcule la variation en proportion par rapport à la ligne précédente{a.grp} (0.01 = +1 %)"
M['diff'] = lambda a: f"calcule la différence avec la ligne précédente{a.grp}"
M['shift'] = lambda a: f"décale les valeurs de {a.n(0, 'periods', '1')} ligne(s) vers le bas{a.grp} (pour comparer avec la veille, par exemple)"
M['rank'] = lambda a: f"donne à chaque valeur son rang (1 = la plus petite, sauf `ascending=False`){a.grp}"
M['rolling'] = lambda a: f"prépare une fenêtre glissante de {a.n(0, 'window')} lignes (le calcul vient juste après)"
M['expanding'] = lambda a: "prépare une fenêtre qui grandit depuis la première ligne (le calcul vient juste après)"
M['ewm'] = lambda a: "prépare une moyenne mobile exponentielle (les lignes récentes pèsent plus)"


@_m('resample')
def m_resample(a):
    v = a.lit(0, 'rule', None)
    return f"regroupe les lignes par {FREQ.get(v, bt(v) if v else 'période')} (il faut un index de dates)"


M['quantile'] = lambda a: f"calcule le quantile {a.n(0, 'q', '0.5')} (0.5 = la médiane){a.grp}"
M['corr'] = lambda a: "calcule les corrélations" + (f" avec {a.n(0)}" if a.has(0) else " entre toutes les colonnes de nombres")
M['cov'] = lambda a: "calcule les covariances"
M['nlargest'] = lambda a: f"garde les {a.n(0, 'n')} lignes où {a.cols(1, 'columns', 'la valeur')} est le plus grand"
M['nsmallest'] = lambda a: f"garde les {a.n(0, 'n')} lignes où {a.cols(1, 'columns', 'la valeur')} est le plus petit"
M['idxmax'] = lambda a: "donne l'étiquette de la ligne où la valeur est maximale"
M['idxmin'] = lambda a: "donne l'étiquette de la ligne où la valeur est minimale"
M['where'] = lambda a: f"garde les valeurs là où {a.n(0, 'cond')} et met {a.n(1, 'other', 'du vide (NaN)')} ailleurs"
M['mask'] = lambda a: f"remplace par {a.n(1, 'other', 'du vide (NaN)')} les valeurs là où {a.n(0, 'cond')}"


@_m('assign')
def m_assign(a):
    parts = [f"{bt(k.arg)} = {a.ex.noun(k.value, True)}" for k in a.call.keywords if k.arg]
    return "ajoute ou remplace les colonnes : " + ' ; '.join(parts)


@_m('pivot_table')
def m_pivot_table(a):
    return (f"construit un tableau croisé : une ligne par {a.cols(None, 'index')}"
            + (f", une colonne par {a.cols(None, 'columns')}" if a.has(None, 'columns') else '')
            + f", et dans les cases {_agg_item(a.ex, a.node(None, 'aggfunc')) if a.has(None, 'aggfunc') else 'la moyenne'}"
            + (f" de {a.cols(None, 'values')}" if a.has(None, 'values') else ''))


M['pivot'] = lambda a: (f"réorganise le tableau : une ligne par {a.cols(None, 'index')}, une colonne par "
                        f"{a.cols(None, 'columns')}, avec les valeurs de {a.cols(None, 'values')}")
M['melt'] = lambda a: "passe du format large au format long : les colonnes deviennent des lignes"
M['unstack'] = lambda a: "fait passer un niveau de l'index en colonnes"
M['stack'] = lambda a: "fait passer les colonnes en lignes (niveau d'index supplémentaire)"
M['transpose'] = lambda a: "échange les lignes et les colonnes"
M['iterrows'] = lambda a: "parcourt le tableau ligne par ligne (étiquette, contenu de la ligne)"
M['itertuples'] = lambda a: "parcourt le tableau ligne par ligne"
M['items'] = lambda a: "parcourt les paires (clé, valeur)"
M['keys'] = lambda a: "donne la liste des clés"
M['append'] = lambda a: f"ajoute {a.n(0)} à la fin"
M['extend'] = lambda a: f"ajoute tous les éléments de {a.n(0)} à la fin"
M['insert'] = lambda a: f"insère {a.n(1)} en position {a.n(0)}"
M['pop'] = lambda a: f"retire et renvoie {'l’élément ' + a.n(0) if a.has(0) else 'le dernier élément'}"
M['get'] = lambda a: f"lit la valeur rangée sous {a.n(0)}" + (f", ou {a.n(1)} si elle n'existe pas" if a.has(1) else " (vide si elle n'existe pas)")
M['update'] = lambda a: f"complète ou met à jour avec {a.n(0)}"
M['format'] = lambda a: "insère des valeurs dans le texte, aux emplacements `{}`"
M['split'] = lambda a: f"découpe le texte en morceaux à chaque {a.n(0, 'sep', 'espace')}"
M['strip'] = lambda a: "enlève les espaces au début et à la fin du texte"
M['replace'] = lambda a: f"remplace {a.n(0)} par {a.n(1)}"
M['upper'] = lambda a: "met le texte en majuscules"
M['lower'] = lambda a: "met le texte en minuscules"
M['startswith'] = lambda a: f"teste si le texte commence par {a.n(0)}"
M['endswith'] = lambda a: f"teste si le texte finit par {a.n(0)}"
M['str.contains'] = lambda a: f"teste, pour chaque ligne, si le texte contient {a.n(0, 'pat')}"
M['str.startswith'] = lambda a: f"teste, pour chaque ligne, si le texte commence par {a.n(0, 'pat')}"
M['str.endswith'] = lambda a: f"teste, pour chaque ligne, si le texte finit par {a.n(0, 'pat')}"
M['str.upper'] = lambda a: "met chaque texte en majuscules"
M['str.lower'] = lambda a: "met chaque texte en minuscules"
M['str.strip'] = lambda a: "enlève les espaces au début et à la fin de chaque texte"
M['str.replace'] = lambda a: f"dans chaque texte, remplace {a.n(0, 'pat')} par {a.n(1, 'repl')}"
M['str.split'] = lambda a: f"découpe chaque texte à chaque {a.n(0, 'pat', 'espace')}"
M['str.len'] = lambda a: "compte le nombre de caractères de chaque texte"
M['str.slice'] = lambda a: f"extrait les caractères de la position {a.n(0, 'start', '0')} à {a.n(1, 'stop', 'la fin')}"
M['str.zfill'] = lambda a: f"complète chaque texte avec des zéros à gauche jusqu'à {a.n(0, 'width')} caractères"
M['str.extract'] = lambda a: f"extrait de chaque texte la partie qui correspond au motif {a.n(0, 'pat')}"
M['str.get'] = lambda a: f"prend l'élément n° {a.n(0)} de chaque valeur"
M['dt.strftime'] = lambda a: f"écrit chaque date sous forme de texte au format {a.n(0, 'date_format')}"
M['dt.normalize'] = lambda a: "remet l'heure de chaque date à minuit"
M['dt.to_period'] = lambda a: f"convertit chaque date en période ({FREQ.get(a.lit(0, 'freq'), '…')})"
M['dt.total_seconds'] = lambda a: "convertit chaque durée en secondes"
M['dt.day_name'] = lambda a: "donne le nom du jour de la semaine de chaque date"
M['strftime'] = lambda a: f"écrit la date sous forme de texte au format {a.n(0)}"
M['isoformat'] = lambda a: "écrit la date au format AAAA-MM-JJ"
M['total_seconds'] = lambda a: "convertit la durée en secondes"
M['execute'] = lambda a: f"envoie à la base la requête SQL {a.n(0)}"
M['executemany'] = lambda a: "envoie la même requête SQL pour toute une liste de valeurs"
M['fetchall'] = lambda a: "récupère toutes les lignes du résultat de la requête"
M['fetchone'] = lambda a: "récupère la ligne suivante du résultat de la requête"
M['fetchmany'] = lambda a: f"récupère {a.n(0, 'size', 'quelques')} lignes du résultat de la requête"
M['cursor'] = lambda a: "ouvre un curseur, l'outil qui envoie les requêtes à la base"
M['commit'] = lambda a: "valide définitivement les modifications dans la base"
M['rollback'] = lambda a: "annule les modifications non validées dans la base"
M['close'] = lambda a: "ferme proprement (connexion, fichier ou figure)"
M['plot'] = lambda a: "trace un graphique" + (f" (type {a.n(None, 'kind')})" if a.has(None, 'kind') else '') + (
    f", avec {a.cols(None, 'x')} en horizontal" if a.has(None, 'x') else '') + (
    f" et {a.cols(None, 'y')} en vertical" if a.has(None, 'y') else '')
M['plot.bar'] = M['plot.barh'] = lambda a: "trace un graphique en barres"
M['plot.line'] = lambda a: "trace un graphique en courbes"
M['plot.scatter'] = lambda a: f"trace un nuage de points ({a.cols(None, 'x')} en horizontal, {a.cols(None, 'y')} en vertical)"
M['plot.hist'] = M['hist'] = lambda a: "trace un histogramme (répartition des valeurs)"
M['savefig'] = lambda a: f"enregistre le graphique dans le fichier {a.n(0)}"
M['set_title'] = lambda a: f"donne au graphique le titre {a.n(0)}"
M['set_xlabel'] = lambda a: f"nomme l'axe horizontal {a.n(0)}"
M['set_ylabel'] = lambda a: f"nomme l'axe vertical {a.n(0)}"
M['reshape'] = lambda a: f"réorganise les valeurs en un tableau de forme {a.all_args() or '…'}"
M['flatten'] = M['ravel'] = lambda a: "met toutes les valeurs à plat, sur une seule ligne"
M['dot'] = lambda a: f"calcule le produit matriciel avec {a.n(0)}"
M['argmax'] = lambda a: "donne la position de la plus grande valeur"
M['argmin'] = lambda a: "donne la position de la plus petite valeur"
M['any'] = lambda a: "teste si au moins une valeur est vraie"
M['all'] = lambda a: "teste si toutes les valeurs sont vraies"
M['read'] = lambda a: "lit tout le contenu du fichier"
M['write'] = lambda a: f"écrit {a.n(0)}"
M['json'] = lambda a: "lit la réponse reçue au format JSON (dictionnaires et listes)"
M['raise_for_status'] = lambda a: "déclenche une erreur si le serveur a répondu par un échec"
M['duplicated'] = lambda a: "repère les lignes en double (vrai/faux pour chaque ligne)"
M['explode'] = lambda a: "crée une ligne par élément quand une case contient une liste"
M['pipe'] = lambda a: f"passe le tableau à {a.fn(0)} et récupère son résultat"
M['add_trace'] = lambda a: "ajoute une série au graphique"
M['update_layout'] = lambda a: "règle la mise en forme du graphique (titres, marges, légende…)"
M['strptime'] = lambda a: f"lit le texte {a.n(0)} comme une date écrite au format {a.n(1)}"


# ---- fonctions -------------------------------------------------------------
def _read(kind):
    def f(a):
        s = f"lit le fichier {kind} {a.n(0, 'filepath_or_buffer' if kind == 'CSV' else 'io' if kind == 'Excel' else 'path')}"
        if kind == 'Excel' and a.has(None, 'sheet_name'):
            s += f" (onglet {a.n(None, 'sheet_name')})"
        return s + " et en fait un tableau (DataFrame)"
    return f


F['pandas.read_csv'] = F['pandas.read_table'] = _read('CSV')
F['pandas.read_excel'] = _read('Excel')
F['pandas.read_parquet'] = _read('Parquet')
F['pandas.read_json'] = _read('JSON')
F['pandas.read_pickle'] = _read('pickle')
F['pandas.read_feather'] = _read('Feather')
F['pandas.read_sql'] = F['pandas.read_sql_query'] = lambda a: (
    f"envoie la requête SQL {a.n(0, 'sql')} à la base {a.n(1, 'con')} et récupère le résultat sous forme de tableau")
F['pandas.read_sql_table'] = lambda a: f"lit toute la table SQL {a.n(0, 'table_name')} de la base {a.n(1, 'con')}"
F['pandas.DataFrame'] = lambda a: (f"construit un tableau (DataFrame) à partir de {a.n(0, 'data')}" if a.has(0, 'data')
                                   else "crée un tableau (DataFrame) vide") + (
    f", avec les colonnes {a.cols(None, 'columns')}" if a.has(None, 'columns') else '')
F['pandas.Series'] = lambda a: f"construit une colonne (Series) à partir de {a.n(0, 'data')}"


@_f('pandas.concat')
def f_concat(a):
    if a.lit(None, 'axis') in (1, 'columns'):
        return f"colle côte à côte, en colonnes, les tableaux {a.n(0, 'objs')}"
    return f"empile les uns sous les autres les tableaux {a.n(0, 'objs')}"


@_f('pandas.merge')
def f_merge(a):
    key = f"qui ont le même {a.cols(None, 'on')}" if a.has(None, 'on') else (
        f"où {a.cols(None, 'left_on')} correspond à {a.cols(None, 'right_on')}" if a.has(None, 'left_on')
        else "sur leurs colonnes de même nom")
    return f"réunit {a.n(0, 'left')} et {a.n(1, 'right')} en associant les lignes {key}{_how(a)}"


F['pandas.to_datetime'] = lambda a: f"convertit {a.n(0, 'arg')} en vraies dates (au lieu de texte)"
F['pandas.to_numeric'] = lambda a: f"convertit {a.n(0, 'arg')} en nombres"
F['pandas.date_range'] = lambda a: (f"crée une suite de dates à partir de {a.n(0, 'start')}"
                                    + (f" jusqu'à {a.n(1, 'end')}" if a.has(1, 'end') else '')
                                    + (f" ({a.n(None, 'periods')} dates)" if a.has(None, 'periods') else '')
                                    + (f", une par {FREQ.get(a.lit(None, 'freq'), 'période')}" if a.has(None, 'freq') else ''))
F['pandas.bdate_range'] = lambda a: f"crée la suite des jours ouvrés de {a.n(0, 'start')} à {a.n(1, 'end')}"
F['pandas.pivot_table'] = lambda a: m_pivot_table(Args(a.ex, ast.Call(func=a.call.func, args=[], keywords=a.call.keywords)))
F['pandas.cut'] = lambda a: f"range chaque valeur de {a.n(0, 'x')} dans une tranche (bornes : {a.n(1, 'bins')})"
F['pandas.qcut'] = lambda a: f"découpe {a.n(0, 'x')} en {a.n(1, 'q')} tranches contenant chacune autant de lignes"
F['pandas.isna'] = F['pandas.isnull'] = lambda a: f"teste si {a.n(0)} est vide (NaN)"
F['pandas.notna'] = F['pandas.notnull'] = lambda a: f"teste si {a.n(0)} n'est pas vide"


@_f('pandas.Timestamp')
def f_timestamp(a):
    v = a.lit(0, None, None)
    if v in ('today', 'now'):
        return "prend la date et l'heure de maintenant"
    return f"crée la date {a.all_args()}"


F['pandas.Timestamp.today'] = F['pandas.Timestamp.now'] = lambda a: "prend la date et l'heure de maintenant"
F['pandas.Timedelta'] = lambda a: f"crée une durée ({code_of(a.call, 50).split('(', 1)[-1].rstrip(')')})"
F['pandas.set_option'] = lambda a: f"règle une option d'affichage de pandas ({a.n(0)})"
F['pandas.ExcelWriter'] = lambda a: f"ouvre le fichier Excel {a.n(0)} en écriture (pour y mettre plusieurs onglets)"
F['pandas.melt'] = lambda a: f"passe {a.n(0)} du format large au format long"
F['pandas.crosstab'] = lambda a: f"compte les lignes pour chaque combinaison de {a.n(0)} et {a.n(1)}"
F['pandas.get_dummies'] = lambda a: f"transforme les catégories de {a.n(0)} en colonnes de 0 et de 1"
F['pandas.unique'] = lambda a: f"liste les valeurs distinctes de {a.n(0)}"
F['pandas.offsets.BDay'] = F['pandas.tseries.offsets.BDay'] = lambda a: f"représente {a.n(0, 'n', '1')} jour(s) ouvré(s) à ajouter ou retirer d'une date"

F['numpy.array'] = F['numpy.asarray'] = lambda a: f"transforme {a.n(0)} en tableau NumPy (calculs rapides sur toutes les valeurs d'un coup)"


@_f('numpy.where')
def f_where(a):
    if a.has(1):
        return f"fabrique une série de valeurs : {a.n(1)} là où {a.n(0)}, et {a.n(2)} ailleurs (comme un SI() d'Excel appliqué à toute la colonne)"
    return f"trouve les positions où {a.n(0)}"


F['numpy.select'] = lambda a: (f"choisit une valeur selon plusieurs conditions testées dans l'ordre ({a.n(0, 'condlist')} → "
                               f"{a.n(1, 'choicelist')}), avec {a.n(2, 'default', '0')} par défaut")
F['numpy.arange'] = lambda a: f"crée la suite de nombres {a.all_args()} (début, fin exclue, pas)"
F['numpy.linspace'] = lambda a: f"crée {a.n(2, 'num', '50')} nombres régulièrement espacés entre {a.n(0)} et {a.n(1)}"
F['numpy.zeros'] = lambda a: f"crée un tableau rempli de 0, de taille {a.n(0)}"
F['numpy.ones'] = lambda a: f"crée un tableau rempli de 1, de taille {a.n(0)}"
F['numpy.full'] = lambda a: f"crée un tableau de taille {a.n(0)} rempli de {a.n(1)}"
F['numpy.average'] = lambda a: (f"calcule la moyenne de {a.n(0)} pondérée par {a.n(None, 'weights')}" if a.has(None, 'weights')
                                else f"calcule la moyenne de {a.n(0)}")


def _np_agg(name):
    return lambda a: f"calcule {AGG[name]} de {a.n(0)}"


for _n in ('sum', 'mean', 'median', 'min', 'max', 'std', 'var', 'prod', 'nansum', 'nanmean', 'nanmax', 'nanmin',
           'nanstd', 'nanmedian'):
    F['numpy.' + _n] = _np_agg(_n)


def _np_elem(name):
    return lambda a: f"calcule {ELEM[name]} de {a.n(0)}, valeur par valeur"


for _n in ELEM:
    F['numpy.' + _n] = _np_elem(_n)
F['numpy.round'] = F['numpy.around'] = lambda a: f"arrondit {a.n(0)} à {a.n(1, 'decimals', '0')} décimale(s)"
F['numpy.power'] = lambda a: f"élève {a.n(0)} à la puissance {a.n(1)}"
F['numpy.maximum'] = lambda a: f"prend, valeur par valeur, la plus grande entre {a.n(0)} et {a.n(1)}"
F['numpy.minimum'] = lambda a: f"prend, valeur par valeur, la plus petite entre {a.n(0)} et {a.n(1)}"
F['numpy.clip'] = lambda a: f"borne les valeurs de {a.n(0)} entre {a.n(1)} et {a.n(2)}"
F['numpy.diff'] = lambda a: f"calcule les écarts entre valeurs successives de {a.n(0)}"
F['numpy.percentile'] = lambda a: f"calcule le {a.n(1)}ᵉ centile de {a.n(0)}"
F['numpy.quantile'] = lambda a: f"calcule le quantile {a.n(1)} de {a.n(0)}"
F['numpy.sort'] = lambda a: f"trie les valeurs de {a.n(0)}"
F['numpy.argsort'] = lambda a: f"donne l'ordre des positions qui trierait {a.n(0)}"
F['numpy.unique'] = lambda a: f"liste les valeurs distinctes de {a.n(0)}"
F['numpy.dot'] = F['numpy.matmul'] = lambda a: f"calcule le produit matriciel de {a.n(0)} et {a.n(1)}"
F['numpy.concatenate'] = lambda a: f"met bout à bout les tableaux {a.n(0)}"
F['numpy.vstack'] = lambda a: f"empile verticalement les tableaux {a.n(0)}"
F['numpy.hstack'] = F['numpy.column_stack'] = lambda a: f"colle côte à côte les tableaux {a.n(0)}"
F['numpy.interp'] = lambda a: (f"interpole : estime la valeur en {a.n(0)} à partir des points connus "
                               f"(abscisses {a.n(1)}, valeurs {a.n(2)}) — pour estimer une valeur entre deux mesures")
F['numpy.polyfit'] = lambda a: f"ajuste un polynôme de degré {a.n(2)} sur les points ({a.n(0)}, {a.n(1)})"
F['numpy.corrcoef'] = lambda a: f"calcule la corrélation entre {a.all_args()}"
F['numpy.cov'] = lambda a: f"calcule la covariance de {a.all_args()}"
F['numpy.busday_count'] = lambda a: f"compte les jours ouvrés entre {a.n(0)} et {a.n(1)}"
F['numpy.nan_to_num'] = lambda a: f"remplace les vides (NaN) de {a.n(0)} par 0"
F['numpy.random.seed'] = lambda a: "fixe le hasard pour obtenir les mêmes tirages à chaque exécution"
F['numpy.random.rand'] = F['numpy.random.random'] = lambda a: "tire des nombres au hasard entre 0 et 1"
F['numpy.random.randn'] = lambda a: "tire des nombres au hasard selon une loi normale (moyenne 0, écart-type 1)"
F['numpy.random.normal'] = lambda a: f"tire des nombres au hasard selon une loi normale (moyenne {a.n(0, 'loc', '0')}, écart-type {a.n(1, 'scale', '1')})"
F['numpy.random.randint'] = lambda a: f"tire des entiers au hasard entre {a.n(0)} et {a.n(1, 'high', '…')}"
F['numpy.random.choice'] = lambda a: f"tire au hasard parmi {a.n(0)}"
F['numpy.random.default_rng'] = lambda a: "crée un générateur de nombres aléatoires"
F['numpy.reshape'] = lambda a: f"réorganise {a.n(0)} en tableau de forme {a.n(1)}"
F['numpy.isclose'] = lambda a: f"teste si {a.n(0)} et {a.n(1)} sont presque égaux"
F['numpy.count_nonzero'] = lambda a: f"compte les valeurs non nulles (ou vraies) de {a.n(0)}"
F['numpy.argmax'] = lambda a: f"donne la position de la plus grande valeur de {a.n(0)}"
F['numpy.argmin'] = lambda a: f"donne la position de la plus petite valeur de {a.n(0)}"
F['numpy.datetime64'] = lambda a: f"crée la date {a.n(0)} au format NumPy"
F['numpy.linalg.inv'] = lambda a: f"inverse la matrice {a.n(0)}"
F['numpy.linalg.solve'] = lambda a: f"résout le système d'équations {a.n(0)} · x = {a.n(1)}"

F['print'] = lambda a: f"affiche {a.all_args() or 'une ligne vide'} à l'écran (dans la console)"
F['len'] = lambda a: f"compte le nombre d'éléments de {a.n(0)} (pour un tableau : le nombre de lignes)"
F['range'] = lambda a: f"crée la suite d'entiers {a.all_args()} (fin exclue)"
F['sum'] = lambda a: f"additionne les éléments de {a.n(0)}"
F['min'] = lambda a: f"prend le plus petit parmi {a.all_args()}"
F['max'] = lambda a: f"prend le plus grand parmi {a.all_args()}"
F['round'] = lambda a: f"arrondit {a.n(0)} à {a.n(1, 'ndigits', '0')} décimale(s)"
F['abs'] = lambda a: f"prend la valeur absolue de {a.n(0)}"
F['sorted'] = lambda a: f"renvoie les éléments de {a.n(0)} triés" + (" du plus grand au plus petit" if a.lit(None, 'reverse') is True else '')
F['enumerate'] = lambda a: f"numérote les éléments de {a.n(0)} (0, 1, 2…)"
F['zip'] = lambda a: f"associe un à un les éléments de {a.all_args()}"
F['int'] = lambda a: f"convertit {a.n(0)} en nombre entier"
F['float'] = lambda a: f"convertit {a.n(0)} en nombre décimal"
F['str'] = lambda a: f"convertit {a.n(0)} en texte"
F['list'] = lambda a: f"transforme {a.n(0)} en liste" if a.has(0) else "crée une liste vide"
F['dict'] = lambda a: f"construit un dictionnaire à partir de {a.n(0)}" if a.has(0) else "crée un dictionnaire"
F['set'] = lambda a: f"garde les valeurs distinctes de {a.n(0)}" if a.has(0) else "crée un ensemble vide"
F['tuple'] = lambda a: f"transforme {a.n(0)} en tuple (liste non modifiable)"
F['isinstance'] = lambda a: f"teste si {a.n(0)} est de type {a.n(1)}"
F['type'] = lambda a: f"donne le type de {a.n(0)}"
F['input'] = lambda a: "attend que l'utilisateur tape quelque chose au clavier"
F['any'] = lambda a: f"teste si au moins un élément de {a.n(0)} est vrai"
F['all'] = lambda a: f"teste si tous les éléments de {a.n(0)} sont vrais"
F['map'] = lambda a: f"applique {a.fn(0)} à chaque élément de {a.n(1)}"
F['filter'] = lambda a: f"garde les éléments de {a.n(1)} pour lesquels {a.fn(0)} est vrai"
F['getattr'] = lambda a: f"lit l'attribut {a.n(1)} de {a.n(0)}"
F['exit'] = F['quit'] = F['sys.exit'] = lambda a: "arrête le programme ici"


@_f('open')
def f_open(a):
    mode = a.lit(1, 'mode', 'r')
    what = {'r': 'en lecture', 'w': 'en écriture (le contenu existant est effacé)', 'a': 'pour ajouter à la fin',
            'rb': 'en lecture (binaire)', 'wb': 'en écriture (binaire)'}.get(mode, f"en mode {mode!r}")
    return f"ouvre le fichier {a.n(0)} {what}"


F['datetime.datetime.now'] = F['datetime.datetime.today'] = lambda a: "prend la date et l'heure de maintenant"
F['datetime.date.today'] = lambda a: "prend la date d'aujourd'hui"
F['datetime.datetime.strptime'] = lambda a: f"lit le texte {a.n(0)} comme une date écrite au format {a.n(1)}"
F['datetime.timedelta'] = lambda a: f"crée une durée ({code_of(a.call, 50).split('(', 1)[-1].rstrip(')')})"
F['datetime.datetime'] = F['datetime.date'] = lambda a: f"crée la date {a.all_args()} (année, mois, jour)"
F['os.path.join'] = lambda a: f"assemble un chemin de fichier à partir de {a.all_args()}"
F['os.path.exists'] = lambda a: f"teste si le fichier ou dossier {a.n(0)} existe"
F['os.listdir'] = lambda a: f"liste les fichiers du dossier {a.n(0, None, 'courant')}"
F['os.getcwd'] = lambda a: "donne le dossier de travail actuel"
F['os.makedirs'] = F['os.mkdir'] = lambda a: f"crée le dossier {a.n(0)}"
F['os.getenv'] = F['os.environ.get'] = lambda a: f"lit la variable d'environnement {a.n(0)} (un réglage de la machine, souvent un mot de passe ou une adresse)"
F['pathlib.Path'] = lambda a: f"représente le chemin de fichier {a.n(0)}"
F['glob.glob'] = lambda a: f"liste les fichiers dont le nom ressemble à {a.n(0)}"
F['json.load'] = lambda a: f"lit le fichier JSON {a.n(0)} et le transforme en dictionnaires et listes"
F['json.loads'] = lambda a: f"transforme le texte JSON {a.n(0)} en dictionnaires et listes"
F['json.dump'] = lambda a: f"écrit {a.n(0)} au format JSON dans le fichier {a.n(1)}"
F['json.dumps'] = lambda a: f"transforme {a.n(0)} en texte JSON"
F['time.sleep'] = lambda a: f"met le programme en pause {a.n(0)} seconde(s)"
F['time.time'] = lambda a: "lit l'heure actuelle en secondes (pour chronométrer)"
F['warnings.filterwarnings'] = F['warnings.simplefilter'] = lambda a: "règle l'affichage des avertissements (souvent pour les masquer)"
F['logging.basicConfig'] = lambda a: "règle le journal du programme (niveau de détail, format)"
F['logging.getLogger'] = lambda a: "récupère le journal du programme, pour y écrire des messages"
F['math.sqrt'] = lambda a: f"calcule la racine carrée de {a.n(0)}"
F['math.log'] = lambda a: f"calcule le logarithme de {a.n(0)}"
F['math.exp'] = lambda a: f"calcule l'exponentielle de {a.n(0)}"

_DB = "ouvre une connexion à la base de données {x}"
F['sqlite3.connect'] = lambda a: f"ouvre une connexion à la base SQLite {a.n(0)} (une base de données contenue dans un simple fichier)"
for _n in ('pyodbc.connect', 'psycopg2.connect', 'cx_Oracle.connect', 'oracledb.connect', 'pymssql.connect',
           'snowflake.connector.connect', 'mysql.connector.connect', 'pymysql.connect', 'duckdb.connect',
           'teradatasql.connect', 'ibm_db.connect'):
    F[_n] = lambda a: "ouvre une connexion à la base de données (adresse, identifiants…)"
F['sqlalchemy.create_engine'] = lambda a: f"prépare l'accès à la base de données décrite par {a.n(0)}"
F['sqlalchemy.text'] = lambda a: f"emballe la requête SQL {a.n(0)} pour l'envoyer à la base"
F['requests.get'] = lambda a: f"interroge l'adresse web {a.n(0)} et récupère la réponse"
F['requests.post'] = lambda a: f"envoie des données à l'adresse web {a.n(0)} et récupère la réponse"

F['matplotlib.pyplot.figure'] = lambda a: "crée une nouvelle figure (la feuille sur laquelle on dessine)"
F['matplotlib.pyplot.subplots'] = lambda a: "crée une figure et ses zones de dessin (axes)"
F['matplotlib.pyplot.plot'] = lambda a: f"trace une courbe avec {a.all_args()}"
F['matplotlib.pyplot.bar'] = lambda a: f"trace des barres ({a.n(0)} en horizontal, {a.n(1)} en hauteur)"
F['matplotlib.pyplot.scatter'] = lambda a: f"trace un nuage de points ({a.n(0)} en horizontal, {a.n(1)} en vertical)"
F['matplotlib.pyplot.hist'] = lambda a: f"trace l'histogramme de {a.n(0)} (répartition des valeurs)"
F['matplotlib.pyplot.title'] = lambda a: f"donne au graphique le titre {a.n(0)}"
F['matplotlib.pyplot.xlabel'] = lambda a: f"nomme l'axe horizontal {a.n(0)}"
F['matplotlib.pyplot.ylabel'] = lambda a: f"nomme l'axe vertical {a.n(0)}"
F['matplotlib.pyplot.legend'] = lambda a: "affiche la légende du graphique"
F['matplotlib.pyplot.grid'] = lambda a: "affiche une grille de fond"
F['matplotlib.pyplot.show'] = lambda a: "affiche le graphique à l'écran"
F['matplotlib.pyplot.savefig'] = lambda a: f"enregistre le graphique dans le fichier {a.n(0)}"
F['matplotlib.pyplot.tight_layout'] = lambda a: "resserre automatiquement les marges du graphique"
F['matplotlib.pyplot.axhline'] = lambda a: f"trace une ligne horizontale à la hauteur {a.n(0, 'y')}"
F['matplotlib.pyplot.axvline'] = lambda a: f"trace une ligne verticale à la position {a.n(0, 'x')}"
F['matplotlib.pyplot.xticks'] = lambda a: "règle les graduations de l'axe horizontal"
F['matplotlib.pyplot.close'] = lambda a: "ferme la figure pour libérer la mémoire"


def _px(kind):
    def f(a):
        s = f"prépare {kind} à partir de {a.n(0, 'data_frame')}"
        if a.has(None, 'x'):
            s += f" : {a.cols(None, 'x')} en horizontal"
        if a.has(None, 'y'):
            s += f", {a.cols(None, 'y')} en vertical"
        if a.has(None, 'color'):
            s += f", une couleur par {a.cols(None, 'color')}"
        return s
    return f


for _n, _k in (('line', 'un graphique en courbes'), ('bar', 'un graphique en barres'), ('scatter', 'un nuage de points'),
               ('area', 'un graphique en aires'), ('histogram', 'un histogramme'), ('box', 'des boîtes à moustaches'),
               ('pie', 'un camembert')):
    F['plotly.express.' + _n] = _px(_k)

_ST = {
    'title': lambda a: f"affiche le grand titre {a.n(0, 'body')} en haut de la page",
    'header': lambda a: f"affiche le titre de section {a.n(0, 'body')}",
    'subheader': lambda a: f"affiche le sous-titre {a.n(0, 'body')}",
    'write': lambda a: f"affiche {a.all_args() or '…'} sur la page (texte, nombre ou tableau : Streamlit s'adapte)",
    'markdown': lambda a: f"affiche le texte mis en forme {a.n(0, 'body')}",
    'text': lambda a: f"affiche le texte brut {a.n(0, 'body')}",
    'caption': lambda a: f"affiche la petite légende {a.n(0, 'body')}",
    'code': lambda a: "affiche un bloc de code",
    'metric': lambda a: f"affiche un gros chiffre clé : {a.n(0, 'label')} = {a.n(1, 'value')}" + (
        f", avec la variation {a.n(2, 'delta')}" if a.has(2, 'delta') else ''),
    'dataframe': lambda a: f"affiche le tableau {a.n(0, 'data')} (triable, avec ascenseur)",
    'data_editor': lambda a: f"affiche le tableau {a.n(0, 'data')} en mode modifiable et renvoie la version modifiée",
    'table': lambda a: f"affiche le tableau {a.n(0, 'data')} en entier, sans ascenseur",
    'json': lambda a: f"affiche {a.n(0)} sous forme d'arborescence",
    'line_chart': lambda a: f"trace un graphique en courbes à partir de {a.n(0, 'data')}",
    'bar_chart': lambda a: f"trace un graphique en barres à partir de {a.n(0, 'data')}",
    'area_chart': lambda a: f"trace un graphique en aires à partir de {a.n(0, 'data')}",
    'scatter_chart': lambda a: f"trace un nuage de points à partir de {a.n(0, 'data')}",
    'plotly_chart': lambda a: f"affiche le graphique Plotly {a.n(0, 'figure_or_data')}",
    'pyplot': lambda a: "affiche le graphique Matplotlib" + (f" {a.n(0, 'fig')}" if a.has(0, 'fig') else ''),
    'altair_chart': lambda a: f"affiche le graphique Altair {a.n(0)}",
    'selectbox': lambda a: f"affiche une liste déroulante {a.n(0, 'label')} (choix parmi {a.n(1, 'options')}) et renvoie le choix de l'utilisateur",
    'multiselect': lambda a: f"affiche une liste à choix multiples {a.n(0, 'label')} (parmi {a.n(1, 'options')}) et renvoie la liste des choix",
    'radio': lambda a: f"affiche des boutons radio {a.n(0, 'label')} (un seul choix parmi {a.n(1, 'options')}) et renvoie le choix",
    'slider': lambda a: f"affiche un curseur {a.n(0, 'label')} (de {a.n(1, 'min_value')} à {a.n(2, 'max_value')}) et renvoie la valeur choisie",
    'select_slider': lambda a: f"affiche un curseur {a.n(0, 'label')} à valeurs prédéfinies et renvoie le choix",
    'number_input': lambda a: f"affiche une case pour saisir un nombre ({a.n(0, 'label')}) et renvoie ce nombre",
    'text_input': lambda a: f"affiche une case pour saisir un texte ({a.n(0, 'label')}) et renvoie ce texte",
    'text_area': lambda a: f"affiche une grande zone de texte ({a.n(0, 'label')}) et renvoie son contenu",
    'date_input': lambda a: f"affiche un sélecteur de date ({a.n(0, 'label')}) et renvoie la date choisie",
    'checkbox': lambda a: f"affiche une case à cocher {a.n(0, 'label')} et renvoie vrai si elle est cochée",
    'toggle': lambda a: f"affiche un interrupteur {a.n(0, 'label')} et renvoie vrai s'il est activé",
    'button': lambda a: f"affiche un bouton {a.n(0, 'label')} et renvoie vrai au moment où on clique dessus",
    'download_button': lambda a: f"affiche un bouton {a.n(0, 'label')} qui télécharge un fichier",
    'file_uploader': lambda a: f"affiche une zone pour déposer un fichier ({a.n(0, 'label')}) et renvoie ce fichier (rien tant qu'aucun n'est déposé)",
    'columns': lambda a: f"découpe la page en {a.n(0, 'spec')} colonnes côte à côte",
    'tabs': lambda a: f"crée des onglets {a.n(0, 'tabs')}",
    'expander': lambda a: f"crée un volet dépliable intitulé {a.n(0, 'label')}",
    'container': lambda a: "crée une zone dans laquelle regrouper des éléments",
    'form': lambda a: "crée un formulaire : rien n'est envoyé tant qu'on n'a pas cliqué sur son bouton",
    'form_submit_button': lambda a: f"affiche le bouton {a.n(0, 'label', 'Envoyer')} qui valide le formulaire",
    'set_page_config': lambda a: "règle la page (titre de l'onglet, icône, mise en page large…)",
    'spinner': lambda a: f"affiche un message d'attente {a.n(0, 'text', '')} pendant le calcul",
    'success': lambda a: f"affiche le message vert {a.n(0, 'body')}",
    'info': lambda a: f"affiche le message d'information {a.n(0, 'body')}",
    'warning': lambda a: f"affiche l'avertissement {a.n(0, 'body')}",
    'error': lambda a: f"affiche le message d'erreur rouge {a.n(0, 'body')}",
    'stop': lambda a: "arrête ici l'exécution du dashboard",
    'rerun': lambda a: "relance tout le script depuis le début",
    'divider': lambda a: "trace une ligne de séparation",
    'empty': lambda a: "réserve un emplacement à remplir plus tard",
    'progress': lambda a: "affiche une barre de progression",
    'image': lambda a: f"affiche l'image {a.n(0)}",
    'cache_data': lambda a: "garde en mémoire le résultat de la fonction pour ne pas la recalculer à chaque rechargement",
    'cache_resource': lambda a: "garde en mémoire un objet coûteux (une connexion, par exemple) entre deux rechargements",
}
for _n, _fn in _ST.items():
    F['streamlit.' + _n] = _fn
ST_NAMES = set(_ST)

F['xbbg.blp.bdp'] = lambda a: f"demande à Bloomberg la valeur actuelle des champs {a.n(1, 'flds')} pour {a.n(0, 'tickers')}"
F['xbbg.blp.bdh'] = lambda a: f"demande à Bloomberg l'historique des champs {a.n(1, 'flds')} pour {a.n(0, 'tickers')}"
F['xbbg.blp.bds'] = lambda a: f"demande à Bloomberg une liste de données ({a.n(1, 'flds')}) pour {a.n(0, 'tickers')}"
F['xlwings.Book'] = lambda a: f"ouvre le classeur Excel {a.n(0, None, 'actif')}"
F['openpyxl.load_workbook'] = lambda a: f"ouvre le classeur Excel {a.n(0)}"


# --------------------------------------------------------------------------
# L'explicateur
# --------------------------------------------------------------------------
def _prec(n):
    op = type(n.op)
    if op in (ast.BitOr, ast.BitXor):
        return 0
    if op is ast.BitAnd:
        return 1
    if op in (ast.Add, ast.Sub):
        return 3
    if op is ast.Pow:
        return 5
    return 4


class Explainer:
    def __init__(self, tree, kb, libs, avail, project=None, me=None, names=None):
        self.alias = collect_aliases(tree)
        self.project = project or {}      # index des fichiers du projet (voir project_index)
        self.me = me                      # le nom de ce fichier dans le projet
        self.names = names or []
        self.ext = {}                     # nom importé d'un autre fichier -> {'file', 'kind', 'line', 'name'}
        self.ext_mods = {}                # nom local d'un module du projet -> son fichier
        self.kb = kb or {}
        self.libs = libs or {}
        self.avail = avail or {}
        self.funcs = {}
        self.classes = {}
        self.cinfo = {}       # classe -> ses parentes, ses méthodes (nom -> ligne), ses attributs
        self.obj_cls = {}     # variable -> classe de l'objet qu'elle contient (quand c'est écrit en clair : v = Velo(...))
        for n in ast.walk(tree):
            if isinstance(n, ast.ClassDef):
                self.classes.setdefault(n.name, n.lineno)
                self._class_info(n)
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if getattr(n, '_dk_cls', None) is None:
                    self.funcs.setdefault(n.name, n.lineno)
            elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                c = self._made_by(n.value)
                if c is not None:
                    self.obj_cls.setdefault(n.targets[0].id, c)
        if self.project and me is not None:
            self._link_project(tree)
        self.has_st = any(v == 'streamlit' or v.startswith('streamlit.') for v in self.alias.values())
        self.terms = []
        self.notes = []
        self.sql = []

    # ---- autres fichiers du projet ----
    def _link_project(self, tree):
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    f = resolve_module(self.names, self.me, a.name, 0)
                    if f is not None and (a.asname or '.' not in a.name):
                        self.ext_mods[a.asname or a.name] = f
            elif isinstance(n, ast.ImportFrom):
                f = resolve_module(self.names, self.me, n.module or '', n.level or 0)
                for a in n.names:
                    local = a.asname or a.name
                    info = self.project.get(f) if f is not None else None
                    if info is None or (a.name not in info['funcs'] and a.name not in info['classes'] and a.name not in info['consts']):
                        sub = resolve_module(self.names, self.me, ((n.module + '.') if n.module else '') + a.name, n.level or 0)
                        if sub is not None:
                            self.ext_mods[local] = sub
                            continue
                    if info is None:
                        continue
                    if a.name in info['funcs']:
                        self.ext[local] = {'file': f, 'kind': 'func', 'line': info['funcs'][a.name], 'name': a.name}
                    elif a.name in info['classes']:
                        self.ext[local] = {'file': f, 'kind': 'class', 'line': info['classes'][a.name]['line'], 'name': a.name}
                        self.classes.setdefault(local, info['classes'][a.name]['line'])
                        self.cinfo.setdefault(local, info['classes'][a.name])
                        # ses classes parentes, pour retrouver les méthodes héritées
                        for cn in info['classes'].keys():
                            self.cinfo.setdefault(cn, info['classes'][cn])
                    elif a.name in info['consts']:
                        self.ext[local] = {'file': f, 'kind': 'const', 'line': 0, 'name': a.name}
        for local in self.ext_mods.keys():
            info = self.project.get(self.ext_mods[local])
            if info is not None:
                for cn in info['classes'].keys():
                    self.cinfo.setdefault(cn, info['classes'][cn])
        # objets fabriqués à partir d'une classe importée : v = Velo(...)
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                c = self._made_by(n.value)
                if c is not None:
                    self.obj_cls.setdefault(n.targets[0].id, c)

    def where(self, cls, line):
        """« ligne N », ou « fichier x.py, ligne N » quand la classe est écrite dans un autre fichier."""
        f = (self.cinfo.get(cls) or {}).get('file')
        if f is not None and f != self.me:
            return f"fichier {bt(f)}, ligne {line}"
        return f"ligne {line}"

    def mod_call(self, n):
        """module.fonction(...) ou module.Classe(...), quand le module est un autre fichier du projet."""
        f = n.func
        if not (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in self.ext_mods):
            return None
        file = self.ext_mods[f.value.id]
        info = self.project.get(file)
        if info is None:
            return None
        args = Args(self, n).all_args()
        kws = [f"{k.arg} = {self.noun(k.value, True)}" for k in n.keywords if k.arg]
        allargs = join_fr(([args] if args else []) + kws)
        tail = f" avec {allargs}" if allargs else ''
        if f.attr in info['funcs']:
            return f"appelle la fonction {bt(f.attr)} du fichier {bt(file)} (ligne {info['funcs'][f.attr]}){tail}"
        if f.attr in info['classes']:
            return f"fabrique un objet {bt(f.attr)} (classe du fichier {bt(file)}, ligne {info['classes'][f.attr]['line']}){tail}"
        return f"appelle {bt(code_of(f, 50) + '()')}, défini dans le fichier {bt(file)}{tail}"

    # ---- classes et objets ----
    def _class_info(self, n):
        methods = {}
        kinds = {}
        attrs = []
        fields = []
        consts = []
        for b in n.body:
            if isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
                b._dk_cls = n.name
                methods.setdefault(b.name, b.lineno)
                decos = [code_of(d.func if isinstance(d, ast.Call) else d, 40) for d in b.decorator_list]
                kind = 'méthode'
                for d in decos:
                    last = d.split('.')[-1]
                    if last in ('property', 'cached_property'):
                        kind = 'propriété'
                    elif last == 'setter':
                        kind = 'écriture'
                    elif last == 'staticmethod':
                        kind = 'statique'
                    elif last == 'classmethod':
                        kind = 'de classe'
                    elif last == 'abstractmethod' and kind == 'méthode':
                        kind = 'abstraite'
                if kind != 'écriture' or b.name not in kinds:
                    kinds[b.name] = kind
                for x in ast.walk(b):
                    x._dk_in = n.name
                    if isinstance(x, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                        tgs = x.targets if isinstance(x, ast.Assign) else [x.target]
                        for t in tgs:
                            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == 'self' and t.attr not in attrs:
                                attrs.append(t.attr)
            elif isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name):
                fields.append(b.target.id)
                b._dk_cbody = n.name
            elif isinstance(b, ast.Assign):
                b._dk_cbody = n.name
                for t in b.targets:
                    if isinstance(t, ast.Name):
                        consts.append(t.id)
        bases = [code_of(b, 30) for b in n.bases]
        decos = [code_of(d.func if isinstance(d, ast.Call) else d, 40).split('.')[-1] for d in n.decorator_list]
        self.cinfo[n.name] = {'name': n.name, 'line': n.lineno, 'bases': bases, 'methods': methods, 'kinds': kinds,
                              'attrs': attrs, 'fields': fields, 'consts': consts, 'decos': decos}

    def _made_by(self, v):
        """La classe de l'objet fabriqué par cette expression, si elle se lit directement : Velo(...), Velo.creer(...)."""
        if isinstance(v, ast.Call):
            f = v.func
            if isinstance(f, ast.Name) and f.id in self.classes:
                return f.id
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in self.classes:
                k = self.cinfo[f.value.id]['kinds'].get(f.attr)
                if k == 'de classe':
                    return f.value.id
        return None

    def find_method(self, cls, name, skip_own=False):
        """Où est écrite la méthode `name` pour un objet de classe `cls` : (classe, ligne), en remontant les parentes."""
        seen = []
        todo = [cls]
        first = True
        i = 0
        while i < len(todo):
            c = todo[i]
            i += 1
            if c in seen or c not in self.cinfo:
                continue
            seen.append(c)
            info = self.cinfo[c]
            if name in info['methods'] and not (first and skip_own):
                return c, info['methods'][name]
            first = False
            for b in info['bases']:
                todo.append(b.split('[')[0].split('.')[-1])
        return None, None

    def parent_of(self, cls):
        info = self.cinfo.get(cls)
        if info is None or not info['bases']:
            return None
        return info['bases'][0]

    def recv_class(self, recv):
        """La classe de l'objet à gauche du point, quand on peut la lire dans le code."""
        if isinstance(recv, ast.Name):
            if recv.id in ('self', 'cls'):
                return getattr(recv, '_dk_in', None)
            if recv.id in self.obj_cls:
                return self.obj_cls[recv.id]
            return None
        c = self._made_by(recv)
        if c is not None:
            return c
        return None

    def user_method(self, name, call, cur_cls=None):
        """Phrase pour l'appel d'une méthode écrite dans ce code, ou None si ce n'en est pas une."""
        recv = call.func.value
        if isinstance(recv, ast.Attribute) and recv.attr in ACCESSORS:
            return None
        a = Args(self, call)
        args = a.all_args()
        kws = [f"{k.arg} = {self.noun(k.value, True)}" for k in call.keywords if k.arg]
        allargs = join_fr(([args] if args else []) + kws)
        tail = f" avec {allargs}" if allargs else ''
        # super().methode(...)
        if isinstance(recv, ast.Call) and isinstance(recv.func, ast.Name) and recv.func.id == 'super':
            here = getattr(call, '_dk_in', None)
            where, line = self.find_method(here, name, True) if here else (None, None)
            par = where or (self.parent_of(here) if here else None)
            whom = f" ({bt(par)})" if par else ''
            if name == '__init__':
                return f"appelle le constructeur de la classe parente{whom}{tail}, pour qu'elle prépare sa part de l'objet"
            return f"appelle la version de {bt(name)} écrite dans la classe parente{whom}{tail}"
        # Classe.methode(...)
        if isinstance(recv, ast.Name) and recv.id in self.classes and recv.id not in self.obj_cls:
            where, line = self.find_method(recv.id, name)
            if where is None:
                return None
            kind = self.cinfo[where]['kinds'].get(name)
            if kind == 'de classe':
                return f"appelle {bt(recv.id + '.' + name)}, une méthode de classe (ligne {line}) : elle s'appelle sur la classe elle-même{tail}"
            if kind == 'statique':
                return f"appelle {bt(recv.id + '.' + name)}, une fonction rangée dans la classe {bt(where)} (ligne {line}){tail}"
            return f"appelle la méthode {bt(name)} de la classe {bt(where)} (ligne {line}){tail}"
        cls = cur_cls or self.recv_class(recv)
        if cls is None:
            # pas de classe lisible : on ne tranche que si ce nom n'existe que dans ce code
            owners = [c for c in self.cinfo.keys() if name in self.cinfo[c]['methods']]
            if not owners or name in M or ('.' + name) in self.kb or name.startswith('__'):
                return None
            where = owners[0]
            line = self.cinfo[where]['methods'][name]
            more = '' if len(owners) == 1 else f" ou d'une autre classe qui a une méthode du même nom"
            return f"appelle sa méthode {bt(name)} (classe {bt(where)}{more}, ligne {line}){tail}"
        where, line = self.find_method(cls, name)
        if where is None:
            return None
        whose = "sa propre méthode" if isinstance(recv, ast.Name) and recv.id == 'self' else "sa méthode"
        src = f"classe {bt(where)}, {self.where(where, line)}" if where == cls else f"héritée de {bt(where)}, {self.where(where, line)}"
        return f"appelle {whose} {bt(name)} ({src}){tail}"

    # ---- outils ----
    def qual(self, node):
        return qual_of(node, self.alias)

    def term(self, key):
        if key in self.kb and key not in self.terms:
            self.terms.append(key)

    def fn(self, node):
        if isinstance(node, ast.Lambda):
            args = join_fr([bt(a.arg) for a in node.args.args]) or 'rien'
            return f"la mini-fonction {bt(code_of(node, 60))} (à partir de {args}, elle calcule {self.noun(node.body, True)})"
        if isinstance(node, ast.Name):
            if node.id in self.funcs:
                return f"ta fonction {bt(node.id)} (définie ligne {self.funcs[node.id]})"
            return f"la fonction {bt(node.id)}"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return AGG.get(node.value, bt(node.value))
        c = code_of(node, 50)
        last = c.split('.')[-1]
        if last in AGG and '(' not in c:
            return f"{AGG[last]} ({bt(c)})"
        return f"la fonction {bt(c)}"

    def is_cond(self, n):
        if isinstance(n, (ast.Compare, ast.BoolOp)):
            return True
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.BitAnd, ast.BitOr)):
            return True
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.Invert, ast.Not)):
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            name = n.func.attr
            recv = n.func.value
            if isinstance(recv, ast.Attribute) and recv.attr in ACCESSORS:
                name = recv.attr + '.' + name
            return name in CONDM
        return False

    def noun(self, n, short=False):
        try:
            return self._noun(n, short)
        except Exception:
            return bt(code_of(n))

    def _noun(self, n, short):
        if n is None:
            return '…'
        if isinstance(n, ast.Constant):
            v = n.value
            if v is None:
                return 'rien (`None`)'
            if v is True:
                return 'vrai (`True`)'
            if v is False:
                return 'faux (`False`)'
            if isinstance(v, str):
                s = v if len(v) <= 60 else v[:59] + '…'
                return bt('"' + ' '.join(s.split()) + '"')
            if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
                v = int(v)
            if isinstance(v, int) and not isinstance(v, bool) and abs(v) >= 10000:
                return bt(f"{v:,}".replace(',', '\u202f'))
            return bt(repr(v))
        if isinstance(n, ast.Name):
            return bt(n.id)
        if isinstance(n, ast.Subscript):
            return self._sub(n, short)
        if isinstance(n, ast.Attribute):
            q = self.qual(n)
            if q is not None:
                k = kbkey(q)
                self.term(k)
                special = {'numpy.nan': 'une case vide (`np.nan`)', 'numpy.inf': "l'infini (`np.inf`)",
                           'numpy.pi': 'π (`np.pi`)', 'pandas.NA': 'une case vide (`pd.NA`)', 'pandas.NaT': 'une date vide (`pd.NaT`)'}
                return special.get(q, bt(code_of(n)))
            if isinstance(n.value, ast.Attribute) and n.value.attr == 'dt' and n.attr in DT_ATTR:
                inner = self._noun(n.value.value, short)
                if isinstance(n.value.value, ast.BinOp):
                    inner = '(' + inner + ')'
                return f"{DT_ATTR[n.attr]} de {inner}"
            if isinstance(n.value, ast.Name) and n.value.id in ('self', 'cls'):
                return bt(n.value.id + '.' + n.attr)
            if n.attr in OBJ_ATTR:
                return OBJ_ATTR[n.attr].format(x=self._noun(n.value, True))
            if n.attr in ('str', 'dt'):
                return self._noun(n.value, short)
            return f"{bt(n.attr)} de {self._noun(n.value, True)}"
        if isinstance(n, ast.BinOp):
            op = OPS.get(type(n.op), '?')
            l = self._noun(n.left, True)
            r = self._noun(n.right, True)
            pp = _prec(n)
            if isinstance(n.left, (ast.Compare, ast.BoolOp, ast.IfExp)) or (isinstance(n.left, ast.BinOp) and _prec(n.left) < pp):
                l = '(' + l + ')'
            if isinstance(n.right, (ast.Compare, ast.BoolOp, ast.IfExp)) or (isinstance(n.right, ast.BinOp) and _prec(n.right) <= pp):
                r = '(' + r + ')'
            return f"{l} {op} {r}"
        if isinstance(n, ast.UnaryOp):
            x = self._noun(n.operand, True)
            if isinstance(n.op, ast.USub):
                return '−' + x
            if isinstance(n.op, ast.Not):
                if isinstance(n.operand, ast.Attribute) and n.operand.attr == 'empty':
                    return f"{self._noun(n.operand.value, True)} n'est pas vide"
                return f"{x} est faux (ou vide)" if isinstance(n.operand, (ast.Name, ast.Attribute, ast.Call, ast.Subscript)) else f"le contraire de ({x})"
            if isinstance(n.op, ast.Invert):
                return f"le contraire de ({x})"
            return x
        if isinstance(n, ast.Compare):
            parts = [self._noun(n.left, True)]
            for op, c in zip(n.ops, n.comparators):
                if isinstance(op, ast.Is) and isinstance(c, ast.Constant) and c.value is None:
                    parts.append("est vide (`None`)")
                    continue
                if isinstance(op, ast.IsNot) and isinstance(c, ast.Constant) and c.value is None:
                    parts.append("n'est pas vide")
                    continue
                parts.append(CMP.get(type(op), '?'))
                parts.append(self._noun(c, True))
            return ' '.join(parts)
        if isinstance(n, ast.BoolOp):
            w = ' et ' if isinstance(n.op, ast.And) else ' ou '
            parts = []
            for v in n.values:
                s = self._noun(v, True)
                parts.append('(' + s + ')' if isinstance(v, ast.BoolOp) else s)
            return w.join(parts)
        if isinstance(n, ast.IfExp):
            return f"{self._noun(n.body, True)} si {self._noun(n.test, True)}, sinon {self._noun(n.orelse, True)}"
        if isinstance(n, ast.Lambda):
            return self.fn(n)
        if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            c = code_of(n, 60)
            if len(n.elts) <= 6 and len(c) < 60:
                return bt(c)
            kind = 'une liste' if isinstance(n, ast.List) else 'un tuple' if isinstance(n, ast.Tuple) else 'un ensemble'
            return f"{kind} de {len(n.elts)} éléments"
        if isinstance(n, ast.Dict):
            c = code_of(n, 60)
            if len(n.keys) <= 3 and len(c) < 60:
                return bt(c)
            return f"un dictionnaire de {len(n.keys)} entrées (clé → valeur)"
        if isinstance(n, ast.JoinedStr):
            return f"un texte fabriqué en insérant des valeurs aux endroits `{{…}}` : {bt(code_of(n, 60))}"
        if isinstance(n, ast.ListComp):
            g = n.generators[0]
            s = f"une liste obtenue en calculant {self._noun(n.elt, True)} pour chaque {self._noun(g.target, True)} de {self._noun(g.iter, True)}"
            if g.ifs:
                s += f" (seulement si {self._noun(g.ifs[0], True)})"
            return s
        if isinstance(n, ast.DictComp):
            g = n.generators[0]
            return f"un dictionnaire construit pour chaque {self._noun(g.target, True)} de {self._noun(g.iter, True)}"
        if isinstance(n, (ast.GeneratorExp, ast.SetComp)):
            g = n.generators[0]
            return f"{self._noun(n.elt, True)} pour chaque {self._noun(g.target, True)} de {self._noun(g.iter, True)}"
        if isinstance(n, ast.Call):
            return self._call_noun(n, short)
        if isinstance(n, ast.Starred):
            return f"tous les éléments de {self._noun(n.value, True)}"
        if isinstance(n, ast.Slice):
            return bt(code_of(n))
        return bt(code_of(n))

    def _sub(self, n, short):
        base, key = n.value, n.slice
        if isinstance(base, ast.Attribute) and base.attr in ('loc', 'iloc', 'at', 'iat'):
            how = 'par étiquette' if base.attr in ('loc', 'at') else 'par position'
            tab = self._noun(base.value, True)
            if isinstance(key, ast.Tuple) and len(key.elts) == 2:
                rows, cols = key.elts
                if isinstance(rows, ast.Slice) and rows.lower is None and rows.upper is None:
                    rtxt = 'toutes les lignes'
                elif self.is_cond(rows):
                    rtxt = f"les lignes où {self._noun(rows, True)}"
                else:
                    rtxt = f"les lignes {self._noun(rows, True)}"
                if isinstance(cols, ast.Slice) and cols.lower is None and cols.upper is None:
                    ctxt = 'toutes les colonnes'
                else:
                    ctxt = f"la ou les colonnes {_colref(self, cols)}"
                return f"dans {tab} : {rtxt}, {ctxt} (sélection {how})"
            if self.is_cond(key):
                return f"les lignes de {tab} où {self._noun(key, True)}"
            if base.attr in ('iloc', 'iat'):
                k = None
                try:
                    k = ast.literal_eval(key)
                except Exception:
                    pass
                if k == 0:
                    return f"la première ligne (ou valeur) de {tab}"
                if k == -1:
                    return f"la dernière ligne (ou valeur) de {tab}"
                if isinstance(k, int):
                    return f"la ligne (ou valeur) en position {k} de {tab} (on compte à partir de 0)"
            return f"la ou les lignes {self._noun(key, True)} de {tab} (sélection {how})"
        if isinstance(base, ast.Attribute) and base.attr == 'str':
            return f"les caractères {bt('[' + code_of(key) + ']')} de chaque texte de {self._noun(base.value, True)}"
        if isinstance(key, ast.Constant) and isinstance(key.value, str):
            dictish = isinstance(base, ast.Name) and DICTISH.match(base.id)
            if isinstance(base, ast.Attribute) and base.attr in ('session_state', 'environ', 'secrets'):
                dictish = True
            if short and not dictish:
                return bt(key.value)
            if dictish:
                return f"la valeur {bt(key.value)} de {self._noun(base, True)}"
            return f"la colonne {bt(key.value)} de {self._noun(base, True)}"
        if isinstance(key, (ast.List, ast.Tuple)) and key.elts and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in key.elts):
            return f"les colonnes {join_fr([bt(e.value) for e in key.elts])} de {self._noun(base, True)}"
        if self.is_cond(key):
            return f"les lignes de {self._noun(base, True)} où {self._noun(key, True)}"
        if isinstance(key, ast.Slice):
            b = self._noun(base, True)
            lo, hi = key.lower, key.upper
            if lo is None and hi is not None:
                if isinstance(hi, ast.UnaryOp):
                    return f"{b} sans ses {self._noun(hi.operand, True)} derniers éléments"
                return f"les {self._noun(hi, True)} premiers éléments de {b}"
            if hi is None and isinstance(lo, ast.UnaryOp) and isinstance(lo.op, ast.USub):
                return f"les {self._noun(lo.operand, True)} derniers éléments de {b}"
            if lo is not None and hi is None:
                return f"{b} à partir de la position {self._noun(lo, True)}"
            if lo is None and hi is None:
                return f"tous les éléments de {b}"
            return f"les éléments de {b} de la position {self._noun(lo, True)} à {self._noun(hi, True)} (exclue)"
        if isinstance(key, ast.Constant) and isinstance(key.value, int):
            if key.value == 0:
                return f"le premier élément de {self._noun(base, True)}"
            return f"l'élément en position {key.value} de {self._noun(base, True)} (on compte à partir de 0)"
        if isinstance(key, ast.UnaryOp) and isinstance(key.op, ast.USub) and isinstance(key.operand, ast.Constant):
            if key.operand.value == 1:
                return f"le dernier élément de {self._noun(base, True)}"
        if isinstance(key, ast.Name):
            return f"la partie de {self._noun(base, True)} désignée par {bt(key.id)}"
        return bt(code_of(n))

    def _call_noun(self, n, short):
        f = n.func
        q = self.qual(f)
        if q is None and isinstance(f, ast.Name):
            q = f.id if f.id not in self.funcs else None
        if q is not None:
            a = Args(self, n)
            last = q.split('.')[-1]
            mod = q.rsplit('.', 1)[0] if '.' in q else ''
            self.term(kbkey(q))
            if mod == 'numpy' and last in ELEM:
                return f"{ELEM[last]} de {a.n(0)}"
            if (mod == 'numpy' or q in ('sum', 'min', 'max')) and last in AGG and len(n.args) == 1:
                return f"{AGG[last]} de {a.n(0)}"
            if q == 'len':
                return f"le nombre d'éléments de {a.n(0)}"
            if q in ('abs', 'numpy.abs'):
                return f"la valeur absolue de {a.n(0)}"
            if q in ('round', 'numpy.round'):
                return f"{a.n(0)} arrondi à {a.n(1, 'decimals', '0')} décimale(s)"
            if q in ('float', 'int', 'str'):
                return f"{a.n(0)} converti en {TYPES[q]}"
            if q == 'pandas.to_datetime':
                return f"{a.n(0)} converti en dates"
            if q == 'numpy.where' and a.has(1):
                return f"{a.n(1)} là où {a.n(0)}, sinon {a.n(2)}"
            if q in ('pandas.Timestamp', 'pandas.Timestamp.today', 'pandas.Timestamp.now', 'datetime.date.today',
                     'datetime.datetime.now', 'datetime.datetime.today'):
                v = a.lit(0, None, None)
                if v in ('today', 'now') or not (n.args or n.keywords):
                    return "la date d'aujourd'hui"
                return f"la date {a.n(0)}"
            if q == 'numpy.average' and a.has(None, 'weights'):
                return f"la moyenne de {a.n(0)} pondérée par {a.n(None, 'weights')}"
            return bt(code_of(n))
        if isinstance(f, ast.Attribute):
            name = f.attr
            recv = f.value
            if isinstance(recv, ast.Attribute) and recv.attr in ACCESSORS:
                name = recv.attr + '.' + name
                recv = recv.value
            a = Args(self, n)
            r = self._noun(recv, True)
            self.term('.' + name)
            simple = not n.args and not n.keywords
            if name in AGG and (simple or name == 'count'):
                # df.groupby(...)... : trop complexe pour une tournure nominale
                if isinstance(recv, ast.Call) or (isinstance(recv, ast.Subscript) and _spine_has_call(recv.value)):
                    return bt(code_of(n))
                return f"{AGG[name]} de {r}"
            table = {
                'isin': lambda: f"{r} fait partie de {a.n(0)}",
                'isna': lambda: f"{r} est vide", 'isnull': lambda: f"{r} est vide",
                'notna': lambda: f"{r} n'est pas vide", 'notnull': lambda: f"{r} n'est pas vide",
                'between': lambda: f"{r} est entre {a.n(0)} et {a.n(1)}",
                'str.contains': lambda: f"{r} contient le texte {a.n(0)}",
                'str.startswith': lambda: f"{r} commence par {a.n(0)}",
                'str.endswith': lambda: f"{r} finit par {a.n(0)}",
                'startswith': lambda: f"{r} commence par {a.n(0)}",
                'endswith': lambda: f"{r} finit par {a.n(0)}",
                'duplicated': lambda: f"la ligne de {r} est un doublon",
                'abs': lambda: f"la valeur absolue de {r}",
                'shift': lambda: f"{r} décalé de {a.n(0, 'periods', '1')} ligne(s)",
                'pct_change': lambda: f"la variation de {r} par rapport à la ligne précédente",
                'diff': lambda: f"l'écart de {r} avec la ligne précédente",
                'cumsum': lambda: f"le cumul de {r}",
                'astype': lambda: f"{r} converti en {TYPES.get(str(a.lit(0, None, '')), bt(code_of(n.args[0], 30)) if n.args else '…')}",
                'round': lambda: f"{r} arrondi à {a.n(0, 'decimals', '0')} décimale(s)",
                'fillna': lambda: f"{r}, les vides étant remplacés par {a.n(0, 'value')}",
                'copy': lambda: f"une copie de {r}",
                'unique': lambda: f"les valeurs distinctes de {r}",
                'tolist': lambda: f"{r} sous forme de liste", 'to_list': lambda: f"{r} sous forme de liste",
                'to_numpy': lambda: f"les valeurs de {r} (tableau NumPy)",
                'str.upper': lambda: f"{r} en majuscules", 'str.lower': lambda: f"{r} en minuscules",
                'str.strip': lambda: f"{r} sans espaces autour", 'str.len': lambda: f"la longueur de {r}",
                'upper': lambda: f"{r} en majuscules", 'lower': lambda: f"{r} en minuscules",
                'strip': lambda: f"{r} sans espaces autour",
                'dt.strftime': lambda: f"{r} écrit au format {a.n(0)}",
                'strftime': lambda: f"{r} écrit au format {a.n(0)}",
                'keys': lambda: f"les clés de {r}", 'items': lambda: f"les paires (clé, valeur) de {r}",
                'get': lambda: f"la valeur {a.n(0)} de {r}" + (f" (ou {a.n(1)} si absente)" if a.has(1) else ''),
                'head': lambda: f"les {a.n(0, 'n', '5')} premières lignes de {r}",
                'tail': lambda: f"les {a.n(0, 'n', '5')} dernières lignes de {r}",
            }
            if name in table:
                return table[name]()
            return bt(code_of(n))
        return bt(code_of(n))

    # ---- actions (phrases qui commencent par un verbe) ----
    def call_action(self, n):
        f = n.func
        try:
            mc = self.mod_call(n)
        except Exception:
            mc = None
        if mc is not None:
            return mc
        q = self.qual(f)
        if q is not None and not (isinstance(f, ast.Name) and f.id in self.ext):
            return self.func_action(q, n)
        if isinstance(f, ast.Name):
            if f.id in self.ext and self.ext[f.id]['kind'] == 'func':
                e = self.ext[f.id]
                args = Args(self, n).all_args()
                kws = [f"{k.arg} = {self.noun(k.value, True)}" for k in n.keywords if k.arg]
                allargs = join_fr(([args] if args else []) + kws)
                return f"appelle la fonction {bt(f.id)} du fichier {bt(e['file'])} (ligne {e['line']})" + (f" avec {allargs}" if allargs else '')
            if f.id in self.funcs:
                args = Args(self, n).all_args()
                kws = [f"{k.arg} = {self.noun(k.value, True)}" for k in n.keywords if k.arg]
                allargs = join_fr([args] + kws if args else kws)
                return f"appelle ta fonction {bt(f.id)} (définie ligne {self.funcs[f.id]})" + (f" avec {allargs}" if allargs else '')
            if f.id in self.classes:
                info = self.cinfo.get(f.id) or {}
                args = Args(self, n).all_args()
                kws = [f"{k.arg} = {self.noun(k.value, True)}" for k in n.keywords if k.arg]
                allargs = join_fr(([args] if args else []) + kws)
                where, line = self.find_method(f.id, '__init__')
                s = f"fabrique un objet {bt(f.id)} (classe définie {self.where(f.id, self.classes[f.id])})"
                if where is not None:
                    s += f" : son constructeur {bt('__init__')} ({self.where(where, line)}) reçoit {allargs}" if allargs else f" : son constructeur {bt('__init__')} ({self.where(where, line)}) s'exécute"
                elif allargs:
                    s += f" à partir de {allargs}"
                return s
            if f.id in F:
                return self.func_action(f.id, n)
            if f.id in self.kb:
                self.term(f.id)
                return f"appelle {bt(f.id + '()')} : {low(self.kb[f.id]['t']).rstrip('.')}"
            if f.id[:1].isupper():
                return f"crée un objet de type {bt(f.id)}"
            return f"appelle la fonction {bt(f.id)}"
        return f"appelle {bt(code_of(f, 50))}"

    def func_action(self, q, n):
        a = Args(self, n)
        side = ''
        if q.startswith('streamlit.sidebar.'):
            q = 'streamlit.' + q[len('streamlit.sidebar.'):]
            side = ' (dans la barre latérale)'
        key = kbkey(q)
        t = None
        if q in F:
            try:
                t = F[q](a)
            except Exception:
                t = None
        self.term(key)
        if not t:
            e = self.kb.get(key)
            if e:
                t = f"appelle {bt(key + '()')} : {low(e['t']).rstrip('.')}"
            else:
                top = q.lstrip('.').split('.')[0]
                d = self.libs.get(top)
                t = f"appelle {bt(code_of(n.func, 50) + '()')}"
                if q.startswith('.'):
                    t += " (code interne au projet)"
                elif d:
                    t += f" de la bibliothèque {bt(top)}"
                elif '.' in q:
                    t += f" de la bibliothèque {bt(top)} (inconnue de cet outil)"
        return t + side

    def method_action(self, name, call, prev, cur_cls=None):
        try:
            u = self.user_method(name, call, cur_cls)
        except Exception:
            u = None
        if u is not None:
            return u
        a = Args(self, call, prev)
        t = None
        f = M.get(name)
        if f is not None:
            try:
                t = f(a)
            except Exception:
                t = None
        key = '.' + name
        if not t and self.has_st and name in ST_NAMES and key not in self.kb:
            try:
                t = F['streamlit.' + name](a)
                self.term('st.' + name)
            except Exception:
                t = None
        self.term(key)
        if not t:
            e = self.kb.get(key)
            if e:
                t = low(e['t']).rstrip('.')
            else:
                t = f"appelle sa fonction {bt(name + '()')}"
                args = a.all_args()
                if args:
                    t += f" avec {args}"
        return t

    def links(self, value):
        return chain_links(value, self.alias)

    def link_texts(self, links):
        out = []
        prev = []
        cur_cls = None
        for kind, node, name in links:
            c = link_code(kind, node, name)
            before = len(self.terms)
            if kind == 'base':
                cur_cls = self.recv_class(node)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'super':
                    t = "passe par la classe parente (`super()`)"
                elif isinstance(node, ast.Call):
                    t = self.call_action(node)
                elif isinstance(node, ast.Name) and node.id == 'self':
                    t = "part de l'objet lui-même (`self`)"
                else:
                    t = "part de " + self.noun(node, False)
            elif kind == 'method':
                # une chaîne objet.a().b() : tant que les méthodes sont celles de la classe, on reste sur le même objet
                if cur_cls is not None and self.find_method(cur_cls, name)[0] is None:
                    cur_cls = None
                t = self.method_action(name, node, tuple(prev), cur_cls if len(prev) > 0 else None)
                prev.append(name)
            elif kind == 'sub':
                key = node.slice
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    t = f"ne garde que la colonne {bt(key.value)}"
                elif isinstance(key, (ast.List, ast.Tuple)) and key.elts and all(isinstance(e, ast.Constant) for e in key.elts):
                    t = f"ne garde que les colonnes {join_fr([bt(e.value) for e in key.elts])}"
                elif self.is_cond(key):
                    t = f"ne garde que les lignes où {self.noun(key, True)}"
                elif isinstance(key, ast.Slice) and key.lower is None and key.upper is not None and not isinstance(key.upper, ast.UnaryOp):
                    t = f"ne garde que les {self.noun(key.upper, True)} premiers éléments"
                elif isinstance(key, ast.Slice) and key.upper is None and isinstance(key.lower, ast.UnaryOp):
                    t = f"ne garde que les {self.noun(key.lower.operand, True)} derniers éléments"
                elif isinstance(key, ast.Constant) and isinstance(key.value, int):
                    t = "prend le premier élément" if key.value == 0 else "prend le dernier élément" if key.value == -1 else f"prend l'élément en position {key.value}"
                elif isinstance(key, ast.UnaryOp) and isinstance(key.operand, ast.Constant) and key.operand.value == 1:
                    t = "prend le dernier élément"
                else:
                    t = f"prend la partie {bt('[' + code_of(key, 50) + ']')}"
                prev.append('[]')
            else:
                if isinstance(node.value, ast.Attribute) and node.value.attr == 'dt' and node.attr in DT_ATTR:
                    t = f"prend {DT_ATTR[node.attr]}"
                elif node.attr in OBJ_ATTR:
                    t = "prend " + OBJ_ATTR[node.attr].format(x='ce résultat')
                elif node.attr in ACCESSORS:
                    t = {'str': "passe en mode « texte » (les fonctions suivantes s'appliquent à chaque texte)",
                         'dt': "passe en mode « date » (les fonctions suivantes s'appliquent à chaque date)"}.get(
                        node.attr, f"prend {bt(node.attr)}")
                else:
                    t = f"prend {bt(node.attr)}"
                prev.append(node.attr)
            k = self.terms[before] if len(self.terms) > before else None
            out.append({'c': c, 't': t, 'k': k})
        return out

    # ---- lignes complexes : une phrase par morceau ----
    def part_text(self, n):
        kind = _piece_kind(n)
        if kind == 'cond':
            if isinstance(n, ast.Compare):
                return f"Teste si {self.noun(n, True)}"
            ops = _operands(n)
            both = isinstance(n, ast.BoolOp) and isinstance(n.op, ast.And) or (isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitAnd))
            if both:
                return f"Réunit les {len(ops)} conditions : il faut qu'elles soient toutes vraies"
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitXor):
                return f"Réunit les {len(ops)} conditions : il faut qu'une seule soit vraie"
            return f"Réunit les {len(ops)} conditions : il suffit qu'une seule soit vraie"
        if kind == 'not':
            return "Inverse le résultat : vrai devient faux, faux devient vrai"
        if kind == 'call':
            links = self.links(n)
            if len(links) >= 2:
                lt = self.link_texts(links)
                return cap(lt[0]['t']) + ''.join([', puis ' + x['t'] for x in lt[1:]])
            return cap(self.call_action(n))
        if kind == 'sub':
            lt = self.link_texts([('base', n.value, None), ('sub', n, None)])
            return f"{cap(lt[0]['t'])}, {lt[1]['t']}"
        if kind == 'choice':
            return f"Choisit {self.noun(n, True)}"
        if kind == 'comp':
            return f"Fabrique {self.noun(n, True)}"
        return f"Calcule {self.noun(n, True)}"

    def part_texts(self, node):
        out = []
        i = 0
        for n, role, depth, at in stmt_parts(node, self.alias):
            try:
                t = self.part_text(n)
            except Exception:
                t = "Calcule ce morceau"
            out.append({'i': PART_BASE + i, 'c': code_of(n, 120), 't': fr_fix(t), 'r': role or '', 'd': depth, 'at': at})
            i += 1
        return out

    # ---- cibles d'affectation ----
    def target(self, t):
        if isinstance(t, ast.Name):
            return bt(t.id), False
        if isinstance(t, ast.Subscript):
            base, key = t.value, t.slice
            if isinstance(base, ast.Attribute) and base.attr in ('loc', 'iloc', 'at', 'iat'):
                tab = self.noun(base.value, True)
                if isinstance(key, ast.Tuple) and len(key.elts) == 2:
                    rows, cols = key.elts
                    r = f"pour les lignes où {self.noun(rows, True)}" if self.is_cond(rows) else (
                        "pour toutes les lignes" if isinstance(rows, ast.Slice) else f"pour les lignes {self.noun(rows, True)}")
                    return f"la colonne {_colref(self, cols)} de {tab}, {r}", False
                return f"les lignes {self.noun(key, True)} de {tab}", False
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                dictish = isinstance(base, ast.Name) and DICTISH.match(base.id)
                if isinstance(base, ast.Attribute) and base.attr in ('session_state', 'environ'):
                    dictish = True
                if dictish:
                    return f"l'entrée {bt(key.value)} de {self.noun(base, True)}", False
                return f"la colonne {bt(key.value)} de {self.noun(base, True)}", True
            if isinstance(key, (ast.List, ast.Tuple)) and key.elts and all(isinstance(e, ast.Constant) for e in key.elts):
                return f"les colonnes {join_fr([bt(e.value) for e in key.elts])} de {self.noun(base, True)}", True
            if self.is_cond(key):
                return f"les lignes de {self.noun(base, True)} où {self.noun(key, True)}", False
            return bt(code_of(t)), False
        if isinstance(t, ast.Attribute):
            if isinstance(t.value, ast.Name) and t.value.id == 'self':
                return f"l'attribut {bt(t.attr)} de l'objet ({bt('self.' + t.attr)})", False
            if isinstance(t.value, ast.Name) and (t.value.id == 'cls' or (t.value.id in self.classes and t.value.id not in self.obj_cls)):
                return f"l'attribut {bt(t.attr)} de la classe {bt(code_of(t.value))} (partagé par tous ses objets)", False
            if t.attr == 'columns':
                return f"les noms de colonnes de {self.noun(t.value, True)}", False
            if t.attr == 'index':
                return f"l'index de {self.noun(t.value, True)}", False
            if isinstance(t.value, ast.Name) and t.value.id in self.obj_cls:
                return f"l'attribut {bt(t.attr)} de l'objet {bt(t.value.id)}", False
            return f"{bt(t.attr)} de {self.noun(t.value, True)}", False
        if isinstance(t, (ast.Tuple, ast.List)):
            return join_fr([self.target(e)[0] for e in t.elts]) + " (dans cet ordre)", False
        if isinstance(t, ast.Starred):
            return self.target(t.value)[0], False
        return bt(code_of(t)), False

    def value_text(self, value, into, steps):
        """Phrase pour « valeur → destination ». `into` peut être vide."""
        links = self.links(value)
        if len(links) >= 2:
            lt = self.link_texts(links)
            if len(links) == 2:
                b0 = links[0][1]
                if isinstance(b0, ast.Call) and isinstance(b0.func, ast.Name) and b0.func.id == 'super':
                    return f"{cap(lt[1]['t'])}{into}."
                return f"{cap(lt[0]['t'])}, {lt[1]['t']}{into}."
            steps.extend(lt)
            return f"Enchaîne {len(links) - 1} opérations l'une après l'autre{into} — le détail est juste en dessous."
        if isinstance(value, ast.Call):
            return cap(self.call_action(value)) + into + "."
        if isinstance(value, ast.Constant):
            return f"Prend la valeur {self.noun(value)}{into}."
        if isinstance(value, ast.Name):
            return f"Prend ce que contient {bt(value.id)}{into}."
        if isinstance(value, (ast.List, ast.Tuple, ast.Dict, ast.Set, ast.JoinedStr, ast.ListComp, ast.DictComp,
                              ast.SetComp, ast.GeneratorExp)):
            return f"Crée {self.noun(value)}{into}."
        if isinstance(value, ast.Lambda):
            return f"Définit {self.fn(value)}{into}."
        if isinstance(value, (ast.Subscript, ast.Attribute)):
            return f"Prend {self.noun(value)}{into}."
        if isinstance(value, ast.Await):
            return self.value_text(value.value, into, steps)
        if isinstance(value, ast.IfExp):
            return f"Choisit {self.noun(value)}{into}."
        return f"Calcule {self.noun(value)}{into}."

    # ---- instructions ----
    def stmt(self, node):
        self.terms = []
        self.notes = []
        self.sql = []
        steps = []
        try:
            t = self._stmt(node, steps)
        except Exception:
            t = f"Instruction Python : {bt(code_of(node))}."
        try:
            self._scan(node)
        except Exception:
            pass
        try:
            parts = self.part_texts(node)
        except Exception:
            parts = []
        seen = []
        for x in self.notes:
            if x not in seen:
                seen.append(x)
        for st in steps:
            st['t'] = fr_fix(st['t'])
        return {'t': fr_fix(t), 'steps': steps, 'parts': parts, 'notes': seen[:6], 'terms': self.terms[:8], 'sql': self.sql[:2]}

    def _header_exprs(self, node):
        if isinstance(node, (ast.Assign,)):
            return list(node.targets) + [node.value]
        if isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            return [node.target] + ([node.value] if node.value is not None else [])
        if isinstance(node, (ast.Expr, ast.Return)):
            return [node.value] if node.value is not None else []
        if isinstance(node, (ast.If, ast.While)):
            return [node.test]
        if isinstance(node, (ast.For, ast.AsyncFor)):
            return [node.iter]
        if isinstance(node, (ast.With, ast.AsyncWith)):
            return [i.context_expr for i in node.items]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return list(node.decorator_list)
        if isinstance(node, ast.Raise):
            return [node.exc] if node.exc is not None else []
        if isinstance(node, ast.Assert):
            return [node.test]
        return []

    def _scan(self, node):
        for e in self._header_exprs(node):
            for n in ast.walk(e):
                if isinstance(n, ast.Call):
                    for k in n.keywords:
                        if k.arg in KW:
                            try:
                                v = ast.literal_eval(k.value)
                            except Exception:
                                v = _MISSING
                            try:
                                txt = KW[k.arg](v)
                            except Exception:
                                txt = None
                            if txt:
                                self.notes.append(txt)
                s = None
                if isinstance(n, ast.Constant) and isinstance(n.value, str):
                    s = n.value
                elif isinstance(n, ast.JoinedStr):
                    s = ''.join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else '{…}' for v in n.values)
                if s and looks_sql(s) and len(self.sql) < 2:
                    try:
                        self.sql.append(explain_sql(s))
                    except Exception:
                        pass

    def lib_text(self, name):
        top = name.split('.')[0]
        d = self.libs.get(name) or self.libs.get(top)
        real = self.avail.get('real', ())
        shim = self.avail.get('shim', ())
        std = getattr(sys, 'stdlib_module_names', ())
        s = d or ''
        if top in shim:
            s += " Dans cet outil, elle est remplacée par une version simplifiée qui imite son comportement."
        elif self.avail.get('local'):
            # sur l'ordinateur (tracer.py) : la bibliothèque est soit installée, soit absente, soit écartée à la demande
            if top in self.avail.get('forced', ()):
                s += " À ta demande (option --sans), elle est remplacée par une doublure, qui ne renvoie pas de vraies données."
            elif top in self.avail.get('missing', ()):
                if self.avail.get('simuler'):
                    s += " Elle n'est pas installée dans ce Python : elle est remplacée par une doublure, qui ne renvoie pas de vraies données."
                else:
                    s += " Elle n'est pas installée dans ce Python : le script s'arrête à cette ligne (option --simuler pour continuer avec une doublure)."
        elif top not in real and top not in std:
            if not d:
                s += "Cet outil ne la connaît pas : c'est sans doute une bibliothèque interne à ton équipe ou un autre fichier du projet."
            s += " Elle n'est pas disponible ici : elle est remplacée par une doublure qui ne renvoie pas de vraies données."
        return s.strip()

    def _stmt(self, node, steps):
        if isinstance(node, ast.Import):
            parts = []
            for a in node.names:
                pf = resolve_module(self.names, self.me, a.name, 0) if self.me is not None else None
                if pf is not None:
                    info = self.project.get(pf) or {'funcs': {}, 'classes': {}}
                    local = a.asname or a.name
                    what = join_fr([bt(x) for x in (list(info['funcs'].keys()) + list(info['classes'].keys()))[:6]])
                    s = (f"Charge {bt(pf)}, un autre fichier de ce projet : Python l'exécute une fois, de haut en bas, puis le rend disponible sous le nom {bt(local)}."
                         + (f" On y trouve {what} : on écrira par exemple {bt(local + '.' + (list(info['funcs'].keys()) + list(info['classes'].keys()))[0])}." if what else ''))
                    parts.append(s)
                    continue
                s = f"Charge la bibliothèque {bt(a.name)}"
                if a.asname:
                    s += f", qu'on appellera {bt(a.asname)} dans la suite"
                s += "."
                d = self.lib_text(a.name)
                if d:
                    s += " " + d
                parts.append(s)
            return ' '.join(parts)
        if isinstance(node, ast.ImportFrom):
            names = join_fr([bt(a.name) + (f" (renommé {bt(a.asname)})" if a.asname else '') for a in node.names])
            if node.names and node.names[0].name == '*':
                names = "tout le contenu"
            pf = resolve_module(self.names, self.me, node.module or '', node.level or 0) if self.me is not None else None
            if pf is not None and not pf.startswith('dir:'):
                info = self.project.get(pf) or {'funcs': {}, 'classes': {}, 'consts': []}
                bits = []
                for a in node.names:
                    if a.name in info['funcs']:
                        bits.append(f"{bt(a.name)}, une fonction (ligne {info['funcs'][a.name]} de ce fichier)")
                    elif a.name in info['classes']:
                        bits.append(f"{bt(a.name)}, une classe (ligne {info['classes'][a.name]['line']} de ce fichier)")
                    elif a.name in info['consts']:
                        bits.append(f"{bt(a.name)}, une valeur")
                    elif a.name != '*':
                        bits.append(bt(a.name))
                s = f"Va chercher {names} dans {bt(pf)}, un autre fichier de ce projet : Python exécute ce fichier une fois, de haut en bas, puis en retient {'ce nom' if len(node.names) == 1 else 'ces noms'}."
                if bits and not (node.names and node.names[0].name == '*'):
                    s += " " + cap(join_fr(bits)) + "."
                return s
            if pf is not None or any(resolve_module(self.names, self.me, ((node.module + '.') if node.module else '') + a.name, node.level or 0) is not None for a in node.names if self.me is not None):
                return f"Va chercher {names} dans le dossier {bt((node.module or '.').replace('.', '/'))} de ce projet : chaque nom est un fichier de ce dossier."
            if node.level:
                return (f"Va chercher {names} dans {bt('.' * node.level + (node.module or ''))}, un autre fichier du même projet "
                        "(du code interne). Ce fichier n'est pas ouvert dans l'outil : il est remplacé par une doublure. "
                        "Ajoute-le avec « Ouvrir des fichiers » pour qu'il soit lu lui aussi.")
            s = f"Va chercher {names} dans la bibliothèque {bt(node.module)}."
            d = self.lib_text(node.module)
            return s + (" " + d if d else '')
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = []
            a = node.args
            pos = list(a.posonlyargs) + list(a.args)
            defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
            owner = getattr(node, '_dk_cls', None)
            me = None
            for arg, d in zip(pos, defaults):
                if owner is not None and me is None and arg.arg in ('self', 'cls') and d is None:
                    me = arg.arg
                    continue
                args.append(bt(arg.arg) + (f" (par défaut {self.noun(d, True)})" if d is not None else ''))
            for arg, d in zip(a.kwonlyargs, a.kw_defaults):
                args.append(bt(arg.arg) + (f" (par défaut {self.noun(d, True)})" if d is not None else ''))
            if a.vararg:
                args.append(bt('*' + a.vararg.arg))
            if a.kwarg:
                args.append(bt('**' + a.kwarg.arg))
            if owner is not None:
                kind = (self.cinfo.get(owner) or {}).get('kinds', {}).get(node.name, 'méthode')
                is_setter = any(code_of(d, 40).endswith('.setter') for d in node.decorator_list)
                wants = f" Elle attend {join_fr(args)}." if args else ''
                if node.name == '__init__':
                    s = (f"Définit le constructeur de la classe {bt(owner)} : ce qui s'exécute chaque fois qu'on fabrique un objet avec {bt(owner + '(…)')}."
                         + (f" Il attend {join_fr(args)}." if args else " Il n'attend aucun paramètre."))
                elif node.name in DUNDER:
                    s = f"Définit la méthode spéciale {bt(node.name)} de la classe {bt(owner)} : {DUNDER[node.name]}. Python l'appelle tout seul, on ne l'écrit presque jamais dans un appel."
                elif is_setter:
                    s = f"Définit ce qui se passe quand on écrit {bt('objet.' + node.name + ' = valeur')} sur un objet {bt(owner)} : la valeur arrive dans {join_fr(args) or 'le paramètre'}, et ce bloc peut la vérifier avant de la ranger."
                elif kind == 'propriété':
                    s = f"Définit la propriété {bt(node.name)} de la classe {bt(owner)} : elle se lit comme un attribut, sans parenthèses ({bt('objet.' + node.name)}), mais sa valeur est recalculée à chaque lecture."
                elif kind == 'statique':
                    s = f"Définit {bt(owner + '.' + node.name)}, une fonction rangée dans la classe {bt(owner)} : elle ne reçoit ni l'objet ni la classe.{wants}"
                elif kind == 'de classe':
                    s = f"Définit la méthode de classe {bt(node.name)} : on l'appelle sur la classe elle-même ({bt(owner + '.' + node.name + '(…)')}), et elle la reçoit dans {bt('cls')}. C'est souvent une autre façon de fabriquer un objet.{wants}"
                elif kind == 'abstraite':
                    s = f"Annonce la méthode {bt(node.name)} sans l'écrire : chaque classe qui hérite de {bt(owner)} devra fournir la sienne.{wants}"
                else:
                    s = f"Définit la méthode {bt(node.name)} de la classe {bt(owner)} : une action que chaque objet {bt(owner)} sait faire, appelée par {bt('objet.' + node.name + '(…)')}.{wants}"
                if me == 'self' and node.name == '__init__':
                    s += " Dans ce bloc, `self` désigne l'objet en train d'être fabriqué."
                elif me == 'self':
                    s += " Dans ce bloc, `self` désigne l'objet sur lequel la méthode est appelée."
                s += " Ces lignes ne s'exécutent que lors d'un appel."
            else:
                s = f"Définit la fonction {bt(node.name)}, une recette réutilisable"
                s += f" qui attend {join_fr(args)}." if args else " qui n'attend aucun paramètre."
                s += " Les lignes indentées en dessous ne s'exécutent que lorsqu'on l'appelle."
            doc = ast.get_docstring(node)
            if doc:
                first = doc.strip().split('\n')[0][:140]
                s += f" Sa documentation dit : « {first} »."
            for d in node.decorator_list:
                q = self.qual(d.func if isinstance(d, ast.Call) else d) or ''
                last = code_of(d.func if isinstance(d, ast.Call) else d, 40).split('.')[-1]
                if q.startswith('streamlit.cache') or q.startswith('streamlit.experimental_memo') or 'lru_cache' in q or q == 'functools.cache':
                    self.notes.append(f"{bt('@' + code_of(d, 40))} : le résultat est gardé en mémoire ; si on rappelle la fonction avec les mêmes paramètres, elle ne recalcule pas.")
                elif owner is not None and last in ('property', 'cached_property', 'setter', 'staticmethod', 'classmethod', 'abstractmethod'):
                    pass
                else:
                    self.notes.append(f"{bt('@' + code_of(d, 40))} : un « décorateur », qui modifie le comportement de la fonction.")
            return s
        if isinstance(node, ast.ClassDef):
            info = self.cinfo.get(node.name) or {'bases': [], 'methods': {}, 'attrs': [], 'fields': [], 'consts': [], 'decos': []}
            s = (f"Définit la classe {bt(node.name)} : un moule qui sert à fabriquer des objets. Chaque objet garde ses propres données "
                 "(ses « attributs ») et sait faire les actions écrites dans ce bloc (ses « méthodes »).")
            for b in info['bases']:
                short = b.split('[')[0].split('.')[-1]
                if short == 'object':
                    continue
                if short in BASE_FR:
                    s += " " + BASE_FR[short]
                elif short.endswith('Error') or short.endswith('Exception') or short == 'Warning':
                    s += (f" C'est un type d'erreur propre à ce code (il hérite de {bt(b)}) : on la déclenche avec {bt('raise ' + node.name + '(…)')} "
                          f"et on la rattrape avec {bt('except ' + node.name)}.")
                elif short in self.cinfo:
                    s += (f" Elle hérite de {bt(b)} (ligne {self.cinfo[short]['line']}) : elle reprend tous ses attributs et toutes ses méthodes, "
                          "et peut en ajouter ou en remplacer.")
                else:
                    s += f" Elle hérite de {bt(b)} : elle reprend tout ce que cette classe sait faire, et peut en ajouter ou en remplacer."
            names = [m for m in info['methods'] if not m.startswith('__')]
            if names:
                s += f" Ses méthodes : {join_fr([bt(m) for m in names[:8]])}" + (" et d'autres." if len(names) > 8 else ".")
            if info['fields']:
                s += f" Ses champs : {join_fr([bt(m) for m in info['fields'][:8]])}."
            elif info['attrs']:
                s += f" Les attributs de chaque objet : {join_fr([bt(m) for m in info['attrs'][:8]])}" + (" et d'autres." if len(info['attrs']) > 8 else ".")
            if info['consts'] and not any(b.split('.')[-1] in ('Enum', 'IntEnum', 'StrEnum', 'Flag') for b in info['bases']):
                s += f" Valeurs partagées par tous les objets : {join_fr([bt(m) for m in info['consts'][:6]])}."
            elif info['consts']:
                s += f" Ses valeurs : {join_fr([bt(m) for m in info['consts'][:8]])}."
            doc = ast.get_docstring(node)
            if doc:
                first = doc.strip().split('\n')[0][:140]
                s += f" Sa documentation dit : « {first} »."
            for d in node.decorator_list:
                last = code_of(d.func if isinstance(d, ast.Call) else d, 40).split('.')[-1]
                if last == 'dataclass':
                    self.notes.append(f"{bt('@' + code_of(d, 40))} : Python écrit tout seul le constructeur à partir des champs annotés ({bt('nom: type')}), ainsi que l'affichage et la comparaison des objets.")
                elif last == 'total_ordering':
                    self.notes.append(f"{bt('@' + code_of(d, 40))} : à partir de `__eq__` et d'une seule comparaison (`__lt__`), Python déduit les autres (`<=`, `>`, `>=`).")
                else:
                    self.notes.append(f"{bt('@' + code_of(d, 40))} : un « décorateur », qui modifie la classe juste après sa création.")
            s += " Rien ne s'exécute ici : la classe est seulement enregistrée, jusqu'à ce qu'on fabrique un objet."
            return s
        if isinstance(node, ast.Return):
            if node.value is None:
                return "Termine la fonction ici, sans rien renvoyer."
            if isinstance(node.value, ast.Name) and node.value.id == 'self':
                return "Renvoie l'objet lui-même (`self`) : c'est ce qui permet d'enchaîner les appels, `objet.a().b()`."
            return self.value_text(node.value, ", puis renvoie le résultat à celui qui a appelé la fonction", steps)
        if isinstance(node, ast.If):
            t = node.test
            if isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == '__name__':
                return ("Point de départ du programme : ce bloc ne s'exécute que si on lance ce fichier directement "
                        "(et pas s'il est importé par un autre fichier).")
            cond = self.noun(t, True)
            if isinstance(t, (ast.Name, ast.Call, ast.Subscript)) and not self.is_cond(t):
                cond += " est vrai (ou non vide)"
            elif isinstance(t, ast.Attribute) and t.attr != 'empty':
                cond += " est vrai (ou non vide)"
            s = ("Sinon, si " if getattr(node, '_dk_elif', False) else "Si ") + cond + " : exécute le bloc indenté juste en dessous."
            if node.orelse:
                s += " Dans le cas contraire, c'est la branche suivante (`elif` / `else`) qui s'exécute."
            else:
                s += " Sinon, ce bloc est sauté."
            return s
        if isinstance(node, (ast.For, ast.AsyncFor)):
            tgt = self.target(node.target)[0]
            it = node.iter
            if isinstance(it, ast.Call):
                q = self.qual(it.func) or (it.func.id if isinstance(it.func, ast.Name) else None)
                a = Args(self, it)
                if q == 'range':
                    if len(it.args) == 1:
                        return f"Répète le bloc en dessous {a.n(0)} fois : {tgt} vaut 0, puis 1, 2… jusqu'à {a.n(0)} − 1."
                    return f"Répète le bloc en dessous en faisant aller {tgt} de {a.n(0)} à {a.n(1)} (exclu)."
                if q == 'enumerate':
                    return f"Répète le bloc pour chaque élément de {a.n(0)} ; {tgt} reçoivent le numéro du tour et l'élément."
                if q == 'zip':
                    return f"Répète le bloc en avançant en parallèle dans {a.all_args()} ; {tgt} reçoivent les éléments de même rang."
                if isinstance(it.func, ast.Attribute):
                    recv = self.noun(it.func.value, True)
                    if it.func.attr == 'iterrows':
                        return f"Répète le bloc pour chaque ligne de {recv}, une par une ; {tgt} reçoivent l'étiquette de la ligne et son contenu."
                    if it.func.attr == 'items':
                        return f"Répète le bloc pour chaque paire (clé, valeur) de {recv}, rangée dans {tgt}."
                    if it.func.attr == 'groupby':
                        return f"Répète le bloc pour chaque groupe de {recv} (regroupé par {a.cols(0, 'by')}) ; {tgt} reçoivent le nom du groupe et ses lignes."
            return f"Répète le bloc en dessous pour chaque élément de {self.noun(it, True)} ; à chaque tour, {tgt} contient l'élément en cours."
        if isinstance(node, ast.While):
            if isinstance(node.test, ast.Constant) and node.test.value is True:
                return "Répète le bloc en dessous sans fin, jusqu'à rencontrer un `break`."
            return f"Répète le bloc en dessous tant que {self.noun(node.test, True)}."
        if isinstance(node, (ast.With, ast.AsyncWith)):
            parts = []
            for it in node.items:
                ce = it.context_expr
                name = f" (nommé {self.target(it.optional_vars)[0]})" if it.optional_vars is not None else ''
                q = self.qual(ce.func if isinstance(ce, ast.Call) else ce) or ''
                if q.startswith('streamlit.'):
                    w = q.split('.')[-1]
                    where = {'sidebar': 'dans la barre latérale', 'expander': 'dans un volet dépliable',
                             'form': "dans un formulaire (validé d'un coup par son bouton)",
                             'container': 'dans une zone regroupée', 'spinner': "pendant qu'un message d'attente est affiché",
                             'popover': 'dans une bulle', 'status': "dans un bloc d'état", 'chat_message': 'dans une bulle de discussion'}.get(w, f"dans {bt(code_of(ce, 40))}")
                    self.term('st.' + w)
                    parts.append(f"Tout ce qui est créé dans le bloc en dessous s'affiche {where}.")
                elif isinstance(ce, ast.Name) and self.has_st:
                    parts.append(f"Tout ce qui est créé dans le bloc en dessous s'affiche dans la zone {bt(ce.id)} (une colonne, un onglet ou un volet de la page).")
                elif isinstance(ce, ast.Call) and (q == 'open' or (isinstance(ce.func, ast.Name) and ce.func.id == 'open')):
                    parts.append(f"{cap(f_open(Args(self, ce)))}{name} le temps du bloc en dessous, puis le referme automatiquement.")
                    self.term('open')
                else:
                    if isinstance(ce, ast.Call):
                        act = self.value_text(ce, '', []).rstrip('.')
                    else:
                        act = f"Utilise {self.noun(ce, True)}"
                    parts.append(f"{act}{name} le temps du bloc en dessous, puis le libère ou le referme proprement.")
            return ' '.join(parts)
        if isinstance(node, ast.Try) or (hasattr(ast, 'TryStar') and isinstance(node, ast.TryStar)):
            return ("Essaie d'exécuter le bloc en dessous. Si une erreur survient, Python passe au bloc `except` "
                    "au lieu d'arrêter tout le programme.")
        if isinstance(node, ast.ExceptHandler):
            s = "Si une erreur" + (f" de type {bt(code_of(node.type, 40))}" if node.type is not None else '')
            s += " s'est produite dans le `try` juste au-dessus, exécute ce bloc"
            s += f" (l'erreur est disponible sous le nom {bt(node.name)})." if node.name else "."
            return s
        if isinstance(node, ast.Raise):
            if node.exc is None:
                return "Relance l'erreur en cours pour qu'elle remonte plus haut."
            return f"Déclenche volontairement une erreur ({bt(code_of(node.exc, 60))}) : le programme s'arrête ici, sauf si un `try` l'attrape."
        if isinstance(node, ast.Assert):
            return f"Vérifie que {self.noun(node.test, True)} ; si ce n'est pas le cas, arrête le programme avec une erreur."
        if isinstance(node, ast.Pass):
            return "Ne fait rien : sert de bouche-trou là où Python exige une ligne."
        if isinstance(node, ast.Break):
            return "Sort immédiatement de la boucle en cours."
        if isinstance(node, ast.Continue):
            return "Abandonne ce tour de boucle et passe directement au suivant."
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            return f"Précise que {join_fr([bt(n) for n in node.names])} désigne la variable définie en dehors de la fonction (pour pouvoir la modifier)."
        if isinstance(node, ast.Delete):
            return f"Supprime {join_fr([self.target(t)[0] for t in node.targets])}."
        if isinstance(node, ast.Expr):
            v = node.value
            if isinstance(v, ast.Constant):
                if isinstance(v.value, str):
                    return "Texte de documentation : Python l'ignore, il est là pour expliquer le code à celui qui le lit."
                return "Valeur seule : cette ligne n'a aucun effet."
            if isinstance(v, (ast.Yield, ast.YieldFrom)):
                return "Fournit une valeur à celui qui parcourt cette fonction, puis se met en pause jusqu'au prochain tour."
            return self.value_text(v, '', steps)
        cbody = getattr(node, '_dk_cbody', None)
        if cbody is not None and isinstance(node, (ast.Assign, ast.AnnAssign)):
            info = self.cinfo.get(cbody) or {'bases': [], 'decos': []}
            is_enum = any(b.split('.')[-1] in ('Enum', 'IntEnum', 'StrEnum', 'Flag', 'IntFlag') for b in info['bases'])
            if isinstance(node, ast.Assign):
                names = join_fr([bt(code_of(t, 30)) for t in node.targets])
                if is_enum:
                    return f"Déclare la valeur {names} de l'énumération {bt(cbody)} : elle vaut {self.noun(node.value, True)}."
                return (f"Range {self.noun(node.value, True)} dans {names}, un attribut de la classe {bt(cbody)} : "
                        "il est partagé par tous ses objets (tant qu'un objet ne le remplace pas par le sien).")
            kind = bt(code_of(node.annotation, 40))
            auto = 'dataclass' in info['decos'] or any(b.split('[')[0].split('.')[-1] in ('NamedTuple', 'BaseModel', 'TypedDict') for b in info['bases'])
            s = f"Déclare le champ {bt(code_of(node.target, 30))} de la classe {bt(cbody)}, de type attendu {kind}"
            if node.value is not None:
                s += f", avec {self.noun(node.value, True)} comme valeur par défaut"
            s += "."
            if auto:
                s += " Il deviendra un paramètre du constructeur, écrit automatiquement."
            return s
        if isinstance(node, ast.Assign):
            tg, is_col = self.target(node.targets[0])
            if len(node.targets) > 1:
                tg = join_fr([self.target(t)[0] for t in node.targets])
            into = f", puis range le résultat dans {tg}"
            if is_col:
                into = f", puis met le résultat dans {tg} (créée si elle n'existe pas encore)"
            v = node.value
            if isinstance(v, ast.Constant) and not is_col:
                return f"Range la valeur {self.noun(v)} dans {tg}."
            if isinstance(v, ast.Constant) and is_col:
                return f"Remplit {tg} avec la valeur {self.noun(v)} sur toutes les lignes (créée si elle n'existe pas encore)."
            if isinstance(v, ast.Name):
                if is_col:
                    return f"Copie {bt(v.id)} dans {tg} (créée si elle n'existe pas encore)."
                if isinstance(node.targets[0], ast.Name):
                    return (f"{cap(tg)} désigne maintenant la même chose que {bt(v.id)} "
                            "(attention : pour un tableau ou une liste, ce n'est pas une copie).")
                return f"Range ce que contient {bt(v.id)} dans {tg}."
            if isinstance(v, ast.Lambda):
                return f"Définit {self.fn(v)} et lui donne le nom {tg}."
            return self.value_text(v, into, steps)
        if isinstance(node, ast.AnnAssign):
            tg, is_col = self.target(node.target)
            if node.value is None:
                return f"Annonce que {tg} sera de type {bt(code_of(node.annotation, 40))} (simple indication, sans effet)."
            return self.value_text(node.value, f", puis range le résultat dans {tg}", steps)
        if isinstance(node, ast.AugAssign):
            tg, _ = self.target(node.target)
            tpl = AUG.get(type(node.op))
            if tpl and not isinstance(node.value, ast.Call):
                return tpl.format(v=self.noun(node.value, True), t=tg) + "."
            op = OPS.get(type(node.op), '?')
            return f"Met à jour {tg} : sa valeur actuelle {op} {self.noun(node.value, True)}."
        if hasattr(ast, 'Match') and isinstance(node, ast.Match):
            return f"Compare {self.noun(node.subject, True)} à plusieurs cas possibles et exécute le premier bloc `case` qui correspond."
        return f"Instruction Python : {bt(code_of(node))}."

    # ---- résumé du script ----
    def summary(self, tree):
        libs = []
        seen = set()
        for n in ast.walk(tree):
            names = []
            if isinstance(n, ast.Import):
                names = [(a.name, a.asname) for a in n.names]
            elif isinstance(n, ast.ImportFrom) and n.module and (not n.level or self.me is not None):
                names = [(n.module, None)]
            for name, asn in names:
                top = name.split('.')[0]
                if top in seen:
                    continue
                seen.add(top)
                pf = resolve_module(self.names, self.me, name, getattr(n, 'level', 0) or 0) if self.me is not None else None
                if pf is not None:
                    libs.append({'name': top, 'as': asn, 'desc': f"un autre fichier de ce projet ({bt(pf[4:] + '/' if pf.startswith('dir:') else pf)}).", 'status': 'projet'})
                    continue
                real = top in self.avail.get('real', ()) or top in getattr(sys, 'stdlib_module_names', ())
                status = 'mini' if top in self.avail.get('shim', ()) else 'ok' if real else 'doublure'
                libs.append({'name': top, 'as': asn, 'desc': self.libs.get(name) or self.libs.get(top) or '', 'status': status})
        reads, writes = [], []
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            q = self.qual(n.func) or (n.func.id if isinstance(n.func, ast.Name) else '')
            a = Args(self, n)
            line = getattr(n, 'lineno', 0)
            if q.startswith('pandas.read_'):
                kind = q.split('read_')[-1]
                reads.append({'line': line, 'what': kind, 'src': code_of(n.args[0], 60) if n.args else ''})
            elif q in ('sqlite3.connect', 'sqlalchemy.create_engine') or q.endswith('.connect') and q.split('.')[0] in self.libs:
                reads.append({'line': line, 'what': 'base de données', 'src': code_of(n.args[0], 50) if n.args else ''})
            elif q.startswith('xbbg.') or q.startswith('blpapi') or q.startswith('pdblp'):
                reads.append({'line': line, 'what': 'Bloomberg', 'src': code_of(n.args[0], 50) if n.args else ''})
            elif q in ('requests.get', 'requests.post'):
                reads.append({'line': line, 'what': 'adresse web', 'src': code_of(n.args[0], 60) if n.args else ''})
            elif q == 'streamlit.file_uploader':
                reads.append({'line': line, 'what': "fichier déposé par l'utilisateur", 'src': ''})
            elif isinstance(n.func, ast.Attribute) and n.func.attr in ('to_csv', 'to_excel', 'to_sql', 'to_parquet', 'savefig', 'to_pickle') and n.args:
                writes.append({'line': line, 'what': n.func.attr, 'dst': code_of(n.args[0], 60)})
        funcs = [{'name': k, 'line': v} for k, v in sorted(self.funcs.items(), key=lambda kv: kv[1])]
        classes = []
        for c in sorted(self.cinfo.values(), key=lambda c: c['line']):
            if c.get('file') is not None and c.get('file') != self.me:
                continue        # une classe importée d'un autre fichier : elle est décrite avec son propre fichier
            ms = [{'name': m, 'line': l, 'kind': c['kinds'].get(m, 'méthode')} for m, l in sorted(c['methods'].items(), key=lambda kv: kv[1])]
            classes.append({'name': c['name'], 'line': c['line'], 'bases': c['bases'], 'methods': ms[:24],
                            'attrs': (c['fields'] + [a for a in c['attrs'] if a not in c['fields']])[:16], 'consts': c['consts'][:10], 'decos': c['decos']})
        return {'libs': libs, 'reads': reads[:12], 'writes': writes[:12], 'funcs': funcs[:30], 'classes': classes[:20], 'streamlit': self.has_st}


def explain_code(src, kb=None, libs=None, avail=None, project=None, me=None, names=None, off=0):
    """Explique un fichier. project / me / names : l'index du projet, le nom de ce fichier, tous les noms de fichiers.
    off : le décalage des numéros d'instruction de ce fichier dans le projet."""
    tree = ast.parse(src)
    lines = src.split('\n')
    stmts = index_statements(tree, lines)
    ex = Explainer(tree, kb, libs, avail, project, me, names)
    out = []
    for s in stmts:
        e = ex.stmt(s['node'])
        nd = s['node']
        out.append({'id': s['id'] + off, 'l1': s['l1'], 'l2': s['l2'], 'depth': s['depth'], 'parent': None if s['parent'] is None else s['parent'] + off,
                    'ty': type(nd).__name__, 'block': bool(s['compound']),
                    'assign': isinstance(nd, ast.AnnAssign) or (isinstance(nd, ast.Assign) and len(nd.targets) == 1),
                    'code': snippet(lines, s['l1'], s['l2']), **e})
    return {'stmts': out, 'summary': ex.summary(tree)}


# --------------------------------------------------------------------------
# SQL
# --------------------------------------------------------------------------
_SQL_START = re.compile(r'^\s*(?:--[^\n]*\n\s*)*\(?\s*(SELECT|WITH|INSERT|UPDATE|DELETE|CREATE|MERGE|EXEC|DROP|ALTER|TRUNCATE)\b', re.I)
_TOK = re.compile(r"""(--[^\n]*|/\*.*?\*/)|('(?:[^']|'')*'|"(?:[^"]|"")*"|\[[^\]]*\]|`[^`]*`)|(\()|(\))|([A-Za-z_][\w$]*)|(\s+)|(.)""", re.S)
JOINW = ('INNER', 'LEFT', 'RIGHT', 'FULL', 'CROSS', 'NATURAL', 'OUTER', 'JOIN')
SQLAGG = {'SUM': 'la somme', 'AVG': 'la moyenne', 'MIN': 'le minimum', 'MAX': 'le maximum', 'COUNT': 'le nombre de valeurs',
          'TOTAL': 'la somme', 'GROUP_CONCAT': 'la liste collée', 'STDEV': "l'écart-type", 'MEDIAN': 'la médiane'}


def looks_sql(s):
    return bool(_SQL_START.match(s)) and len(s) > 14 and bool(re.search(r'\b(FROM|INTO|SET|TABLE|VALUES|VIEW|PROCEDURE)\b', s, re.I))


def _tokens(sql):
    out = []
    depth = 0
    for m in _TOK.finditer(sql):
        com, st, lp, rp, word, ws, other = m.groups()
        if lp:
            out.append(('(', '(', depth, m.start(), m.end()))
            depth += 1
        elif rp:
            depth = max(0, depth - 1)
            out.append((')', ')', depth, m.start(), m.end()))
        elif word:
            out.append(('w', word, depth, m.start(), m.end()))
        elif com:
            out.append(('c', com, depth, m.start(), m.end()))
        elif st:
            out.append(('s', st, depth, m.start(), m.end()))
        elif ws:
            continue
        else:
            out.append(('o', other, depth, m.start(), m.end()))
    return out


def split_statements(sql):
    parts, start = [], 0
    for kind, text, depth, a, b in _tokens(sql):
        if kind == 'o' and text == ';' and depth == 0:
            if sql[start:a].strip():
                parts.append(sql[start:a].strip())
            start = b
    if sql[start:].strip():
        parts.append(sql[start:].strip())
    return [p for p in parts if re.sub(r'--[^\n]*|/\*.*?\*/', '', p, flags=re.S).strip()]


def split_clauses(sql):
    toks = [t for t in _tokens(sql) if t[0] != 'c']
    marks = []   # (kw, start, body_start, extra)
    i = 0
    n = len(toks)
    seen_main = False
    while i < n:
        kind, text, depth, a, b = toks[i]
        if kind == 'w' and depth == 0:
            W = text.upper()
            nxt = toks[i + 1][1].upper() if i + 1 < n and toks[i + 1][0] == 'w' else ''
            kw = None
            end = b
            extra = None
            if W in ('SELECT', 'FROM', 'WHERE', 'HAVING', 'LIMIT', 'OFFSET', 'VALUES', 'UPDATE', 'QUALIFY'):
                kw = W
            elif W == 'WITH' and not marks:
                kw = W
            elif W == 'SET' and marks and marks[0][0] == 'UPDATE':
                kw = W
            elif W in ('GROUP', 'ORDER') and nxt == 'BY':
                kw = W + ' BY'
                end = toks[i + 1][4]
                i += 1
            elif W in ('INSERT', 'DELETE', 'MERGE') and nxt in ('INTO', 'FROM'):
                kw = W + ' ' + nxt
                end = toks[i + 1][4]
                i += 1
            elif W in ('CREATE', 'DROP', 'ALTER', 'TRUNCATE', 'EXEC', 'EXECUTE') and not marks:
                kw = W
            elif W in ('UNION', 'EXCEPT', 'INTERSECT'):
                kw = W
                if nxt == 'ALL':
                    kw += ' ALL'
                    end = toks[i + 1][4]
                    i += 1
            elif W in JOINW:
                j = i
                words = []
                while j < n and toks[j][0] == 'w' and toks[j][1].upper() in JOINW and toks[j][2] == 0:
                    words.append(toks[j][1].upper())
                    j += 1
                    if words[-1] == 'JOIN':
                        break
                if words and words[-1] == 'JOIN':
                    kw = 'JOIN'
                    extra = words[0] if words[0] != 'JOIN' else 'INNER'
                    end = toks[j - 1][4]
                    i = j - 1
            if kw:
                marks.append((kw, a, end, extra))
        i += 1
    clauses = []
    for k, (kw, a, bstart, extra) in enumerate(marks):
        stop = marks[k + 1][1] if k + 1 < len(marks) else len(sql)
        clauses.append({'kw': kw, 'raw': sql[a:stop].strip(), 'body': sql[bstart:stop].strip().rstrip(';').strip(), 'jtype': extra})
    return clauses


def _split_top(text, sep=','):
    parts, depth, cur, q = [], 0, [], None
    i = 0
    while i < len(text):
        ch = text[i]
        if q:
            cur.append(ch)
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
            cur.append(ch)
        elif ch == '(':
            depth += 1
            cur.append(ch)
        elif ch == ')':
            depth -= 1
            cur.append(ch)
        elif ch == sep and depth == 0:
            parts.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    if ''.join(cur).strip():
        parts.append(''.join(cur).strip())
    return parts


def _split_kw(text, words):
    """Coupe sur des mots-clés au niveau 0 ; renvoie [(séparateur_précédent, morceau)]."""
    toks = _tokens(text)
    out, start, prev = [], 0, None
    pending_between = False
    for kind, t, depth, a, b in toks:
        if kind == 'w' and depth == 0:
            W = t.upper()
            if W == 'BETWEEN':
                pending_between = True
            elif W in words:
                if W == 'AND' and pending_between:
                    pending_between = False
                    continue
                out.append((prev, text[start:a].strip()))
                prev = W
                start = b
    out.append((prev, text[start:].strip()))
    return out


def _sq(s):
    s = ' '.join(s.split())
    return bt(s if len(s) <= 70 else s[:69] + '…')


def sql_expr_fr(e):
    e = e.strip()
    m = re.match(r'^(\w+)\s*\((.*)\)$', e, re.S)
    if e == '*':
        return 'toutes les colonnes'
    if re.match(r'^\w+\.\*$', e):
        return f"toutes les colonnes de {bt(e[:-2])}"
    if re.search(r'\bOVER\s*\(', e, re.I):
        return f"{_sq(e)} (calcul sur une fenêtre de lignes : `OVER`)"
    if m and _balanced(m.group(2)):
        fn, arg = m.group(1).upper(), m.group(2).strip()
        if fn == 'COUNT':
            if arg == '*':
                return 'le nombre de lignes'
            md = re.match(r'^DISTINCT\s+(.*)$', arg, re.I | re.S)
            if md:
                return f"le nombre de valeurs distinctes de {_sq(md.group(1))}"
            return f"le nombre de valeurs non vides de {_sq(arg)}"
        if fn in SQLAGG:
            quoi = sql_expr_fr(arg) if re.match(r'^[\w.]+$', arg) is None else bt(arg)
            return f"{SQLAGG[fn]} de {quoi}"
        if fn == 'ROUND':
            parts = _split_top(arg)
            return f"{sql_expr_fr(parts[0])}, arrondi à {parts[1] if len(parts) > 1 else '0'} décimale(s)"
        if fn in ('COALESCE', 'IFNULL', 'ISNULL', 'NVL'):
            parts = _split_top(arg)
            return f"{_sq(parts[0])}, ou {_sq(parts[1]) if len(parts) > 1 else '…'} si c'est vide"
        if fn == 'CAST':
            return f"{_sq(arg)} (changement de type)"
        if fn in ('UPPER', 'LOWER'):
            return f"{_sq(arg)} en {'majuscules' if fn == 'UPPER' else 'minuscules'}"
        if fn in ('SUBSTR', 'SUBSTRING', 'LEFT', 'RIGHT'):
            return f"un morceau du texte {_sq(_split_top(arg)[0])}"
        if fn in ('DATE', 'STRFTIME', 'DATEDIFF', 'JULIANDAY', 'DATEADD', 'YEAR', 'MONTH'):
            return f"{_sq(e)} (calcul sur des dates)"
    if re.match(r'^CASE\b', e, re.I):
        return f"une valeur choisie selon des conditions ({_sq(e)}) — l'équivalent d'un SI()"
    if re.match(r'^[\w.\[\]"`]+$', e):
        return bt(e)
    return f"le calcul {_sq(e)}"


def _balanced(s):
    d = 0
    for ch in s:
        if ch == '(':
            d += 1
        elif ch == ')':
            d -= 1
            if d < 0:
                return False
    return d == 0


def _alias_split(item):
    parts = _split_kw(item, ('AS',))
    if len(parts) == 2 and re.match(r'^[\w"\[\]`]+$', parts[1][1]):
        return parts[0][1], parts[1][1].strip('"[]`')
    m = re.match(r'^(.*\))\s+([A-Za-z_]\w*)$', item, re.S)
    if m and _balanced(m.group(1)) and m.group(2).upper() not in ('END', 'DESC', 'ASC'):
        return m.group(1), m.group(2)
    return item, None


_CMPSQL = [('>=', 'atteint ou dépasse'), ('<=', 'ne dépasse pas'), ('<>', 'ne vaut pas'),
           ('!=', 'ne vaut pas'), ('=', 'vaut'), ('>', 'dépasse'), ('<', 'est en dessous de')]


def sql_pred_fr(p):
    p = p.strip()
    if p.startswith('(') and p.endswith(')') and _balanced(p[1:-1]):
        return '(' + sql_cond_fr(p[1:-1]) + ')'
    m = re.match(r'^(.*?)\s+IS\s+NOT\s+NULL$', p, re.I | re.S)
    if m:
        return f"{_sq(m.group(1))} n'est pas vide"
    m = re.match(r'^(.*?)\s+IS\s+NULL$', p, re.I | re.S)
    if m:
        return f"{_sq(m.group(1))} est vide"
    m = re.match(r'^(.*?)\s+(NOT\s+)?BETWEEN\s+(.*?)\s+AND\s+(.*)$', p, re.I | re.S)
    if m:
        return f"{_sq(m.group(1))} {'n’est pas' if m.group(2) else 'est'} entre {_sq(m.group(3))} et {_sq(m.group(4))}"
    m = re.match(r'^(.*?)\s+(NOT\s+)?IN\s*\((.*)\)$', p, re.I | re.S)
    if m:
        inner = m.group(3)
        what = "du résultat d'une sous-requête" if re.match(r'^\s*SELECT\b', inner, re.I) else f"de la liste ({' '.join(inner.split())[:60]})"
        return f"{_sq(m.group(1))} {'ne fait pas partie' if m.group(2) else 'fait partie'} {what}"
    m = re.match(r'^(.*?)\s+(NOT\s+)?I?LIKE\s+(.*)$', p, re.I | re.S)
    if m:
        return f"{_sq(m.group(1))} {'ne ressemble pas' if m.group(2) else 'ressemble'} au modèle {_sq(m.group(3))} (`%` = n'importe quel texte)"
    m = re.match(r'^(NOT\s+)?EXISTS\s*\(', p, re.I)
    if m:
        return f"la sous-requête {'ne renvoie aucune' if m.group(1) else 'renvoie au moins une'} ligne"
    d = 0
    for i, ch in enumerate(p):
        if ch == '(':
            d += 1
        elif ch == ')':
            d -= 1
        elif d == 0:
            for op, fr in _CMPSQL:
                if p.startswith(op, i):
                    l, r = p[:i].strip(), p[i + len(op):].strip()
                    if l and r:
                        return f"{_sq(l)} {fr} {_sq(r)}"
    return _sq(p)


def sql_cond_fr(text):
    ors = _split_kw(text, ('OR',))
    out = []
    for _, part in ors:
        ands = _split_kw(part, ('AND',))
        out.append(' ET '.join(sql_pred_fr(x[1]) for x in ands if x[1]))
    return ' OU '.join(out)


def _table_fr(t):
    t = t.strip()
    if t.startswith('('):
        m = re.match(r'^\((.*)\)\s*(?:AS\s+)?(\w+)?$', t, re.I | re.S)
        al = m.group(2) if m else None
        return "une sous-requête (une requête dans la requête)" + (f", surnommée {bt(al)}" if al else '')
    m = re.match(r'^([\w.\[\]"`#@]+)(?:\s+(?:AS\s+)?(\w+))?$', t, re.I)
    if m:
        return f"la table {bt(m.group(1))}" + (f" (surnommée {bt(m.group(2))})" if m.group(2) else '')
    return _sq(t)


def explain_sql(sql):
    sql = sql.strip().rstrip(';').strip()
    clauses = split_clauses(sql)
    out = []
    for c in clauses:
        kw, body = c['kw'], c['body']
        item = {'kw': kw if kw != 'JOIN' else (c['jtype'] + ' JOIN'), 'code': ' '.join(c['raw'].split())[:400], 't': ''}
        try:
            if kw == 'WITH':
                ctes = []
                for part in _split_top(body):
                    m = re.match(r'^(?:RECURSIVE\s+)?([\w"\[\]`]+)\s*(?:\([^)]*\)\s*)?AS\s*\((.*)\)$', part, re.I | re.S)
                    if m:
                        ctes.append({'name': m.group(1), 'clauses': explain_sql(m.group(2))['clauses']})
                names = join_fr([bt(x['name']) for x in ctes])
                item['t'] = (f"Prépare {len(ctes) or 'des'} tableau(x) intermédiaire(s) : {names}. La suite de la requête peut "
                             "s'en servir comme de vraies tables.")
                item['ctes'] = ctes
            elif kw == 'SELECT':
                b = body
                extra = ''
                m = re.match(r'^DISTINCT\b\s*', b, re.I)
                if m:
                    b = b[m.end():]
                    extra += " Les lignes en double sont supprimées (`DISTINCT`)."
                m = re.match(r'^TOP\s+\(?(\d+)\)?\s*', b, re.I)
                if m:
                    b = b[m.end():]
                    extra += f" Seules les {m.group(1)} premières lignes sont gardées (`TOP`)."
                items = []
                for it in _split_top(b):
                    e, al = _alias_split(it)
                    items.append(sql_expr_fr(e) + (f", nommé {bt(al)}" if al else ''))
                if len(items) == 1 and items[0] == 'toutes les colonnes':
                    item['t'] = "Affiche toutes les colonnes (`*`)." + extra
                else:
                    item['t'] = "Choisit ce qui apparaît dans le résultat : " + ' ; '.join(items[:12]) + ('…' if len(items) > 12 else '') + "." + extra
            elif kw == 'FROM':
                tabs = _split_top(body)
                item['t'] = "Part de " + join_fr([_table_fr(t) for t in tabs]) + "."
            elif kw == 'JOIN':
                jt = c['jtype']
                parts = _split_kw(body, ('ON', 'USING'))
                tab = _table_fr(parts[0][1])
                cond = ''
                if len(parts) > 1:
                    cond = (f" en associant les lignes où {sql_cond_fr(parts[1][1])}" if parts[1][0] == 'ON'
                            else f" en associant les lignes qui ont le même {_sq(parts[1][1].strip('() '))}")
                how = {'INNER': " Seules les lignes qui ont une correspondance des deux côtés sont gardées.",
                       'LEFT': " Toutes les lignes de la table de départ sont gardées ; sans correspondance, les colonnes ajoutées restent vides.",
                       'RIGHT': " Toutes les lignes de la table ajoutée sont gardées.",
                       'FULL': " Toutes les lignes des deux tables sont gardées.",
                       'CROSS': " Chaque ligne de gauche est combinée avec chaque ligne de droite.",
                       'NATURAL': " L'association se fait sur les colonnes de même nom."}.get(jt, '')
                item['t'] = f"Colle à côté les colonnes de {tab}{cond}.{how}"
            elif kw == 'WHERE':
                item['t'] = f"Filtre les lignes : ne garde que celles où {sql_cond_fr(body)}."
            elif kw == 'GROUP BY':
                cols = join_fr([_sq(x) for x in _split_top(body)])
                item['t'] = (f"Regroupe les lignes qui ont la même valeur de {cols} : le résultat aura une seule ligne par groupe, "
                             "et les fonctions SUM, AVG, COUNT… se calculent groupe par groupe.")
            elif kw == 'HAVING':
                item['t'] = f"Filtre les groupes (après le regroupement) : ne garde que ceux où {sql_cond_fr(body)}."
            elif kw == 'ORDER BY':
                parts = []
                for it in _split_top(body):
                    m = re.match(r'^(.*?)\s+(ASC|DESC)$', it, re.I | re.S)
                    if m and m.group(2).upper() == 'DESC':
                        parts.append(f"{_sq(m.group(1))} du plus grand au plus petit")
                    else:
                        parts.append(f"{_sq(m.group(1) if m else it)} du plus petit au plus grand")
                item['t'] = "Trie le résultat par " + ', puis par '.join(parts) + "."
            elif kw == 'LIMIT':
                item['t'] = f"Ne garde que les {body} premières lignes du résultat."
            elif kw == 'OFFSET':
                item['t'] = f"Saute les {body} premières lignes."
            elif kw.startswith('UNION'):
                item['t'] = "Empile en dessous le résultat de la requête qui suit" + (
                    " (en gardant les doublons)." if 'ALL' in kw else " (en supprimant les doublons).")
            elif kw in ('EXCEPT', 'INTERSECT'):
                item['t'] = "Compare avec le résultat de la requête qui suit : " + (
                    "ne garde que les lignes absentes de celle-ci." if kw == 'EXCEPT' else "ne garde que les lignes communes.")
            elif kw == 'INSERT INTO':
                item['t'] = f"Ajoute de nouvelles lignes dans la table {_sq(body.split('(')[0])}."
            elif kw == 'VALUES':
                item['t'] = "Les valeurs à insérer, une parenthèse par ligne."
            elif kw == 'UPDATE':
                item['t'] = f"Modifie des lignes existantes de la table {_sq(body)}."
            elif kw == 'SET':
                item['t'] = "Nouvelles valeurs : " + ' ; '.join(_sq(x) for x in _split_top(body)) + "."
            elif kw == 'DELETE FROM':
                item['t'] = f"Supprime des lignes de la table {_sq(body)} — toutes les lignes s'il n'y a pas de `WHERE`."
            elif kw == 'CREATE':
                item['t'] = "Crée un nouvel objet dans la base (table, vue…)." + (
                    " Son contenu vient de la requête qui suit." if re.search(r'\bAS\s*$', body, re.I) else '')
            elif kw == 'DROP':
                item['t'] = f"Supprime définitivement {_sq(body)} de la base."
            elif kw in ('EXEC', 'EXECUTE'):
                item['t'] = f"Lance une procédure enregistrée dans la base : {_sq(body)}."
            else:
                item['t'] = f"Instruction SQL {bt(kw)}."
        except Exception:
            item['t'] = f"Clause {bt(kw)}."
        out.append(item)
    kws = [c['kw'] for c in clauses]
    note = ''
    if 'SELECT' in kws and len(kws) >= 3:
        note = ("Ordre réel de calcul : FROM et JOIN d'abord, puis WHERE, GROUP BY, HAVING, SELECT, et enfin ORDER BY et LIMIT — "
                "même si SELECT est écrit en premier.")
    return {'clauses': out, 'note': note, 'sql': sql[:1500]}


# ==========================================================================
# 2. LE MOTEUR DE SUIVI
#    Exécute le script sous surveillance et note ce qui change après chaque ligne.
# ==========================================================================
X = sys.modules[__name__]      # les fonctions de la partie 1, appelées ici sous le nom X.fonction
# -*- coding: utf-8 -*-
"""Moteur du décodeur : exécution pas à pas, aperçus, doublures, mini-Streamlit, SQL, atelier."""
import ast
import base64
import contextlib
import csv
import datetime as _dt
import enum
import functools
import importlib.abc
import importlib.machinery
import importlib.util
import io
import json
import math
import os
import re
import sqlite3
import sys
import time
import types
import warnings

os.environ.setdefault('MPLBACKEND', 'Agg')
import numpy as np
import pandas as pd


USER_FILE = '<ton_code>'
PROJ_PREFIX = '<projet>/'       # nom donné à Python pour le code d'un autre fichier du projet
DB_FILE = 'boutique.db'
BIG = 1_500_000
MAX_STEPS = 1500
MAX_REP = 3
MAX_CALLS = 3
MAX_ENTRY_SM = 300
MAX_MOD_STEPS = 600            # en local : étapes détaillées, au total, dans le code de premier niveau des fichiers importés
MAX_MOD_FILE = 120             # … et par fichier importé
CO_ITEMS = 40                   # éléments d'une liste ou d'un dictionnaire gardés dans un aperçu
PREVIEW_ROWS = 8                # lignes d'un tableau gardées dans un aperçu
LOCAL = False                   # True quand le moteur tourne sur l'ordinateur (tracer.py) : vrais fichiers, vraies bibliothèques
LOCAL_LIBS = {}                 # en local : bibliothèques absentes, écartées à la demande, et si --simuler est demandé
KEEP_CELLS = 400_000            # en local : taille jusqu'à laquelle on garde une copie d'un tableau pour retrouver les lignes touchées
TOUCH_ROWS = 12                 # lignes touchées montrées en plus de l'aperçu
TIME_BUDGET = 15.0
NB = ' '

WORKDIR = os.getcwd()
KB = {}
LIBS = {}
REAL = {'pandas', 'numpy', 'sqlite3', 'matplotlib', 'dateutil', 'pytz', 'six'}
SHIMS = {'streamlit', 'plotly'}
DATASETS = {}
CTX = None           # exécution en cours
SESSION = {}         # st.session_state, conservé entre deux relances
_DF_CACHE = {}


_HIDDEN = (types.ModuleType, types.FunctionType, types.BuiltinFunctionType, types.MethodType, type, staticmethod, classmethod, property)


def is_user_file(fn):
    return fn == USER_FILE or fn.startswith(PROJ_PREFIX)


class DKStop(BaseException):
    pass


class StStop(BaseException):
    pass


def note(msg):
    if CTX is not None and msg not in CTX.notices:
        CTX.notices.append(msg)


# --------------------------------------------------------------------------
# Affichage des valeurs
# --------------------------------------------------------------------------
def fmt_num(v):
    if isinstance(v, (bool, np.bool_)):
        return 'True' if v else 'False'
    if isinstance(v, (int, np.integer)):
        v = int(v)
        return f"{v:,}".replace(',', NB) if abs(v) >= 10000 else str(v)
    f = float(v)
    if math.isnan(f):
        return None
    if math.isinf(f):
        return 'inf' if f > 0 else '-inf'
    a = abs(f)
    if a != 0 and (a < 1e-4 or a >= 1e15):
        return f"{f:.4g}"
    s = f"{f:,.6f}".rstrip('0')
    if s.endswith('.'):
        s += '0'
    if a < 10000:
        s = s.replace(',', '')
    return s.replace(',', NB)


def short_repr(v, n=80):
    try:
        s = repr(v)
    except Exception:
        s = '<' + type(v).__name__ + '>'
    s = ' '.join(s.split())
    return s if len(s) <= n else s[:n - 1] + '…'


def cell(v):
    if v is None or v is pd.NaT or v is pd.NA:
        return None
    if isinstance(v, str):
        return v if len(v) <= 60 else v[:59] + '…'
    if isinstance(v, (bool, np.bool_, int, np.integer, float, np.floating)):
        return fmt_num(v)
    if isinstance(v, (pd.Timestamp, _dt.datetime)):
        if pd.isna(v):
            return None
        if v.hour == 0 and v.minute == 0 and v.second == 0:
            return v.strftime('%Y-%m-%d')
        return v.strftime('%Y-%m-%d %H:%M:%S')
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, np.datetime64):
        return cell(pd.Timestamp(v))
    if isinstance(v, (pd.Timedelta, _dt.timedelta, np.timedelta64)):
        try:
            return None if pd.isna(v) else str(pd.Timedelta(v))
        except Exception:
            return str(v)
    if isinstance(v, Fake):
        return '⟨simulé⟩'
    if isinstance(v, (pd.DataFrame, pd.Series, np.ndarray)):
        return '⟨' + brief(v) + '⟩'
    return short_repr(v, 60)


def kind_of(dt):
    try:
        if pd.api.types.is_bool_dtype(dt):
            return 'bool'
        if pd.api.types.is_numeric_dtype(dt):
            return 'num'
        if pd.api.types.is_datetime64_any_dtype(dt):
            return 'date'
        if pd.api.types.is_timedelta64_dtype(dt):
            return 'num'
    except Exception:
        pass
    return 'text'


def colname(c):
    if isinstance(c, tuple):
        return ' | '.join(str(x) for x in c if str(x) != '')
    return str(c)


def _idx_cell(i):
    if isinstance(i, tuple):
        return ' | '.join(str(cell(x)) for x in i)
    c = cell(i)
    return 'NaN' if c is None else c


def _idx_name(obj):
    try:
        names = [str(n) for n in obj.index.names if n is not None]
        return ' | '.join(names) if names else None
    except Exception:
        return None


def preview_df(df, n=8, maxcols=24):
    rows, cols = df.shape
    head = df.iloc[:n, :maxcols]
    columns = []
    for i in range(head.shape[1]):
        dt = head.dtypes.iloc[i]
        columns.append({'n': colname(head.columns[i]), 'd': str(dt), 'k': kind_of(dt)})
    data = [[cell(v) for v in row] for row in head.itertuples(index=False, name=None)]
    idx = df.index
    plain = isinstance(idx, pd.RangeIndex) and idx.start == 0 and idx.step == 1
    return {'rows': int(rows), 'cols': int(cols), 'columns': columns, 'data': data,
            'index': [_idx_cell(i) for i in head.index], 'iname': _idx_name(df), 'plain': bool(plain)}


def brief(v):
    try:
        if isinstance(v, pd.DataFrame):
            return f"tableau de {fmt_num(v.shape[0])} lignes × {v.shape[1]} colonnes"
        if isinstance(v, pd.Series):
            return f"colonne de {fmt_num(len(v))} valeurs"
        if isinstance(v, np.ndarray):
            return f"tableau NumPy de forme {tuple(v.shape)}"
        if isinstance(v, str):
            return short_repr(v, 50)
        if isinstance(v, (list, tuple, set, dict)):
            return f"{TYPE_FR.get(type(v).__name__, type(v).__name__)} de {len(v)} éléments"
        if isinstance(v, Fake):
            return 'valeur simulée'
        if isinstance(v, enum.Enum):
            return type(v).__name__ + '.' + str(v.name)
        if v is None or isinstance(v, (bool, int, float, np.generic, _dt.date)):
            c = cell(v)
            return 'None' if v is None else ('NaN' if c is None else c)
    except Exception:
        pass
    return type_label(v)


TYPE_FR = {'list': 'liste', 'tuple': 'tuple (liste figée)', 'dict': 'dictionnaire', 'set': 'ensemble', 'str': 'texte',
           'int': 'nombre entier', 'float': 'nombre décimal', 'bool': 'vrai/faux', 'NoneType': 'vide (None)',
           'Timestamp': 'date', 'datetime': 'date et heure', 'date': 'date', 'Timedelta': 'durée', 'timedelta': 'durée',
           'Connection': 'connexion à une base de données', 'Cursor': 'curseur SQL', 'DataFrameGroupBy': 'regroupement en attente (GroupBy)',
           'SeriesGroupBy': 'regroupement en attente (GroupBy)', 'Rolling': 'fenêtre glissante', 'Figure': 'figure (graphique)',
           'Axes': 'zone de dessin (graphique)', 'TextIOWrapper': 'fichier ouvert', 'Index': 'index', 'RangeIndex': 'index',
           'DatetimeIndex': 'index de dates', 'MultiIndex': 'index à plusieurs niveaux', 'FakeFigure': 'graphique Plotly (simplifié)',
           'StBox': 'zone du dashboard', 'Styler': 'tableau mis en forme', 'range': 'suite de nombres', 'Path': 'chemin de fichier',
           'PosixPath': 'chemin de fichier', 'Response': 'réponse web', 'Period': 'période', 'ExcelWriter': 'fichier Excel ouvert',
           'Categorical': 'catégories', 'Generator': 'générateur aléatoire', '_XlFile': 'classeur Excel ouvert',
           '_XlWriter': 'classeur Excel en écriture'}


def type_label(v):
    n = type(v).__name__
    return TYPE_FR.get(n, 'objet ' + n)


USER_MODULES = {'__main__'}      # là où vivent les classes écrites par l'utilisateur (le script, puis les fichiers du projet)


def is_user_obj(v):
    """Un objet fabriqué à partir d'une classe écrite dans le code décodé (ni énumération, ni erreur, ni tuple nommé)."""
    try:
        t = type(v)
        return (getattr(t, '__module__', None) in USER_MODULES and not isinstance(v, (BaseException, enum.Enum, type, tuple))
                and isinstance(getattr(v, '__dict__', None), dict))
    except Exception:
        return False


def obj_attrs(v, limit=24):
    out = []
    for k, x in list(vars(v).items()):
        if not isinstance(k, str) or k.startswith('__') or isinstance(x, _HIDDEN):
            continue
        if len(out) >= limit:
            break
        out.append((k, x))
    return out


def summarize(v, n=None):
    try:
        return _summarize(v, n or PREVIEW_ROWS)
    except Exception:
        return {'t': 'ob', 'label': type_label(v), 'repr': '(aperçu impossible)'}


def _summarize(v, n):
    if isinstance(v, pd.DataFrame):
        d = preview_df(v, n)
        d.update(t='df', label='tableau (DataFrame)')
        return d
    if isinstance(v, pd.Series):
        head = v.iloc[:n]
        idx = v.index
        plain = isinstance(idx, pd.RangeIndex) and idx.start == 0 and idx.step == 1
        return {'t': 'se', 'label': 'colonne (Series)', 'name': None if v.name is None else colname(v.name), 'rows': int(len(v)),
                'd': str(v.dtype), 'k': kind_of(v.dtype), 'index': [_idx_cell(i) for i in head.index],
                'data': [cell(x) for x in head.tolist()], 'iname': _idx_name(v), 'plain': bool(plain)}
    if isinstance(v, np.ndarray):
        if v.ndim <= 1:
            data = [[cell(x) for x in v.ravel()[:12].tolist()]]
        elif v.ndim == 2:
            data = [[cell(x) for x in row] for row in v[:6, :10].tolist()]
        else:
            data = [[cell(x) for x in v.ravel()[:12].tolist()]]
        return {'t': 'nd', 'label': 'tableau NumPy', 'shape': [int(s) for s in v.shape], 'd': str(v.dtype),
                'k': kind_of(v.dtype), 'data': data, 'size': int(v.size)}
    if isinstance(v, pd.Index):
        return {'t': 'co', 'label': type_label(v), 'len': int(len(v)),
                'repr': ', '.join(str(cell(x)) for x in v[:12]) + ('…' if len(v) > 12 else '')}
    if isinstance(v, Fake):
        return {'t': 'fk', 'label': 'valeur simulée', 'repr': v._n}
    if v is None:
        return {'t': 'sc', 'label': 'vide (None)', 'repr': 'None'}
    if isinstance(v, (bool, np.bool_)):
        return {'t': 'sc', 'label': 'vrai/faux', 'repr': str(bool(v))}
    if isinstance(v, (int, np.integer)):
        return {'t': 'sc', 'label': 'nombre entier', 'repr': fmt_num(v)}
    if isinstance(v, (float, np.floating)):
        return {'t': 'sc', 'label': 'nombre décimal', 'repr': fmt_num(v) or 'NaN (vide)'}
    if isinstance(v, str):
        return {'t': 'sc', 'label': 'texte', 'repr': short_repr(v, 160), 'len': len(v)}
    if isinstance(v, (_dt.date, pd.Timestamp, pd.Timedelta, _dt.timedelta, np.datetime64)):
        return {'t': 'sc', 'label': type_label(v), 'repr': cell(v) or 'NaT (vide)'}
    if isinstance(v, (list, tuple, set, frozenset, dict)):
        d = {'t': 'co', 'label': TYPE_FR.get(type(v).__name__, type(v).__name__), 'len': len(v), 'repr': _crepr(v)}
        # le contenu, élément par élément : pour dessiner des cases (liste) ou des cartes clé → valeur (dictionnaire)
        if isinstance(v, dict):
            d['kind'] = 'dict'
            d['pairs'] = [[short_repr(_plain(k), 24), _erepr(x)] for k, x in list(v.items())[:CO_ITEMS]]
        else:
            d['kind'] = 'list' if isinstance(v, list) else 'tuple' if isinstance(v, tuple) else 'set'
            d['items'] = [_erepr(x) for x in list(v)[:CO_ITEMS]]
            if isinstance(v, tuple) and isinstance(getattr(v, '_fields', None), tuple):
                d['fields'] = [str(f) for f in v._fields[:CO_ITEMS]]      # tuple nommé : le nom de chaque case
        return d
    if isinstance(v, enum.Enum):
        return {'t': 'sc', 'label': "valeur d'énumération", 'repr': type(v).__name__ + '.' + str(v.name)}
    if isinstance(v, io.IOBase):
        return {'t': 'ob', 'label': type_label(v), 'repr': '<fichier ouvert : ' + os.path.basename(str(getattr(v, 'name', ''))) + '>'}
    if is_user_obj(v):
        every = obj_attrs(v, 10 ** 6)
        d = {'t': 'ob', 'label': type_label(v), 'repr': short_repr(v, 100), 'cls': type(v).__name__,
             'attrs': [{'n': k, 'v': brief(x), 'l': type_label(x)} for k, x in every[:12]]}
        if len(every) > 12:
            d['more'] = len(every) - 12
        return d
    tn = type(v).__name__
    if 'GroupBy' in tn:
        try:
            return {'t': 'ob', 'label': TYPE_FR['DataFrameGroupBy'], 'repr': f"{v.ngroups} groupes — en attente d'un calcul (somme, moyenne…)"}
        except Exception:
            pass
    return {'t': 'ob', 'label': type_label(v), 'repr': short_repr(v, 100)}


def _crepr(v, n=160):
    try:
        if isinstance(v, dict):
            parts = [f"{short_repr(_plain(k), 24)}: {_erepr(x)}" for k, x in list(v.items())[:8]]
            s = '{' + ', '.join(parts) + (', …' if len(v) > 8 else '') + '}'
        else:
            items = list(v)[:10]
            s = ', '.join(_erepr(x) for x in items) + (', …' if len(v) > 10 else '')
            s = ('[' + s + ']') if isinstance(v, list) else ('(' + s + ')') if isinstance(v, tuple) else ('{' + s + '}')
        return s if len(s) <= n else s[:n - 1] + '…'
    except Exception:
        return short_repr(v, n)


def _plain(x, depth=0):
    """Un nombre NumPy rangé dans une liste ou un dictionnaire s'écrit comme un nombre ordinaire : 1.5, pas np.float64(1.5)."""
    if isinstance(x, (np.floating, np.integer, np.bool_, np.str_)):
        return x.item()
    if depth < 3 and type(x) in (list, tuple, dict) and len(x) <= 6:
        if type(x) is dict:
            return {_plain(k, depth + 1): _plain(v, depth + 1) for k, v in x.items()}
        return type(x)(_plain(v, depth + 1) for v in x)
    return x


_OBJ_AT = re.compile(r'<(?:[\w.<>]+\.)?(\w+) object at 0x[0-9a-fA-F]+>')


def _erepr(x):
    if isinstance(x, (pd.DataFrame, pd.Series, np.ndarray)):
        return '⟨' + brief(x) + '⟩'
    if isinstance(x, (list, tuple, dict, set)) and len(x) > 4:
        return f"⟨{TYPE_FR.get(type(x).__name__, 'liste')} de {len(x)}⟩"
    # un objet sans texte d'affichage à lui : « objet Velo », plutôt que son adresse en mémoire
    s = _OBJ_AT.sub(lambda m: '⟨objet ' + m.group(1) + '⟩', short_repr(_plain(x), 200))
    return s if len(s) <= 30 else s[:29] + '…'


# --------------------------------------------------------------------------
# Empreintes : savoir si une variable a changé
# --------------------------------------------------------------------------
def _rowhash(obj, index=True):
    try:
        h = pd.util.hash_pandas_object(obj, index=index).to_numpy(dtype='uint64')
    except Exception:
        try:
            h = pd.util.hash_pandas_object(obj.astype(str), index=index).to_numpy(dtype='uint64')
        except Exception:
            return (None, None)
    n = len(h)
    if n == 0:
        return (0, 0)
    with np.errstate(over='ignore'):
        s = int(h.sum(dtype=np.uint64))
        o = int((h * np.arange(1, n + 1, dtype=np.uint64)).sum(dtype=np.uint64))
    return (s, o)


def _fp_values(a):
    """Empreinte rapide d'un bloc de valeurs (tableau NumPy ou colonne spéciale de pandas)."""
    nd = getattr(a, '_ndarray', a)
    if not isinstance(nd, np.ndarray):
        raise TypeError('pas un tableau NumPy')
    if nd.dtype == object:
        return hash(tuple(nd.ravel().tolist()))
    return hash(nd.tobytes())


def _fast_hash(obj):
    """Empreinte du contenu d'un petit tableau ou d'une petite colonne, sans passer par le hachage de pandas
    (dont la mise en route coûte plus cher que le calcul quand il y a peu de lignes).
    Elle est calculée colonne par colonne : elle ne dépend pas de la façon dont pandas range les données en interne."""
    if isinstance(obj, pd.DataFrame):
        out = [None] * obj.shape[1]
        for blk in obj._mgr.blocks:
            vals = blk.values
            if type(vals).__name__ == 'Categorical':
                raise TypeError('catégories')
            locs = blk.mgr_locs.as_array
            nd = getattr(vals, '_ndarray', vals)
            if not isinstance(nd, np.ndarray):
                raise TypeError('pas un tableau NumPy')
            if nd.ndim == 1:
                out[int(locs[0])] = _fp_values(nd)
            else:
                for j in range(nd.shape[0]):
                    out[int(locs[j])] = _fp_values(nd[j])
        vals = tuple(out)
    else:
        if type(obj._values).__name__ == 'Categorical':
            raise TypeError('catégories')
        vals = (_fp_values(obj._values),)
    idx = obj.index
    if isinstance(idx, pd.RangeIndex):
        ih = (idx.start, idx.stop, idx.step)
    elif isinstance(idx, pd.MultiIndex):
        ih = hash(tuple(idx.tolist()))
    else:
        ih = _fp_values(idx._values)
    return ('f', vals, ih)


def content_hash(obj):
    if obj.size <= 20000:
        try:
            return _fast_hash(obj)
        except Exception:
            pass
    return _rowhash(obj)


def _esig(x, depth=0):
    if isinstance(x, pd.DataFrame):
        return ('df', x.shape)
    if isinstance(x, pd.Series):
        return ('se', len(x))
    if isinstance(x, np.ndarray):
        return ('nd', x.shape)
    if x is None or isinstance(x, (bool, int, float, np.generic)):
        return repr(x)
    if isinstance(x, str):
        return hash(x)
    if isinstance(x, (list, tuple)) and depth < 2:
        return (type(x).__name__, len(x), tuple(_esig(e, depth + 1) for e in x[:20]))
    if isinstance(x, dict) and depth < 2:
        return ('dict', len(x), tuple((repr(k)[:30], _esig(e, depth + 1)) for k, e in list(x.items())[:20]))
    if isinstance(x, (set, frozenset)):
        return ('set', len(x))
    return type(x).__name__


def sig_of(v):
    try:
        if isinstance(v, pd.DataFrame):
            cols = tuple(colname(c) for c in v.columns)
            dts = tuple(str(d) for d in v.dtypes)
            h = content_hash(v) if v.size <= BIG else (None, id(v))
            return ('df', v.shape, cols, dts, _idx_name(v), h)
        if isinstance(v, pd.Series):
            return ('se', len(v), str(v.dtype), str(v.name), content_hash(v) if len(v) <= BIG else (None, id(v)))
        if isinstance(v, np.ndarray):
            if v.dtype == object or v.size > BIG:
                return ('nd', v.shape, str(v.dtype), short_repr(v, 200))
            return ('nd', v.shape, str(v.dtype), hash(v.tobytes()))
        if isinstance(v, pd.Index):
            return ('ix', len(v), hash(tuple(str(x) for x in v[:300])))
        if v is None or isinstance(v, (bool, int, float, complex, np.generic)):
            return ('sc', type(v).__name__, repr(v))
        if isinstance(v, str):
            return ('st', len(v), hash(v))
        if isinstance(v, (_dt.date, _dt.timedelta, pd.Timestamp, pd.Timedelta)):
            return ('sc', type(v).__name__, str(v))
        if isinstance(v, (list, tuple, dict, set, frozenset)):
            return ('co', _esig(v))
        if isinstance(v, Fake):
            return ('fk', v._n)
    except Exception:
        pass
    return ('ob', type(v).__name__, id(v))


def obj_state(v):
    try:
        return ('ob', type(v).__name__, id(v), _esig(dict(obj_attrs(v)), 1))
    except Exception:
        return ('ob', type(v).__name__, id(v))


def col_hashes(df):
    if df.size > BIG:
        return None
    out = {}
    for i, c in enumerate(df.columns):
        out.setdefault(colname(c), _rowhash(df.iloc[:, i], index=False))
    return out


class VarState:
    __slots__ = ('sig', 'cols', 'sm', 'keep')

    def __init__(self, sig, cols=None, sm=None):
        self.sig = sig
        self.cols = cols
        self.sm = sm
        self.keep = None


def _same_but_unhashed(a, b):
    """Deux états d'un même gros tableau, dont un seul a une empreinte de contenu (le seuil a changé en cours de route)."""
    try:
        return a[0] == 'df' and b[0] == 'df' and a[:5] == b[:5] and (a[5][0] is None) != (b[5][0] is None)
    except Exception:
        return False


def _touched(old, new):
    """Entre deux états d'un tableau de même longueur : les lignes dont au moins une case a changé.
    Renvoie leur nombre et, pour celles qui sont au-delà de l'aperçu, leur contenu avant et après."""
    if old is None or len(old) != len(new) or len(new) == 0:
        return None
    if not (old.columns.is_unique and new.columns.is_unique):
        return None
    mask = np.zeros(len(new), dtype=bool)
    for c in new.columns:
        if c not in old.columns:
            continue
        x = old[c].reset_index(drop=True)
        y = new[c].reset_index(drop=True)
        try:
            eq = np.asarray((x == y).fillna(False), dtype=bool)
        except Exception:
            eq = np.asarray(x.astype(str) == y.astype(str), dtype=bool)
        mask |= ~(eq | (np.asarray(x.isna(), dtype=bool) & np.asarray(y.isna(), dtype=bool)))
    pos = np.flatnonzero(mask)
    if len(pos) == 0:
        return None
    t = {'n': int(len(pos))}
    extra = [int(p) for p in pos if p >= PREVIEW_ROWS][:TOUCH_ROWS]
    if extra:
        a = preview_df(old.iloc[extra], len(extra))
        b = preview_df(new.iloc[extra], len(extra))
        t.update(pos=extra, before={'columns': a['columns'], 'data': a['data'], 'index': a['index']},
                 after={'columns': b['columns'], 'data': b['data'], 'index': b['index']})
    return t


def state_of(v, with_summary=False):
    sg = sig_of(v)
    st = VarState(sg)
    if sg[0] == 'df':
        try:
            st.cols = col_hashes(v)
        except Exception:
            st.cols = None
    if with_summary:
        st.sm = summarize(v)
    return st


def diff_df(old, new):
    o, n = old.sig, new.sig
    d = {'rows': [int(o[1][0]), int(n[1][0])], 'ncols': [int(o[1][1]), int(n[1][1])]}
    oc, nc = list(o[2]), list(n[2])
    d['added'] = [c for c in nc if c not in oc]
    d['removed'] = [c for c in oc if c not in nc]
    common = [c for c in nc if c in oc]
    mod, reord = [], False
    if o[1][0] == n[1][0] and old.cols and new.cols:
        moved = 0
        for c in common:
            a, b = old.cols.get(c), new.cols.get(c)
            if a is None or b is None or a == b or a[0] is None or b[0] is None:
                continue
            if a[0] == b[0]:
                moved += 1
            else:
                mod.append(c)
        reord = moved > 0
    od = dict(zip(o[2], o[3]))
    nd = dict(zip(n[2], n[3]))
    d['retyped'] = [[c, od[c], nd[c]] for c in common if od.get(c) != nd.get(c)]
    d['mod'] = mod
    d['reordered'] = reord
    if o[4] != n[4]:
        d['index'] = [o[4], n[4]]
    if o[2] != n[2] and sorted(o[2]) == sorted(n[2]):
        d['colorder'] = True
    return d


# --------------------------------------------------------------------------
# Doublures pour les bibliothèques absentes
# --------------------------------------------------------------------------
class Fake:
    __slots__ = ('_n',)

    def __init__(self, n='doublure'):
        object.__setattr__(self, '_n', n)

    def __getattr__(self, a):
        if a.startswith('__') and a.endswith('__'):
            raise AttributeError(a)
        return Fake(f"{self._n}.{a}")

    def __setattr__(self, a, v):
        pass

    def __call__(self, *a, **k):
        if CTX is not None:
            CTX.fake_calls += 1
        base = self._n[:-3] if self._n.endswith('(…)') else self._n
        return Fake(base + '(…)')

    def __getitem__(self, k):
        return Fake(self._n)

    def __setitem__(self, k, v):
        pass

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0

    def __bool__(self):
        return False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __repr__(self):
        return f"<doublure : {self._n}>"

    __str__ = __repr__

    def _op(self, *a):
        return Fake(self._n)

    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _op
    __floordiv__ = __mod__ = __pow__ = __and__ = __or__ = __rand__ = __ror__ = __neg__ = __pos__ = __invert__ = _op

    def __eq__(self, o):
        return False

    def __ne__(self, o):
        return True

    def __lt__(self, o):
        return False

    __le__ = __gt__ = __ge__ = __lt__

    def __hash__(self):
        return id(self)

    def __int__(self):
        return 0

    def __float__(self):
        return float('nan')

    def __index__(self):
        return 0

    def __contains__(self, x):
        return False


class FakeModule(types.ModuleType):
    def __getattr__(self, a):
        if a.startswith('__') and a.endswith('__'):
            raise AttributeError(a)
        sp = _FAKE_SPECIAL.get(self.__name__, {})
        if a in sp:
            return sp[a]
        return Fake(f"{self.__name__}.{a}")


_FAKE_SPECIAL = {'sqlalchemy': {'text': lambda s, *a, **k: s}, 'sqlalchemy.sql': {'text': lambda s, *a, **k: s}}


class FakeFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def __init__(self):
        self.faked = set()
        self.allow = set()
        self.force = set()      # bibliothèques à remplacer même si elles sont installées
        self.strict = False     # True : seules les bibliothèques nommées sont remplacées, pas toutes celles qui manquent

    def find_spec(self, fullname, path=None, target=None):
        top = fullname.split('.')[0]
        if top in self.force:
            self.faked.add(top)
            return importlib.machinery.ModuleSpec(fullname, self, is_package=True)
        if top in self.faked or top in self.allow or (not self.strict and self._from_user()):
            if top not in self.allow:
                self.faked.add(top)
            return importlib.machinery.ModuleSpec(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        m = FakeModule(spec.name)
        m.__path__ = []
        m.__all__ = []
        return m

    def exec_module(self, module):
        pass

    @staticmethod
    def _from_user():
        try:
            f = sys._getframe(2)
        except Exception:
            return False
        while f is not None:
            fn = f.f_code.co_filename
            if is_user_file(fn):
                return True
            if 'importlib' in fn:
                f = f.f_back
                continue
            return False
        return False


class ProjectFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Fait d'un « import » écrit dans le code la lecture d'un autre fichier du projet (gardé en mémoire, pas sur disque).
    Le fichier est exécuté comme Python le ferait, avec les mêmes relevés que le fichier de départ."""

    def __init__(self, files, main, tr, inject):
        self.texts = {f[0]: f[1] for f in files}
        self.names = [f[0] for f in files]
        self.main = main
        self.tr = tr
        self.inject = inject
        self.offs = X.file_offsets(files, main)
        self.by_mod = {}
        self.created = []
        self.paths = {}         # en local : le vrai chemin de chaque fichier du projet
        self.canon = {}
        for n in self.names:
            if n.endswith('.py') and n != main:
                self.canon.setdefault(X.canon_module(n, main), n)

    def locate(self, fullname):
        if fullname in self.by_mod:
            return self.by_mod[fullname]
        f = self.canon.get(fullname)
        if f is None:
            f = X.resolve_module(self.names, self.main, fullname, 0)
        if f is None or f == self.main:
            return None
        self.by_mod[fullname] = f
        return f

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in REAL or not FakeFinder._from_user():
            return None
        f = self.locate(fullname)
        if f is None:
            return None
        pkg = f.startswith('dir:') or f.rsplit('/', 1)[-1] == '__init__.py'
        return importlib.machinery.ModuleSpec(fullname, self, origin=f, is_package=pkg)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        f = self.by_mod[module.__name__]
        self.created.append(module.__name__)
        USER_MODULES.add(module.__name__)
        if f.startswith('dir:'):
            return
        src = self.texts[f]
        fname = PROJ_PREFIX + f
        tree = ast.parse(src, fname)
        stmts = X.index_statements(tree, src.split('\n'))
        off = self.offs.get(f, 0)
        transform(tree, stmts, X.collect_aliases(tree), {}, set(), off)
        fix_imports(tree, f, self.names, self.main)
        self.tr.files[fname] = {'lmap': X.line_map(stmts), 'off': off, 'name': f, 'stmts': stmts}
        d = module.__dict__
        d.update(self.inject)
        d['__file__'] = self.paths.get(f, f)
        exec(compile(tree, fname, 'exec'), d)


def fix_imports(tree, importer, names, main):
    """Les imports relatifs (from . import x, from .outils import f) deviennent des imports par nom complet.
    Le fichier visé est trouvé par la même règle que dans le mode lecture ; s'il n'est pas dans le projet,
    il sera remplacé par une doublure, comme toute bibliothèque absente."""

    class _Fix(ast.NodeTransformer):
        def visit_ImportFrom(self, node):
            if not node.level:
                return node
            r = X.resolve_module(names, importer, node.module or '', node.level) if names else None
            if r is not None and not r.startswith('dir:') and X.canon_module(r, main):
                node.module = X.canon_module(r, main)
                node.level = 0
                return node
            out = []
            rest = []
            for a in node.names:
                sub = X.resolve_module(names, importer, ((node.module + '.') if node.module else '') + a.name, node.level) if names else None
                if sub is not None:
                    out.append(ast.copy_location(ast.Import(names=[ast.alias(name=X.canon_module(sub, main), asname=a.asname or a.name)]), node))
                else:
                    rest.append(a)
            if rest and node.module:
                out.append(ast.copy_location(ast.ImportFrom(module=node.module, names=rest, level=0), node))
            elif rest:
                out.append(ast.copy_location(ast.Import(names=[ast.alias(name=a.name, asname=a.asname) for a in rest]), node))
            return out

    _Fix().visit(tree)
    ast.fix_missing_locations(tree)


def _user_line():
    try:
        f = sys._getframe(1)
    except Exception:
        return None
    while f is not None:
        if is_user_file(f.f_code.co_filename):
            return f.f_lineno
        f = f.f_back
    return None


def _log_reset():
    # état du module logging avant le script ; le script démarre comme dans un Python tout neuf
    try:
        import logging
        root = logging.getLogger()
        st = {'handlers': list(root.handlers), 'level': root.level, 'disable': root.manager.disable, 'names': set(root.manager.loggerDict)}
        root.handlers[:] = []
        root.setLevel(logging.WARNING)
        logging.disable(logging.NOTSET)
        return st
    except Exception:
        return None


def _log_restore(st):
    if not st:
        return
    try:
        import logging
        root = logging.getLogger()
        root.handlers[:] = st['handlers']
        root.setLevel(st['level'])
        logging.disable(st['disable'])
        # les journaux créés par le script disparaissent avec lui
        for name in list(root.manager.loggerDict):
            if name not in st['names']:
                del root.manager.loggerDict[name]
        try:
            root.manager._clear_cache()
        except Exception:
            pass
    except Exception:
        pass


def _user_file():
    # le fichier du projet (autre que celui de départ) dont une ligne est en train de s'exécuter
    try:
        f = sys._getframe(1)
    except Exception:
        return None
    while f is not None:
        fn = f.f_code.co_filename
        if is_user_file(fn):
            return fn[len(PROJ_PREFIX):] if fn.startswith(PROJ_PREFIX) else None
        f = f.f_back
    return None


# --------------------------------------------------------------------------
# Graphiques : description neutre, dessinée ensuite par la page
# --------------------------------------------------------------------------
def _txt(x, n=300):
    if x is None:
        return ''
    if isinstance(x, (float, np.floating, int, np.integer)) and not isinstance(x, bool):
        return fmt_num(x) or 'NaN'
    s = str(x)
    return s if len(s) <= n else s[:n - 1] + '…'


def _xvals(s):
    s = pd.Series(s)
    if pd.api.types.is_datetime64_any_dtype(s):
        return [cell(v) or '' for v in s.tolist()], 'date'
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        return [None if pd.isna(v) else float(v) for v in s.tolist()], 'num'
    return [_txt(cell(v) if not isinstance(v, str) else v, 40) for v in s.tolist()], 'cat'


def _yvals(s):
    s = pd.to_numeric(pd.Series(s), errors='coerce')
    return [None if pd.isna(v) else float(v) for v in s.tolist()]


def chart_spec(kind, data=None, x=None, y=None, color=None, title=None, names=None, values=None, nbins=None):
    spec = {'t': 'chart', 'kind': kind, 'title': _txt(title) if title else None, 'x': [], 'series': [], 'xkind': 'cat',
            'xl': None, 'yl': None}
    try:
        if isinstance(data, Fake):
            spec['kind'] = 'none'
            spec['note'] = 'Les données de ce graphique sont simulées (vides).'
            return spec
        if data is None:
            cols = {}
            if x is not None and not isinstance(x, str):
                cols['x'] = list(x)
                x = 'x'
            if y is not None and not isinstance(y, str):
                cols['y'] = list(y)
                y = 'y'
            df = pd.DataFrame(cols)
        elif isinstance(data, pd.Series):
            df = data.to_frame(name=data.name if data.name is not None else 'valeur')
        elif isinstance(data, pd.DataFrame):
            df = data
        else:
            df = pd.DataFrame(data)
        if type(df).__name__ == 'Styler':
            df = df.data
        if kind == 'pie':
            x, y, kind = names, values, 'bar'
            spec['kind'] = 'bar'
            spec['note'] = 'Camembert dessiné ici sous forme de barres.'
        if kind == 'histogram':
            col = x if isinstance(x, str) else y if isinstance(y, str) else None
            if col is None:
                num = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
                col = num[0] if num else df.columns[0]
            vals = pd.to_numeric(df[col], errors='coerce').dropna()
            counts, edges = np.histogram(vals, bins=int(nbins) if nbins else 20)
            spec.update(kind='bar', x=[fmt_num(round((a + b) / 2, 4)) for a, b in zip(edges[:-1], edges[1:])],
                        series=[{'name': 'nombre de lignes', 'y': [float(c) for c in counts]}], xl=str(col), yl='nombre de lignes')
            return spec
        if kind not in ('line', 'bar', 'area', 'scatter'):
            spec['kind'] = 'none'
            spec['note'] = f"Type de graphique « {kind} » non dessiné dans cet outil."
            return spec
        xcol = x if (isinstance(x, str) and x in df.columns) else None
        if isinstance(y, str):
            ycols = [y]
        elif y is not None:
            ycols = [c for c in list(y) if c in df.columns]
        else:
            ycols = [c for c in df.columns if c != xcol and c != color and pd.api.types.is_numeric_dtype(df[c])
                     and not pd.api.types.is_bool_dtype(df[c])]
        ycols = [c for c in ycols if c in df.columns][:8]
        if not ycols:
            spec['kind'] = 'none'
            spec['note'] = 'Aucune colonne de nombres à tracer.'
            return spec
        if isinstance(color, str) and color in df.columns and len(ycols) == 1:
            idx = xcol if xcol else df.index
            p = df.pivot_table(index=idx, columns=color, values=ycols[0], aggfunc='sum' if kind == 'bar' else 'first')
            p = p.iloc[:, :8]
            xs = p.index
            body = p
            spec['yl'] = str(ycols[0])
        else:
            body = df
            if kind == 'bar' and xcol and df[xcol].duplicated().any():
                body = df.groupby(xcol, sort=False)[ycols].sum()
                xs = body.index
            else:
                xs = df[xcol] if xcol else df.index
            body = body[ycols]
            if len(ycols) == 1:
                spec['yl'] = str(ycols[0])
        limit = 40 if kind == 'bar' else 400
        n = len(body)
        if n > limit:
            pos = np.unique(np.linspace(0, n - 1, limit).astype(int))
            body = body.iloc[pos]
            xs = pd.Series(xs).iloc[pos]
            spec['note'] = f"{fmt_num(n)} points : seul un échantillon régulier est dessiné."
        xv, xk = _xvals(xs)
        spec['x'], spec['xkind'] = xv, xk
        spec['xl'] = str(xcol) if xcol else (_idx_name(df) or None)
        for c in body.columns:
            spec['series'].append({'name': colname(c), 'y': _yvals(body[c])})
        return spec
    except Exception as e:
        spec['kind'] = 'none'
        spec['note'] = f"Graphique non dessiné ({type(e).__name__})."
        return spec


def _mpl():
    return sys.modules.get('matplotlib.pyplot')


def _is_mpl_fig(v):
    return type(v).__name__ in ('Figure', 'SubFigure') and 'matplotlib' in type(v).__module__


def _fig_png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format='png', dpi=80, bbox_inches='tight')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def capture_figs(close=True):
    plt = _mpl()
    out = []
    if plt is None:
        return out
    try:
        for num in plt.get_fignums():
            fig = plt.figure(num)
            if fig.get_axes():
                out.append(_fig_png(fig))
        if close:
            plt.close('all')
    except Exception:
        pass
    return out


def _plt_show(*a, **k):
    for src in capture_figs():
        if CTX is not None:
            CTX.items.append({'kind': 'img', 'src': src})


# --------------------------------------------------------------------------
# Plotly simplifié
# --------------------------------------------------------------------------
class _Trace:
    def __init__(self, kind, x=None, y=None, name=None, mode=None, **k):
        self.kind = 'scatter' if (kind == 'line' and mode == 'markers') else kind
        self.x, self.y, self.name = x, y, name


class FakeFigure:
    def __init__(self, spec=None, data=None, **k):
        self._spec = spec
        self._traces = []
        self._title = None
        if data is not None:
            for t in (data if isinstance(data, (list, tuple)) else [data]):
                if isinstance(t, _Trace):
                    self._traces.append(t)

    def add_trace(self, tr=None, *a, **k):
        if isinstance(tr, _Trace):
            self._traces.append(tr)
        return self

    def add_scatter(self, **k):
        self._traces.append(_Trace('line', **k))
        return self

    def add_bar(self, **k):
        self._traces.append(_Trace('bar', **k))
        return self

    def update_layout(self, *a, **k):
        t = k.get('title')
        if isinstance(t, dict):
            t = t.get('text')
        if t:
            self._title = _txt(t)
        return self

    def spec(self):
        if self._spec is not None and not self._traces:
            s = dict(self._spec)
            if self._title:
                s['title'] = self._title
            return s
        tr = [t for t in self._traces if t.kind in ('line', 'bar', 'scatter', 'area') and t.y is not None]
        if not tr:
            return {'t': 'chart', 'kind': 'none', 'note': 'Graphique Plotly non dessiné dans cet outil.', 'title': self._title,
                    'x': [], 'series': []}
        first = tr[0]
        n = len(list(first.y))
        xs = first.x if first.x is not None else list(range(n))
        xv, xk = _xvals(xs)
        kind = 'bar' if all(t.kind == 'bar' for t in tr) else first.kind
        return {'t': 'chart', 'kind': kind, 'title': self._title, 'x': xv[:400], 'xkind': xk, 'xl': None, 'yl': None,
                'series': [{'name': _txt(t.name or f"série {i + 1}", 40), 'y': _yvals(t.y)[:400]} for i, t in enumerate(tr[:8])]}

    def show(self, *a, **k):
        if CTX is not None:
            CTX.items.append({'kind': 'chart', 'spec': self.spec()})

    def __getattr__(self, name):
        if name.startswith('__') and name.endswith('__'):
            raise AttributeError(name)
        return lambda *a, **k: self


def _make_plotly():
    def px_fn(kind):
        def f(data_frame=None, x=None, y=None, color=None, title=None, names=None, values=None, nbins=None, **k):
            return FakeFigure(chart_spec(kind, data_frame, x, y, color, title, names=names, values=values, nbins=nbins))
        return f

    px = FakeModule('plotly.express')
    px.__path__ = []
    for k in ('line', 'bar', 'area', 'scatter', 'histogram', 'pie', 'box', 'violin', 'imshow', 'density_heatmap', 'treemap', 'sunburst', 'funnel'):
        setattr(px, k, px_fn(k))
    go = FakeModule('plotly.graph_objects')
    go.__path__ = []
    go.Figure = FakeFigure
    go.Scatter = lambda **k: _Trace('line', **k)
    go.Scattergl = go.Scatter
    go.Bar = lambda **k: _Trace('bar', **k)
    for other in ('Candlestick', 'Heatmap', 'Table', 'Indicator', 'Pie', 'Histogram', 'Box', 'Surface', 'Waterfall'):
        setattr(go, other, (lambda kind: (lambda **k: _Trace(kind)))(other))
    sub = FakeModule('plotly.subplots')
    sub.__path__ = []
    sub.make_subplots = lambda *a, **k: FakeFigure()
    root = FakeModule('plotly')
    root.__path__ = []
    root.express, root.graph_objects, root.subplots = px, go, sub
    return {'plotly': root, 'plotly.express': px, 'plotly.graph_objects': go, 'plotly.graph_objs': go, 'plotly.subplots': sub}


# --------------------------------------------------------------------------
# Mini-Streamlit : enregistre ce que le dashboard afficherait
# --------------------------------------------------------------------------
class SessionState(dict):
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)

    def __setattr__(self, k, v):
        self[k] = v

    def __delattr__(self, k):
        self.pop(k, None)


class StBox:
    def __init__(self, app, node):
        self._app = app
        self._node = node

    def __enter__(self):
        self._app.stack.append(self._node)
        return self

    def __exit__(self, *a):
        if len(self._app.stack) > 1 and self._app.stack[-1] is self._node:
            self._app.stack.pop()
        return False

    def __getattr__(self, name):
        if name.startswith('__') and name.endswith('__'):
            raise AttributeError(name)
        f = getattr(self._app, name)
        if not callable(f):
            return f

        def call(*a, **k):
            self._app.stack.append(self._node)
            try:
                return f(*a, **k)
            finally:
                self._app.stack.pop()
        return call


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Cache:
    def __call__(self, func=None, **k):
        def wrap(f):
            try:
                f.clear = lambda *a, **k: None
            except Exception:
                pass
            return f
        if callable(func):
            return wrap(func)
        return wrap

    def clear(self):
        pass


def _options(options):
    if isinstance(options, pd.DataFrame):
        return list(options.iloc[:, 0])
    if isinstance(options, Fake) or options is None:
        return []
    try:
        return list(options)
    except Exception:
        return []


class MiniSt:
    def __init__(self, overrides, session):
        self.root = {'t': 'box', 'kind': 'root', 'ch': []}
        self.side = {'t': 'box', 'kind': 'sidebar', 'ch': []}
        self.stack = [self.root]
        self.over = overrides or {}
        self.seen = {}
        self.page = {}
        self.used = False
        self.session_state = session
        self.sidebar = StBox(self, self.side)
        self.secrets = Fake('st.secrets')
        self.query_params = {}
        self.column_config = Fake('st.column_config')
        self.cache_data = self.cache_resource = self.cache = self.experimental_memo = self.experimental_singleton = _Cache()

    # -- briques de base
    def _add(self, el):
        self.used = True
        el['line'] = _user_line()
        uf = _user_file()
        if uf:
            el['file'] = uf
        self.stack[-1]['ch'].append(el)
        if CTX is not None:
            lab = el.get('label') or el.get('text') or ''
            CTX.items.append({'kind': 'st', 'what': el.get('w') or el.get('kind') or el['t'], 'label': _txt(lab, 60)})
        return el

    def _box(self, kind, label=None, parent=None, quiet=False):
        node = {'t': 'box', 'kind': kind, 'ch': [], 'line': _user_line()}
        uf = _user_file()
        if uf:
            node['file'] = uf
        if label is not None:
            node['label'] = _txt(label, 80)
        (parent if parent is not None else self.stack[-1])['ch'].append(node)
        self.used = True
        if CTX is not None and not quiet:
            CTX.items.append({'kind': 'st', 'what': kind, 'label': _txt(label or '', 60)})
        return node

    def _ph(self, text):
        self._add({'t': 'ph', 'text': text})

    # -- textes
    def title(self, body='', *a, **k):
        self._add({'t': 'title', 'text': _txt(body)})

    def header(self, body='', *a, **k):
        self._add({'t': 'header', 'text': _txt(body)})

    def subheader(self, body='', *a, **k):
        self._add({'t': 'subheader', 'text': _txt(body)})

    def text(self, body='', *a, **k):
        self._add({'t': 'text', 'text': _txt(body, 1200)})

    def caption(self, body='', *a, **k):
        self._add({'t': 'caption', 'text': _txt(body, 600)})

    def markdown(self, body='', *a, **k):
        s = str(body)
        if k.get('unsafe_allow_html') and re.search(r'<\w+[^>]*>', s):
            s2 = re.sub(r'<style.*?</style>', '', s, flags=re.S | re.I)
            s2 = re.sub(r'<[^>]+>', ' ', s2).strip()
            if not s2:
                self._ph('Mise en forme HTML/CSS personnalisée (non reproduite ici)')
                return
            s = s2
        self._add({'t': 'markdown', 'text': _txt(s, 1500)})

    def code(self, body='', *a, **k):
        self._add({'t': 'code', 'text': _txt(body, 1500)})

    def latex(self, body='', *a, **k):
        self._add({'t': 'code', 'text': _txt(body, 400)})

    def divider(self, *a, **k):
        self._add({'t': 'divider'})

    def write(self, *args, **k):
        for a in args:
            self._write_one(a)

    def _write_one(self, a):
        if isinstance(a, str):
            self._add({'t': 'markdown', 'text': _txt(a, 1500)})
        elif isinstance(a, (pd.DataFrame, pd.Series, pd.Index, np.ndarray)) or type(a).__name__ == 'Styler':
            self._table(a)
        elif isinstance(a, FakeFigure):
            self._add(a.spec())
        elif _is_mpl_fig(a):
            self.pyplot(a)
        elif isinstance(a, (dict, list)):
            self.json(a)
        elif isinstance(a, Fake):
            self._ph(f"Valeur simulée ({a._n}) : rien de réel à afficher")
        else:
            self._add({'t': 'text', 'text': _txt(a, 600)})

    def _alert(self, level, body):
        self._add({'t': 'alert', 'level': level, 'text': _txt(body, 600)})

    def success(self, body='', *a, **k):
        self._alert('success', body)

    def info(self, body='', *a, **k):
        self._alert('info', body)

    def warning(self, body='', *a, **k):
        self._alert('warning', body)

    def error(self, body='', *a, **k):
        self._alert('error', body)

    def exception(self, e=None, *a, **k):
        self._alert('error', f"{type(e).__name__} : {e}")

    def toast(self, body='', *a, **k):
        self._alert('info', body)

    # -- données
    def metric(self, label='', value=None, delta=None, *a, **k):
        self._add({'t': 'metric', 'label': _txt(label, 80), 'value': _txt(value, 60), 'delta': _txt(delta, 40) if delta is not None else None})

    def _table(self, data, editable=False):
        if type(data).__name__ == 'Styler':
            data = data.data
        if isinstance(data, Fake) or data is None:
            self._ph('Tableau simulé : pas de vraies données à afficher')
            return
        try:
            if isinstance(data, pd.Series):
                df = data.to_frame()
            elif isinstance(data, pd.DataFrame):
                df = data
            else:
                df = pd.DataFrame(data)
            self._add({'t': 'table', 'data': preview_df(df, 12), 'editable': editable})
        except Exception:
            self._ph('Tableau non affichable ici')

    def dataframe(self, data=None, *a, **k):
        self._table(data)

    def table(self, data=None, *a, **k):
        self._table(data)

    def data_editor(self, data=None, *a, **k):
        self._table(data, True)
        return data

    def json(self, body=None, *a, **k):
        try:
            s = json.dumps(body, default=str, indent=1, ensure_ascii=False)
        except Exception:
            s = str(body)
        self._add({'t': 'code', 'text': _txt(s, 1500)})

    def _chart(self, kind, data=None, x=None, y=None, color=None, **k):
        self._add(chart_spec(kind, data, x, y, color if isinstance(color, str) else None))

    def line_chart(self, data=None, *, x=None, y=None, color=None, **k):
        self._chart('line', data, x, y, color)

    def area_chart(self, data=None, *, x=None, y=None, color=None, **k):
        self._chart('area', data, x, y, color)

    def bar_chart(self, data=None, *, x=None, y=None, color=None, **k):
        self._chart('bar', data, x, y, color)

    def scatter_chart(self, data=None, *, x=None, y=None, color=None, **k):
        self._chart('scatter', data, x, y, color)

    def plotly_chart(self, fig=None, *a, **k):
        if isinstance(fig, FakeFigure):
            self._add(fig.spec())
        else:
            self._ph('Graphique Plotly (non dessiné ici)')

    def pyplot(self, fig=None, *a, **k):
        try:
            plt = _mpl()
            if fig is None and plt is not None:
                fig = plt.gcf()
            if hasattr(fig, 'figure') and not _is_mpl_fig(fig):
                fig = fig.figure
            self._add({'t': 'img', 'src': _fig_png(fig)})
        except Exception:
            self._ph('Graphique Matplotlib (non dessiné ici)')

    def image(self, *a, **k):
        self._ph('Image')

    def map(self, *a, **k):
        self._ph('Carte (non dessinée ici)')

    # -- zones
    def columns(self, spec=2, *a, **k):
        n = spec if isinstance(spec, int) else len(list(spec))
        node = self._box('columns', str(n))
        return [StBox(self, self._box('column', parent=node, quiet=True)) for _ in range(max(1, n))]

    def tabs(self, labels=(), *a, **k):
        node = self._box('tabs', ', '.join(str(x) for x in labels))
        return [StBox(self, self._box('tab', label=lab, parent=node, quiet=True)) for lab in labels]

    def expander(self, label='', *a, **k):
        return StBox(self, self._box('expander', label))

    def popover(self, label='', *a, **k):
        return StBox(self, self._box('expander', label))

    def status(self, label='', *a, **k):
        return StBox(self, self._box('expander', label))

    def chat_message(self, name='', *a, **k):
        return StBox(self, self._box('container', str(name)))

    def container(self, *a, **k):
        return StBox(self, self._box('container', quiet=True))

    def empty(self, *a, **k):
        return StBox(self, self._box('container', quiet=True))

    def form(self, key='', *a, **k):
        return StBox(self, self._box('form', None))

    def spinner(self, *a, **k):
        return _Null()

    def echo(self, *a, **k):
        return _Null()

    def progress(self, *a, **k):
        self._add({'t': 'ph', 'text': 'Barre de progression'})
        return Fake('st.progress')

    # -- widgets
    def _w(self, w, label, key=None, **extra):
        k = str(key) if key is not None else f"{w}:{label}"
        c = self.seen.get(k, 0)
        self.seen[k] = c + 1
        if c:
            k = f"{k}#{c}"
        el = {'t': 'widget', 'w': w, 'key': k, 'label': _txt(label, 100)}
        el.update(extra)
        self._add(el)
        return el, (k in self.over), self.over.get(k)

    def _choice(self, w, label, options, index, format_func, key):
        opts = _options(options)
        try:
            disp = [_txt(format_func(o), 60) for o in opts]
        except Exception:
            disp = [_txt(o, 60) for o in opts]
        el, has, val = self._w(w, label, key, options=disp)
        idx = index
        if has:
            try:
                idx = int(val)
            except Exception:
                idx = index
        if not opts or idx is None or idx < 0 or idx >= len(opts):
            el['value'] = None
            return None
        el['value'] = idx
        return opts[idx]

    def selectbox(self, label='', options=(), index=0, format_func=str, key=None, *a, **k):
        return self._choice('selectbox', label, options, index, format_func, key)

    def radio(self, label='', options=(), index=0, format_func=str, key=None, *a, **k):
        return self._choice('radio', label, options, index, format_func, key)

    def select_slider(self, label='', options=(), value=None, format_func=str, key=None, *a, **k):
        opts = _options(options)
        idx = opts.index(value) if value in opts else 0
        return self._choice('selectbox', label, opts, idx, format_func, key)

    def segmented_control(self, label='', options=(), *a, **k):
        return self._choice('radio', label, options, k.get('index', 0) or 0, k.get('format_func', str), k.get('key'))

    pills = segmented_control

    def multiselect(self, label='', options=(), default=None, format_func=str, key=None, *a, **k):
        opts = _options(options)
        try:
            disp = [_txt(format_func(o), 60) for o in opts]
        except Exception:
            disp = [_txt(o, 60) for o in opts]
        el, has, val = self._w('multiselect', label, key, options=disp)
        if has and isinstance(val, list):
            idxs = [int(i) for i in val if 0 <= int(i) < len(opts)]
        else:
            d = [] if default is None else (list(default) if isinstance(default, (list, tuple, set, pd.Series, np.ndarray, pd.Index)) else [default])
            idxs = [opts.index(x) for x in d if x in opts]
        el['value'] = idxs
        return [opts[i] for i in idxs]

    def slider(self, label='', min_value=None, max_value=None, value=None, step=None, key=None, *a, **k):
        simple = all(isinstance(x, (int, float, np.integer, np.floating, type(None))) and not isinstance(x, bool)
                     for x in (min_value, max_value, value, step))
        if not simple:
            el, has, val = self._w('slider', label, key, disabled=True, shown=_txt(value if value is not None else min_value, 60))
            return value if value is not None else min_value
        mn = 0 if min_value is None else min_value
        mx = 100 if max_value is None else max_value
        v = mn if value is None else value
        is_int = all(isinstance(x, (int, np.integer)) for x in (mn, mx, v)) and (step is None or isinstance(step, (int, np.integer)))
        st = step if step is not None else (1 if is_int else (float(mx) - float(mn)) / 100 or 0.01)
        el, has, val = self._w('slider', label, key, min=float(mn), max=float(mx), step=float(st))
        if has:
            try:
                v = float(val)
            except Exception:
                pass
        v = int(round(v)) if is_int else float(v)
        el['value'] = v
        return v

    def number_input(self, label='', min_value=None, max_value=None, value='min', step=None, key=None, *a, **k):
        v = value
        if v == 'min' or v is None:
            v = min_value if min_value is not None else 0.0
        is_int = isinstance(v, (int, np.integer)) and not isinstance(v, bool)
        el, has, val = self._w('number', label, key, min=None if min_value is None else float(min_value),
                               max=None if max_value is None else float(max_value),
                               step=float(step) if isinstance(step, (int, float)) else (1 if is_int else 0.01))
        if has:
            try:
                v = float(val)
            except Exception:
                pass
        v = int(round(v)) if is_int else float(v)
        el['value'] = v
        return v

    def text_input(self, label='', value='', key=None, *a, **k):
        el, has, val = self._w('text', label, key)
        v = str(val) if has else ('' if value is None else str(value))
        el['value'] = v
        return v

    text_area = text_input

    def date_input(self, label='', value='today', key=None, *a, **k):
        if isinstance(value, (list, tuple)):
            el, has, val = self._w('date', label, key, disabled=True, shown=' → '.join(_txt(cell(x)) for x in value))
            return value
        v = value
        if v == 'today' or v is None:
            v = _dt.date.today()
        if isinstance(v, (pd.Timestamp, _dt.datetime)):
            v = v.date()
        el, has, val = self._w('date', label, key)
        if has:
            try:
                v = _dt.date.fromisoformat(str(val))
            except Exception:
                pass
        el['value'] = v.isoformat() if isinstance(v, _dt.date) else _txt(v)
        return v

    def time_input(self, label='', value=None, key=None, *a, **k):
        el, has, val = self._w('text', label, key, disabled=True, shown=_txt(value))
        return value if value is not None else _dt.datetime.now().time()

    def checkbox(self, label='', value=False, key=None, *a, **k):
        el, has, val = self._w('checkbox', label, key)
        v = bool(val) if has else bool(value)
        el['value'] = v
        return v

    toggle = checkbox

    def button(self, label='', key=None, *a, **k):
        el, has, val = self._w('button', label, key)
        return bool(val) if has else False

    def form_submit_button(self, label='Submit', *a, **k):
        return self.button(label, key=k.get('key'))

    def download_button(self, label='', *a, **k):
        self._w('button', label, k.get('key'), disabled=True, shown='téléchargement')
        return False

    def link_button(self, label='', *a, **k):
        self._w('button', label, None, disabled=True, shown='lien')
        return False

    def file_uploader(self, label='', *a, **k):
        self._w('file', label, k.get('key'), disabled=True, shown='aucun fichier déposé')
        note("`st.file_uploader` renvoie toujours « rien » (None) dans cet outil : le code se comporte comme si aucun fichier n'avait été déposé.")
        return None

    def color_picker(self, label='', value='#000000', *a, **k):
        return value

    def chat_input(self, *a, **k):
        return None

    # -- divers
    def set_page_config(self, *a, **k):
        self.used = True
        self.page.update({kk: _txt(v, 80) for kk, v in k.items()})

    def stop(self):
        raise StStop('stop')

    def rerun(self, *a, **k):
        raise StStop('rerun')

    experimental_rerun = rerun

    def fragment(self, func=None, **k):
        return func if callable(func) else (lambda f: f)

    dialog = fragment

    def balloons(self, *a, **k):
        pass

    snow = balloons

    def __getattr__(self, name):
        if name.startswith('__') and name.endswith('__'):
            raise AttributeError(name)
        if name.startswith('experimental_'):
            return getattr(self, name[len('experimental_'):])

        def unknown(*a, **k):
            self._ph(f"st.{name}(…) — élément non simulé dans cet outil")
            return Fake('st.' + name)
        return unknown


def _make_streamlit(overrides):
    app = MiniSt(overrides, SESSION.setdefault('state', SessionState()))
    mod = types.ModuleType('streamlit')
    mod.__path__ = []
    mod.__dict__['__getattr__'] = lambda name: getattr(app, name)
    return app, mod


# --------------------------------------------------------------------------
# Traceur : une étape par instruction exécutée
# --------------------------------------------------------------------------
_SKIP_TYPES = (types.ModuleType, types.FunctionType, types.BuiltinFunctionType, types.MethodType, type, StBox, MiniSt, _Cache,
               staticmethod, classmethod, property)


class _FS:
    __slots__ = ('depth', 'is_mod', 'name', 'cur', 'cur_sid', 'vars', 'stale', 'exc', 'info', 'imp')


class _Out:
    def __init__(self, tr):
        self.tr = tr

    def write(self, s):
        if s:
            self.tr.out.append(str(s))
        return len(s) if s else 0

    def flush(self):
        pass

    def isatty(self):
        return False


class Tracer:
    def __init__(self, stmts, lmap):
        self.stmts = stmts
        self.lmap = lmap
        # chaque fichier suivi : sa table des lignes, le décalage de ses numéros d'instruction, son nom dans le projet
        self.files = {USER_FILE: {'lmap': lmap, 'off': 0, 'name': None, 'stmts': stmts}}
        self.steps = []
        self.frames = {}
        self.stack = []
        self.counts = {}
        self.calls = {}
        self.last_rec = {}
        self.call_rec = {}
        self.ticks = 0
        self.deadline = time.time() + TIME_BUDGET
        self.truncated = False
        self.exc_origin = {}
        self.exc_keep = []
        self.out = []
        self.items = []
        self.links = []
        self.notices = []
        self.written = []
        self.fake_calls = 0
        self.muted = 0
        self.entry_sm = 0
        self.mod_steps = 0
        self.mod_file = {}
        self.gaps = False       # True : ce qui change pendant les passages non détaillés est quand même noté (étape « gap »)
        self.io = []            # en local : les lectures et écritures de données
        self.slow = False

    # -- variables visibles
    @staticmethod
    def visible(frame, is_mod):
        d = frame.f_globals if is_mod else frame.f_locals
        out = {}
        for k, v in list(d.items()):
            if k.startswith('_') or isinstance(v, _SKIP_TYPES):
                continue
            if isinstance(v, FakeModule) or getattr(type(v), '__module__', None) == 'typing':
                continue
            out[k] = v
            if is_user_obj(v):
                for a, x in obj_attrs(v):
                    out[k + '.' + a] = x
        return out

    def snap(self, frame, fs, old):
        cur = self.visible(frame, fs.is_mod)
        new = {}
        chg = []
        for name, v in cur.items():
            sg = obj_state(v) if '.' in name and is_user_obj(v) else sig_of(v)
            o = old.get(name) if old is not None else None
            if o is not None and o.sig == sg:
                new[name] = o
                continue
            if o is not None and LOCAL and _same_but_unhashed(o.sig, sg):
                o.sig = sg
                new[name] = o
                continue
            st = VarState(sg)
            if LOCAL and sg[0] == 'df' and v.size <= KEEP_CELLS:
                try:
                    st.keep = v.copy()
                except Exception:
                    st.keep = None
            if sg[0] == 'df':
                try:
                    st.cols = col_hashes(v)
                except Exception:
                    st.cols = None
            new[name] = st
            if old is None:
                # à l'entrée d'une fonction ou d'une méthode : on garde l'état des tableaux reçus (un paramètre, self.df),
                # pour pouvoir montrer « avant » quand la première ligne les transforme
                if sg[0] in ('df', 'se'):
                    if self.entry_sm < MAX_ENTRY_SM:
                        self.entry_sm += 1
                        st.sm = summarize(v)
                else:
                    # et celui des valeurs simples, des listes et des dictionnaires : leur aperçu ne coûte presque rien
                    sm = summarize(v)
                    if sm.get('t') in ('sc', 'co', 'nd'):
                        st.sm = sm
                continue
            st.sm = summarize(v)
            c = {'name': name, 'how': 'new' if o is None else 'mod', 'val': st.sm}
            if o is not None:
                if o.sig[0] == 'df' and sg[0] == 'df':
                    c['diff'] = diff_df(o, st)
                    if LOCAL and o.keep is not None:
                        try:
                            t = _touched(o.keep, v)
                            if t:
                                c['touched'] = t
                        except Exception:
                            pass
                elif o.sig[0] == 'se' and sg[0] == 'se':
                    c['diff'] = {'rows': [int(o.sig[1]), int(sg[1])]}
                if o.sm is not None and o.sm.get('t') in ('df', 'se', 'nd'):
                    c['before'] = o.sm
                elif o.sm is not None and o.sm.get('repr') is not None:
                    c['was'] = o.sm.get('repr')
                    if o.sm.get('t') in ('co', 'ob'):
                        c['before'] = o.sm      # liste, dictionnaire, objet : l'état d'avant, élément par élément
            chg.append(c)
        if old is None:
            return new
        for name in old:
            if name not in cur:
                chg.append({'name': name, 'how': 'del'})
        # un objet qui vient d'apparaître, de disparaître ou d'être remplacé : ses attributs sont déjà dans sa fiche
        fresh = {c['name'] for c in chg if '.' not in c['name']}
        chg = [c for c in chg if '.' not in c['name'] or c['name'].split('.')[0] not in fresh]
        order = {'df': 0, 'se': 1, 'nd': 2}
        chg.sort(key=lambda c: order.get((c.get('val') or {}).get('t'), 5))
        return new, chg[:12]

    # -- évènements
    def global_trace(self, frame, event, arg):
        code = frame.f_code
        info = self.files.get(code.co_filename)
        if info is None or self.muted:
            return None
        name = code.co_name
        is_mod = name == '<module>'
        if is_mod and info['name'] is not None:
            # le corps d'un fichier importé : détaillé seulement sur l'ordinateur (tracer.py), comme l'intérieur d'une fonction,
            # et dans une limite raisonnable ; dans la page, seules ses fonctions le sont, quand on les appelle
            if not LOCAL or len(self.stack) > 5 or self.mod_steps >= MAX_MOD_STEPS or len(self.steps) >= MAX_STEPS:
                return None
        if not is_mod:
            # ni corps de classe, ni lambda ou compréhension, ni fonction génératrice (yield) ou asynchrone
            if name.startswith('<') or not (code.co_flags & 0x02) or (code.co_flags & 0x3A0):
                return None
            c = self.calls.get(code, 0) + 1
            self.calls[code] = c
            if c > MAX_CALLS or len(self.stack) > 8 or len(self.steps) >= MAX_STEPS:
                r = self.call_rec.get(code)
                if r is not None:
                    r['more'] = r.get('more', 0) + 1
                return None
        fs = _FS()
        fs.info = info
        fs.depth = len(self.stack)
        fs.is_mod = is_mod
        fs.imp = is_mod and info['name'] is not None
        fs.name = name
        fs.cur = None
        fs.cur_sid = None
        fs.stale = False
        fs.exc = False
        try:
            fs.vars = {} if is_mod else self.snap(frame, fs, None)
        except Exception:
            fs.vars = {}
        self.frames[id(frame)] = fs
        self.stack.append(fs)
        if not is_mod:
            args = []
            try:
                loc = frame.f_locals
                n = code.co_argcount + code.co_kwonlyargcount
                for a in code.co_varnames[:n]:
                    if a in loc and a != 'self' and a != 'cls':
                        args.append({'name': a, 'val': brief(loc[a])})
            except Exception:
                pass
            rec = {'k': 'call', 'func': name, 'line': code.co_firstlineno, 'depth': fs.depth, 'args': args[:8]}
            if info['name'] is not None:
                rec['file'] = info['name']
            try:
                # une méthode : la classe où elle est écrite, et la classe de l'objet sur lequel elle est appelée
                parts = getattr(code, 'co_qualname', name).split('.')
                if len(parts) >= 2 and parts[-2] != '<locals>':
                    rec['cls'] = parts[-2]
                    if code.co_argcount > 0:
                        me = frame.f_locals.get(code.co_varnames[0])
                        if is_user_obj(me):
                            rec['on'] = type(me).__name__
            except Exception:
                pass
            self.steps.append(rec)
            self.call_rec[code] = rec
        elif fs.imp:
            self.steps.append({'k': 'call', 'func': '<module>', 'mod': True, 'line': 1, 'depth': fs.depth, 'args': [], 'file': info['name']})
        return self.local_trace

    def local_trace(self, frame, event, arg):
        fs = self.frames.get(id(frame))
        if fs is None:
            return None
        if event == 'line':
            self.on_line(fs, frame)
        elif event == 'return':
            self.on_return(fs, frame, arg)
        elif event == 'exception':
            fs.exc = True
            try:
                v = arg[1]
                if id(v) not in self.exc_origin:
                    cols = None
                    if isinstance(v, KeyError):
                        cols = {}
                        for k, x in self.visible(frame, fs.is_mod).items():
                            if isinstance(x, pd.DataFrame) and len(cols) < 3:
                                cols[k] = [colname(c) for c in x.columns[:40]]
                    self.exc_origin[id(v)] = {'rec': fs.cur, 'line': frame.f_lineno, 'depth': fs.depth, 'cols': cols, 'file': fs.info['name']}
                    self.exc_keep.append(v)
            except Exception:
                pass
        return self.local_trace

    def on_line(self, fs, frame):
        self.ticks += 1
        if self.ticks % 40 == 0 and time.time() > self.deadline:
            raise DKStop('time')
        fs.exc = False
        sid = fs.info['lmap'].get(frame.f_lineno)
        if sid is None:
            return
        sid += fs.info['off']
        if fs.cur_sid == sid:
            return
        self.finalize(fs, frame)
        n = self.counts.get(sid, 0) + 1
        self.counts[sid] = n
        fs.cur_sid = sid
        if fs.imp and (self.mod_steps >= MAX_MOD_STEPS or self.mod_file.get(fs.info['name'], 0) >= MAX_MOD_FILE):
            n = MAX_REP + 1      # limite atteinte pour le code des fichiers importés : la suite n'est plus détaillée
        if n <= MAX_REP and len(self.steps) < MAX_STEPS:
            if fs.stale:
                self.close_gap(fs, frame)
            rec = {'k': 's', 'sid': sid, 'line': frame.f_lineno, 'depth': fs.depth, 'n': n, 'chg': []}
            if fs.info['name'] is not None:
                rec['file'] = fs.info['name']
            if fs.imp:
                self.mod_steps += 1
                self.mod_file[fs.info['name']] = self.mod_file.get(fs.info['name'], 0) + 1
            self.steps.append(rec)
            fs.cur = rec
            self.last_rec[sid] = rec
        else:
            fs.cur = None
            fs.stale = True
            r = self.last_rec.get(sid)
            if r is not None:
                r['more'] = r.get('more', 0) + 1
            if len(self.steps) >= MAX_STEPS:
                self.truncated = True

    def close_gap(self, fs, frame):
        """Après des passages non détaillés (boucle longue, limite atteinte) : on repart de l'état réel.
        Avec l'option « gaps », ce qui a changé entre-temps est noté dans une étape à part."""
        fs.stale = False
        try:
            if self.gaps:
                new, chg = self.snap(frame, fs, fs.vars)
                fs.vars = new
                if chg:
                    rec = {'k': 'gap', 'depth': fs.depth, 'chg': chg}
                    if fs.info['name'] is not None:
                        rec['file'] = fs.info['name']
                    self.steps.append(rec)
            else:
                fs.vars = self.snap(frame, fs, None)
        except DKStop:
            raise
        except Exception:
            pass

    def finalize(self, fs, frame):
        sid = fs.cur_sid
        if sid is None:
            return
        rec = fs.cur
        fs.cur = None
        fs.cur_sid = None
        if rec is None:
            return
        t0 = time.time() if LOCAL else 0
        try:
            new, chg = self.snap(frame, fs, fs.vars)
            fs.vars = new
            rec['chg'] = chg
        except DKStop:
            raise
        except Exception:
            pass
        if LOCAL and time.time() - t0 > 0.5:
            self.slow_down()
        self.flush_into(rec, sid)

    def flush_into(self, rec, sid=None):
        if self.out:
            s = ''.join(self.out)
            self.out = []
            if len(s) > 3000:
                s = s[:3000] + '\n… (affichage tronqué)'
            rec['out'] = (rec.get('out', '') + s)
        if self.items:
            rec.setdefault('items', []).extend(self.items[:14])
            self.items = []
        if sid is not None and self.links:
            mine = [l for l in self.links if l[0] == sid]
            if mine:
                rec['links'] = {str(i): s for (_, i, s) in mine}
                self.links = [l for l in self.links if l[0] != sid]

    def slow_down(self):
        """Des tableaux très gros ralentissent le suivi : au-delà d'une certaine taille, on ne compare plus leur contenu
        case par case (leur forme et leurs colonnes restent suivies)."""
        global BIG, KEEP_CELLS
        if BIG > 60_000:
            BIG = max(60_000, BIG // 4)
            KEEP_CELLS = min(KEEP_CELLS, BIG)
            if not self.slow:
                self.slow = True
                self.notices.append("Certains tableaux sont très gros : pour ne pas ralentir, le contenu des plus gros n'est plus comparé "
                                    "case par case après chaque ligne. Leur forme (lignes × colonnes) et leurs colonnes restent suivies.")

    def on_return(self, fs, frame, arg):
        self.finalize(fs, frame)
        if fs.is_mod and fs.stale and self.gaps:
            self.close_gap(fs, frame)
        if fs.imp and fs.stale:
            fs.stale = False
        if self.stack and self.stack[-1] is fs:
            self.stack.pop()
        elif fs in self.stack:
            self.stack.remove(fs)
        self.frames.pop(id(frame), None)
        if not fs.is_mod or fs.imp:
            rec = {'k': 'ret', 'func': fs.name, 'depth': fs.depth, 'val': None}
            if fs.exc:
                rec['raised'] = True
            elif arg is not None:
                rec['val'] = summarize(arg, 6)
            self.steps.append(rec)

    # -- fonctions injectées dans le code
    def link(self, sid, i, v):
        self.muted += 1
        try:
            sm = summarize(v, 5)
            # une condition calculée sur toute une colonne : combien de lignes la vérifient
            if isinstance(v, pd.Series) and str(v.dtype) == 'bool':
                sm['ntrue'] = int(v.sum())
            self.links.append((sid, i, sm))
        except Exception:
            pass
        finally:
            self.muted -= 1
        return v

    def show(self, v):
        self.muted += 1
        try:
            self._show(v)
        finally:
            self.muted -= 1
        return v

    def _show(self, v):
        try:
            ok = isinstance(v, (pd.DataFrame, pd.Series, np.ndarray, int, float, str, np.generic)) and not isinstance(v, bool)
            if isinstance(v, tuple) and 0 < len(v) <= 6 and all(isinstance(x, (int, float, str)) for x in v):
                ok = True
            if ok:
                self.items.append({'kind': 'value', 'val': summarize(v, 8)})
        except Exception:
            pass
        return v


def _wrap_links(links, sid, mk):
    prev = None
    for i, (kind, node, name) in enumerate(links):
        if i > 0:
            if kind == 'method':
                fa = node.func
                if '.' in name:
                    fa.value.value = prev
                else:
                    fa.value = prev
            else:
                node.value = prev
        if kind == 'base' and isinstance(node, (ast.Name, ast.Constant)):
            prev = node
        else:
            prev = mk('__dk_link__', [ast.Constant(sid), ast.Constant(i), node], node)
    return prev


def transform(tree, stmts, alias, subst, skip, off=0):
    def mk(name, args, ref):
        c = ast.Call(func=ast.Name(id=name, ctx=ast.Load()), args=args, keywords=[])
        return ast.copy_location(c, ref)

    for s in stmts:
        node = s['node']
        ln = s['l1']
        if ln in skip and s['container'] is not None and not s['compound']:
            s['container'][s['pos']] = ast.copy_location(ast.Pass(), node)
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and str(ln) in subst and node.value is not None:
            node.value = mk('__dk_data__', [ast.Constant(subst[str(ln)])], node.value)
            continue
        # une ligne complexe : chaque morceau est relevé au passage (numéros 100 et suivants)
        parts = X.stmt_parts(node, alias)
        if parts:
            ids = {id(n): X.PART_BASE + i for i, (n, _r, _d, _a) in enumerate(parts)}
            sid = s['id'] + off

            class _Wrap(ast.NodeTransformer):
                def visit(self, n):
                    if isinstance(n, ast.Lambda):
                        return n
                    n = self.generic_visit(n)
                    k = ids.get(id(n))
                    return n if k is None else mk('__dk_link__', [ast.Constant(sid), ast.Constant(k), n], n)

            if isinstance(node, ast.If):
                node.test = _Wrap().visit(node.test)
            else:
                node.value = _Wrap().visit(node.value)
        if not isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Return, ast.Expr)) or node.value is None:
            continue
        links = X.chain_links(node.value, alias)
        if len(links) >= 3:
            node.value = _wrap_links(links, s['id'] + off, mk)
        if isinstance(node, ast.Expr) and not isinstance(node.value, (ast.Constant, ast.Yield, ast.YieldFrom, ast.Await)):
            node.value = mk('__dk_show__', [node.value], node.value)
    ast.fix_missing_locations(tree)


# --------------------------------------------------------------------------
# Erreurs expliquées
# --------------------------------------------------------------------------
def fr_error(e, cols=None):
    t = type(e).__name__
    m = str(e)
    fr, hint = "Python a rencontré une erreur à cette ligne.", ''
    if m.startswith('DK_SQL::') or isinstance(e, sqlite3.Error) or (t in ('DatabaseError', 'OperationalError')):
        m = m.replace('DK_SQL::', '')
        t = 'Erreur SQL'
        mm = re.search(r'no such table: (\S+)', m)
        mc = re.search(r'no such column: (\S+)', m)
        tables = ', '.join(sorted({d['table'] for d in DATASETS.values()}))
        if mm:
            fr = f"La table « {mm.group(1)} » n'existe pas dans la base d'exemple de l'outil."
            hint = f"Tables disponibles : {tables}. Pour en ajouter une, charge un fichier du même nom dans l'onglet Données, ou remplace le résultat de cette ligne par un tableau."
        elif mc:
            fr = f"La colonne « {mc.group(1)} » n'existe dans aucune des tables utilisées par la requête."
            hint = "Vérifie le nom exact de la colonne dans l'onglet Données."
        elif 'syntax error' in m:
            fr = "La base n'a pas compris la requête SQL (erreur d'écriture, ou tournure propre à une autre base que SQLite)."
            hint = "L'outil utilise SQLite : certaines tournures d'Oracle ou de SQL Server ne passent pas."
        else:
            fr = "La requête SQL n'a pas pu s'exécuter sur la base d'exemple."
    elif isinstance(e, FileNotFoundError):
        if m.startswith('DK_NOFILE::'):
            p = m.split('::', 1)[1]
            m = f"No such file or directory: '{p}'"
            fr = f"Le code veut lire « {p} », qui n'existe pas dans cet outil."
            hint = "Charge ce fichier dans l'onglet Données (avec le même nom), ou remplace le résultat de cette ligne par un tableau."
        else:
            fr = "Le fichier ou le dossier demandé est introuvable."
            hint = "Charge le fichier dans l'onglet Données, avec le même nom."
    elif isinstance(e, KeyError):
        fr = f"La clé ou la colonne {m} n'existe pas à cet endroit."
        hint = "Vérifie l'orthographe exacte : majuscules, espaces et accents comptent."
        if cols:
            for k, cs in cols.items():
                hint += f" Colonnes de `{k}` : {', '.join(cs)}."
    elif isinstance(e, NameError):
        mm = re.search(r"name '(.+?)' is not defined", m)
        fr = f"Le nom « {mm.group(1) if mm else '?'} » est utilisé alors qu'il n'a pas été défini avant cette ligne."
        hint = "Soit une faute de frappe, soit la ligne qui le crée est plus bas, manquante ou n'a pas été exécutée."
    elif isinstance(e, AttributeError):
        mm = re.search(r"'(\w+)' object has no attribute '(\w+)'", m)
        if mm:
            fr = f"Un objet de type {mm.group(1)} n'a ni fonction ni propriété appelée « {mm.group(2)} »."
            if mm.group(1) == 'DataFrame':
                hint = f"Si « {mm.group(2)} » est une colonne, écris plutôt df[\"{mm.group(2)}\"]."
            elif mm.group(1) == 'NoneType':
                hint = "La variable est vide (None) : l'étape qui devait la remplir n'a rien renvoyé."
            elif mm.group(1) == 'str':
                hint = "La valeur est un simple texte. Pour une colonne de textes dans pandas, il faut passer par `.str`."
        else:
            fr = "Cet objet n'a pas la fonction ou la propriété demandée."
    elif isinstance(e, ZeroDivisionError):
        fr = "Division par zéro."
    elif isinstance(e, IndexError):
        fr = "Le code demande un élément à une position qui n'existe pas (liste ou tableau trop court, ou vide)."
    elif isinstance(e, ModuleNotFoundError):
        fr = "Une bibliothèque nécessaire n'est pas disponible dans cet outil."
        if 'matplotlib' in m:
            hint = "Relance le décodage : l'outil charge Matplotlib quand le code en a besoin."
    elif isinstance(e, ImportError):
        fr = "Une bibliothèque nécessaire n'est pas disponible dans cet outil."
        if 'openpyxl' in m or 'xlrd' in m:
            hint = "La lecture Excel n'a pas pu se charger : enregistre la feuille en CSV et charge le CSV."
    elif isinstance(e, TypeError):
        fr = ("L'opération est impossible avec ce type de valeur : mélange de texte et de nombres, "
              "ou fonction appelée avec de mauvais paramètres.")
        if 'Fake' in m or 'doublure' in m:
            hint = "Cette ligne manipule une valeur simulée (bibliothèque absente). Remplace le résultat de la ligne qui la crée par un vrai tableau."
    elif isinstance(e, ValueError) and m.startswith('DK_XL::'):
        m = m.split('::', 1)[1]
        fr = m
    elif isinstance(e, ValueError) and 'Worksheet' in m:
        fr = "Cet onglet n'existe pas dans le classeur Excel."
        hint = "Vérifie le nom exact de l'onglet (majuscules, espaces) dans l'onglet Données."
    elif isinstance(e, ValueError):
        fr = "Une valeur n'a pas la forme attendue : conversion impossible, tailles différentes, format de date inattendu…"
    elif isinstance(e, IndentationError):
        fr = "Le décalage en début de ligne (l'indentation) n'est pas cohérent : Python s'en sert pour délimiter les blocs."
    elif isinstance(e, SyntaxError):
        fr = "Python n'arrive pas à lire cette ligne : il manque sans doute une parenthèse, un guillemet, une virgule ou les deux-points."
        m = (e.msg or m)
    elif isinstance(e, AssertionError):
        fr = "La vérification `assert` a échoué : la condition attendue n'est pas remplie."
    elif isinstance(e, RecursionError):
        fr = "Une fonction s'appelle elle-même sans jamais s'arrêter."
    elif isinstance(e, MemoryError):
        fr = "Le calcul demande trop de mémoire pour le navigateur."
    elif isinstance(e, PermissionError):
        fr = "Accès refusé à ce fichier ou ce dossier."
    elif isinstance(e, (OSError, ConnectionError)):
        fr = "L'accès à une ressource extérieure (réseau, fichier, serveur) a échoué : cet outil n'a pas accès à ton réseau interne."
    d = {'type': t, 'msg': m[:500], 'fr': fr, 'hint': hint}
    if LOCAL:
        _fr_local(e, d)
    return d


PIP_NAMES = {'sklearn': 'scikit-learn', 'cv2': 'opencv-python', 'PIL': 'pillow', 'yaml': 'pyyaml', 'bs4': 'beautifulsoup4',
             'dateutil': 'python-dateutil', 'dotenv': 'python-dotenv', 'docx': 'python-docx', 'pptx': 'python-pptx',
             'win32com': 'pywin32', 'win32api': 'pywin32', 'pythoncom': 'pywin32', 'Crypto': 'pycryptodome', 'attr': 'attrs',
             'skimage': 'scikit-image', 'fitz': 'pymupdf', 'serial': 'pyserial', 'jose': 'python-jose', 'magic': 'python-magic'}


def _fr_local(e, d):
    """Les mêmes erreurs, dites pour un script lancé sur l'ordinateur (vrais fichiers, vraies bibliothèques)."""
    if d['type'] == 'Erreur SQL':
        d['fr'] = "La base de données a refusé la requête, ou la connexion n'a pas pu se faire."
        d['hint'] = "Le message d'origine, juste en dessous, dit laquelle des deux. Sans accès à cette base, relance avec --sans suivi du nom de la bibliothèque de connexion."
    elif isinstance(e, FileNotFoundError):
        p = getattr(e, 'filename', None)
        if p:
            p = os.fspath(p) if not isinstance(p, (bytes, int)) else str(p)
            d['fr'] = f"Le code veut ouvrir « {p} », mais ce fichier (ou ce dossier) n'existe pas à cet endroit."
            d['hint'] = (f"Chemin complet cherché : {os.path.abspath(p)}. Un chemin écrit sans dossier part du dossier d'où la commande est lancée : "
                         "place-toi dans le dossier habituel du projet, ou vérifie que le fichier attendu est bien là.")
        else:
            d['hint'] = "Vérifie le chemin écrit dans le code, et le dossier d'où tu lances la commande."
    elif isinstance(e, ModuleNotFoundError):
        name = (getattr(e, 'name', None) or '?').split('.')[0]
        d['fr'] = f"La bibliothèque « {name} » n'est pas installée dans ce Python."
        d['hint'] = (f"Si tu y as droit : pip install {PIP_NAMES.get(name, name)}. Sinon relance avec --simuler : elle sera remplacée par une doublure "
                     "et le reste du script sera quand même suivi.")
    elif isinstance(e, ImportError):
        d['fr'] = "Une bibliothèque s'est mal chargée (version trop ancienne, ou élément introuvable dedans)."
        d['hint'] = ''
    elif isinstance(e, MemoryError):
        d['fr'] = "Le calcul demande plus de mémoire que l'ordinateur n'en a de libre."
    elif isinstance(e, PermissionError):
        d['hint'] = "Le fichier est peut-être ouvert dans Excel, ou rangé dans un dossier où tu n'as pas le droit d'écrire."
    elif isinstance(e, (OSError, ConnectionError)):
        d['fr'] = "L'accès à une ressource extérieure (réseau, base, serveur, fichier) a échoué."
        d['hint'] = "Si le script a besoin d'une source à laquelle tu n'as pas accès, relance avec --sans suivi du nom de la bibliothèque concernée."
    if 'onglet Données' in d['hint'] or 'cet outil' in d['hint']:
        d['hint'] = ''


_WATCHED = False


def _watch_io():
    """En local : note quelles données le script lit et écrit avec pandas (pour la vue « Données » du lecteur)."""
    global _WATCHED
    if _WATCHED:
        return
    _WATCHED = True

    def spy(owner, fname, op):
        orig = getattr(owner, fname, None)
        if orig is None:
            return

        @functools.wraps(orig)
        def w(*a, **k):
            out = orig(*a, **k)
            tr = CTX
            if tr is not None and len(tr.io) < 80:
                try:
                    if op == 'read':
                        src = a[0] if a else k.get('filepath_or_buffer', k.get('io', k.get('path', k.get('sql'))))
                        df = out
                    else:
                        src = a[1] if len(a) > 1 else k.get('path_or_buf', k.get('excel_writer', k.get('path', k.get('name'))))
                        df = a[0] if a else None
                    if isinstance(src, (str, os.PathLike)):
                        src = ' '.join(str(os.fspath(src)).split())[:160]
                    else:
                        src = '(' + type(src).__name__ + ')' if src is not None else '(texte renvoyé)'
                    rec = {'op': op, 'func': fname, 'src': src, 'line': _user_line()}
                    uf = _user_file()
                    if uf:
                        rec['file'] = uf
                    if isinstance(df, pd.DataFrame):
                        rec['rows'], rec['cols'] = int(df.shape[0]), int(df.shape[1])
                        rec['columns'] = [colname(c) for c in df.columns[:40]]
                    tr.io.append(rec)
                    # la lecture est rattachée à l'étape en cours : la ligne du projet qui l'a déclenchée, même de loin
                    for fs in reversed(tr.stack):
                        if fs.cur is not None:
                            fs.cur.setdefault('io', []).append(len(tr.io) - 1)
                            break
                except Exception:
                    pass
            return out
        setattr(owner, fname, w)

    for f in ('read_csv', 'read_excel', 'read_json', 'read_parquet', 'read_table', 'read_pickle', 'read_feather', 'read_sql',
              'read_sql_query', 'read_sql_table', 'read_html', 'read_xml', 'read_fwf', 'read_hdf', 'read_stata', 'read_sas'):
        spy(pd, f, 'read')
    for f in ('to_csv', 'to_excel', 'to_parquet', 'to_json', 'to_pickle', 'to_sql', 'to_feather', 'to_html'):
        spy(pd.DataFrame, f, 'write')


# --------------------------------------------------------------------------
# Exécution d'un script
# --------------------------------------------------------------------------
def code_imports(code):
    mods = set()
    try:
        tree = ast.parse(code)
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods.update(a.name.split('.')[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                mods.add(n.module.split('.')[0])
    except Exception:
        for m in re.finditer(r'^\s*(?:import|from)\s+([A-Za-z_]\w*)', code, re.M):
            mods.add(m.group(1))
    mpl = 'matplotlib' in mods or 'seaborn' in mods or bool(re.search(r'\.plot\b|\.hist\(|\bplt\.|\.boxplot\(', code))
    xl = bool(re.search(r'excel|\.xlsx?\b|openpyxl|xlrd|ExcelWriter', code, re.I))
    return {'mods': sorted(mods), 'mpl': mpl, 'xl': xl}


def run_code(code, opts=None):
    global CTX
    opts = opts or {}
    res = {'ok': True, 'steps': [], 'error': None, 'notices': [], 'st': None, 'figs': [], 'files': [], 'truncated': False,
           'end': 'ok', 'fakes': []}
    try:
        tree = ast.parse(code, USER_FILE)
    except SyntaxError as e:
        err = fr_error(e)
        err['line'] = e.lineno
        res.update(ok=False, error=err, end='error')
        return res
    lines = code.split('\n')
    stmts = X.index_statements(tree, lines)
    lmap = X.line_map(stmts)
    alias = X.collect_aliases(tree)
    subst = {str(k): v for k, v in (opts.get('subst') or {}).items()}
    skip = {int(x) for x in (opts.get('skip') or [])}
    transform(tree, stmts, alias, subst, skip)
    files = [f for f in (opts.get('files') or []) if '..' not in f[0] and not f[0].startswith('/')]
    main = opts.get('main') or (files[0][0] if files else None)
    fix_imports(tree, main or 'main.py', [f[0] for f in files], main)
    try:
        codeobj = compile(tree, USER_FILE, 'exec')
    except Exception as e:
        err = fr_error(e)
        err['line'] = getattr(e, 'lineno', None)
        res.update(ok=False, error=err, end='error')
        return res

    tr = Tracer(stmts, lmap)
    tr.gaps = bool(opts.get('gaps'))
    _watch_io()
    if not opts.get('rerun'):
        SESSION.pop('state', None)
    app, stmod = _make_streamlit(opts.get('widgets') or {})
    finder = FakeFinder()
    finder.allow.update(('streamlit', 'plotly'))
    forcer = None
    if LOCAL:
        # sur l'ordinateur, une bibliothèque absente reste une erreur, sauf demande contraire (--simuler) ;
        # celles nommées avec --sans sont remplacées même si elles sont installées
        finder.strict = not opts.get('simuler')
        sans = {str(x).split('.')[0] for x in (opts.get('sans') or [])} - {'pandas', 'numpy', 'streamlit', 'plotly'}
        if sans:
            forcer = FakeFinder()
            forcer.strict = True
            forcer.force = sans
    shim = {'streamlit': stmod}
    shim.update(_make_plotly())
    saved_mods = {k: sys.modules.get(k) for k in shim}
    before_mods = set(sys.modules)

    def dk_data(name):
        raise RuntimeError("remplacer un résultat par un tableau d'exemple : réservé à la page web")

    def fake_input(prompt=''):
        note("`input()` attend une saisie au clavier : ici, il renvoie un texte vide.")
        return ''

    ns = {'__name__': '__main__', '__file__': opts.get('path') or main or 'script.py', '__dk_link__': tr.link, '__dk_show__': tr.show,
          '__dk_data__': dk_data, 'input': fake_input}
    if LOCAL:
        # comme un vrai lancement : le script vit dans un module appelé __main__ (certaines bibliothèques vont l'y chercher)
        mainmod = types.ModuleType('__main__')
        mainmod.__dict__.update(ns)
        ns = mainmod.__dict__
        sys.modules['__main__'] = mainmod
    pfinder = None
    if files and LOCAL:
        pfinder = ProjectFinder(files, main, tr, {'__dk_link__': tr.link, '__dk_show__': tr.show, 'input': fake_input})
        pfinder.paths = dict(opts.get('paths') or {})
    elif files:
        ns['open'] = dk_open
        pfinder = ProjectFinder(files, main, tr, {'__dk_link__': tr.link, '__dk_show__': tr.show, 'input': fake_input, 'open': dk_open})
    plt = None
    if importlib.util.find_spec('matplotlib') is not None and opts.get('mpl'):
        try:
            import matplotlib
            matplotlib.use('Agg')
            import matplotlib.pyplot as plt
            plt.close('all')
            plt.show = _plt_show
        except Exception:
            plt = None
    old_out, old_err, old_cwd = sys.stdout, sys.stderr, os.getcwd()
    files_before = {}
    try:
        os.chdir(WORKDIR)
        if not LOCAL:
            _write_docs(files)
        files_before = {f: os.path.getmtime(f) for f in os.listdir('.') if os.path.isfile(f)}
    except Exception:
        pass
    CTX = tr
    failure = None
    forced_mods = {}
    if forcer is not None:
        for k in list(sys.modules):
            if k.split('.')[0] in forcer.force:
                forced_mods[k] = sys.modules.pop(k)
        sys.meta_path.insert(0, forcer)
    sys.modules.update(shim)
    sys.meta_path.append(finder)
    if pfinder is not None:
        sys.meta_path.insert(0, pfinder)
    sys.stdout = sys.stderr = _Out(tr)
    old_argv = sys.argv
    log_state = None
    if not LOCAL:
        # dans la page, pas de ligne de commande : le script se voit lancé seul, sans argument (comme en mode lecture)
        sys.argv = [str(opts.get('argv0') or main or 'script.py')]
        # et le journal (logging) repart de zéro : les réglages d'un script précédent ne doivent pas déteindre sur celui-ci
        log_state = _log_reset()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            sys.settrace(tr.global_trace)
            try:
                exec(codeobj, ns)
            finally:
                sys.settrace(None)
    except StStop as e:
        res['end'] = 'stop'
        if str(e) == 'rerun':
            tr.notices.append("`st.rerun()` relance normalement tout le script : ici, l'exécution s'arrête à cet endroit.")
    except DKStop:
        res['end'] = 'timeout'
        res['truncated'] = True
    except SystemExit:
        res['end'] = 'exit'
    except KeyboardInterrupt:
        res['end'] = 'exit'
        if LOCAL:
            res['truncated'] = True
            tr.notices.append("Le suivi a été arrêté au clavier (Ctrl+C) : la trace s'arrête à cet endroit.")
    except BaseException as e:
        failure = e
    finally:
        sys.settrace(None)
        sys.stdout, sys.stderr = old_out, old_err
        sys.argv = old_argv
        _log_restore(log_state)
        try:
            sys.meta_path.remove(finder)
        except ValueError:
            pass
        if forcer is not None:
            try:
                sys.meta_path.remove(forcer)
            except ValueError:
                pass
            finder.faked |= forcer.faked
            for k in list(sys.modules):
                if k.split('.')[0] in forcer.force:
                    sys.modules.pop(k, None)
            sys.modules.update(forced_mods)
        if pfinder is not None:
            try:
                sys.meta_path.remove(pfinder)
            except ValueError:
                pass
            for k in pfinder.created:
                sys.modules.pop(k, None)
        USER_MODULES.clear()
        USER_MODULES.add('__main__')
        for k in list(sys.modules):
            if k not in before_mods and (k.split('.')[0] in finder.faked or k.split('.')[0] in ('streamlit', 'plotly')):
                sys.modules.pop(k, None)
        for k, v in saved_mods.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        CTX = None

    # arrêt en plein milieu de passages non détaillés : on note quand même où en étaient les variables
    if tr.gaps and tr.stack and tr.stack[0].is_mod and tr.stack[0].stale:
        class _Etat:
            f_globals = ns
            f_locals = ns
        tr.close_gap(tr.stack[0], _Etat)
    # sorties restées en attente
    if tr.out or tr.items:
        target = None
        for r in reversed(tr.steps):
            if r.get('k') == 's':
                target = r
                break
        if target is not None:
            tr.flush_into(target)
    res['figs'] = capture_figs()
    if failure is not None:
        err = fr_error(failure)
        info = tr.exc_origin.get(id(failure))
        # la ligne où l'erreur est née : la plus profonde dans le code de l'utilisateur (fichier de départ ou autre fichier
        # du projet), même si cet appel n'était plus suivi
        line = None
        finfo = tr.files[USER_FILE]
        tb = failure.__traceback__
        while tb is not None:
            fi = tr.files.get(tb.tb_frame.f_code.co_filename)
            if fi is not None:
                line = tb.tb_lineno
                finfo = fi
            tb = tb.tb_next
        rec = None
        efile = finfo['name']
        if isinstance(failure, SyntaxError) and str(failure.filename or '').startswith(PROJ_PREFIX):
            # un autre fichier du projet que Python n'arrive pas à lire
            efile = failure.filename[len(PROJ_PREFIX):]
            line = failure.lineno
            finfo = None
        elif info:
            if info.get('cols'):
                err = fr_error(failure, info['cols'])
            if line is None or (info['line'] == line and info.get('file') == efile):
                line = info['line']
                rec = info.get('rec')
        local = finfo['lmap'].get(line) if (finfo is not None and line is not None) else None
        sid = None if local is None else local + finfo['off']
        if rec is None and line is not None:
            for r in reversed(tr.steps):
                if r.get('k') == 's' and r.get('sid') == sid:
                    rec = r
                    break
            if rec is None and sid is not None:
                rec = {'k': 's', 'sid': sid, 'line': line, 'depth': info['depth'] if info else 0, 'n': 1, 'chg': []}
                if efile is not None:
                    rec['file'] = efile
                tr.steps.append(rec)
        err['line'] = line
        if efile is not None:
            err['file'] = efile
        if sid is not None:
            st = finfo['stmts'][local]
            node = st['node']
            err['sid'] = sid
            err['l1'] = st['l1']
            err['can_subst'] = efile is None and isinstance(node, (ast.Assign, ast.AnnAssign)) and len(getattr(node, 'targets', [1])) == 1
            err['can_skip'] = efile is None and not st['compound']
        if rec is not None:
            rec['error'] = err
        res['error'] = err
        res['end'] = 'error'
    res['steps'] = tr.steps
    res['truncated'] = res['truncated'] or tr.truncated
    res['notices'] = tr.notices
    res['fakes'] = sorted(finder.faked)
    if LOCAL:
        res['io'] = tr.io
    if app.used:
        res['st'] = {'page': app.page, 'main': app.root, 'side': app.side}
    try:
        for f in sorted(os.listdir(WORKDIR)):
            p = os.path.join(WORKDIR, f)
            if os.path.isfile(p) and f != DB_FILE and (f not in files_before or os.path.getmtime(p) > files_before[f] + 1e-6):
                res['files'].append({'name': f, 'size': os.path.getsize(p), 'sim': False})
        os.chdir(old_cwd)
    except Exception:
        pass
    return res


_DOCS_WRITTEN = []
_real_open = open


def dk_open(file, mode='r', *a, **k):
    """open() pour le code décodé : un document du projet se retrouve par son nom, même si le dossier écrit dans le code
    n'existe pas ici (les fichiers ouverts un par un perdent leur dossier)."""
    try:
        if isinstance(file, (str, os.PathLike)) and 'r' in str(mode) and not os.path.exists(file):
            b = os.path.basename(str(file).replace('\\', '/'))
            for p in _DOCS_WRITTEN:
                if os.path.basename(p) == b:
                    file = p
                    break
    except Exception:
        pass
    return _real_open(file, mode, *a, **k)

_DATA_EXT = ('.py', '.csv', '.tsv', '.xlsx', '.xlsm', '.xls', '.parquet', '.feather', '.pkl', '.pickle')


def _write_docs(files):
    """Les documents du projet (json, sql, txt, yaml…) sont posés dans le dossier de travail : open() les trouve.
    Les fichiers Python restent en mémoire (lus par ProjectFinder) ; les tableaux passent par l'onglet Données."""
    keep = []
    for name, text in files:
        if name.lower().endswith(_DATA_EXT):
            continue
        path = os.path.join(WORKDIR, name)
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            fh.write(text)
        keep.append(path)
    for old in _DOCS_WRITTEN:
        if old not in keep:
            try:
                os.remove(old)
            except OSError:
                pass
    _DOCS_WRITTEN[:] = keep


def explain_api(p):
    """Explique le fichier de départ, et — pour un projet — chacun de ses autres fichiers Python."""
    avail = {'real': REAL, 'shim': SHIMS}
    if LOCAL:
        avail.update(local=True, missing=LOCAL_LIBS.get('missing', ()), forced=LOCAL_LIBS.get('forced', ()), simuler=LOCAL_LIBS.get('simuler', False))
    files = p.get('files') or []
    main = p.get('main') or (files[0][0] if files else None)
    names = [f[0] for f in files]
    index = X.project_index(files) if files else None
    try:
        r = X.explain_code(p['code'], KB, LIBS, avail, index, main, names, 0)
        r['ok'] = True
    except SyntaxError as e:
        err = fr_error(e)
        err['line'] = e.lineno
        r = {'ok': False, 'error': err}
    if files:
        offs = X.file_offsets(files, main)
        others = []
        for name, text in files:
            if name == main or not name.endswith('.py'):
                continue
            try:
                e = X.explain_code(text, KB, LIBS, avail, index, name, names, offs[name])
                e.update(name=name, off=offs[name], ok=True)
            except SyntaxError as ex:
                err = fr_error(ex)
                err['line'] = ex.lineno
                e = {'name': name, 'off': offs[name], 'ok': False, 'error': err, 'stmts': []}
            others.append(e)
        r['files'] = others
        r['index'] = index
        r['main'] = main
    return r


# --------------------------------------------------------------------------
# Écriture en JSON
# --------------------------------------------------------------------------
def _default(o):
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        f = float(o)
        return None if math.isnan(f) else f
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def _clean(o):
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else o
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


# ==========================================================================
# 3. LA BASE D'EXPLICATIONS
#    Une phrase par fonction connue (Python, pandas, NumPy, Streamlit…).
# ==========================================================================
KB_DATA = {
    'import': {'t': "Charge une bibliothèque : une boîte à outils écrite par d'autres. `as` lui donne un surnom plus court."},
    'from … import': {'t': "Va chercher un outil précis dans une bibliothèque, pour l'utiliser sans préfixe."},
    'variable': {'t': 'Une étiquette collée sur une valeur. Le signe `=` ne veut pas dire « égal » mais « range à droite dans le nom de gauche ».'},
    'def': {'t': "Définit une fonction : une recette réutilisable, avec des paramètres. Rien ne s'exécute tant qu'on ne l'appelle pas."},
    'return': {'t': "Dans une fonction : renvoie le résultat à celui qui l'a appelée, et termine la fonction."},
    'if / elif / else': {'t': 'Exécute un bloc seulement si une condition est vraie. `elif` teste une autre condition, `else` couvre tous les autres cas.'},
    'for': {'t': "Répète un bloc pour chaque élément d'une liste (ou chaque ligne, chaque fichier…)."},
    'while': {'t': "Répète un bloc tant qu'une condition reste vraie."},
    'indentation': {'t': 'Les espaces en début de ligne délimitent les blocs : tout ce qui est décalé sous un `if`, `for` ou `def` lui appartient.'},
    'liste [ ]': {'t': 'Une suite ordonnée de valeurs. On compte à partir de 0 : `l[0]` est le premier élément, `l[-1]` le dernier.'},
    'dictionnaire { }': {'t': 'Des paires clé → valeur. On retrouve une valeur par sa clé.'},
    'tuple ( )': {'t': 'Comme une liste, mais figée : on ne peut plus la modifier.'},
    'f-string': {'t': 'Un texte dans lequel on insère des valeurs entre accolades. `:.2f` impose 2 décimales.'},
    'lambda': {'t': 'Une mini-fonction écrite sur une seule ligne, souvent passée à `apply` ou `sort`.'},
    'compréhension de liste': {'t': "Construit une liste en une ligne, à partir d'une autre."},
    'try / except': {'t': 'Essaie un bloc ; si une erreur survient, exécute le bloc `except` au lieu de planter.'},
    'with': {'t': "Ouvre une ressource (fichier, connexion) le temps d'un bloc, puis la referme automatiquement."},
    'class': {'t': "Définit un type d'objet qui regroupe des données et les fonctions qui vont avec."},
    'self': {'t': "Dans une classe : désigne l'objet lui-même. `self.modele` est « le modèle de cet objet »."},
    'None': {'t': 'La valeur « rien ». Une fonction sans `return` renvoie `None`.'},
    'True / False': {'t': "Vrai et faux. Le résultat d'une comparaison."},
    '== != < > <= >=': {'t': 'Comparaisons. Attention : `==` compare, `=` range une valeur.'},
    'and / or / not': {'t': 'Combine des conditions sur des valeurs simples. Pour des colonnes pandas, on écrit `&`, `|` et `~`.'},
    '+=': {'t': 'Raccourci : `x += 1` veut dire `x = x + 1`. Existe aussi en `-=`, `*=`, `/=`.'},
    '#': {'t': "Commentaire : tout ce qui suit sur la ligne est ignoré par Python. C'est écrit pour le lecteur."},
    'print': {'t': "Affiche une valeur à l'écran (dans la console). Sert surtout à vérifier ce qu'on a."},
    'len': {'t': "Donne le nombre d'éléments. Sur un tableau pandas : le nombre de lignes."},
    'range': {'t': "Fabrique une suite d'entiers. `range(5)` donne 0, 1, 2, 3, 4 : la fin est exclue."},
    'round': {'t': 'Arrondit un nombre.'},
    'sum': {'t': "Additionne les éléments d'une liste."},
    'min': {'t': 'Renvoie le plus petit élément.'},
    'max': {'t': 'Renvoie le plus grand élément.'},
    'abs': {'t': 'Valeur absolue : enlève le signe.'},
    'sorted': {'t': "Renvoie une copie triée d'une liste."},
    'enumerate': {'t': "Dans une boucle : donne à la fois le numéro du tour et l'élément."},
    'zip': {'t': 'Avance en parallèle dans plusieurs listes.'},
    'open': {'t': 'Ouvre un fichier pour le lire ou y écrire.'},
    'int': {'t': 'Convertit en nombre entier.'},
    'float': {'t': 'Convertit en nombre décimal.'},
    'str': {'t': 'Convertit en texte.'},
    'isinstance': {'t': "Teste le type d'une valeur."},
    'input': {'t': 'Attend une saisie au clavier et la renvoie sous forme de texte.'},
    '.append': {'t': 'Sur une liste : ajoute un élément à la fin.'},
    '.items': {'t': 'Sur un dictionnaire : parcourt les paires (clé, valeur).'},
    '.get': {'t': 'Sur un dictionnaire : lit une valeur sans planter si la clé manque.'},
    '.format': {'t': 'Insère des valeurs dans un texte, aux emplacements `{}`.'},
    '.split': {'t': 'Découpe un texte en morceaux.'},
    '.strip': {'t': "Enlève les espaces au début et à la fin d'un texte."},
    '.replace': {'t': 'Remplace un morceau de texte par un autre. Sur une colonne pandas : remplace des valeurs.'},
    '.upper': {'t': 'Met un texte en majuscules.'},
    '.lower': {'t': 'Met un texte en minuscules.'},
    '.startswith': {'t': 'Teste si un texte commence par un certain morceau.'},
    '.join': {'t': "Sur un texte : colle les éléments d'une liste avec ce texte comme séparateur. Sur un tableau pandas : ajoute les colonnes d'un autre tableau en se basant sur l'index."},
    'datetime': {'t': 'Le module des dates et heures. `timedelta` représente une durée.'},
    'if __name__ == "__main__"': {'t': 'Point de départ du programme : ce bloc ne tourne que si on lance le fichier directement.'},
    'DataFrame': {'t': "Le tableau de pandas : des lignes, des colonnes nommées et un index (l'étiquette de chaque ligne). On l'appelle presque toujours `df`."},
    'Series': {'t': "Une seule colonne d'un tableau, avec son index."},
    'index': {'t': "L'étiquette de chaque ligne (0, 1, 2… par défaut). Après un `groupby`, ce sont les noms des groupes."},
    'pd.read_csv': {'t': 'Lit un fichier CSV et en fait un tableau.'},
    'pd.read_excel': {'t': "Lit un onglet d'un classeur Excel et en fait un tableau."},
    'pd.read_sql': {'t': 'Envoie une requête SQL à une base de données et récupère le résultat sous forme de tableau.'},
    'pd.read_sql_query': {'t': 'Comme `pd.read_sql` : exécute une requête SQL et renvoie un tableau.'},
    'pd.read_parquet': {'t': 'Lit un fichier Parquet, un format compact courant pour les gros volumes.'},
    'pd.DataFrame': {'t': "Construit un tableau à partir d'un dictionnaire, d'une liste ou d'un tableau NumPy."},
    'pd.concat': {'t': 'Empile plusieurs tableaux les uns sous les autres (ou côte à côte avec `axis=1`).'},
    'pd.merge': {'t': 'Associe deux tableaux ligne à ligne sur une colonne commune.'},
    'pd.to_datetime': {'t': 'Convertit du texte en vraies dates, pour pouvoir calculer dessus.'},
    'pd.to_numeric': {'t': "Convertit du texte en nombres. `errors='coerce'` met du vide là où c'est impossible."},
    'pd.date_range': {'t': 'Fabrique une suite de dates régulières.'},
    'pd.bdate_range': {'t': 'Fabrique la suite des jours ouvrés entre deux dates.'},
    'pd.cut': {'t': 'Range chaque valeur dans une tranche dont on donne les bornes.'},
    'pd.Timestamp': {'t': "Une date précise. `pd.Timestamp('today')` donne maintenant."},
    'pd.pivot_table': {'t': 'Construit un tableau croisé.'},
    'pd.isna': {'t': 'Teste si une valeur est vide (NaN).'},
    'df["col"]': {'t': 'Sélectionne une colonne. Avec une liste de noms, sélectionne plusieurs colonnes.'},
    'df[condition]': {'t': 'Filtre : ne garde que les lignes où la condition est vraie. Plusieurs conditions se combinent avec `&` (et), `|` (ou), chacune entre parenthèses.'},
    'df["nouvelle"] = …': {'t': "Crée une colonne (ou la remplace). Le calcul se fait sur toutes les lignes d'un coup."},
    '.loc': {'t': 'Sélectionne par étiquette : `df.loc[lignes, colonnes]`. Sert aussi à modifier une partie du tableau.'},
    '.iloc': {'t': 'Sélectionne par position : `df.iloc[0]` est la première ligne, `df.iloc[-1]` la dernière.'},
    '.head': {'t': 'Garde les premières lignes (5 par défaut). Idéal pour jeter un œil.'},
    '.tail': {'t': 'Garde les dernières lignes.'},
    '.shape': {'t': 'Les dimensions du tableau : (nombre de lignes, nombre de colonnes).'},
    '.columns': {'t': 'La liste des noms de colonnes.'},
    '.dtypes': {'t': 'Le type de chaque colonne : `float64` décimal, `int64` entier, `object` texte, `datetime64` date.'},
    '.info': {'t': 'Affiche un résumé : colonnes, types, valeurs non vides.'},
    '.describe': {'t': 'Statistiques de base de chaque colonne de nombres : moyenne, écart-type, min, quartiles, max.'},
    '.sort_values': {'t': 'Trie les lignes selon une ou plusieurs colonnes.'},
    '.sort_index': {'t': 'Trie les lignes selon leur index.'},
    '.groupby': {'t': 'Regroupe les lignes qui partagent la même valeur ; on enchaîne ensuite avec un calcul par groupe (`sum`, `mean`, `agg`…).'},
    '.agg': {'t': 'Après un `groupby` : précise quels calculs faire, colonne par colonne.'},
    '.transform': {'t': 'Calcule par groupe mais recopie le résultat sur chaque ligne : le tableau garde sa taille.'},
    '.merge': {'t': "Colle en face de chaque ligne les colonnes d'un autre tableau, en associant les lignes par une colonne commune. `how` décide quoi faire des lignes sans correspondance."},
    '.drop': {'t': 'Supprime des colonnes (`columns=`) ou des lignes.'},
    '.rename': {'t': 'Renomme des colonnes.'},
    '.dropna': {'t': 'Supprime les lignes qui contiennent des cases vides.'},
    '.fillna': {'t': 'Remplace les cases vides par une valeur.'},
    '.isna': {'t': 'Repère les cases vides : vrai ou faux pour chaque case.'},
    '.notna': {'t': 'Repère les cases remplies.'},
    '.ffill': {'t': 'Remplit chaque case vide avec la dernière valeur connue au-dessus. Courant sur des historiques de prix.'},
    '.drop_duplicates': {'t': 'Supprime les lignes en double.'},
    '.duplicated': {'t': 'Repère les lignes en double.'},
    '.reset_index': {'t': "Renumérote les lignes 0, 1, 2… et transforme l'ancien index en colonne. Presque toujours utilisé après un `groupby`."},
    '.set_index': {'t': 'Utilise une colonne comme étiquette des lignes.'},
    '.astype': {'t': "Change le type d'une colonne."},
    '.apply': {'t': 'Applique une fonction à chaque valeur, chaque ligne (`axis=1`) ou chaque groupe. Pratique mais lent : à éviter si un calcul direct sur les colonnes suffit.'},
    '.map': {'t': "Transforme chaque valeur d'une colonne, avec une fonction ou une table de correspondance."},
    '.isin': {'t': "Teste si chaque valeur fait partie d'une liste."},
    '.between': {'t': 'Teste si chaque valeur est comprise entre deux bornes.'},
    '.query': {'t': 'Filtre avec une condition écrite sous forme de texte.'},
    '.value_counts': {'t': 'Compte combien de fois chaque valeur apparaît.'},
    '.unique': {'t': 'Liste les valeurs distinctes.'},
    '.nunique': {'t': 'Compte les valeurs distinctes.'},
    '.sum': {'t': 'Additionne les valeurs (par colonne, ou par groupe après un `groupby`).'},
    '.mean': {'t': 'Calcule la moyenne.'},
    '.median': {'t': 'Calcule la médiane.'},
    '.min': {'t': 'Donne le minimum.'},
    '.max': {'t': 'Donne le maximum.'},
    '.std': {'t': "Calcule l'écart-type : la dispersion autour de la moyenne."},
    '.count': {'t': 'Compte les valeurs non vides.'},
    '.cumsum': {'t': 'Cumul ligne après ligne.'},
    '.pct_change': {'t': 'Variation par rapport à la ligne précédente, en proportion (0.01 = +1 %).'},
    '.diff': {'t': 'Différence avec la ligne précédente.'},
    '.shift': {'t': "Décale les valeurs d'une ou plusieurs lignes : sert à comparer avec la veille."},
    '.rolling': {'t': 'Fenêtre glissante : le calcul qui suit porte sur les N dernières lignes.'},
    '.rank': {'t': 'Donne le rang de chaque valeur.'},
    '.quantile': {'t': 'Calcule un quantile (0.5 = médiane, 0.95 = 95ᵉ centile).'},
    '.corr': {'t': 'Calcule la corrélation entre colonnes.'},
    '.nlargest': {'t': 'Garde les N lignes où une colonne est la plus grande.'},
    '.nsmallest': {'t': 'Garde les N lignes où une colonne est la plus petite.'},
    '.idxmax': {'t': "Donne l'étiquette de la ligne où la valeur est maximale."},
    '.clip': {'t': 'Borne les valeurs entre un minimum et un maximum.'},
    '.round': {'t': 'Arrondit les valeurs.'},
    '.abs': {'t': 'Valeur absolue.'},
    '.where': {'t': 'Garde les valeurs là où une condition est vraie, met autre chose ailleurs.'},
    '.assign': {'t': "Ajoute des colonnes à l'intérieur d'une chaîne d'opérations."},
    '.pivot_table': {'t': 'Tableau croisé : une ligne par valeur de `index`, une colonne par valeur de `columns`, un calcul dans les cases.'},
    '.pivot': {'t': 'Réorganise un tableau long en tableau large, sans calcul.'},
    '.melt': {'t': "L'inverse de `pivot` : passe du format large au format long."},
    '.resample': {'t': "Regroupe par période (jour, semaine, mois) quand l'index est une date."},
    '.copy': {'t': "Fait une copie indépendante du tableau. Sans elle, modifier la « copie » peut modifier l'original."},
    '.to_csv': {'t': 'Enregistre le tableau dans un fichier CSV.'},
    '.to_excel': {'t': 'Enregistre le tableau dans un fichier Excel.'},
    '.to_sql': {'t': "Écrit le tableau dans une table d'une base de données."},
    '.to_numpy': {'t': 'Récupère les valeurs brutes sous forme de tableau NumPy.'},
    '.to_dict': {'t': 'Transforme le tableau en dictionnaire.'},
    '.tolist': {'t': 'Transforme une colonne en liste Python.'},
    '.iterrows': {'t': 'Parcourt le tableau ligne par ligne. Lent : à réserver aux cas où un calcul sur colonnes entières est impossible.'},
    '.str': {'t': 'Donne accès aux fonctions de texte sur toute une colonne.'},
    '.str.contains': {'t': 'Teste si chaque texte contient un certain morceau.'},
    '.str.replace': {'t': 'Remplace un morceau de texte dans toute la colonne.'},
    '.str.upper': {'t': 'Met toute la colonne en majuscules.'},
    '.dt': {'t': "Donne accès aux composantes d'une colonne de dates : `.dt.year`, `.dt.month`, `.dt.days`…"},
    '.dt.strftime': {'t': 'Écrit chaque date sous forme de texte, au format voulu.'},
    '.plot': {'t': 'Trace un graphique à partir du tableau.'},
    '.T': {'t': 'Retourne le tableau : les lignes deviennent des colonnes.'},
    '.values': {'t': 'Les valeurs brutes, sans index ni noms de colonnes.'},
    '.empty': {'t': "Vrai si le tableau n'a aucune ligne."},
    'NaN': {'t': '« Not a Number » : la façon dont pandas note une case vide.'},
    'inplace=True': {'t': "Demande à modifier le tableau lui-même au lieu d'en renvoyer un nouveau. Sans lui, il faut écrire `df = df.quelquechose()`."},
    'axis': {'t': '`axis=0` : le long des lignes (un résultat par colonne). `axis=1` : le long des colonnes (un résultat par ligne).'},
    'ndarray': {'t': "Le tableau de NumPy : des nombres rangés en grille, sans noms de colonnes. Les calculs portent sur toutes les valeurs d'un coup, sans boucle (« vectorisé »)."},
    'np.array': {'t': 'Transforme une liste en tableau NumPy.'},
    'np.where': {'t': "Choisit entre deux valeurs selon une condition, pour toute une colonne d'un coup."},
    'np.select': {'t': "Comme `np.where`, mais avec plusieurs conditions testées dans l'ordre."},
    'np.mean': {'t': 'Calcule la moyenne.'},
    'np.average': {'t': 'Moyenne, avec des poids si on donne `weights`. Typique : un tarif moyen pondéré par les quantités.'},
    'np.sum': {'t': 'Additionne les valeurs.'},
    'np.std': {'t': "Calcule l'écart-type."},
    'np.min': {'t': 'Donne le minimum.'},
    'np.max': {'t': 'Donne le maximum.'},
    'np.median': {'t': 'Calcule la médiane.'},
    'np.percentile': {'t': 'Calcule un centile.'},
    'np.cumsum': {'t': 'Cumul valeur après valeur.'},
    'np.diff': {'t': 'Écarts entre valeurs successives.'},
    'np.log': {'t': 'Logarithme, valeur par valeur.'},
    'np.exp': {'t': "Exponentielle, valeur par valeur. Sert à l'actualisation continue."},
    'np.sqrt': {'t': 'Racine carrée. Sert à annualiser une volatilité : `vol * np.sqrt(252)`.'},
    'np.abs': {'t': 'Valeur absolue.'},
    'np.round': {'t': 'Arrondit.'},
    'np.maximum': {'t': 'Compare deux séries case par case et garde la plus grande valeur.'},
    'np.minimum': {'t': 'Compare deux séries case par case et garde la plus petite valeur.'},
    'np.clip': {'t': 'Borne les valeurs entre un minimum et un maximum.'},
    'np.arange': {'t': 'Suite de nombres régulière : début, fin exclue, pas.'},
    'np.linspace': {'t': 'N nombres régulièrement espacés entre deux bornes.'},
    'np.zeros': {'t': 'Tableau rempli de zéros.'},
    'np.ones': {'t': 'Tableau rempli de uns.'},
    'np.nan': {'t': 'La valeur « vide » de NumPy et pandas.'},
    'np.isnan': {'t': 'Teste si une valeur est vide.'},
    'np.interp': {'t': 'Interpolation linéaire : estime une valeur entre deux points connus, par exemple une température entre deux relevés.'},
    'np.dot': {'t': 'Produit matriciel, ou somme des produits de deux séries.'},
    'np.corrcoef': {'t': 'Calcule la corrélation entre séries.'},
    'np.polyfit': {'t': 'Ajuste une droite ou un polynôme sur des points.'},
    'np.concatenate': {'t': 'Met des tableaux bout à bout.'},
    'np.unique': {'t': 'Liste les valeurs distinctes.'},
    'np.sort': {'t': 'Trie les valeurs.'},
    'np.argmax': {'t': 'Donne la position de la plus grande valeur.'},
    'np.random.seed': {'t': 'Fixe le hasard, pour retrouver les mêmes tirages à chaque exécution.'},
    'np.random.normal': {'t': 'Tire des nombres au hasard selon une loi normale. Sert aux simulations.'},
    'np.busday_count': {'t': 'Compte les jours ouvrés entre deux dates.'},
    '.reshape': {'t': "Réorganise les mêmes valeurs dans une grille d'une autre forme."},
    '.shape (NumPy)': {'t': 'Les dimensions du tableau : `(250,)` pour une série de 250 valeurs, `(250, 6)` pour 250 lignes et 6 colonnes.'},
    'vectorisation': {'t': "Écrire le calcul sur la colonne entière plutôt que dans une boucle `for`. C'est plus court et souvent 100 fois plus rapide."},
    'broadcasting': {'t': 'Quand on combine un tableau et un nombre seul, NumPy applique le nombre à chaque case.'},
    'SELECT': {'t': 'Choisit les colonnes à afficher. `*` veut dire toutes.'},
    'FROM': {'t': 'Indique dans quelle table on lit.'},
    'WHERE': {'t': 'Filtre les lignes avant tout calcul.'},
    'AND / OR / NOT': {'t': 'Combine plusieurs conditions.'},
    'ORDER BY': {'t': 'Trie le résultat. `DESC` : du plus grand au plus petit.'},
    'LIMIT': {'t': 'Ne garde que les N premières lignes. (`TOP N` sur SQL Server, `FETCH FIRST` sur Oracle.)'},
    'DISTINCT': {'t': 'Supprime les doublons du résultat.'},
    'AS': {'t': 'Donne un nom à une colonne calculée, ou un surnom court à une table.'},
    'GROUP BY': {'t': "Regroupe les lignes : une ligne de résultat par groupe. S'utilise avec SUM, AVG, COUNT…"},
    'HAVING': {'t': 'Filtre les groupes, après le GROUP BY (alors que WHERE filtre les lignes avant).'},
    'SUM': {'t': "Additionne une colonne, par groupe s'il y a un GROUP BY."},
    'AVG': {'t': 'Calcule la moyenne.'},
    'COUNT': {'t': 'Compte les lignes. `COUNT(*)` : toutes ; `COUNT(DISTINCT x)` : les valeurs distinctes.'},
    'MIN / MAX': {'t': 'Plus petite et plus grande valeur.'},
    'JOIN': {'t': "Colle les colonnes d'une autre table, en associant les lignes par une condition `ON`. Seul, il ne garde que les lignes trouvées des deux côtés (INNER)."},
    'LEFT JOIN': {'t': 'Comme JOIN, mais garde toutes les lignes de la table de gauche ; sans correspondance, les colonnes ajoutées restent vides.'},
    'ON': {'t': "La condition qui dit comment associer les lignes des deux tables d'un JOIN."},
    'IN': {'t': "Teste si une valeur fait partie d'une liste."},
    'BETWEEN': {'t': 'Teste si une valeur est comprise entre deux bornes (incluses).'},
    'LIKE': {'t': "Compare à un modèle de texte : `%` remplace n'importe quelle suite de caractères."},
    'IS NULL': {'t': "Teste si une case est vide. (On n'écrit jamais `= NULL`.)"},
    'CASE WHEN': {'t': 'Renvoie une valeur selon des conditions.'},
    'COALESCE': {'t': 'Renvoie la première valeur non vide. (`ISNULL` sur SQL Server, `NVL` sur Oracle.)'},
    'ROUND': {'t': 'Arrondit.'},
    'WITH … AS': {'t': 'Prépare un tableau intermédiaire nommé (une « CTE »), réutilisable dans la suite de la requête.'},
    'sous-requête': {'t': "Une requête entre parenthèses, utilisée à l'intérieur d'une autre."},
    'UNION ALL': {'t': 'Empile les résultats de deux requêtes.'},
    'OVER (PARTITION BY …)': {'t': 'Fonction de fenêtre : calcule par groupe tout en gardant chaque ligne (rang, cumul, moyenne mobile).'},
    'INSERT INTO': {'t': 'Ajoute des lignes dans une table.'},
    'UPDATE … SET': {'t': 'Modifie des lignes existantes. Sans WHERE, toutes les lignes sont modifiées.'},
    'DELETE FROM': {'t': 'Supprime des lignes. Sans WHERE, toute la table est vidée.'},
    'ordre de calcul': {'t': "Une requête ne se lit pas dans l'ordre où elle s'exécute : FROM et JOIN d'abord, puis WHERE, GROUP BY, HAVING, SELECT, ORDER BY, LIMIT."},
    'SQL ↔ pandas': {'t': "WHERE = `df[condition]` · GROUP BY = `.groupby()` · JOIN = `.merge()` · ORDER BY = `.sort_values()` · LIMIT = `.head()` · SELECT a, b = `df[['a', 'b']]`."},
    'Streamlit': {'t': 'Transforme un script Python en page web (un dashboard). À chaque clic sur un bouton ou un filtre, tout le script est relancé du début à la fin avec les nouvelles valeurs.'},
    'st.title': {'t': 'Affiche le grand titre de la page.'},
    'st.header': {'t': 'Affiche un titre de section.'},
    'st.subheader': {'t': 'Affiche un sous-titre.'},
    'st.write': {'t': "Affiche à peu près n'importe quoi : texte, nombre, tableau, graphique. Streamlit choisit la présentation."},
    'st.markdown': {'t': 'Affiche du texte mis en forme (gras, titres, listes).'},
    'st.caption': {'t': 'Affiche une petite légende en gris.'},
    'st.metric': {'t': 'Affiche un gros chiffre clé, avec une variation optionnelle.'},
    'st.dataframe': {'t': 'Affiche un tableau interactif : triable, avec ascenseur.'},
    'st.table': {'t': 'Affiche un tableau fixe, en entier.'},
    'st.data_editor': {'t': "Affiche un tableau que l'utilisateur peut modifier, et renvoie la version modifiée."},
    'st.line_chart': {'t': 'Trace un graphique en courbes.'},
    'st.bar_chart': {'t': 'Trace un graphique en barres.'},
    'st.plotly_chart': {'t': 'Affiche un graphique construit avec Plotly.'},
    'st.pyplot': {'t': 'Affiche un graphique construit avec Matplotlib.'},
    'st.selectbox': {'t': "Liste déroulante. Renvoie le choix de l'utilisateur."},
    'st.multiselect': {'t': 'Liste à choix multiples. Renvoie la liste des choix.'},
    'st.radio': {'t': 'Boutons radio : un seul choix possible.'},
    'st.slider': {'t': 'Curseur. Renvoie la valeur choisie.'},
    'st.number_input': {'t': "Case de saisie d'un nombre."},
    'st.text_input': {'t': "Case de saisie d'un texte."},
    'st.date_input': {'t': 'Sélecteur de date.'},
    'st.checkbox': {'t': 'Case à cocher. Renvoie vrai ou faux.'},
    'st.button': {'t': 'Bouton. Renvoie vrai uniquement au moment du clic.'},
    'st.download_button': {'t': 'Bouton qui télécharge un fichier.'},
    'st.file_uploader': {'t': "Zone où l'utilisateur dépose un fichier. Renvoie le fichier, ou rien tant qu'il n'y en a pas."},
    'st.sidebar': {'t': 'La barre latérale, à gauche de la page : on y met en général les filtres.'},
    'st.columns': {'t': 'Découpe la largeur en colonnes côte à côte.'},
    'st.tabs': {'t': 'Crée des onglets.'},
    'st.expander': {'t': "Volet que l'on déplie d'un clic."},
    'st.form': {'t': "Regroupe des saisies : le script n'est relancé qu'au clic sur le bouton du formulaire."},
    'st.cache_data': {'t': "À placer au-dessus d'une fonction : son résultat est gardé en mémoire, pour ne pas recharger les données à chaque clic."},
    'st.session_state': {'t': "Une mémoire qui survit aux relances du script : on y garde des valeurs d'un clic à l'autre."},
    'st.set_page_config': {'t': "Règle la page : titre de l'onglet, mise en page large. Doit être la première commande Streamlit."},
    'st.success': {'t': 'Affiche un message vert.'},
    'st.warning': {'t': 'Affiche un avertissement jaune.'},
    'st.error': {'t': "Affiche un message d'erreur rouge."},
    'st.info': {'t': "Affiche un message d'information bleu."},
    'st.spinner': {'t': "Affiche un message d'attente pendant un calcul long."},
    'st.stop': {'t': "Arrête le script à cet endroit : rien de ce qui suit ne s'affiche."},
    'plt.plot': {'t': 'Matplotlib : trace une courbe.'},
    'plt.bar': {'t': 'Matplotlib : trace des barres.'},
    'plt.scatter': {'t': 'Matplotlib : trace un nuage de points.'},
    'plt.hist': {'t': 'Matplotlib : trace la répartition des valeurs.'},
    'plt.subplots': {'t': 'Matplotlib : crée une figure et ses zones de dessin (`ax`).'},
    'plt.show': {'t': 'Matplotlib : affiche le graphique.'},
    'plt.savefig': {'t': 'Matplotlib : enregistre le graphique dans un fichier image.'},
    'px.line': {'t': 'Plotly Express : graphique en courbes interactif.'},
    'px.bar': {'t': 'Plotly Express : graphique en barres interactif.'},
    'px.scatter': {'t': 'Plotly Express : nuage de points interactif.'},
    'fig.show': {'t': 'Affiche le graphique.'},
    '.update_layout': {'t': 'Plotly : règle la mise en forme (titres, légende, marges).'},
    'sqlite3.connect': {'t': 'Ouvre une connexion à une base SQLite, contenue dans un simple fichier.'},
    'connexion (conn)': {'t': 'Le « fil » ouvert entre le script et une base de données. On la passe aux fonctions qui lisent ou écrivent.'},
    '.cursor': {'t': "Ouvre un curseur : l'outil qui envoie les requêtes à la base."},
    '.execute': {'t': 'Envoie une requête SQL à la base.'},
    '.fetchall': {'t': "Récupère toutes les lignes du résultat d'une requête, sous forme de liste."},
    '.commit': {'t': 'Valide définitivement les modifications faites dans la base.'},
    '.close': {'t': 'Ferme proprement une connexion, un fichier ou une figure.'},
    'paramètres de requête': {'t': "Les `?` ou `:nom` dans une requête sont des emplacements remplis au moment de l'exécution : plus sûr que de coller du texte."},
    'RECHERCHEV': {'t': "En pandas : `df.merge(autre, on='clé', how='left')`. En SQL : `LEFT JOIN`."},
    'Tableau croisé dynamique': {'t': 'En pandas : `df.pivot_table(...)` ou `df.groupby(...).agg(...)`. En SQL : `GROUP BY`.'},
    'SI': {'t': 'En pandas / NumPy : `np.where(condition, si_vrai, si_faux)`. En SQL : `CASE WHEN`.'},
    'SOMME.SI': {'t': 'En pandas : filtrer puis sommer, ou `groupby`.'},
    'SOMMEPROD': {'t': 'En pandas : multiplier deux colonnes puis sommer. Moyenne pondérée : `np.average(x, weights=w)`.'},
    'Filtre automatique': {'t': 'En pandas : `df[condition]`. En SQL : `WHERE`.'},
    'Trier': {'t': "En pandas : `df.sort_values('col')`. En SQL : `ORDER BY`."},
    'Formule recopiée vers le bas': {'t': 'En pandas, on écrit la formule une seule fois, sur la colonne entière.'},
    'Macro VBA : boucle sur les lignes': {'t': 'En VBA on écrit souvent `For i = 2 To derniereLigne`. En pandas, la boucle disparaît : le calcul porte sur la colonne entière.'},
    'Macro VBA : Range / Cells': {'t': '`Range("A1")` ou `Cells(1, 1)` désigne une cellule. En pandas : `df.loc[ligne, \'colonne\']`.'},
    'Macro VBA : Dim, Sub, Function': {'t': "`Dim x As Double` déclare une variable (inutile en Python). `Sub` est une procédure, `Function` une fonction : l'équivalent de `def`."},
    'Macro VBA : If … Then … End If': {'t': "Même logique que `if` en Python, où ce sont les deux-points et l'indentation qui délimitent le bloc."},
}
LIBS_DATA = {
    'pandas': "C'est l'outil principal pour manipuler des tableaux de données (lire, filtrer, calculer, regrouper) — l'Excel de Python.",
    'numpy': 'Elle fait des calculs rapides sur des séries entières de nombres, sans boucle.',
    'streamlit': 'Elle transforme un script Python en page web interactive (un dashboard).',
    'matplotlib': "C'est la bibliothèque classique pour tracer des graphiques.",
    'matplotlib.pyplot': "C'est la partie de Matplotlib qui trace les graphiques.",
    'plotly': 'Elle trace des graphiques interactifs (zoom, survol).',
    'plotly.express': "C'est la version simple de Plotly : un graphique interactif en une ligne.",
    'plotly.graph_objects': "C'est la version détaillée de Plotly, pour construire un graphique pièce par pièce.",
    'seaborn': 'Elle trace des graphiques statistiques, au-dessus de Matplotlib.',
    'altair': 'Elle trace des graphiques interactifs.',
    'bokeh': 'Elle trace des graphiques interactifs pour le web.',
    'dash': 'Elle construit des applications web de visualisation, comme Streamlit.',
    'scipy': 'Elle fournit les outils scientifiques : optimisation, interpolation, statistiques.',
    'statsmodels': 'Elle sert aux régressions et aux modèles statistiques.',
    'sklearn': "C'est la bibliothèque d'apprentissage automatique (régression, classification).",
    'sqlite3': 'Elle lit et écrit des bases SQLite, des bases de données contenues dans un simple fichier.',
    'sqlalchemy': "Elle sert d'intermédiaire entre Python et une base de données (Oracle, SQL Server, PostgreSQL…).",
    'pyodbc': 'Elle connecte Python à une base de données, souvent SQL Server, via le pilote ODBC de Windows.',
    'pymssql': 'Elle connecte Python à une base SQL Server.',
    'cx_Oracle': 'Elle connecte Python à une base Oracle.',
    'oracledb': 'Elle connecte Python à une base Oracle.',
    'psycopg2': 'Elle connecte Python à une base PostgreSQL.',
    'snowflake': "Elle connecte Python à l'entrepôt de données Snowflake.",
    'duckdb': "C'est une base de données analytique qui tourne directement dans Python.",
    'pykx': 'Elle connecte Python à kdb+, une base très utilisée en salle de marché pour les données tick.',
    'qpython': 'Elle connecte Python à kdb+, une base très utilisée en salle de marché.',
    'redis': 'Elle connecte Python à Redis, un stockage de données en mémoire très rapide.',
    'requests': 'Elle interroge des adresses web et des API.',
    'json': 'Elle lit et écrit le format JSON (dictionnaires et listes sous forme de texte).',
    'os': "Elle donne accès au système : dossiers, fichiers, variables d'environnement.",
    'sys': 'Elle donne accès aux réglages de Python lui-même (arguments, chemins).',
    'pathlib': 'Elle manipule les chemins de fichiers proprement.',
    'glob': 'Elle liste des fichiers selon un modèle de nom.',
    'shutil': 'Elle copie, déplace et supprime des fichiers.',
    'datetime': 'Elle gère les dates, les heures et les durées.',
    'time': 'Elle sert à mesurer le temps et à faire des pauses.',
    'calendar': 'Elle fournit des outils de calendrier.',
    'dateutil': 'Elle complète `datetime` : lecture de dates en texte, décalages en mois.',
    'pytz': 'Elle gère les fuseaux horaires.',
    'zoneinfo': 'Elle gère les fuseaux horaires.',
    'holidays': 'Elle connaît les jours fériés par pays.',
    'pandas_market_calendars': "Elle connaît les calendriers d'ouverture des marchés.",
    'exchange_calendars': "Elle connaît les calendriers d'ouverture des marchés.",
    'math': 'Elle fournit les fonctions mathématiques de base (racine, logarithme, exponentielle).',
    'statistics': 'Elle fournit des statistiques simples (moyenne, médiane).',
    'random': 'Elle tire des nombres au hasard.',
    'decimal': "Elle fait des calculs décimaux exacts, sans erreur d'arrondi.",
    're': 'Elle recherche des motifs dans du texte (expressions régulières).',
    'logging': 'Elle écrit des messages de suivi dans un journal, pour savoir ce que le programme a fait.',
    'warnings': 'Elle gère les avertissements affichés par Python.',
    'typing': "Elle sert à annoter le type attendu des valeurs. C'est une aide à la lecture, sans effet sur l'exécution.",
    'dataclasses': "Elle simplifie l'écriture de classes qui ne font que porter des données.",
    'functools': 'Elle fournit des outils pour les fonctions (mise en cache, par exemple).',
    'itertools': 'Elle fournit des outils pour parcourir et combiner des listes.',
    'collections': 'Elle fournit des listes et dictionnaires spécialisés (compteurs, valeurs par défaut).',
    'argparse': 'Elle lit les options passées au script sur la ligne de commande.',
    'subprocess': "Elle lance d'autres programmes depuis Python.",
    'io': "Elle traite du texte ou des octets en mémoire comme s'il s'agissait d'un fichier.",
    'csv': 'Elle lit et écrit des fichiers CSV ligne par ligne (pandas le fait plus simplement).',
    'pickle': 'Elle enregistre un objet Python tel quel dans un fichier.',
    'zipfile': 'Elle lit et crée des archives ZIP.',
    'smtplib': 'Elle envoie des e-mails.',
    'email': 'Elle construit des e-mails (texte, pièces jointes).',
    'yaml': 'Elle lit des fichiers de configuration YAML.',
    'dotenv': 'Elle lit les réglages et mots de passe rangés dans un fichier `.env`.',
    'configparser': 'Elle lit des fichiers de configuration `.ini`.',
    'tqdm': 'Elle affiche une barre de progression.',
    'schedule': 'Elle lance des tâches à heures fixes.',
    'threading': 'Elle exécute plusieurs tâches en parallèle.',
    'concurrent': 'Elle exécute plusieurs tâches en parallèle.',
    'multiprocessing': 'Elle répartit des calculs sur plusieurs processeurs.',
    'asyncio': 'Elle gère des tâches qui attendent (réseau, flux temps réel) sans bloquer le programme.',
    'pydantic': 'Elle vérifie que des données ont bien la forme attendue.',
    'numba': 'Elle accélère des calculs Python en les compilant.',
    'polars': "C'est une alternative rapide à pandas pour les tableaux de données.",
    'pyarrow': 'Elle lit et écrit les formats Parquet et Arrow, pour les gros volumes.',
    'openpyxl': 'Elle lit et écrit des classeurs Excel `.xlsx`.',
    'xlrd': 'Elle lit les anciens classeurs Excel `.xls`.',
    'xlsxwriter': 'Elle écrit des classeurs Excel avec mise en forme et graphiques.',
    'xlwings': 'Elle pilote Excel depuis Python : lire et écrire dans un classeur ouvert, remplacer des macros VBA.',
    'win32com': 'Elle pilote des applications Windows (Excel, Outlook) depuis Python.',
    'blpapi': "C'est l'accès officiel aux données Bloomberg depuis Python.",
    'xbbg': 'Elle interroge Bloomberg simplement : `bdp` (valeur actuelle), `bdh` (historique), `bds` (listes).',
    'pdblp': 'Elle interroge Bloomberg et renvoie des tableaux pandas.',
    'tia': "Elle fournit des outils d'accès à Bloomberg et d'analyse.",
    'eikon': 'Elle interroge les données Refinitiv Eikon.',
    'refinitiv': 'Elle interroge les données Refinitiv (LSEG).',
    'lseg': 'Elle interroge les données LSEG (ex-Refinitiv).',
    'QuantLib': "C'est une bibliothèque de finance quantitative : calendriers, courbes, calculs de prix.",
    'rateslib': "Elle sert à des calculs de finance : courbes et prix d'instruments.",
    'financepy': 'Elle sert au pricing de produits financiers.',
    'numpy_financial': 'Elle fournit les fonctions financières classiques (VAN, TRI, mensualités).',
    'yfinance': 'Elle télécharge des cours depuis Yahoo Finance.',
    'boto3': 'Elle connecte Python au cloud Amazon (AWS).',
    'paramiko': 'Elle se connecte à des serveurs distants (SSH, SFTP).',
    'kafka': 'Elle lit et écrit des flux de messages Kafka.',
    'IPython': "C'est le moteur des notebooks Jupyter ; `display` y affiche joliment un objet.",
}


# ==========================================================================
# 4. LIGNE DE COMMANDE
#    Trouve les fichiers du projet, lance le script sous surveillance,
#    écrit la trace.
# ==========================================================================
import argparse
import linecache
import tokenize

FORMAT = 'decodeur-trace'
VERSION_TRACE = 1
MASK = '•••'
SKIP_DIRS = {'.git', '.hg', '.svn', '__pycache__', 'node_modules', '.venv', 'venv', 'env', 'site-packages', 'build', 'dist',
             '.tox', '.mypy_cache', '.pytest_cache', '.idea', '.vscode', '.ipynb_checkpoints'}
MARKERS = ('pyproject.toml', 'requirements.txt', 'setup.py', 'setup.cfg', 'poetry.lock', 'Pipfile', '.git')
MAX_FILES = 150


def dire(*a):
    """Écrit dans le terminal, sans jamais planter sur un caractère que la console ne sait pas afficher."""
    s = ' '.join(str(x) for x in a)
    try:
        print(s)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, 'encoding', None) or 'ascii'
        print(s.encode(enc, 'replace').decode(enc))


def lire_texte(path):
    """Le texte d'un fichier Python, avec l'encodage qu'il déclare (comme Python le lit)."""
    try:
        with tokenize.open(path) as f:
            return f.read()
    except (SyntaxError, UnicodeDecodeError, LookupError):
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read()


def nb(n):
    return f"{n:,}".replace(',', ' ')


# -- le projet sur le disque -------------------------------------------------
def trouver_racine(script):
    """Le dossier du projet : le premier dossier, en remontant depuis le script, qui contient un fichier de projet."""
    d = os.path.dirname(script)
    cur = d
    for _ in range(5):
        if any(os.path.exists(os.path.join(cur, m)) for m in MARKERS):
            return cur
        up = os.path.dirname(cur)
        if up == cur:
            break
        cur = up
    return d


def lister_py(racine, limite=4000):
    """Les fichiers Python du dossier du projet (sans les environnements virtuels ni les dossiers techniques)."""
    names = []
    for d, dirs, fs in os.walk(racine):
        if 'pyvenv.cfg' in fs and os.path.abspath(d) != os.path.abspath(racine):
            dirs[:] = []
            continue
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS and not x.endswith('.egg-info'))
        for f in sorted(fs):
            if f.endswith('.py'):
                names.append(os.path.relpath(os.path.join(d, f), racine).replace(os.sep, '/'))
        if len(names) >= limite:
            break
    return names


def imports_de(text):
    """Les imports écrits dans un fichier : (module, nombre de points devant)."""
    out = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.extend((a.name, 0) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            out.append((node.module or '', node.level))
            for a in node.names:
                if a.name != '*':
                    out.append((((node.module + '.') if node.module else '') + a.name, node.level))
    return out


def fichiers_utiles(racine, names, main):
    """Le fichier de départ, puis tous les fichiers du projet qu'il atteint d'import en import."""
    vus, textes, file_ = [main], {}, [main]
    trop = False
    while file_:
        f = file_.pop(0)
        textes[f] = lire_texte(os.path.join(racine, f))
        for mod, lvl in imports_de(textes[f]):
            parts = mod.split('.') if mod else ['']
            for i in range(1, len(parts) + 1):
                r = resolve_module(names, f, '.'.join(parts[:i]), lvl)
                if r and not r.startswith('dir:') and r not in vus:
                    if len(vus) >= MAX_FILES:
                        trop = True
                        continue
                    vus.append(r)
                    file_.append(r)
    return [(f, textes[f]) for f in vus], trop


def lanceur_streamlit(text, dossier, racine):
    """Si le script ne fait que lancer Streamlit sur un autre fichier (streamlit run appli.py), renvoie ce fichier."""
    if 'streamlit' not in text:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    consts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    if not any(c == 'run' or 'streamlit run' in c for c in consts):
        return None
    for c in consts:
        for piece in c.split():
            if piece.endswith('.py'):
                for base in (dossier, racine, os.getcwd()):
                    p = os.path.normpath(os.path.join(base, piece))
                    if os.path.isfile(p):
                        return p
    return None


# -- les bibliothèques -------------------------------------------------------
def est_standard(top):
    std = getattr(sys, 'stdlib_module_names', None)
    if std is not None:
        return top in std
    if top in sys.builtin_module_names:
        return True
    try:
        spec = importlib.util.find_spec(top)
    except Exception:
        return False
    origin = getattr(spec, 'origin', None) or ''
    if origin in ('built-in', 'frozen'):
        return True
    import sysconfig
    base = sysconfig.get_paths().get('stdlib') or ''
    return bool(origin) and origin.startswith(base) and 'site-packages' not in origin and 'dist-packages' not in origin


def version_de(top):
    try:
        import importlib.metadata as md
        return md.version(PIP_NAMES.get(top, top))
    except Exception:
        v = getattr(sys.modules.get(top), '__version__', None)
        return str(v) if v else None


def etat_bibliotheques(files, names, doublures=()):
    """Pour chaque bibliothèque importée par le projet : standard, installée, absente, simulée."""
    vues = {}
    for fname, text in files:
        for mod, lvl in imports_de(text):
            if lvl or not mod:
                continue
            top = mod.split('.')[0]
            if top in vues or resolve_module(names, fname, top, 0):
                continue
            vues[top] = fname
    out = []
    for top in sorted(vues):
        d = {'nom': top, 'fichier': vues[top], 'pip': PIP_NAMES.get(top, top)}
        if LIBS.get(top):
            d['role'] = LIBS[top]
        if top in ('streamlit', 'plotly'):
            d['etat'] = 'simulee'
        elif top in doublures:
            d['etat'] = 'doublure'
        elif est_standard(top):
            d['etat'] = 'standard'
        else:
            try:
                ok = importlib.util.find_spec(top) is not None
            except Exception:
                ok = False
            d['etat'] = 'installee' if ok else 'absente'
            if ok:
                v = version_de(top)
                if v:
                    d['version'] = v
        out.append(d)
    return out


# -- masquer les valeurs (--sans-valeurs) -------------------------------------
# Principe : tout ce qui n'est pas reconnu comme un élément de structure est remplacé par des points.
# Restent lisibles : le code, les noms de variables, de colonnes et d'attributs, les types, les formes
# (nombre de lignes et de colonnes), les numéros de ligne. Tout le reste est masqué.
TYPES_VALEUR = ('df', 'se', 'nd', 'co', 'ob', 'sc', 'fk')


def _masquer_valeur(v):
    if not isinstance(v, dict) or v.get('masque'):
        return v
    t = v.get('t')
    garde = {k: v[k] for k in ('t', 'label', 'rows', 'cols', 'columns', 'shape', 'd', 'k', 'size', 'len', 'kind', 'plain', 'iname',
                               'name', 'cls', 'more') if k in v}
    if t == 'df':
        garde['data'] = [[None if c is None else MASK for c in row] for row in v.get('data') or []]
        garde['index'] = list(v.get('index') or []) if v.get('plain') else [MASK for _ in v.get('index') or []]
    elif t == 'se':
        garde['data'] = [None if c is None else MASK for c in v.get('data') or []]
        garde['index'] = list(v.get('index') or []) if v.get('plain') else [MASK for _ in v.get('index') or []]
    elif t == 'nd':
        garde['data'] = [[MASK for _ in row] for row in v.get('data') or []]
    elif t == 'co':
        garde['repr'] = MASK
        if 'items' in v:
            garde['items'] = [MASK for _ in v['items']]
        if 'pairs' in v:
            garde['pairs'] = [[MASK, MASK] for _ in v['pairs']]
    elif t == 'ob':
        garde['repr'] = MASK
        garde['attrs'] = [{'n': a.get('n'), 'v': MASK, 'l': a.get('l')} for a in v.get('attrs') or []]
    else:
        garde['t'] = t if t in ('sc', 'fk') else 'sc'
        garde['repr'] = 'None' if v.get('repr') == 'None' else MASK
    garde['masque'] = True
    v.clear()               # sur place : le même aperçu sert d'« après » à une étape et d'« avant » à la suivante
    v.update(garde)
    return v


def _masquer_apercu(d):
    """Un aperçu de tableau sans étiquette de type (table d'une page Streamlit, lignes touchées)."""
    return {'rows': d.get('rows'), 'cols': d.get('cols'), 'columns': d.get('columns'),
            'data': [[None if c is None else MASK for c in row] for row in d.get('data') or []],
            'index': [MASK for _ in d.get('index') or []], 'plain': d.get('plain'), 'iname': d.get('iname'), 'masque': True}


def _masquer_page(node):
    """La page Streamlit : on garde la nature des éléments et le libellé des widgets, pas ce qu'ils affichent."""
    if isinstance(node, list):
        return [_masquer_page(x) for x in node]
    if not isinstance(node, dict):
        return MASK if isinstance(node, str) else (node if isinstance(node, bool) or node is None else None)
    t = node.get('t')
    if t in TYPES_VALEUR and 'ch' not in node:
        return _masquer_valeur(node)
    if t in ('chart', 'img') or 'spec' in node or 'src' in node:
        return {'t': 'ph', 'text': 'Graphique ou image (contenu masqué)', 'line': node.get('line')}
    if 'columns' in node and 'data' in node:
        return _masquer_apercu(node)
    out = {}
    for k, x in node.items():
        if k in ('t', 'kind', 'w', 'line', 'level'):
            out[k] = x
        elif k in ('key', 'label') and t == 'widget':
            out[k] = x
        elif k == 'ch':
            out[k] = [_masquer_page(c) for c in x or []]
        elif isinstance(x, (dict, list)):
            out[k] = _masquer_page(x)
        elif isinstance(x, str):
            out[k] = MASK
        else:
            out[k] = None
    return out


def _masquer_erreur(e):
    return {'type': e.get('type'), 'line': e.get('line'), 'file': e.get('file'), 'sid': e.get('sid'), 'l1': e.get('l1'),
            'msg': '(message masqué)', 'fr': f"Le script s'est arrêté ici sur une erreur de type {e.get('type')} (détail masqué).", 'hint': ''}


def masquer(run):
    """Remplace toutes les valeurs par des points, en gardant la structure."""
    steps = []
    for r in run.get('steps') or []:
        k = r.get('k')
        n = {x: r[x] for x in ('k', 'sid', 'line', 'depth', 'n', 'more', 'file', 'func', 'cls', 'on', 'raised') if x in r}
        if 'chg' in r:
            n['chg'] = []
            for c in r['chg']:
                m = {'name': c.get('name'), 'how': c.get('how')}
                if 'val' in c:
                    m['val'] = _masquer_valeur(c['val'])
                if 'before' in c:
                    m['before'] = _masquer_valeur(c['before'])
                if 'was' in c:
                    m['was'] = MASK
                if 'diff' in c:
                    m['diff'] = c['diff']
                t = c.get('touched')
                if t:
                    m['touched'] = {'n': t.get('n')}
                n['chg'].append(m)
        if r.get('out'):
            n['out'] = '(texte affiché : masqué)\n'
        if r.get('items'):
            n['items'] = []
            for it in r['items']:
                if it.get('kind') == 'value':
                    n['items'].append({'kind': 'value', 'val': _masquer_valeur(it.get('val'))})
                elif it.get('kind') == 'st':
                    n['items'].append({'kind': 'st', 'what': it.get('what'), 'label': MASK if it.get('label') else ''})
                else:
                    n['items'].append({'kind': 'st', 'what': 'graphique', 'label': '(contenu masqué)'})
        if r.get('links'):
            n['links'] = {}
            for i, v in r['links'].items():
                if isinstance(v, dict):
                    v.pop('ntrue', None)
                n['links'][i] = _masquer_valeur(v)
        if k == 'call':
            n['args'] = [{'name': a.get('name'), 'val': MASK} for a in r.get('args') or []]
        if k == 'ret':
            n['val'] = _masquer_valeur(r['val']) if isinstance(r.get('val'), dict) else None
        if r.get('error'):
            n['error'] = _masquer_erreur(r['error'])
        steps.append(n)
    run['steps'] = steps
    if run.get('error'):
        run['error'] = _masquer_erreur(run['error'])
    if run.get('st'):
        run['st'] = {'page': {}, 'main': _masquer_page(run['st'].get('main')), 'side': _masquer_page(run['st'].get('side'))}
    run['figs'] = []
    run['files'] = [{'name': f.get('name')} for f in run.get('files') or []]
    run['io'] = [{'op': x.get('op'), 'func': x.get('func'), 'line': x.get('line'), 'rows': x.get('rows'), 'cols': x.get('cols'),
                  'columns': x.get('columns'), 'src': '(requête)' if 'sql' in str(x.get('func')) else x.get('src')} for x in run.get('io') or []]
    run['masque'] = True


def alleger(run):
    """Chaque aperçu n'est écrit qu'une fois : l'état « avant » d'une étape est l'état « après » d'une étape précédente."""
    vals, where = [], {}

    def ref(v):
        if not isinstance(v, dict):
            return v
        i = where.get(id(v))
        if i is None:
            i = len(vals)
            where[id(v)] = i
            vals.append(v)
        return {'$': i}

    for r in run.get('steps') or []:
        for c in r.get('chg') or []:
            if 'val' in c:
                c['val'] = ref(c['val'])
            if 'before' in c:
                c['before'] = ref(c['before'])
    run['vals'] = vals


# -- programme principal -------------------------------------------------------
AIDE = """
Exemples :
  python tracer.py app.py                      suit app.py et écrit trace.json
  python tracer.py app.py --simuler            remplace les bibliothèques absentes par des doublures
  python tracer.py app.py --sans blpapi        remplace cette bibliothèque même si elle est installée
  python tracer.py app.py --widget "selectbox:Ville=1"
  python tracer.py app.py --sans-valeurs       garde les noms, les types et les formes, masque les valeurs
  python tracer.py app.py -- --date 2024-01-31 (ce qui suit « -- » est passé au script)

À savoir : le script est réellement exécuté, exactement comme avec « python app.py » (lectures, écritures,
requêtes). Ce programme n'ouvre aucune connexion lui-même et n'écrit qu'un fichier : la trace.
"""


def valeur_widget(s):
    low = s.strip().lower()
    if low in ('true', 'vrai', 'oui'):
        return True
    if low in ('false', 'faux', 'non'):
        return False
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s.replace(',', '.'))
    except ValueError:
        return s


def main(argv=None):
    global LOCAL, MAX_STEPS, MAX_REP, MAX_CALLS, TIME_BUDGET, PREVIEW_ROWS, MAX_ENTRY_SM, WORKDIR, BIG, KEEP_CELLS
    argv = list(sys.argv[1:] if argv is None else argv)
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(errors='replace')      # une console qui ne connaît pas un caractère affiche « ? » au lieu de planter
        except Exception:
            pass
    reste = []
    if '--' in argv:
        i = argv.index('--')
        argv, reste = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(prog='tracer.py', formatter_class=argparse.RawDescriptionHelpFormatter, epilog=AIDE,
                                 description="Suit l'exécution d'un script Python ligne par ligne et écrit une trace à ouvrir dans l'onglet Lecteur du Décodeur.")
    ap.add_argument('script', nargs='?', help="le fichier Python à suivre")
    ap.add_argument('--projet', metavar='FICHIER.json', help="projet exporté depuis le Lecteur (scripts collés dans la page)")
    ap.add_argument('--racine', metavar='DOSSIER', help="dossier du projet (deviné si absent)")
    ap.add_argument('--sortie', metavar='FICHIER', default='trace.json', help="où écrire la trace (défaut : trace.json, dans le dossier courant)")
    ap.add_argument('--simuler', action='store_true', help="remplacer par une doublure toute bibliothèque absente")
    ap.add_argument('--sans', metavar='a,b', default='', help="bibliothèques à remplacer par une doublure même si elles sont installées")
    ap.add_argument('--widget', metavar='"clé=valeur"', action='append', default=[], help="valeur d'un widget Streamlit (répétable)")
    ap.add_argument('--sans-valeurs', dest='sans_valeurs', action='store_true', help="garder la structure, masquer toutes les valeurs")
    ap.add_argument('--etapes', metavar='N', type=int, default=5000, help="nombre maximal d'étapes enregistrées (défaut 5000)")
    ap.add_argument('--tours', metavar='N', type=int, default=12, help="passages d'une même ligne détaillés un par un (défaut 12)")
    ap.add_argument('--appels', metavar='N', type=int, default=6, help="appels d'une même fonction détaillés (défaut 6)")
    ap.add_argument('--duree', metavar='SECONDES', type=float, default=120, help="durée maximale du suivi, en secondes (défaut 120)")
    ap.add_argument('--lignes', metavar='N', type=int, default=20, help="lignes gardées par aperçu de tableau (défaut 20)")
    ap.add_argument('--tel-quel', dest='tel_quel', action='store_true', help="suivre le fichier donné même s'il ne fait que lancer Streamlit")
    a = ap.parse_args(argv)

    LOCAL = True
    MAX_STEPS = max(50, min(a.etapes, 50000))
    MAX_REP = max(1, min(a.tours, 500))
    MAX_CALLS = max(1, min(a.appels, 200))
    TIME_BUDGET = max(1.0, a.duree)
    PREVIEW_ROWS = max(3, min(a.lignes, 60))
    MAX_ENTRY_SM = 2000
    BIG = 6_000_000
    KEEP_CELLS = 3_000_000
    WORKDIR = os.getcwd()
    globals()['KB'] = KB_DATA
    globals()['LIBS'] = LIBS_DATA

    dire("tracer.py : suit l'exécution d'un script Python, ligne par ligne")
    widgets, notes = {}, []
    paths, chemin = {}, None

    if a.projet:
        try:
            with open(a.projet, encoding='utf-8') as f:
                pj = json.load(f)
            files = [(str(s['nom']), str(s['code'])) for s in pj.get('scripts') or [] if str(s.get('nom', '')).endswith('.py')]
        except Exception as e:
            dire(f"  Le fichier de projet « {a.projet} » est illisible : {type(e).__name__}: {e}")
            return 2
        names = [f[0] for f in files]
        cible = (a.script or pj.get('principal') or '').replace('\\', '/')
        principal = cible if cible in names else next((n for n in names if n.rsplit('/', 1)[-1] == cible.rsplit('/', 1)[-1]), None)
        if principal is None:
            dire(f"  Le script « {cible or '?'} » n'est pas dans ce projet. Scripts du projet : {', '.join(names) or 'aucun'}.")
            return 2
        files.sort(key=lambda f: f[0] != principal)
        racine = os.getcwd()
        chemin = os.path.abspath(principal)
        widgets.update(pj.get('widgets') or {})
        if pj.get('donnees'):
            notes.append("Les données d'exemple rangées dans le fichier de projet ne sont pas utilisées ici : sur l'ordinateur, le script lit les vrais fichiers.")
        dire(f"  projet   : {pj.get('nom') or a.projet} ({len(files)} script(s) lus dans {os.path.basename(a.projet)})")
    else:
        if not a.script:
            ap.print_help()
            return 2
        chemin = os.path.abspath(a.script)
        if not os.path.isfile(chemin):
            dire(f"  Fichier introuvable : {chemin}")
            dire("  Vérifie le nom, ou place-toi d'abord dans le bon dossier (commande cd).")
            return 2
        racine = os.path.abspath(a.racine) if a.racine else trouver_racine(chemin)
        if not a.tel_quel:
            autre = lanceur_streamlit(lire_texte(chemin), os.path.dirname(chemin), racine)
            if autre and os.path.abspath(autre) != chemin:
                dire(f"  « {os.path.basename(chemin)} » ne fait que lancer Streamlit sur « {os.path.basename(autre)} » :")
                dire("  c'est ce second fichier qui est suivi, comme le ferait Streamlit (option --tel-quel pour l'éviter).")
                notes.append(f"Le fichier donné, {os.path.basename(chemin)}, ne fait que lancer Streamlit sur {os.path.basename(autre)} : c'est ce second fichier qui a été suivi.")
                chemin = os.path.abspath(autre)
                if not a.racine:
                    racine = trouver_racine(chemin)
        try:
            principal = os.path.relpath(chemin, racine).replace(os.sep, '/')
        except ValueError:
            principal = '..'
        if principal.startswith('..'):
            racine = os.path.dirname(chemin)
            principal = os.path.basename(chemin)
        names = lister_py(racine)
        if principal not in names:
            names.insert(0, principal)
        files, trop = fichiers_utiles(racine, names, principal)
        if trop:
            notes.append(f"Le projet est très grand : seuls les {MAX_FILES} premiers fichiers atteints depuis le script sont détaillés.")
        names = [f[0] for f in files]
        paths = {n: os.path.join(racine, n.replace('/', os.sep)) for n in names}
        dire(f"  script   : {principal}")
        dire(f"  projet   : dossier « {os.path.basename(racine) or racine} », {len(files)} fichier(s) Python utile(s)")

    for w in a.widget:
        if '=' not in w:
            dire(f"  --widget attend la forme clé=valeur (reçu : {w})")
            return 2
        k, v = w.split('=', 1)
        widgets[k.strip()] = valeur_widget(v)
    sans = [x.strip() for x in a.sans.split(',') if x.strip()]
    interdits = [x for x in sans if x.split('.')[0] in ('pandas', 'numpy')]
    if interdits:
        dire("  pandas et numpy ne peuvent pas être remplacés par des doublures : le suivi en a besoin.")
        return 2

    code = files[0][1]
    multi = len(files) > 1
    libs = etat_bibliotheques(files, names)
    REAL.update(d['nom'] for d in libs if d['etat'] in ('installee', 'standard'))
    absentes = [d['nom'] for d in libs if d['etat'] == 'absente' and d['nom'] not in sans]
    if absentes and not a.simuler:
        dire(f"  attention : bibliothèque(s) absente(s) de ce Python : {', '.join(absentes)}")
        dire("  le script s'arrêtera à leur import. Pour continuer quand même : ajoute --simuler")

    # comme « python script.py » : le dossier du script en tête des chemins d'import, les arguments du script
    dossier = os.path.dirname(chemin)
    for p in (racine, dossier):
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)
    sys.argv = [chemin] + reste
    linecache.cache[USER_FILE] = (len(code), None, code.splitlines(True), USER_FILE)
    for n, t in files[1:]:
        linecache.cache[PROJ_PREFIX + n] = (len(t), None, t.splitlines(True), PROJ_PREFIX + n)

    payload = {'code': code}
    opts = {'gaps': True, 'widgets': widgets, 'simuler': a.simuler, 'sans': sans, 'path': chemin,
            'mpl': importlib.util.find_spec('matplotlib') is not None and 'matplotlib' not in sans}
    if multi:
        payload.update(files=[list(f) for f in files], main=principal)
        opts.update(files=[list(f) for f in files], main=principal, paths=paths)
    else:
        opts['main'] = principal

    LOCAL_LIBS.update(missing=set(absentes), forced={x.split('.')[0] for x in sans}, simuler=bool(a.simuler))
    dire("  exécution réelle en cours : mêmes effets que « python " + os.path.basename(chemin) + " » (Ctrl+C pour arrêter)")
    t0 = time.time()
    ex = explain_api(payload)
    moi = sys.modules.get('__main__')
    try:
        run = run_code(code, opts)
    finally:
        if moi is not None:
            sys.modules['__main__'] = moi
    duree = time.time() - t0
    run['notices'] = notes + list(run.get('notices') or [])
    libs = etat_bibliotheques(files, names, run.get('fakes') or ())

    if a.sans_valeurs:
        masquer(run)
    alleger(run)
    cmd = 'python tracer.py ' + ' '.join(('"' + x + '"') if (' ' in x or '=' in x) else x for x in argv + (['--'] + reste if reste else []))
    trace = {
        'format': FORMAT, 'version': VERSION_TRACE, 'moteur': 'python',
        'cree': time.strftime('%Y-%m-%d %H:%M'), 'python': sys.version.split()[0], 'pandas': pd.__version__, 'numpy': np.__version__,
        'principal': principal, 'dossier': os.path.basename(racine), 'commande': cmd, 'duree': round(duree, 2),
        'options': {'etapes': MAX_STEPS, 'tours': MAX_REP, 'appels': MAX_CALLS, 'lignes': PREVIEW_ROWS, 'simuler': bool(a.simuler),
                    'sans': sans, 'widgets': widgets, 'sans_valeurs': bool(a.sans_valeurs), 'arguments': reste},
        'fichiers': [{'nom': n, 'code': t} for n, t in files],
        'libs': libs, 'ex': ex, 'run': run,
    }
    sortie = os.path.abspath(a.sortie)
    try:
        with open(sortie, 'w', encoding='utf-8') as f:
            json.dump(_clean(trace), f, default=_default, ensure_ascii=False, separators=(',', ':'))
    except OSError as e:
        dire(f"  Impossible d'écrire la trace dans {sortie} : {e}")
        return 1

    # -- bilan dans le terminal
    steps = [r for r in run['steps'] if r.get('k') == 's']
    fin = run.get('end')
    if fin == 'error':
        err = run.get('error') or {}
        ou = f"{err.get('file') or principal}, ligne {err.get('line')}" if err.get('line') else principal
        dire(f"  le script s'est arrêté sur une erreur ({ou}) : {err.get('type')}")
        dire(f"    {err.get('fr')}")
        if err.get('hint'):
            dire(f"    {err.get('hint')}")
        dire("  la trace contient tout ce qui s'est passé jusqu'à cette ligne.")
    elif fin == 'timeout':
        dire(f"  arrêt après {a.duree:g} s (boucle sans fin, ou script très long) : la trace contient le début. Option --duree pour aller plus loin.")
    elif fin == 'stop':
        dire("  le script s'est arrêté lui-même (st.stop ou st.rerun).")
    else:
        dire("  le script est allé jusqu'au bout.")
    dire(f"  {nb(len(steps))} étape(s) enregistrée(s) en {duree:.1f} s".replace('.', ','))
    if run.get('truncated') and fin != 'timeout':
        dire(f"  limite de {nb(MAX_STEPS)} étapes atteinte : la suite a été exécutée sans être détaillée (option --etapes).")
    for d in libs:
        if d['etat'] == 'doublure':
            dire(f"  doublure utilisée à la place de : {d['nom']} (ses résultats sont marqués « simulés » dans le Lecteur)")
    if any(d['etat'] == 'simulee' for d in libs):
        dire("  Streamlit n'a pas été lancé : la page qu'il aurait dessinée est reconstituée dans le Lecteur.")
    try:
        taille = os.path.getsize(sortie)
    except OSError:
        taille = 0
    dire(f"  trace écrite : {sortie} ({nb(max(1, taille // 1024))} Ko)")
    if a.sans_valeurs:
        dire("  valeurs masquées : la trace contient le code, les noms, les types et les formes, pas le contenu des données.")
    else:
        dire("  cette trace contient le code et des extraits des données : elle reste sur cet ordinateur, comme le code lui-même.")
    dire("  pour la lire : ouvre le Décodeur, onglet Lecteur, bouton « Ouvrir une trace ».")
    return 0 if fin != 'error' else 1


if __name__ == '__main__':
    sys.exit(main())
