#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
carte_projet.py : la carte d'un projet Python.

À quoi ça sert
    On lui donne le fichier qu'on lance (par exemple lancer_appli.py). Il répond, en français :
      - quels fichiers du projet entrent en jeu, et dans quel ordre ;
      - ce que chaque fichier exécute quand il est chargé ;
      - ce que chaque fichier va chercher dans les autres ;
      - où le projet lit des données (Bloomberg, base, fichier, web) ;
      - et, si on le demande, ce qui se passe réellement à l'exécution, jusqu'à l'arrêt.

Deux façons de s'en servir
    python carte_projet.py lancer_appli.py
        Mode « carte ». Le projet n'est PAS exécuté : ses fichiers sont seulement lus.
        Sans risque, et sans besoin de Bloomberg ni d'aucun accès.

    python carte_projet.py --executer lancer_appli.py
        Mode « exécution suivie ». Le projet est réellement lancé, et chaque passage d'un
        fichier à l'autre est noté, jusqu'à la fin ou jusqu'à l'erreur.
        À n'utiliser que sur un projet qu'on a le droit de lancer.

    python carte_projet.py --executer --simuler lancer_appli.py
        Comme ci-dessus, mais une bibliothèque absente (Bloomberg, par exemple) est
        remplacée par une doublure vide, pour voir le déroulé plus loin.

Ce que fait ce script, et ce qu'il ne fait pas
    - Il n'utilise que la bibliothèque standard de Python : rien à installer.
    - Il n'ouvre aucune connexion réseau.
    - Il lit les fichiers .py du projet. Il n'en modifie aucun.
    - Il écrit UN fichier : le rapport HTML, dans le dossier « carte_projet » de ton dossier
      personnel (ou là où --sortie le demande). Ce rapport cite le code du projet : il reste
      une information interne, à ne pas faire sortir.
"""
from __future__ import print_function

import argparse
import ast
import datetime
import html
import importlib.util
import linecache
import os
import re
import runpy
import sys
import threading
import tokenize
import traceback

VERSION = "1.0"

# ------------------------------------------------------------------------------------------
# Réglages
# ------------------------------------------------------------------------------------------

DOSSIERS_IGNORES = {
    ".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "env", ".env", "node_modules",
    "site-packages", "build", "dist", ".tox", ".nox", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".idea", ".vscode", ".ipynb_checkpoints", "egg-info",
}
MARQUES_RACINE = ("pyproject.toml", "poetry.lock", "uv.lock", "setup.py", "setup.cfg",
                  "requirements.txt", ".git", "Pipfile", ".python-version")
MAX_FICHIERS = 4000

# Ce qu'on sait des bibliothèques courantes : nom -> (famille, ce que c'est)
BIBLIOTHEQUES = {
    # données de marché
    "blpapi": ("bloomberg", "l'accès officiel aux données Bloomberg"),
    "xbbg": ("bloomberg", "un accès simplifié aux données Bloomberg"),
    "pdblp": ("bloomberg", "un accès aux données Bloomberg, en tableaux pandas"),
    "bql": ("bloomberg", "le langage de requêtes de Bloomberg"),
    "tia": ("bloomberg", "des outils d'analyse branchés sur Bloomberg"),
    "pybbg": ("bloomberg", "un accès aux données Bloomberg"),
    "bbg": ("bloomberg", "un accès aux données Bloomberg"),
    "blp": ("bloomberg", "un accès aux données Bloomberg"),
    "eikon": ("marche", "l'accès aux données Refinitiv Eikon"),
    "refinitiv": ("marche", "l'accès aux données Refinitiv"),
    "lseg": ("marche", "l'accès aux données LSEG / Refinitiv"),
    # bases de données
    "sqlalchemy": ("base", "la connexion aux bases de données"),
    "pyodbc": ("base", "la connexion à une base par ODBC (SQL Server, entre autres)"),
    "cx_Oracle": ("base", "la connexion à une base Oracle"),
    "oracledb": ("base", "la connexion à une base Oracle"),
    "psycopg2": ("base", "la connexion à une base PostgreSQL"),
    "psycopg": ("base", "la connexion à une base PostgreSQL"),
    "pymssql": ("base", "la connexion à une base SQL Server"),
    "pymysql": ("base", "la connexion à une base MySQL"),
    "sqlite3": ("base", "une petite base de données rangée dans un fichier"),
    "duckdb": ("base", "une base de données d'analyse, locale"),
    "pymongo": ("base", "la connexion à une base MongoDB"),
    "redis": ("base", "la connexion à un cache Redis"),
    "snowflake": ("base", "la connexion à Snowflake"),
    "teradatasql": ("base", "la connexion à une base Teradata"),
    "qpython": ("base", "la connexion à une base kdb+"),
    "pykx": ("base", "la connexion à une base kdb+"),
    "pyspark": ("base", "le calcul sur de très gros volumes (Spark)"),
    # web et réseau
    "requests": ("web", "les demandes à un service web"),
    "httpx": ("web", "les demandes à un service web"),
    "urllib": ("web", "les demandes à un service web"),
    "urllib3": ("web", "les demandes à un service web"),
    "aiohttp": ("web", "les demandes à un service web"),
    "websocket": ("web", "une liaison web permanente"),
    "websockets": ("web", "une liaison web permanente"),
    "socket": ("web", "les connexions réseau de bas niveau"),
    "ssl": ("web", "le chiffrement des connexions"),
    "certifi": ("web", "la liste des certificats de confiance"),
    "paramiko": ("web", "la connexion à un serveur par SSH"),
    "ftplib": ("web", "le transfert de fichiers par FTP"),
    # données et calcul
    "pandas": ("donnees", "les tableaux de données"),
    "numpy": ("donnees", "le calcul sur des tableaux de nombres"),
    "polars": ("donnees", "les tableaux de données, version rapide"),
    "pyarrow": ("donnees", "le format de données en colonnes"),
    "scipy": ("calcul", "le calcul scientifique"),
    "statsmodels": ("calcul", "les statistiques"),
    "sklearn": ("calcul", "l'apprentissage automatique"),
    "QuantLib": ("calcul", "les calculs financiers"),
    "numba": ("calcul", "l'accélération des calculs"),
    # affichage
    "streamlit": ("ecran", "l'application web affichée dans le navigateur"),
    "dash": ("ecran", "l'application web affichée dans le navigateur"),
    "plotly": ("ecran", "les graphiques interactifs"),
    "matplotlib": ("ecran", "les graphiques"),
    "seaborn": ("ecran", "les graphiques statistiques"),
    "altair": ("ecran", "les graphiques"),
    "bokeh": ("ecran", "les graphiques interactifs"),
    "tkinter": ("ecran", "les fenêtres d'une application de bureau"),
    "flask": ("ecran", "un petit serveur web"),
    "fastapi": ("ecran", "un service web"),
    "uvicorn": ("ecran", "le serveur qui fait tourner un service web"),
    # Excel et bureautique
    "openpyxl": ("excel", "la lecture et l'écriture de fichiers Excel"),
    "xlrd": ("excel", "la lecture d'anciens fichiers Excel"),
    "xlsxwriter": ("excel", "l'écriture de fichiers Excel"),
    "xlwings": ("excel", "le pilotage d'Excel ouvert sur le poste"),
    "win32com": ("excel", "le pilotage des logiciels Windows (Excel, Outlook)"),
    "pythoncom": ("excel", "le pilotage des logiciels Windows"),
    "docx": ("excel", "les documents Word"),
    "pptx": ("excel", "les présentations PowerPoint"),
    # courrier
    "smtplib": ("mail", "l'envoi de courriels"),
    "email": ("mail", "la fabrication de courriels"),
    "exchangelib": ("mail", "la messagerie Exchange / Outlook"),
    # système
    "os": ("systeme", "les dossiers, les fichiers, les variables d'environnement"),
    "sys": ("systeme", "les réglages de Python lui-même"),
    "pathlib": ("systeme", "les chemins de fichiers"),
    "subprocess": ("systeme", "le lancement d'autres programmes"),
    "shutil": ("systeme", "la copie et le déplacement de fichiers"),
    "glob": ("systeme", "la recherche de fichiers par motif"),
    "logging": ("systeme", "le journal du programme"),
    "argparse": ("systeme", "les options de la ligne de commande"),
    "json": ("systeme", "la lecture et l'écriture du format JSON"),
    "yaml": ("systeme", "la lecture de fichiers de réglages YAML"),
    "toml": ("systeme", "la lecture de fichiers de réglages TOML"),
    "tomllib": ("systeme", "la lecture de fichiers de réglages TOML"),
    "configparser": ("systeme", "la lecture de fichiers de réglages .ini"),
    "dotenv": ("systeme", "la lecture d'un fichier de réglages .env"),
    "datetime": ("systeme", "les dates et les heures"),
    "time": ("systeme", "le temps, les pauses"),
    "re": ("systeme", "la recherche de motifs dans du texte"),
    "typing": ("systeme", "les annotations de types (aide à la lecture, sans effet)"),
    "dataclasses": ("systeme", "les classes de données"),
    "enum": ("systeme", "les listes de valeurs nommées"),
    "functools": ("systeme", "des outils pour les fonctions"),
    "itertools": ("systeme", "des outils pour les boucles"),
    "collections": ("systeme", "des conteneurs de données"),
    "threading": ("systeme", "plusieurs tâches en parallèle"),
    "multiprocessing": ("systeme", "plusieurs programmes en parallèle"),
    "concurrent": ("systeme", "plusieurs tâches en parallèle"),
    "asyncio": ("systeme", "les tâches qui attendent sans bloquer"),
    "pickle": ("systeme", "la sauvegarde d'objets Python dans un fichier"),
    "csv": ("systeme", "la lecture et l'écriture de fichiers CSV"),
    "math": ("calcul", "les fonctions mathématiques"),
    "random": ("calcul", "le hasard"),
    "pytest": ("test", "les tests automatiques"),
    "unittest": ("test", "les tests automatiques"),
    "pydantic": ("systeme", "la vérification de la forme des données"),
    "keyring": ("systeme", "le coffre à mots de passe du poste"),
    "getpass": ("systeme", "la saisie d'un mot de passe"),
}
FAMILLES = {
    "bloomberg": "Bloomberg",
    "marche": "Données de marché",
    "base": "Base de données",
    "web": "Web et réseau",
    "donnees": "Tableaux de données",
    "calcul": "Calcul",
    "ecran": "Affichage",
    "excel": "Excel et bureautique",
    "mail": "Courrier",
    "systeme": "Outils de Python",
    "test": "Tests",
    "autre": "Autre bibliothèque",
    "interne": "Bibliothèque introuvable ici (interne à l'entreprise ?)",
}

# Appels qui disent d'où viennent les données, ou ce que le programme fait vers l'extérieur.
# clé = dernier mot de l'appel ; valeur = (genre, phrase)
APPELS_REPERES = {
    "read_csv": ("lit", "lit un fichier CSV"),
    "read_excel": ("lit", "lit un fichier Excel"),
    "read_parquet": ("lit", "lit un fichier Parquet"),
    "read_json": ("lit", "lit un fichier JSON"),
    "read_pickle": ("lit", "lit un fichier de sauvegarde Python"),
    "read_feather": ("lit", "lit un fichier Feather"),
    "read_table": ("lit", "lit un fichier texte en tableau"),
    "read_hdf": ("lit", "lit un fichier HDF"),
    "read_html": ("web", "lit un tableau dans une page web"),
    "load_workbook": ("lit", "ouvre un classeur Excel"),
    "open": ("lit", "ouvre un fichier"),
    "read_text": ("lit", "lit un fichier texte"),
    "read_bytes": ("lit", "lit un fichier"),
    "to_csv": ("ecrit", "écrit un fichier CSV"),
    "to_excel": ("ecrit", "écrit un fichier Excel"),
    "to_parquet": ("ecrit", "écrit un fichier Parquet"),
    "to_json": ("ecrit", "écrit un fichier JSON"),
    "to_pickle": ("ecrit", "écrit un fichier de sauvegarde Python"),
    "write_text": ("ecrit", "écrit un fichier texte"),
    "savefig": ("ecrit", "enregistre un graphique dans un fichier"),
    "read_sql": ("base", "interroge une base de données"),
    "read_sql_query": ("base", "interroge une base de données"),
    "read_sql_table": ("base", "lit une table d'une base de données"),
    "to_sql": ("base", "écrit dans une base de données"),
    "create_engine": ("base", "prépare la connexion à une base de données"),
    "urlopen": ("web", "interroge une adresse web"),
    "getenv": ("reglage", "lit une variable d'environnement"),
    "load_dotenv": ("reglage", "charge un fichier de réglages .env"),
    "system": ("lance", "lance une commande du système"),
    "startfile": ("lance", "ouvre un fichier avec son logiciel"),
    "sendmail": ("mail", "envoie un courriel"),
    "send_message": ("mail", "envoie un courriel"),
}
# Appels Bloomberg : derniers mots reconnus
MOTS_BLOOMBERG = {"bdh", "bdp", "bds", "bdib", "bdtick", "beqs", "bql", "ref", "ref_hist",
                  "BCon", "startSession", "openService", "sendRequest", "bulkref", "bulkref_hist"}
VERBES_WEB = {"get", "post", "put", "delete", "patch", "request", "head"}
LANCEURS = {"run", "Popen", "call", "check_call", "check_output"}
NOMS_BANALS = {
    "get", "set", "run", "items", "keys", "values", "append", "extend", "update", "format",
    "join", "split", "strip", "read", "write", "close", "copy", "sum", "mean", "max", "min",
    "head", "tail", "add", "remove", "pop", "sort", "start", "stop", "open", "load", "save",
    "info", "debug", "warning", "error", "main", "execute", "fetch", "connect", "send",
    "apply", "map", "filter", "merge", "show", "plot", "render", "reset", "clear", "index",
    "count", "find", "replace", "lower", "upper", "encode", "decode", "name", "to_dict",
}
CO_NEWLOCALS = 0x2
CO_GENERATEUR = 0x20 | 0x80 | 0x200


def cp(s, n=110):
    """Raccourcit un texte pour l'affichage."""
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def pluriel(n, mot, mots=None):
    return "%d %s" % (n, mot if n < 2 else (mots or mot + "s"))


def lire_source(chemin):
    """Lit un fichier .py en respectant son encodage déclaré."""
    try:
        with tokenize.open(chemin) as f:
            return f.read()
    except (SyntaxError, UnicodeDecodeError, LookupError):
        with open(chemin, "r", encoding="latin-1") as f:
            return f.read()


def texte_de(noeud, source=None):
    """Le code d'un morceau de programme, remis en texte."""
    try:
        return ast.unparse(noeud)
    except Exception:
        try:
            return ast.get_source_segment(source or "", noeud) or "…"
        except Exception:
            return "…"


def chemin_pointe(noeud):
    """« pd.read_csv », « self.con.bdh », « f » : le nom complet de ce qu'on appelle."""
    if isinstance(noeud, ast.Name):
        return noeud.id
    if isinstance(noeud, ast.Attribute):
        base = chemin_pointe(noeud.value)
        return (base + "." if base else "?.") + noeud.attr
    if isinstance(noeud, ast.Call):
        base = chemin_pointe(noeud.func)
        return (base or "?") + "()"
    if isinstance(noeud, ast.Subscript):
        base = chemin_pointe(noeud.value)
        return (base or "?") + "[]"
    return ""


def morceaux_de_chemin(noeud):
    """Les textes fixes qui composent un chemin : os.path.join(X, "app", "main.py"), Path(..) / "app" / "main.py"."""
    if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
        return [noeud.value]
    if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Div):
        return morceaux_de_chemin(noeud.left) + morceaux_de_chemin(noeud.right)
    if isinstance(noeud, ast.Call):
        nom = chemin_pointe(noeud.func).split(".")[-1]
        if nom in ("join", "Path", "joinpath", "PurePath", "abspath", "normpath", "str", "realpath", "resolve"):
            out = []
            if isinstance(noeud.func, ast.Attribute) and nom in ("joinpath", "resolve"):
                out += morceaux_de_chemin(noeud.func.value)
            for a in noeud.args:
                out += morceaux_de_chemin(a)
            return out
    if isinstance(noeud, ast.JoinedStr):
        out = []
        for v in noeud.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                out.append(v.value)
        return out
    return []


# ------------------------------------------------------------------------------------------
# Le projet : ses fichiers, et la façon dont Python retrouve un fichier à partir d'un import
# ------------------------------------------------------------------------------------------

class Definition(object):
    def __init__(self, genre, nom, noeud, classe=None):
        self.genre = genre            # 'f' fonction, 'c' classe
        self.nom = nom
        self.noeud = noeud
        self.ligne = noeud.lineno
        self.classe = classe          # nom de la classe, pour une méthode
        self.methodes = {}
        self.bases = []
        doc = ast.get_docstring(noeud) if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else None
        self.doc = cp(doc.strip().split("\n")[0], 140) if doc else ""

    @property
    def complet(self):
        return (self.classe + "." if self.classe else "") + self.nom


class Fichier(object):
    """Un fichier .py du projet, lu et découpé."""

    def __init__(self, projet, chemin):
        self.projet = projet
        self.chemin = chemin
        self.rel = os.path.relpath(chemin, projet.racine).replace(os.sep, "/")
        self.source = lire_source(chemin)
        self.lignes = self.source.split("\n")
        self.erreur = None
        try:
            self.arbre = ast.parse(self.source, filename=chemin)
        except (SyntaxError, ValueError, RecursionError) as e:
            self.arbre = None
            self.erreur = "%s (ligne %s)" % (getattr(e, "msg", e), getattr(e, "lineno", "?"))
        self.defs = {}           # nom -> Definition (niveau du fichier)
        self.noms = {}           # nom local -> référence ('mod', Fichier) / ('sym', Fichier, nom) / ('ext', lib, chemin)
        self.etoiles = []        # fichiers importés par « from x import * »
        self.imports = []        # tous les imports, dans l'ordre du texte
        self.ext = {}            # bibliothèque extérieure -> lignes
        self.litteraux_py = []   # (ligne, Fichier) : autres fichiers .py cités dans un texte
        self.reperes = []        # (ligne, genre, phrase, code)
        self.proteges = set()    # lignes des imports écrits dans un « try … except ImportError » (import facultatif)
        self.teintes = set()     # noms d'objets fabriqués par une bibliothèque Bloomberg : « con », « self.session »
        self.analyse = False

    def ligne(self, n):
        return self.lignes[n - 1].strip() if 0 < n <= len(self.lignes) else ""

    def docstring(self):
        if not self.arbre:
            return ""
        d = ast.get_docstring(self.arbre)
        return cp(d.strip().split("\n")[0], 160) if d else ""


class Projet(object):
    def __init__(self, depart, racine=None):
        self.depart_chemin = os.path.abspath(depart)
        self.racine = os.path.abspath(racine) if racine else self.trouver_racine(os.path.dirname(self.depart_chemin))
        if not (self.depart_chemin + os.sep).startswith(self.racine + os.sep):
            self.racine = os.path.dirname(self.depart_chemin)
        self._dossiers = None
        self.fichiers = {}       # chemin normalisé -> Fichier
        self.par_rel = {}
        self.trop = False
        self.collecter()
        # Les dossiers où Python cherche un import : celui du fichier lancé, puis la racine, puis src/
        self.bases = []
        for d in (os.path.dirname(self.depart_chemin), self.racine, os.path.join(self.racine, "src")):
            if os.path.isdir(d) and d not in self.bases:
                self.bases.append(d)
        for d in os.environ.get("PYTHONPATH", "").split(os.pathsep):
            d = os.path.abspath(d) if d else ""
            if d and os.path.isdir(d) and (d + os.sep).startswith(self.racine + os.sep) and d not in self.bases:
                self.bases.append(d)
        self.depart = self.fichiers.get(self.cle(self.depart_chemin))
        self.cache_ext = {}
        for f in list(self.fichiers.values()):
            self.analyser(f)
        for f in list(self.fichiers.values()):
            if f.arbre is not None:
                self.lire_reperes(f)

    @staticmethod
    def cle(chemin):
        return os.path.normcase(os.path.abspath(chemin))

    @staticmethod
    def trouver_racine(dossier):
        d = dossier
        for _ in range(6):
            if any(os.path.exists(os.path.join(d, m)) for m in MARQUES_RACINE):
                return d
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
        return dossier

    def collecter(self):
        n = 0
        for dossier, sous, fichiers in os.walk(self.racine):
            sous[:] = sorted(s for s in sous if s not in DOSSIERS_IGNORES and not s.endswith(".egg-info"))
            for nom in sorted(fichiers):
                if nom.endswith(".py"):
                    chemin = os.path.join(dossier, nom)
                    try:
                        f = Fichier(self, chemin)
                    except (OSError, IOError):
                        continue
                    self.fichiers[self.cle(chemin)] = f
                    self.par_rel[f.rel] = f
                    n += 1
                    if n >= MAX_FICHIERS:
                        self.trop = True
                        return
        if self.cle(self.depart_chemin) not in self.fichiers and os.path.isfile(self.depart_chemin):
            f = Fichier(self, self.depart_chemin)
            self.fichiers[self.cle(self.depart_chemin)] = f
            self.par_rel[f.rel] = f

    # -- retrouver le fichier désigné par un import ----------------------------------------

    def fichier_de(self, dossier, parties):
        """dossier + ['a', 'b'] -> la liste des fichiers que Python exécute pour importer a.b (None : pas dans le projet)"""
        chaine = []
        d = dossier
        for i, p in enumerate(parties):
            dernier = i == len(parties) - 1
            sous = os.path.join(d, p)
            if os.path.isdir(sous) and self.dossier_python(sous):
                accueil = self.fichiers.get(self.cle(os.path.join(sous, "__init__.py")))
                if accueil:
                    chaine.append(accueil)
                d = sous
                continue
            if os.path.isfile(sous + ".py"):
                f = self.fichiers.get(self.cle(sous + ".py"))
                return chaine + [f] if (f and dernier) else None
            return None
        return chaine

    def dossier_python(self, d):
        """Ce dossier contient-il, quelque part, un fichier .py du projet ?"""
        if self._dossiers is None:
            self._dossiers = set()
            for x in self.fichiers.values():
                parent = os.path.dirname(self.cle(x.chemin))
                while parent not in self._dossiers and len(parent) >= len(self.cle(self.racine)):
                    self._dossiers.add(parent)
                    parent = os.path.dirname(parent)
        return self.cle(d) in self._dossiers

    def resoudre(self, module, niveau, depuis):
        """Les fichiers du projet exécutés par « import module » écrit dans le fichier `depuis` (ou None)."""
        parties = [p for p in (module or "").split(".") if p]
        if niveau:
            d = os.path.dirname(depuis.chemin)
            for _ in range(niveau - 1):
                d = os.path.dirname(d)
            if not parties:
                f = self.fichiers.get(self.cle(os.path.join(d, "__init__.py")))
                return [f] if f else []
            r = self.fichier_de(d, parties)
            return r
        if not parties:
            return None
        for base in self.bases:
            r = self.fichier_de(base, parties)
            if r is not None:
                return r
        return None

    def famille(self, lib):
        """(famille, description, présente ou non) pour une bibliothèque extérieure."""
        if lib in self.cache_ext:
            return self.cache_ext[lib]
        fam, desc = BIBLIOTHEQUES.get(lib, (None, None))
        std = getattr(sys, "stdlib_module_names", None)
        est_std = (lib in std) if std else (lib in sys.builtin_module_names)
        try:
            present = est_std or lib in sys.modules or importlib.util.find_spec(lib) is not None
        except Exception:
            present = False
        if fam is None:
            if est_std:
                fam, desc = "systeme", "un outil fourni avec Python"
            elif present:
                fam, desc = "autre", "une bibliothèque installée"
            else:
                fam, desc = "interne", "introuvable dans ce Python"
        self.cache_ext[lib] = (fam, desc, present)
        return self.cache_ext[lib]

    # -- lecture d'un fichier ---------------------------------------------------------------

    def analyser(self, f):
        if f.analyse or f.arbre is None:
            f.analyse = True
            return
        f.analyse = True
        for n in f.arbre.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                f.defs[n.name] = Definition("f", n.name, n)
            elif isinstance(n, ast.ClassDef):
                d = Definition("c", n.name, n)
                d.bases = [chemin_pointe(b) for b in n.bases]
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        d.methodes[m.name] = Definition("f", m.name, m, classe=n.name)
                f.defs[n.name] = d
        self.lire_imports(f)
        for n in ast.walk(f.arbre):
            if isinstance(n, ast.Try) or n.__class__.__name__ == "TryStar":
                attrape = any(h.type is None or re.search(r"ImportError|ModuleNotFoundError|\bException\b", texte_de(h.type, f.source)) for h in n.handlers)
                if attrape:
                    for x in n.body:
                        for y in ast.walk(x):
                            if isinstance(y, (ast.Import, ast.ImportFrom)):
                                f.proteges.add(y.lineno)

    def lire_imports(self, f):
        pile = [(f.arbre, None, False)]
        trouves = []
        while pile:
            noeud, portee, pour_types = pile.pop()
            for enfant in ast.iter_child_nodes(noeud):
                p = portee
                t = pour_types
                if isinstance(enfant, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    p = (portee + "." if portee else "") + enfant.name
                elif isinstance(enfant, ast.ClassDef):
                    p = (portee + "." if portee else "") + enfant.name
                elif isinstance(enfant, ast.If) and "TYPE_CHECKING" in texte_de(enfant.test, f.source):
                    t = True
                if isinstance(enfant, (ast.Import, ast.ImportFrom)):
                    trouves.append((enfant, portee, pour_types))
                else:
                    pile.append((enfant, p, t))
        trouves.sort(key=lambda x: (x[0].lineno, x[0].col_offset))
        for noeud, portee, pour_types in trouves:
            imp = self.decrire_import(f, noeud)
            imp["portee"] = portee
            imp["types"] = pour_types
            f.imports.append(imp)
            for nom, ref in imp["noms"].items():
                f.noms.setdefault(nom, ref)
            for lib in imp["libs"]:
                f.ext.setdefault(lib, []).append(noeud.lineno)

    def decrire_import(self, f, noeud):
        """Ce qu'un import va chercher : des fichiers du projet, ou des bibliothèques."""
        imp = {"ligne": noeud.lineno, "code": cp(texte_de(noeud, f.source), 160), "cibles": [], "libs": [], "noms": {}, "noeud": noeud}
        if isinstance(noeud, ast.Import):
            for a in noeud.names:
                chaine = self.resoudre(a.name, 0, f)
                if chaine is not None:
                    imp["cibles"].append({"module": a.name, "chaine": chaine, "symboles": []})
                    if a.asname and chaine:
                        imp["noms"][a.asname] = ("mod", chaine[-1])
                    else:
                        imp["noms"][a.asname or a.name.split(".")[0]] = ("chemin", a.name.split(".")[0])
                else:
                    lib = a.name.split(".")[0]
                    imp["libs"].append(lib)
                    imp["noms"][a.asname or lib] = ("ext", lib, a.name if a.asname else lib)
        else:
            module = noeud.module or ""
            chaine = self.resoudre(module, noeud.level, f)
            if chaine is None and noeud.level == 0:
                lib = module.split(".")[0]
                imp["libs"].append(lib)
                for a in noeud.names:
                    if a.name != "*":
                        imp["noms"][a.asname or a.name] = ("ext", lib, module + "." + a.name)
            else:
                chaine = chaine or []
                cible = {"module": "." * noeud.level + module, "chaine": list(chaine), "symboles": []}
                imp["cibles"].append(cible)
                for a in noeud.names:
                    if a.name == "*":
                        if chaine:
                            f.etoiles.append(chaine[-1])
                        cible["symboles"].append("*")
                        continue
                    # « from paquet import x » : x est-il lui-même un fichier ?
                    sous = self.resoudre((module + "." if module else "") + a.name, noeud.level, f)
                    if sous:
                        for s in sous:
                            if s not in cible["chaine"]:
                                cible["chaine"].append(s)
                        imp["noms"][a.asname or a.name] = ("mod", sous[-1])
                        cible["symboles"].append(a.name + " (un fichier)")
                    elif chaine:
                        imp["noms"][a.asname or a.name] = ("sym", chaine[-1], a.name)
                        cible["symboles"].append(a.name)
        return imp

    def lire_reperes(self, f):
        """Repère, dans tout le fichier, les endroits où le programme lit, écrit, se connecte, lance."""
        for _ in range(4):
            avant = len(f.teintes)
            for noeud in ast.walk(f.arbre):
                if isinstance(noeud, ast.Assign) and isinstance(noeud.value, ast.Call):
                    r = self.repere(f, noeud.value)
                    if r and r[0] == "bloomberg":
                        for cible in noeud.targets:
                            nom = chemin_pointe(cible)
                            if nom and "(" not in nom and "[" not in nom:
                                f.teintes.add(nom)
                                if nom.startswith("self.") and nom.count(".") == 1:
                                    f.teintes.add("." + nom.split(".")[1])
                elif isinstance(noeud, (ast.With, ast.AsyncWith)):
                    for it in noeud.items:
                        if isinstance(it.context_expr, ast.Call) and it.optional_vars is not None:
                            r = self.repere(f, it.context_expr)
                            if r and r[0] == "bloomberg":
                                f.teintes.add(chemin_pointe(it.optional_vars))
            if len(f.teintes) == avant:
                break
        portee = {}
        for d in f.defs.values():
            noeuds = [d.noeud] if d.genre == "f" else [m.noeud for m in d.methodes.values()]
            for nd in noeuds:
                for sous in ast.walk(nd):
                    if hasattr(sous, "lineno"):
                        portee.setdefault(id(sous), (d.nom if d.genre == "f" else d.nom + "." + nd.name))
        for noeud in ast.walk(f.arbre):
            if isinstance(noeud, ast.Call):
                r = self.repere(f, noeud)
                if r and r[0] != "ecran":
                    c = self.cible_appel(f, noeud)
                    if c and c[2]:
                        r = None        # c'est une fonction du projet : on y entrera, ce n'est pas un appel extérieur
                if r:
                    f.reperes.append((noeud.lineno, r[0], r[1], cp(texte_de(noeud, f.source), 150), portee.get(id(noeud))))
                parts = morceaux_de_chemin(noeud)
                if parts and parts[-1].endswith(".py"):
                    self.noter_litteral(f, noeud.lineno, parts)
            elif isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Div):
                parts = morceaux_de_chemin(noeud)
                if parts and parts[-1].endswith(".py"):
                    self.noter_litteral(f, noeud.lineno, parts)
            elif isinstance(noeud, ast.Constant) and isinstance(noeud.value, str) and noeud.value.endswith(".py") and len(noeud.value) < 200:
                self.noter_litteral(f, noeud.lineno, [noeud.value])
            elif isinstance(noeud, ast.Subscript) and chemin_pointe(noeud.value) in ("os.environ", "environ"):
                f.reperes.append((noeud.lineno, "reglage", "lit une variable d'environnement", cp(texte_de(noeud, f.source), 150), portee.get(id(noeud))))
        f.reperes.sort(key=lambda r: r[0])
        vus = set()
        uniques = []
        for l, cible in sorted(f.litteraux_py, key=lambda x: x[0]):
            if (l, cible.rel) not in vus and cible is not f:
                vus.add((l, cible.rel))
                uniques.append((l, cible))
        f.litteraux_py = uniques

    def noter_litteral(self, f, ligne, parts):
        """Un texte comme "app/main.py" : désigne-t-il un fichier du projet ?"""
        cand = "/".join(p.strip("/\\").replace("\\", "/") for p in parts if p and p not in (".", ""))
        cand = re.sub(r"^(\./)+", "", cand)
        if not cand.endswith(".py") or " " in cand.split("/")[-1]:
            return
        trouves = [x for x in self.fichiers.values() if x.rel == cand or x.rel.endswith("/" + cand)]
        essai = cand
        while not trouves and "/" in essai:
            essai = essai.split("/", 1)[1]
            trouves = [x for x in self.fichiers.values() if x.rel == essai or x.rel.endswith("/" + essai)]
        if len(trouves) > 1:
            ici = os.path.dirname(f.rel)
            proches = [x for x in trouves if os.path.dirname(x.rel).startswith(ici)]
            trouves = proches if len(proches) == 1 else trouves
        if len(trouves) == 1:
            f.litteraux_py.append((ligne, trouves[0]))

    def repere(self, f, appel):
        """(genre, phrase) si cet appel lit, écrit, se connecte ou lance quelque chose."""
        chemin = chemin_pointe(appel.func)
        if not chemin:
            return None
        mots = chemin.split(".")
        dernier = mots[-1]
        premier = mots[0]
        ref = f.noms.get(premier)
        lib = ref[1] if ref and ref[0] == "ext" else None
        fam = BIBLIOTHEQUES.get(lib, (None,))[0] if lib else None
        bas = chemin.lower()
        teinte = False
        for t in f.teintes:
            if t.startswith("."):
                teinte = teinte or (t + "." in "." + chemin)
            else:
                teinte = teinte or chemin.startswith(t + ".")
        if fam == "bloomberg" or teinte or "bloomberg" in bas or "blpapi" in bas \
                or (dernier in MOTS_BLOOMBERG and ("bl" in bas or "bbg" in bas or dernier in ("bdh", "bdp", "bds", "bdib", "beqs", "BCon", "startSession", "openService", "sendRequest"))):
            return ("bloomberg", "s'adresse à Bloomberg")
        if fam == "marche":
            return ("bloomberg", "interroge un fournisseur de données de marché")
        if lib == "subprocess" and dernier in LANCEURS or chemin in ("os.system", "os.startfile", "os.popen"):
            return ("lance", "lance un autre programme")
        if lib == "streamlit" and len(mots) >= 2:
            if dernier in ("main", "run") and ("cli" in mots or "bootstrap" in mots or "stcli" in bas):
                return ("lance", "démarre l'application Streamlit")
            return ("ecran", "affiche dans la page (Streamlit)")
        if ref and ref[0] == "ext" and "streamlit" in str(ref[2]) and dernier in ("main", "run", "main_run"):
            return ("lance", "démarre l'application Streamlit")
        if fam == "web" and dernier in VERBES_WEB or lib in ("requests", "httpx") and dernier in VERBES_WEB:
            return ("web", "interroge un service web")
        if fam == "base" and dernier in ("connect", "create_engine", "Connection", "makedsn", "execute"):
            return ("base", "se connecte à une base de données")
        if dernier == "Dispatch" and appel.args and isinstance(appel.args[0], ast.Constant):
            return ("lance", "pilote un logiciel du poste (%s)" % appel.args[0].value)
        if dernier in ("SMTP", "SMTP_SSL"):
            return ("mail", "se connecte à un serveur de courrier")
        if dernier in APPELS_REPERES:
            genre, phrase = APPELS_REPERES[dernier]
            if dernier == "open":
                if not (chemin in ("open", "io.open", "codecs.open") or (len(mots) > 1 and not (ref and ref[0] == "ext"))):
                    return None
                mode = ""
                if len(appel.args) > 1 and isinstance(appel.args[1], ast.Constant):
                    mode = str(appel.args[1].value)
                for k in appel.keywords:
                    if k.arg == "mode" and isinstance(k.value, ast.Constant):
                        mode = str(k.value.value)
                if any(c in mode for c in "wax+"):
                    return ("ecrit", "écrit dans un fichier" + self.precision(appel))
            if dernier == "system" and premier != "os":
                return None
            if dernier in ("getenv",) and premier not in ("os",):
                return None
            return (genre, phrase + self.precision(appel))
        if chemin in ("os.environ.get", "environ.get"):
            return ("reglage", "lit une variable d'environnement")
        return None

    @staticmethod
    def precision(appel):
        """Le nom de fichier, de table ou de variable écrit en toutes lettres dans l'appel, s'il y en a un."""
        for a in list(appel.args[:1]) + [k.value for k in appel.keywords if k.arg in ("path", "filepath_or_buffer", "io", "file", "key", "sql", "con")]:
            parts = [x for x in morceaux_de_chemin(a) if x.strip()]
            if parts:
                return " : « %s »" % cp("/".join(x.strip("/\\") for x in parts), 80)
        return ""

    # -- suivre un nom jusqu'à sa définition -------------------------------------------------

    def suivre(self, f, nom, garde=0):
        """(Fichier, Definition) pour un nom utilisé dans le fichier f, ou None."""
        if garde > 8 or f is None:
            return None
        if nom in f.defs:
            return (f, f.defs[nom])
        ref = f.noms.get(nom)
        if ref and ref[0] == "sym":
            return self.suivre(ref[1], ref[2], garde + 1)
        for e in f.etoiles:
            r = self.suivre(e, nom, garde + 1)
            if r:
                return r
        return None

    def cible_appel(self, f, appel, classe=None, types=None):
        """Si l'appel vise une fonction, une classe ou une méthode du projet : (Fichier, Definition, sûr ?)."""
        chemin = chemin_pointe(appel.func)
        if isinstance(appel.func, ast.Attribute) and isinstance(appel.func.value, ast.Call) and chemin_pointe(appel.func.value.func) == "super":
            d = f.defs.get(classe) if classe else None
            for b in (d.bases if d else []):
                r = self.suivre(f, b.split(".")[-1])
                if r and r[1].genre == "c":
                    m = self.methode(r[0], r[1].nom, appel.func.attr)
                    if m:
                        return (m[0], m[1], True)
            return None
        if not chemin or "(" in chemin or "[" in chemin or "?" in chemin:
            if isinstance(appel.func, ast.Attribute):
                return self.methode_unique(appel.func.attr)
            return None
        mots = chemin.split(".")
        if len(mots) == 1:
            r = self.suivre(f, mots[0])
            return (r[0], r[1], True) if r else None
        premier = mots[0]
        if premier in ("self", "cls") and classe and len(mots) == 2:
            r = self.methode(f, classe, mots[1])
            return (r[0], r[1], True) if r else None
        if types and premier in types and len(mots) == 2:
            cf, cd = types[premier]
            r = self.methode(cf, cd.nom, mots[1])
            if r:
                return (r[0], r[1], True)
        ref = f.noms.get(premier)
        if ref and ref[0] == "mod":
            cible = ref[1]
            for m in mots[1:-1]:
                sous = cible.noms.get(m)
                if sous and sous[0] == "mod":
                    cible = sous[1]
                else:
                    cible = None
                    break
            if cible:
                r = self.suivre(cible, mots[-1])
                if r:
                    return (r[0], r[1], True)
            return None
        if ref and ref[0] == "chemin":
            for k in range(len(mots) - 1, 0, -1):
                chaine = self.resoudre(".".join(mots[:k]), 0, f)
                if chaine:
                    reste = mots[k:]
                    if len(reste) == 1:
                        r = self.suivre(chaine[-1], reste[0])
                        if r:
                            return (r[0], r[1], True)
                    elif len(reste) == 2:
                        r = self.suivre(chaine[-1], reste[0])
                        if r and r[1].genre == "c" and reste[1] in r[1].methodes:
                            return (r[0], r[1].methodes[reste[1]], True)
                    return None
            return None
        if ref and ref[0] == "sym" and len(mots) == 2:
            r = self.suivre(f, premier)
            if r and r[1].genre == "c":
                m = self.methode(r[0], r[1].nom, mots[1])
                if m:
                    return (m[0], m[1], True)
            return None
        if premier in f.defs and f.defs[premier].genre == "c" and len(mots) == 2:
            m = self.methode(f, premier, mots[1])
            return (m[0], m[1], True) if m else None
        if ref and ref[0] == "ext":
            return None
        return self.methode_unique(mots[-1])

    def methode(self, f, classe, nom, garde=0):
        d = f.defs.get(classe)
        if not d or d.genre != "c" or garde > 6:
            return None
        if nom in d.methodes:
            return (f, d.methodes[nom])
        for b in d.bases:
            r = self.suivre(f, b.split(".")[-1]) if "." not in b else None
            if r and r[1].genre == "c":
                m = self.methode(r[0], r[1].nom, nom, garde + 1)
                if m:
                    return m
        return None

    def methode_unique(self, nom):
        """« objet.calculer() » : si une seule classe du projet a une méthode de ce nom, c'est sans doute elle."""
        if nom in NOMS_BANALS or nom.startswith("__"):
            return None
        if not hasattr(self, "_methodes"):
            self._methodes = {}
            for x in self.fichiers.values():
                for d in x.defs.values():
                    if d.genre == "c":
                        for m in d.methodes.values():
                            self._methodes.setdefault(m.nom, []).append((x, m))
        c = self._methodes.get(nom, [])
        return (c[0][0], c[0][1], False) if len(c) == 1 else None


# ------------------------------------------------------------------------------------------
# Le film prévu : ce que Python fera, dans l'ordre, sans rien exécuter
# ------------------------------------------------------------------------------------------

class Etape(object):
    __slots__ = ("n", "prof", "genre", "fichier", "ligne", "texte", "code", "note", "alerte")

    def __init__(self, prof, genre, fichier, ligne, texte, code="", note="", alerte=False):
        self.n = 0
        self.prof = prof
        self.genre = genre
        self.fichier = fichier
        self.ligne = ligne
        self.texte = texte
        self.code = code
        self.note = note
        self.alerte = alerte


class Film(object):
    """Rejoue, sur le papier, le lancement du fichier de départ."""

    def __init__(self, projet, profondeur=6, max_etapes=2500):
        self.p = projet
        self.profondeur = profondeur
        self.max_etapes = max_etapes
        self.etapes = []
        self.charges = []         # fichiers du projet, dans l'ordre où ils sont exécutés
        self.deja = {}            # fonction -> numéro de l'étape où elle est détaillée
        self.coupe = False
        self.lances = []          # autres programmes lancés
        self.en_cours = []
        self.attente = []         # annonces « si… », « pour chaque… » pas encore écrites
        self.ecran = None
        self.pile_fonctions = []

    # -- écriture des étapes ----------------------------------------------------------------

    def ajoute(self, prof, genre, f, ligne, texte, code="", note="", alerte=False):
        if len(self.etapes) >= self.max_etapes:
            self.coupe = True
            return None
        for a in self.attente:
            if not a[0]:
                a[0] = True
                e = Etape(a[1], "si", a[2], a[3], a[4], a[5])
                e.n = len(self.etapes) + 1
                self.etapes.append(e)
        if genre != "ecran":
            self.ecran = None
        e = Etape(prof, genre, f, ligne, texte, code, note, alerte)
        e.n = len(self.etapes) + 1
        self.etapes.append(e)
        return e

    def decalage(self):
        return len(self.attente)

    # -- le déroulé -----------------------------------------------------------------------------

    def lancer(self):
        f = self.p.depart
        self.ajoute(0, "depart", f, 1, "Tout commence ici : Python ouvre %s et l'exécute de haut en bas." % f.rel)
        self.module(f, 1, principal=True)
        fait = set()
        while self.lances:
            cible, par, ligne = self.lances.pop(0)
            if cible.rel in fait or cible is self.p.depart:
                continue
            fait.add(cible.rel)
            if ligne == 0:
                self.ajoute(0, "depart", cible, 1, "Page de l'application : %s. Elle s'exécute de haut en bas quand on la choisit dans le menu." % cible.rel)
            else:
                self.ajoute(0, "depart", cible, 1,
                            "Nouveau programme : %s, démarré par %s (ligne %d). Python l'exécute de haut en bas." % (cible.rel, par.rel, ligne))
            self.module(cible, 1, principal=True)
        return self

    def module(self, f, prof, principal=False):
        if f not in self.charges:
            self.charges.append(f)
        if f.arbre is None:
            self.ajoute(prof, "erreur", f, 1, "Ce fichier contient une faute d'écriture : Python ne peut pas le lire. %s" % (f.erreur or ""), alerte=True)
            return
        self.en_cours.append(f)
        garde, self.attente = self.attente, []
        self.corps(f.arbre.body, f, prof, principal=principal, niveau_fichier=True)
        self.attente = garde
        self.en_cours.pop()
        if principal:
            # un fichier cité en toutes lettres (« app/main.py ») et pas encore suivi : sans doute lancé par ce programme
            for l, c in f.litteraux_py:
                if c not in self.charges and all(c is not x[0] for x in self.lances):
                    self.ajoute(prof, "lance", f, l, "Ce fichier cite %s : il est sans doute lancé, ou lu, par ce programme. Son déroulé est détaillé plus bas." % c.rel, f.ligne(l))
                    self.lances.append((c, f, l))
            self.pages(f, prof)

    def pages(self, f, prof):
        """Une application Streamlit à plusieurs pages : le dossier « pages » voisin."""
        if "streamlit" not in f.ext or not any(r[1] == "ecran" for r in f.reperes):
            return
        dossier = os.path.join(os.path.dirname(f.chemin), "pages")
        trouvees = sorted((x for x in self.p.fichiers.values() if os.path.dirname(x.chemin) == dossier), key=lambda x: x.rel)
        if trouvees:
            self.ajoute(prof, "lance", f, 1, "Application à plusieurs pages : %s dans le dossier « pages ». Chacune s'exécute quand on la choisit dans le menu : %s." % (
                pluriel(len(trouvees), "page"), cp(", ".join(os.path.basename(x.rel) for x in trouvees), 200)))
            for x in trouvees:
                if x not in self.charges and all(x is not y[0] for y in self.lances):
                    self.lances.append((x, f, 0))

    def corps(self, instructions, f, prof, principal=False, niveau_fichier=False, classe=None, types=None):
        types = dict(types or {})
        defs = []
        reglages = []

        def vider():
            if defs:
                fo = [d for g, d in defs if g == "f"]
                cl = [d for g, d in defs if g == "c"]
                bouts = []
                if fo:
                    bouts.append("%s (%s)" % (pluriel(len(fo), "fonction"), cp(", ".join(fo), 90)))
                if cl:
                    bouts.append("%s (%s)" % (pluriel(len(cl), "classe"), cp(", ".join(cl), 90)))
                self.ajoute(prof + self.decalage(), "retient", f, defs_ligne[0], "Retient %s. Rien ne s'exécute : c'est du rangement." % " et ".join(bouts))
                del defs[:]
            if reglages:
                self.ajoute(prof + self.decalage(), "reglage", f, reglages[0][0],
                            "Pose %s : %s." % (pluriel(len(reglages), "réglage"), cp(", ".join(r[1] for r in reglages), 120)))
                del reglages[:]

        defs_ligne = [0]
        for i, ins in enumerate(instructions):
            if self.coupe:
                return
            if isinstance(ins, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if niveau_fichier:
                    if reglages:
                        vider()
                    if not defs:
                        defs_ligne[0] = ins.lineno
                    defs.append(("f", ins.name))
                continue
            if isinstance(ins, ast.ClassDef):
                if niveau_fichier:
                    if reglages:
                        vider()
                    if not defs:
                        defs_ligne[0] = ins.lineno
                    defs.append(("c", ins.name))
                continue
            if isinstance(ins, ast.Expr) and isinstance(ins.value, ast.Constant) and isinstance(ins.value.value, str):
                continue    # un texte de documentation
            if niveau_fichier and isinstance(ins, (ast.Assign, ast.AnnAssign)) and not self.contient_appel(ins):
                if defs:
                    vider()
                noms = [texte_de(t, f.source) for t in (ins.targets if isinstance(ins, ast.Assign) else [ins.target])]
                reglages.append((ins.lineno, cp(" = ".join(noms), 40)))
                continue
            vider()
            self.instruction(ins, f, prof, principal, classe, types)
        vider()

    @staticmethod
    def contient_appel(noeud):
        for n in ast.walk(noeud):
            if isinstance(n, (ast.Call, ast.Await)):
                return True
        return False

    def instruction(self, ins, f, prof, principal, classe, types):
        p = prof + self.decalage()
        if isinstance(ins, (ast.Import, ast.ImportFrom)):
            self.un_import(ins, f, p)
            return
        if isinstance(ins, ast.If):
            cond = texte_de(ins.test, f.source)
            if "__name__" in cond and "__main__" in cond:
                if principal:
                    self.ajoute(p, "main", f, ins.lineno, "Ce fichier est bien celui qu'on a lancé : le bloc « if __name__ == \"__main__\" » s'exécute.", cp(cond))
                    self.corps(ins.body, f, prof + 1, principal, classe=classe, types=types)
                else:
                    self.ajoute(p, "saute", f, ins.lineno, "Bloc « if __name__ == \"__main__\" » ignoré : ce fichier est importé, il n'est pas celui qu'on a lancé.")
                return
            if "TYPE_CHECKING" in cond:
                return
            self.appels(ins.test, f, prof, classe, types)
            self.bloc(ins.body, f, prof, ins.lineno, "Si %s :" % cp(cond, 80), principal, classe, types)
            if ins.orelse:
                self.bloc(ins.orelse, f, prof, ins.orelse[0].lineno, "Sinon (si « %s » est faux) :" % cp(cond, 60), principal, classe, types)
            return
        if isinstance(ins, (ast.For, ast.AsyncFor)):
            self.appels(ins.iter, f, prof, classe, types)
            self.bloc(ins.body, f, prof, ins.lineno, "Pour chaque %s de %s (boucle) :" % (cp(texte_de(ins.target, f.source), 30), cp(texte_de(ins.iter, f.source), 60)), principal, classe, types)
            return
        if isinstance(ins, ast.While):
            self.appels(ins.test, f, prof, classe, types)
            self.bloc(ins.body, f, prof, ins.lineno, "Tant que %s (boucle) :" % cp(texte_de(ins.test, f.source), 70), principal, classe, types)
            return
        if isinstance(ins, ast.Try) or ins.__class__.__name__ == "TryStar":
            self.corps(ins.body, f, prof, principal, classe=classe, types=types)
            for h in ins.handlers:
                quoi = texte_de(h.type, f.source) if h.type is not None else "une erreur"
                self.bloc(h.body, f, prof, h.lineno, "En cas d'erreur (%s) :" % cp(quoi, 60), principal, classe, types)
            if ins.orelse:
                self.corps(ins.orelse, f, prof, principal, classe=classe, types=types)
            if ins.finalbody:
                self.bloc(ins.finalbody, f, prof, ins.finalbody[0].lineno, "Dans tous les cas, pour finir :", principal, classe, types)
            return
        if isinstance(ins, (ast.With, ast.AsyncWith)):
            for it in ins.items:
                self.appels(it.context_expr, f, prof, classe, types)
            self.corps(ins.body, f, prof, principal, classe=classe, types=types)
            return
        if ins.__class__.__name__ == "Match":
            self.appels(ins.subject, f, prof, classe, types)
            for cas in ins.cases:
                self.bloc(cas.body, f, prof, cas.body[0].lineno, "Selon le cas %s :" % cp(texte_de(cas.pattern, f.source), 50), principal, classe, types)
            return
        if isinstance(ins, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        # une instruction ordinaire : on suit les appels qu'elle contient
        if isinstance(ins, ast.Assign) and len(ins.targets) == 1 and isinstance(ins.targets[0], ast.Name) and isinstance(ins.value, ast.Call):
            c = self.p.cible_appel(f, ins.value, classe, types)
            if c and c[1].genre == "c":
                types[ins.targets[0].id] = (c[0], c[1])
        self.appels(ins, f, prof, classe, types)

    def bloc(self, instructions, f, prof, ligne, annonce, principal, classe, types):
        """Un bloc conditionnel : son annonce n'est écrite que s'il contient quelque chose à montrer."""
        marque = [False, prof + self.decalage(), f, ligne, annonce, ""]
        self.attente.append(marque)
        self.ecran = None
        self.corps(instructions, f, prof, principal, classe=classe, types=types)
        self.attente.pop()
        self.ecran = None

    def un_import(self, ins, f, p):
        imp = None
        for x in f.imports:
            if x["noeud"] is ins:
                imp = x
                break
        if imp is None:
            imp = self.p.decrire_import(f, ins)
        for cible in imp["cibles"]:
            symboles = [s for s in cible["symboles"]]
            pris = (" Il y prend : %s." % cp(", ".join(symboles), 100)) if symboles else ""
            nouveaux = [c for c in cible["chaine"] if c not in self.charges]
            if not cible["chaine"]:
                self.ajoute(p, "lib", f, ins.lineno, "Va chercher « %s » : c'est un dossier du projet, sans fichier à exécuter.%s" % (cible["module"], pris), imp["code"])
                continue
            dernier = cible["chaine"][-1]
            if not nouveaux:
                if dernier in self.en_cours and dernier is not f:
                    self.ajoute(p, "deja", f, ins.lineno, "Va chercher dans %s, qui est lui-même en cours de chargement : deux fichiers s'importent l'un l'autre.%s" % (dernier.rel, pris), imp["code"])
                else:
                    self.ajoute(p, "deja", f, ins.lineno, "Va chercher dans %s, déjà chargé : rien n'est réexécuté.%s" % (dernier.rel, pris), imp["code"])
                continue
            for c in cible["chaine"]:
                if c in self.charges:
                    continue
                if c.rel.endswith("__init__.py") and c.arbre is not None and not [x for x in c.arbre.body if not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant))]:
                    self.charges.append(c)
                    self.ajoute(p, "deja", f, ins.lineno, "Passe d'abord par %s, le fichier d'accueil du dossier : il est vide, rien ne s'exécute." % c.rel, imp["code"] if c is dernier else "")
                    continue
                role = " (le fichier d'accueil du dossier)" if c.rel.endswith("__init__.py") and c is not dernier else ""
                self.ajoute(p, "ouvre", f, ins.lineno, "Va chercher dans %s%s : Python l'exécute de haut en bas, pour la première fois.%s" % (c.rel, role, pris if c is dernier else ""), imp["code"])
                self.module(c, p + 1)
                self.ajoute(p, "retour", f, ins.lineno, "Retour dans %s, à la ligne suivante." % f.rel)
        if imp["libs"]:
            groupes = []
            alerte = False
            facultatif = ins.lineno in f.proteges
            for lib in imp["libs"]:
                fam, desc, present = self.p.famille(lib)
                etat = "" if present else (" — absente, mais un repli est prévu juste après" if facultatif else " — ABSENTE de ce Python")
                if fam == "bloomberg":
                    alerte = True
                    etat += " — demande un accès Bloomberg"
                if not present and not facultatif:
                    alerte = True
                groupes.append("%s (%s)%s" % (lib, desc, etat))
            verbe = "Essaie de charger" if facultatif else "Charge"
            self.ajoute(p, "lib", f, ins.lineno, "%s %s : %s." % (verbe, "la bibliothèque" if len(groupes) == 1 else "les bibliothèques", " ; ".join(groupes)), imp["code"], alerte=alerte)

    def appels(self, noeud, f, prof, classe, types):
        """Suit, dans l'ordre où Python les exécute, les appels contenus dans un morceau de code."""
        for appel in self.dans_l_ordre(noeud):
            if self.coupe:
                return
            p = prof + self.decalage()
            code = cp(texte_de(appel, f.source), 150)
            rep = self.p.repere(f, appel)
            cible = self.p.cible_appel(f, appel, classe, types)
            # une fonction du projet donnée en argument (à un bouton, une tâche parallèle, un « apply ») : elle sera appelée plus tard
            for a in list(appel.args) + [k.value for k in appel.keywords]:
                if isinstance(a, (ast.Name, ast.Attribute)):
                    r = self.p.cible_appel(f, ast.Call(func=a, args=[], keywords=[]), classe, types)
                    if r and r[2] and r[1].genre == "f":
                        self.entrer(f, appel.lineno, r[0], r[1], True, p, code, confie=cp(chemin_pointe(appel.func) or "un autre morceau de code", 40))
            if cible and cible[2] and not (rep and rep[0] == "ecran"):
                self.entrer(f, appel.lineno, cible[0], cible[1], True, p, code)
                continue
            if rep and rep[0] == "ecran":
                if self.ecran is not None and self.ecran.prof == p and self.ecran.fichier is f:
                    self.ecran.note = str(int(self.ecran.note or "1") + 1)
                    continue
                self.ecran = self.ajoute(p, "ecran", f, appel.lineno, "Affiche dans la page (Streamlit).", code, note="1")
                continue
            if rep:
                alerte = rep[0] == "bloomberg"
                self.ajoute(p, rep[0], f, appel.lineno, rep[1][0].upper() + rep[1][1:] + (" — demande un accès Bloomberg." if alerte else "."), code, alerte=alerte)
                if rep[0] == "lance":
                    cibles = [c for l, c in f.litteraux_py]
                    proches = [c for l, c in f.litteraux_py if abs(l - appel.lineno) <= 12]
                    for c in (proches or cibles)[:3]:
                        self.ajoute(p, "lance", f, appel.lineno, "Le programme démarré est %s : son déroulé est détaillé plus bas." % c.rel)
                        self.lances.append((c, f, appel.lineno))
                continue
            if not cible:
                continue
            cf, cd, sur = cible
            self.entrer(f, appel.lineno, cf, cd, sur, p, code)

    def entrer(self, f, ligne, cf, cd, sur, p, code, confie=None):
        """Une fonction, une classe ou une méthode du projet est appelée : on entre dedans."""
        doute = "" if sur else " (probablement)"
        ou = "dans ce même fichier" if cf is f else "dans %s" % cf.rel
        if cd.genre == "c":
            init = self.p.methode(cf, cd.nom, "__init__")
            texte = "Fabrique un objet %s%s (classe définie %s, ligne %d)." % (cd.nom, doute, ou, cd.ligne)
            if not init:
                self.ajoute(p, "appel", f, ligne, texte, code)
                return
            cf, cd = init
            cle = (cf.rel, cd.complet)
            texte += " Son constructeur __init__ s'exécute."
        else:
            cle = (cf.rel, cd.complet)
            quoi = "la méthode" if cd.classe else "la fonction"
            if confie:
                texte = "Confie %s %s à %s : elle sera appelée plus tard, par lui. Elle est définie %s (ligne %d)." % (quoi, cd.complet, confie, ou, cd.ligne)
            else:
                texte = "Appelle %s %s%s, définie %s (ligne %d)." % (quoi, cd.complet, doute, ou, cd.ligne)
        if cd.doc:
            texte += " Son rôle, d'après son auteur : « %s »" % cd.doc
        if cle in self.deja:
            self.ajoute(p, "appel", f, ligne, texte, code, note="déjà détaillée à l'étape %d" % self.deja[cle])
            return
        if len(self.pile_fonctions) >= self.profondeur or cle in self.pile_fonctions:
            self.ajoute(p, "appel", f, ligne, texte, code, note="non détaillée ici (trop profond, ou elle s'appelle elle-même)")
            return
        e = self.ajoute(p, "appel", f, ligne, texte, code)
        if e is None:
            return
        self.deja[cle] = e.n
        self.pile_fonctions.append(cle)
        garde = self.attente
        self.attente = []
        avant = len(self.etapes)
        self.corps(cd.noeud.body, cf, p + 1, classe=cd.classe)
        if len(self.etapes) == avant:
            e.note = "elle ne passe par aucune autre fonction du projet"
        elif cf is not f:
            self.ajoute(p, "retour", f, ligne, "Retour dans %s." % f.rel)
        self.attente = garde
        self.pile_fonctions.pop()

    def dans_l_ordre(self, noeud):
        """Les appels d'un morceau de code, arguments d'abord (c'est l'ordre réel d'exécution)."""
        if isinstance(noeud, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        for enfant in ast.iter_child_nodes(noeud):
            for x in self.dans_l_ordre(enfant):
                yield x
        if isinstance(noeud, ast.Call):
            yield noeud


# ------------------------------------------------------------------------------------------
# L'exécution suivie : le projet est réellement lancé, et on note ses passages
# ------------------------------------------------------------------------------------------

class Faux(object):
    """Doublure d'une bibliothèque absente : tout ce qu'on lui demande « marche », et ne rend rien."""
    __slots__ = ("_nom",)

    def __init__(self, nom="donnée simulée"):
        object.__setattr__(self, "_nom", nom)

    def __getattr__(self, nom):
        if nom.startswith("__") and nom.endswith("__"):
            raise AttributeError(nom)
        return Faux(object.__getattribute__(self, "_nom") + "." + nom)

    def __setattr__(self, nom, valeur):
        pass

    def __call__(self, *a, **k):
        nom = object.__getattribute__(self, "_nom")
        suivi = Faux.suivi
        fam = BIBLIOTHEQUES.get(nom.split(".")[0], ("",))[0]
        if suivi is not None and suivi.actif and (fam in ("bloomberg", "marche") or ("(" not in nom and "[" not in nom)):
            try:
                rel, ligne, prof = suivi.ici(1)
                if rel and (rel, ligne) not in suivi.vus_faux:
                    suivi.vus_faux.add((rel, ligne))
                    code = linecache.getline(suivi.p.par_rel[rel].chemin, ligne).strip()
                    if fam in ("bloomberg", "marche"):
                        suivi.note("bloomberg", prof, rel, ligne, "S'adresse à Bloomberg (%s) : bibliothèque simulée, aucune donnée n'est rendue." % nom, code, alerte=True)
                    else:
                        suivi.note("appel", prof, rel, ligne, "Appelle %s : bibliothèque simulée, rien n'est rendu." % nom, code, alerte=True)
            except Exception:
                pass
        return Faux(nom + "()")
    suivi = None

    def __mro_entries__(self, bases):
        return (object,)

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0

    def __bool__(self):
        return True
    __nonzero__ = __bool__

    def __getitem__(self, cle):
        return Faux(object.__getattribute__(self, "_nom") + "[]")

    def __setitem__(self, cle, valeur):
        pass

    def __contains__(self, x):
        return False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __repr__(self):
        return "<simulé : %s>" % object.__getattribute__(self, "_nom")
    __str__ = __repr__

    def __int__(self):
        return 0

    def __float__(self):
        return 0.0

    def __index__(self):
        return 0

    def __eq__(self, autre):
        return False

    def __ne__(self, autre):
        return True

    def __hash__(self):
        return id(self)

    def _op(self, *a):
        return Faux(object.__getattribute__(self, "_nom"))
    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _op
    __floordiv__ = __mod__ = __pow__ = __and__ = __or__ = __neg__ = __pos__ = __invert__ = _op
    __lt__ = __le__ = __gt__ = __ge__ = lambda self, autre: False


class ChercheurFaux(object):
    """Fournit une doublure quand un import échoue (ou pour les noms demandés avec --simuler=a,b)."""

    def __init__(self, suivi, forces, seulement=False):
        self.suivi = suivi
        self.forces = set(forces)
        self.seulement = seulement      # placé en tête : ne répond que pour les noms forcés

    def find_spec(self, nom, chemin=None, cible=None):
        tete = nom.split(".")[0]
        if self.suivi.projet_a(tete) or not self.suivi.actif:
            return None
        if tete in self.forces:
            return importlib.util.spec_from_loader(nom, self, is_package=True)
        if self.seulement:
            return None
        # Qui demande cet import ? Une bibliothèque essaie souvent des imports facultatifs : on la laisse faire.
        c = sys._getframe(1)
        garde = 0
        while c is not None and garde < 80:
            fichier = c.f_code.co_filename
            if not (fichier.startswith("<frozen") or "importlib" in fichier or fichier == __file__):
                break
            c = c.f_back
            garde += 1
        if c is None:
            return None
        rel = self.suivi.rel(c.f_code.co_filename)
        if not rel or c.f_lineno in self.suivi.p.par_rel[rel].proteges:
            return None
        return importlib.util.spec_from_loader(nom, self, is_package=True)

    def create_module(self, spec):
        import types
        suivi = self.suivi

        class ModuleFaux(types.ModuleType):
            def __getattr__(self, nom):
                if nom.startswith("__") and nom.endswith("__"):
                    raise AttributeError(nom)
                return Faux(self.__name__ + "." + nom)

        m = ModuleFaux(spec.name)
        m.__path__ = []
        m.__all__ = []
        suivi.simules.setdefault(spec.name.split(".")[0], 0)
        suivi.simules[spec.name.split(".")[0]] += 1
        return m

    def exec_module(self, module):
        pass


class ProcessusFaux(object):
    """Ce que reçoit le projet quand il croit avoir lancé « streamlit run » dans un autre programme."""
    returncode = 0
    pid = 0
    stdout = None
    stderr = None
    args = ()

    def wait(self, *a, **k):
        return 0

    def poll(self):
        return 0

    def communicate(self, *a, **k):
        return (b"", b"")

    def kill(self):
        pass
    terminate = kill

    def check_returncode(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Suivi(object):
    """Lance le fichier de départ et note chaque passage dans un fichier du projet."""

    MAX_EVENEMENTS = 20000
    MAX_PAR_FONCTION = 12

    def __init__(self, projet, simuler=None, arguments=None, duree=0):
        self.p = projet
        self.ev = []                     # (genre, prof, fichier rel, ligne, texte, code, alerte)
        self.local = threading.local()
        self.cache = {}
        self.compte = {}
        self.total = {}
        self.fichiers = []               # ordre réel d'exécution des fichiers du projet
        self.simules = {}
        self.forces = list(simuler or [])
        self.simuler = simuler is not None
        self.tout_simuler = self.simuler
        self.arguments = arguments or []
        self.duree = duree
        self.fin = None                  # (genre, phrase, détail)
        self.pile_erreur = []
        self.actif = False
        self.occupe = False
        self.prof_principal = 0
        self.coupe = False
        self.vus_ouverts = set()
        self.vus_reseau = set()
        self.vus_faux = set()
        self.libs_vues = set()
        self.racines_projet = {f.rel.split("/")[0].replace(".py", "") for f in projet.fichiers.values()}
        self.prefixes_ignores = tuple(os.path.normcase(os.path.abspath(x)) for x in {sys.prefix, sys.base_prefix, sys.exec_prefix, os.path.dirname(os.__file__)})

    def projet_a(self, tete):
        return tete in self.racines_projet

    def rel(self, nom_fichier):
        r = self.cache.get(nom_fichier, 0)
        if r == 0:
            f = self.p.fichiers.get(Projet.cle(nom_fichier)) if nom_fichier and not nom_fichier.startswith("<") else None
            r = f.rel if f else None
            self.cache[nom_fichier] = r
        return r

    def etat(self):
        e = self.local
        if not hasattr(e, "prof"):
            e.principal = threading.current_thread() is threading.main_thread()
            e.prof = 0 if e.principal else self.prof_principal
            e.muet = None
            e.gens = set()
        return e

    def note(self, genre, prof, rel, ligne, texte, code="", alerte=False):
        if len(self.ev) >= self.MAX_EVENEMENTS:
            self.coupe = True
            return
        self.ev.append((genre, prof, rel, ligne, texte, code, alerte))

    def appelant(self, cadre):
        c = cadre.f_back
        garde = 0
        while c is not None and garde < 400:
            r = self.rel(c.f_code.co_filename)
            if r:
                return r, c.f_lineno
            c = c.f_back
            garde += 1
        return None, 0

    # -- le traceur ---------------------------------------------------------------------------------

    def trace(self, cadre, evenement, arg):
        if evenement != "call" or not self.actif:
            return None
        code = cadre.f_code
        rel = self.rel(code.co_filename)
        if rel is None:
            return None
        try:
            cadre.f_trace_lines = False
        except Exception:
            pass
        e = self.etat()
        nom = code.co_name
        e.prof += 1
        if e.principal:
            self.prof_principal = e.prof
        if e.muet is not None:
            return self.sortie
        if nom == "<module>":
            par, ligne = self.appelant(cadre)
            if rel not in self.fichiers:
                self.fichiers.append(rel)
            if par:
                self.note("ouvre", e.prof - 1, par, ligne, "Va chercher dans %s : Python l'exécute de haut en bas." % rel, linecache.getline(self.p.par_rel[par].chemin, ligne).strip())
            else:
                self.note("depart", 0, rel, 1, "Python ouvre %s et l'exécute de haut en bas." % rel)
            return self.sortie
        if nom.startswith("<") or not (code.co_flags & CO_NEWLOCALS):
            return self.sortie              # une classe en cours de définition, une compréhension, un lambda
        if code.co_flags & CO_GENERATEUR:
            if id(cadre) in e.gens:
                return self.sortie
            e.gens.add(id(cadre))
        complet = getattr(code, "co_qualname", None) or nom
        if complet == nom and "self" in cadre.f_locals:
            try:
                complet = type(cadre.f_locals["self"]).__name__ + "." + nom
            except Exception:
                pass
        complet = complet.replace(".<locals>.", " › ")
        cle = (rel, complet)
        self.total[cle] = self.total.get(cle, 0) + 1
        n = self.compte.get(cle, 0) + 1
        self.compte[cle] = n
        if n > self.MAX_PAR_FONCTION:
            e.muet = e.prof
            return self.sortie
        par, ligne = self.appelant(cadre)
        ou = "dans ce même fichier" if par == rel else "dans %s" % rel
        if par:
            texte = "Appelle %s, définie %s (ligne %d)." % (complet, ou, code.co_firstlineno)
            src = linecache.getline(self.p.par_rel[par].chemin, ligne).strip()
            self.note("appel", e.prof - 1, par, ligne, texte, src)
        else:
            qui = "Dans une tâche parallèle, Python appelle" if not e.principal else "Une bibliothèque appelle"
            self.note("appel", e.prof - 1, rel, code.co_firstlineno, "%s %s, définie dans %s (ligne %d)." % (qui, complet, rel, code.co_firstlineno))
        return self.sortie

    def sortie(self, cadre, evenement, arg):
        if evenement == "return":
            e = self.etat()
            if e.muet is not None and e.prof <= e.muet:
                e.muet = None
            e.prof = max(0, e.prof - 1)
            if e.principal:
                self.prof_principal = e.prof
        return self.sortie

    # -- les guetteurs : fichiers ouverts, programmes lancés, connexions ------------------------------

    def ici(self, saut=2):
        """Le fichier du projet et la ligne d'où part l'action en cours."""
        try:
            c = sys._getframe(saut)
        except Exception:
            return None, 0, 0
        garde = 0
        while c is not None and garde < 400:
            r = self.rel(c.f_code.co_filename)
            if r:
                return r, c.f_lineno, self.etat().prof
            c = c.f_back
            garde += 1
        return None, 0, 0

    def guetteur(self, evenement, args):
        if not self.actif or self.occupe:
            return
        self.occupe = True
        try:
            self.guetter(evenement, args)
        except Exception:
            pass
        finally:
            self.occupe = False

    def guetter(self, evenement, args):
        if evenement == "open":
            chemin, mode = args[0], args[1]
            if not isinstance(chemin, str) or not mode:
                return
            norme = os.path.normcase(os.path.abspath(chemin))
            if norme.endswith((".py", ".pyc", ".pyd", ".so", ".dll", ".pth")) or "__pycache__" in norme or "site-packages" in norme:
                return
            if norme.startswith(self.prefixes_ignores) or os.path.isdir(norme):
                return
            ecrit = any(c in mode for c in "wax+")
            cle = (norme, ecrit)
            if cle in self.vus_ouverts:
                return
            self.vus_ouverts.add(cle)
            rel, ligne, prof = self.ici()
            if rel is None:
                return
            code = linecache.getline(self.p.par_rel[rel].chemin, ligne).strip()
            existe = os.path.exists(chemin)
            court = os.path.relpath(norme, self.p.racine) if norme.startswith(os.path.normcase(self.p.racine)) else chemin
            if ecrit:
                self.note("ecrit", prof, rel, ligne, "Écrit dans le fichier %s." % court, code)
            else:
                self.note("lit", prof, rel, ligne, "Ouvre le fichier %s%s." % (court, "" if existe else " — INTROUVABLE"), code, alerte=not existe)
        elif evenement in ("subprocess.Popen", "os.system"):
            rel, ligne, prof = self.ici()
            if rel is None:
                return
            cmd = args[1] if evenement == "subprocess.Popen" else args[0]
            if isinstance(cmd, (list, tuple)):
                cmd = " ".join(str(x) for x in cmd)
            if isinstance(cmd, bytes):
                cmd = cmd.decode("utf-8", "replace")
            self.note("lance", prof, rel, ligne, "Lance un autre programme : %s" % cp(cmd, 160))
        elif evenement in ("socket.connect", "socket.getaddrinfo"):
            cible = args[1] if evenement == "socket.connect" else (args[0], args[1])
            if isinstance(cible, tuple) and len(cible) >= 2:
                cible = "%s:%s" % (cible[0], cible[1])
            cible = str(cible)
            if cible in self.vus_reseau or cible.startswith(("127.0.0.1", "localhost", "::1", "None")):
                return
            self.vus_reseau.add(cible)
            rel, ligne, prof = self.ici()
            if rel:
                self.note("web", prof, rel, ligne, "Tente de joindre, par le réseau : %s" % cp(cible, 120))
        elif evenement == "sqlite3.connect":
            rel, ligne, prof = self.ici()
            if rel:
                self.note("base", prof, rel, ligne, "Ouvre la base de données locale %s." % cp(args[0], 120))

    # -- Streamlit : exécuter la page ici, au lieu de démarrer un serveur -----------------------------

    def script_streamlit(self, commande):
        """Dans « streamlit run app.py … », retrouve app.py."""
        if isinstance(commande, (bytes, str)):
            if isinstance(commande, bytes):
                commande = commande.decode("utf-8", "replace")
            import shlex
            try:
                mots = shlex.split(commande, posix=(os.name != "nt"))
            except ValueError:
                mots = commande.split()
        else:
            mots = [str(x) for x in commande]
        mots = [m.strip("\"'") for m in mots]
        if not any("streamlit" in os.path.basename(m).lower() for m in mots[:4]) or "run" not in mots:
            return None
        apres = mots[mots.index("run") + 1:]
        for m in apres:
            if m.endswith(".py"):
                return m
        return None

    def jouer_page(self, script, origine):
        chemin = os.path.abspath(script)
        rel, ligne, prof = self.ici()
        if not os.path.isfile(chemin):
            self.note("lance", prof, rel or self.p.depart.rel, ligne, "Demande à Streamlit d'ouvrir %s, qui est introuvable." % script, alerte=True)
            return
        self.note("lance", prof, rel or self.p.depart.rel, ligne,
                  "Démarre l'application Streamlit sur %s (%s). Pour l'observer, sa page est exécutée ici une fois, sans ouvrir le navigateur." % (os.path.relpath(chemin, self.p.racine).replace(os.sep, "/"), origine))
        ancien_argv, ancien_chemin = sys.argv[:], sys.path[:]
        sys.argv = [chemin]
        sys.path.insert(0, os.path.dirname(chemin))
        try:
            runpy.run_path(chemin, run_name="__main__")
        finally:
            sys.argv, sys.path[:] = ancien_argv, ancien_chemin

    def detourner(self):
        import builtins
        import subprocess
        suivi = self
        vrai_import = builtins.__import__

        def importer(nom, globals=None, locals=None, fromlist=(), level=0):
            if suivi.actif and level == 0 and not suivi.occupe:
                tete = nom.split(".")[0]
                if tete not in suivi.libs_vues and not suivi.projet_a(tete):
                    try:
                        c = sys._getframe(1)
                        rel = suivi.rel(c.f_code.co_filename)
                        if rel:
                            suivi.libs_vues.add(tete)
                            suivi.occupe = True
                            try:
                                fam, desc, present = suivi.p.famille(tete)
                                code = linecache.getline(c.f_code.co_filename, c.f_lineno).strip()
                            finally:
                                suivi.occupe = False
                            if "import" not in code:
                                return vrai_import(nom, globals, locals, fromlist, level)
                            facultatif = c.f_lineno in suivi.p.par_rel[rel].proteges
                            etat = "" if present else (" — absente, mais un repli est prévu juste après" if facultatif else " — ABSENTE de ce Python")
                            if fam == "bloomberg":
                                etat += " — demande un accès Bloomberg"
                            suivi.note("lib", suivi.etat().prof, rel, c.f_lineno, "%s la bibliothèque %s (%s)%s." % ("Essaie de charger" if facultatif else "Charge", tete, desc, etat), code,
                                       alerte=(fam == "bloomberg" or (not present and not facultatif)))
                    except Exception:
                        suivi.occupe = False
            return vrai_import(nom, globals, locals, fromlist, level)
        builtins.__import__ = importer

        def enrobe(nom):
            vrai = getattr(subprocess, nom)

            def faux(*a, **k):
                cmd = a[0] if a else k.get("args")
                script = suivi.script_streamlit(cmd) if cmd is not None and suivi.actif else None
                if script is None:
                    return vrai(*a, **k)
                suivi.jouer_page(os.path.join(k.get("cwd") or os.getcwd(), script) if not os.path.isabs(script) else script, "par un sous-programme")
                if nom == "run":
                    return subprocess.CompletedProcess(cmd, 0, b"", b"")
                if nom == "check_output":
                    return b""
                return 0
            faux.__name__ = nom
            setattr(subprocess, nom, faux)

        for nom in ("run", "call", "check_call", "check_output"):
            enrobe(nom)

        VraiPopen = subprocess.Popen

        class PopenSuivi(VraiPopen):
            def __new__(cls, *a, **k):
                cmd = a[0] if a else k.get("args")
                script = suivi.script_streamlit(cmd) if cmd is not None and suivi.actif else None
                if script is None:
                    return VraiPopen.__new__(cls)
                suivi.jouer_page(os.path.join(k.get("cwd") or os.getcwd(), script) if not os.path.isabs(script) else script, "par un sous-programme")
                return ProcessusFaux()
        PopenSuivi.__name__ = "Popen"
        subprocess.Popen = PopenSuivi

        vrai_system = os.system

        def system(cmd):
            script = suivi.script_streamlit(cmd) if suivi.actif else None
            if script is None:
                return vrai_system(cmd)
            suivi.jouer_page(script, "par une commande")
            return 0
        os.system = system

        # « from streamlit.web import cli ; cli.main() » : même détour, si Streamlit est installé
        try:
            if any("streamlit" in x.ext for x in self.p.fichiers.values()) and importlib.util.find_spec("streamlit") is not None:
                # exécutée hors de son serveur, une page Streamlit répète le même avertissement à chaque affichage : on ne garde que ses erreurs
                import streamlit.logger as journal_st
                vrai_niveau = journal_st.set_log_level
                journal_st.set_log_level = lambda niveau: vrai_niveau("ERROR")
                vrai_niveau("ERROR")
                from streamlit.web import cli as stcli
                from streamlit.web import bootstrap as stboot

                def main_detourne(*a, **k):
                    script = suivi.script_streamlit(sys.argv)
                    if script:
                        suivi.jouer_page(script, "depuis Python")
                    return 0

                def run_detourne(main_script_path, *a, **k):
                    suivi.jouer_page(main_script_path, "depuis Python")
                stcli.main = main_detourne
                stboot.run = run_detourne
        except Exception:
            pass

    # -- le lancement ----------------------------------------------------------------------------------

    def lancer(self):
        depart = self.p.depart.chemin
        if self.simuler:
            if self.forces:
                sys.meta_path.insert(0, ChercheurFaux(self, self.forces, seulement=True))
                for nom in list(sys.modules):
                    if nom.split(".")[0] in self.forces:
                        del sys.modules[nom]
            sys.meta_path.append(ChercheurFaux(self, self.forces))
        Faux.suivi = self
        self.detourner()
        if hasattr(sys, "addaudithook"):
            sys.addaudithook(self.guetteur)
        ancien_argv, ancien_chemin, ancien_dossier = sys.argv[:], sys.path[:], os.getcwd()
        sys.argv = [depart] + list(self.arguments)
        sys.path[0] = os.path.dirname(depart)
        for d in self.p.bases:           # comme le fait PyCharm : le dossier du projet (et src/) sont aussi des lieux de recherche
            if d not in sys.path:
                sys.path.append(d)
        minuteur = None
        if self.duree and self.duree > 0:
            import _thread
            minuteur = threading.Timer(self.duree, _thread.interrupt_main)
            minuteur.daemon = True
            minuteur.start()
        self.actif = True
        threading.settrace(self.trace)
        sys.settrace(self.trace)
        try:
            runpy.run_path(depart, run_name="__main__")
            self.fin = ("ok", "Le programme est allé jusqu'au bout, sans erreur.", "")
        except SystemExit as e:
            code = e.code
            if code in (None, 0):
                self.fin = ("ok", "Le programme s'est terminé de lui-même, normalement.", "")
            else:
                self.fin = ("arret", "Le programme s'est arrêté de lui-même en signalant un problème.", str(code))
        except KeyboardInterrupt:
            self.fin = ("arret", "Le programme a été interrompu (Ctrl+C, ou durée maximale atteinte).", "")
            self.pile_erreur = self.pile(sys.exc_info()[2])
        except BaseException as e:
            sys.settrace(None)
            self.actif = False
            nom = type(e).__name__
            if nom in ("StopException", "RerunException"):
                self.fin = ("ok", "La page s'est arrêtée volontairement (st.stop ou rechargement demandé).", "")
            else:
                self.fin = ("erreur", expliquer_erreur(e, self), "%s: %s" % (nom, cp(e, 400)))
            self.pile_erreur = self.pile(sys.exc_info()[2])
        finally:
            sys.settrace(None)
            threading.settrace(None)
            self.actif = False
            if minuteur:
                minuteur.cancel()
            sys.argv, sys.path[:] = ancien_argv, ancien_chemin
            try:
                os.chdir(ancien_dossier)
            except OSError:
                pass
        return self

    def compacter(self):
        """Fusionne les passages identiques qui se suivent : (genre, prof, rel, ligne, texte, code, alerte, fois)."""
        out = []
        for ev in self.ev:
            if out and tuple(out[-1][:5]) == tuple(ev[:5]):
                out[-1][7] += 1
            else:
                out.append(list(ev) + [1])
        return out

    def pile(self, tb):
        """Le chemin de l'erreur, réduit aux fichiers du projet (plus le dernier maillon)."""
        out = []
        tous = traceback.extract_tb(tb)
        tous = [c for c in tous if not (c.filename == __file__ or c.filename.startswith("<frozen") or "importlib" in c.filename or c.filename.endswith("runpy.py"))]
        for i, cadre in enumerate(tous):
            rel = self.rel(cadre.filename)
            if rel or i == len(tous) - 1:
                out.append((rel or os.path.basename(os.path.dirname(cadre.filename)) + "/" + os.path.basename(cadre.filename), cadre.lineno, cadre.name, cadre.line or "", bool(rel)))
        return out


def expliquer_erreur(e, suivi=None):
    """Une phrase en français pour l'erreur qui a arrêté le programme."""
    nom = type(e).__name__
    texte = str(e)
    if isinstance(e, ModuleNotFoundError):
        lib = (getattr(e, "name", None) or texte).split(".")[0]
        fam, desc = BIBLIOTHEQUES.get(lib, ("", ""))
        if fam == "bloomberg":
            return "Il manque la bibliothèque « %s » (%s). Sans accès Bloomberg, le programme ne peut pas aller plus loin. Relance avec --simuler pour voir la suite du déroulé." % (lib, desc)
        return "Il manque la bibliothèque « %s » dans ce Python. Soit l'environnement du projet n'est pas activé, soit elle n'y est pas installée. Avec --simuler, elle est remplacée par une doublure." % lib
    if isinstance(e, ImportError):
        return "Un import a échoué : le nom demandé n'existe pas dans le fichier ou la bibliothèque visés."
    if isinstance(e, FileNotFoundError):
        return "Un fichier attendu est introuvable : %s" % cp(getattr(e, "filename", None) or texte, 200)
    if isinstance(e, PermissionError):
        return "Le poste a refusé l'accès à un fichier ou à un programme."
    if nom in ("SSLCertVerificationError", "SSLError") or "CERTIFICATE_VERIFY_FAILED" in texte:
        return "La connexion sécurisée a échoué : le certificat du serveur n'a pas pu être vérifié (certificats de l'entreprise inconnus de Python)."
    if nom == "gaierror" or "getaddrinfo" in texte:
        return "Un nom de serveur n'a pas pu être trouvé : proxy non indiqué à Python, VPN coupé, ou adresse inconnue."
    if isinstance(e, (ConnectionError, TimeoutError)) or "Connect" in nom or "Timeout" in nom or "Proxy" in nom:
        return "Une connexion vers un serveur a échoué (réseau, proxy, ou service non accessible avec tes droits)."
    if suivi is not None and suivi.simules:
        return "Le programme s'est arrêté sur des données simulées (bibliothèque absente remplacée par une doublure vide) : c'est attendu, il attendait de vraies données ici."
    if isinstance(e, KeyError):
        return "Le programme a demandé une clé ou une colonne qui n'existe pas : %s" % cp(texte, 120)
    if isinstance(e, AttributeError):
        return "Le programme a demandé à un objet quelque chose qu'il n'a pas."
    if isinstance(e, NameError):
        return "Le programme utilise un nom qui n'a jamais été défini."
    if isinstance(e, TypeError):
        return "Une opération a reçu une donnée du mauvais genre."
    if isinstance(e, ValueError):
        return "Une valeur n'a pas la forme attendue."
    if isinstance(e, SyntaxError):
        return "Un fichier contient une faute d'écriture : Python ne peut pas le lire."
    return "Le programme s'est arrêté sur une erreur (%s)." % nom


# ------------------------------------------------------------------------------------------
# Les rapports : dans le terminal, et en page HTML
# ------------------------------------------------------------------------------------------

SIGNES = {
    "depart": ">>", "ouvre": "->", "retour": "<-", "deja": "==", "lib": "[]", "appel": "()",
    "retient": "..", "reglage": "..", "main": ">>", "saute": "--", "si": "?:", "bloomberg": "!!",
    "base": "DB", "web": "WW", "lit": "<f", "ecrit": "f>", "lance": ">>", "ecran": "[#]", "mail": "@@",
    "erreur": "!!",
}
NOMS_GENRES = {
    "depart": "départ", "ouvre": "ouvre un fichier", "retour": "retour", "deja": "déjà chargé", "lib": "bibliothèque",
    "appel": "appel", "retient": "rangement", "reglage": "réglage", "main": "bloc principal", "saute": "ignoré",
    "si": "condition", "bloomberg": "Bloomberg", "base": "base de données", "web": "réseau", "lit": "lecture",
    "ecrit": "écriture", "lance": "lancement", "ecran": "affichage", "mail": "courrier", "passe": "confie", "erreur": "erreur",
}


class Bilan(object):
    """Rassemble ce que les rapports ont besoin de savoir."""

    def __init__(self, projet, film, suivi=None, commande=""):
        self.p = projet
        self.film = film
        self.suivi = suivi
        self.commande = commande
        self.ordre = list(film.charges)
        self.jamais = sorted((f for f in projet.fichiers.values() if f not in self.ordre), key=lambda f: f.rel)
        self.libs = {}
        for f in self.ordre:
            for lib, lignes in f.ext.items():
                self.libs.setdefault(lib, []).append((f, lignes))
        self.bloomberg = []
        for f in self.ordre:
            for lib, lignes in f.ext.items():
                if projet.famille(lib)[0] in ("bloomberg", "marche"):
                    self.bloomberg.append((f, lignes[0], "import de %s" % lib, f.ligne(lignes[0])))
            for l, genre, phrase, code, portee in f.reperes:
                if genre == "bloomberg":
                    self.bloomberg.append((f, l, phrase + (" (dans %s)" % portee if portee else " (dès le chargement du fichier)"), code))
        self.bloomberg.sort(key=lambda x: (self.ordre.index(x[0]), x[1]))
        def obligatoire(lib):
            return any(l not in f.proteges for f, lignes in self.libs[lib] for l in lignes)
        self.absentes = sorted(lib for lib in self.libs if not projet.famille(lib)[2] and obligatoire(lib))
        self.facultatives = sorted(lib for lib in self.libs if not projet.famille(lib)[2] and not obligatoire(lib))
        self.fautes = [f for f in projet.fichiers.values() if f.erreur]

    def role(self, f):
        """Le rôle probable d'un fichier, en quelques mots."""
        if f is self.p.depart:
            return "le fichier de départ"
        nom = os.path.basename(f.rel)
        if nom == "__init__.py":
            return "le fichier d'accueil du dossier « %s »" % (os.path.dirname(f.rel) or ".")
        genres = {g for (l, g, ph, c, po) in f.reperes}
        if "bloomberg" in genres:
            return "accès aux données Bloomberg"
        if "base" in genres:
            return "accès à une base de données"
        if "ecran" in genres:
            return "affichage (page Streamlit)"
        bas = nom.lower()
        if any(m in bas for m in ("config", "settings", "constant", "param")):
            return "réglages"
        if any(m in bas for m in ("calc", "comput", "pricer", "pricing", "analytic", "metric", "risk")):
            return "calculs"
        if any(m in bas for m in ("loader", "load_", "source", "repository", "dao", "fetch", "reader")) and "ecran" not in genres:
            return "chargement des données"
        if any(m in bas for m in ("util", "helper", "tools", "outil", "common")):
            return "fonctions utilitaires"
        if any(m in bas for m in ("model", "modele", "schema", "entity")):
            return "définitions (classes)"
        if "web" in genres:
            return "échanges avec un service web"
        if "lit" in genres or "ecrit" in genres:
            return "lecture ou écriture de fichiers"
        nb_c = len([d for d in f.defs.values() if d.genre == "c"])
        nb_f = len([d for d in f.defs.values() if d.genre == "f"])
        if nb_c and nb_c >= nb_f:
            return "définitions (classes)"
        if nb_f:
            return "des fonctions"
        return "code exécuté au chargement"

    def phrases(self):
        """Le résumé en quelques lignes."""
        p = self.p
        out = []
        out.append("Le lancement part de %s." % p.depart.rel)
        autres = [f for f in self.ordre if f is not p.depart]
        out.append("Il met en jeu %s du projet (sur %d) et %s." % (
            pluriel(len(self.ordre), "fichier"), len(p.fichiers), pluriel(len(self.libs), "bibliothèque extérieure", "bibliothèques extérieures")))
        if autres:
            out.append("Ordre d'entrée en scène : %s." % cp(" puis ".join(f.rel for f in self.ordre), 420))
        if self.bloomberg:
            f0, l0 = self.bloomberg[0][0], self.bloomberg[0][1]
            charge = [x for x in self.bloomberg if "dès le chargement" in x[2] or x[2].startswith("import")]
            out.append("Bloomberg intervient dans %s ; première rencontre : %s, ligne %d." % (
                pluriel(len({x[0].rel for x in self.bloomberg}), "fichier"), f0.rel, l0))
        else:
            out.append("Aucun appel à Bloomberg repéré sur ce chemin.")
        if self.absentes:
            out.append("Bibliothèques absentes de ce Python : %s." % ", ".join(self.absentes))
        if self.fautes:
            out.append("Fichiers illisibles (faute d'écriture) : %s." % ", ".join(f.rel + ("" if f in self.ordre else " (non utilisé par ce lancement)") for f in self.fautes))
        return out


def arbre_imports(bilan):
    """Qui va chercher quoi chez qui, en arbre."""
    lignes = []
    vus = set()

    def descend(f, prof):
        marque = " (déjà montré plus haut)" if f.rel in vus else ""
        lignes.append((prof, f.rel, bilan.role(f), marque))
        if f.rel in vus:
            return
        vus.add(f.rel)
        cibles = []
        for imp in f.imports:
            for c in imp["cibles"]:
                for x in c["chaine"]:
                    if x is not f and x not in cibles:
                        cibles.append(x)
        for l, c in f.litteraux_py:
            if c not in cibles:
                cibles.append(c)
        for c in cibles:
            descend(c, prof + 1)

    descend(bilan.p.depart, 0)
    return lignes


def rapport_terminal(bilan, max_lignes=70):
    p = bilan.p
    out = []
    regle = "=" * 78
    out.append(regle)
    out.append("CARTE DU PROJET : %s" % os.path.basename(p.racine))
    out.append(regle)
    for ph in bilan.phrases():
        if not ph.startswith("Ordre d'entrée"):
            out.append("  " + ph)
    out.append("")
    out.append("LES FICHIERS, DANS L'ORDRE OU ILS ENTRENT EN SCENE")
    for i, f in enumerate(bilan.ordre[:40]):
        out.append("  %2d. %-38s %s" % (i + 1, f.rel, bilan.role(f)))
    if len(bilan.ordre) > 40:
        out.append("      … et %d autres (voir le rapport HTML)" % (len(bilan.ordre) - 40))
    s = bilan.suivi
    if s is not None:
        out.append("")
        out.append("CE QUI S'EST PASSE A L'EXECUTION")
        out.append("  " + s.fin[1])
        if s.fin[2]:
            out.append("  Message d'origine : " + cp(s.fin[2], 300))
        if s.simules:
            out.append("  Bibliothèques remplacées par une doublure : %s" % ", ".join(sorted(s.simules)))
        if s.pile_erreur and s.fin[0] != "ok":
            out.append("  Chemin jusqu'à l'arrêt :")
            for rel, ligne, nom, code, projet in s.pile_erreur:
                out.append("    %s, ligne %d, %s : %s" % (rel, ligne, "au chargement du fichier" if nom == "<module>" else "dans " + nom, cp(code, 90)))
        out.append("")
        passages = s.compacter()
        out.append("LE FILM REEL (les %d premiers passages)" % min(max_lignes, len(passages)))
        for i, (genre, prof, rel, ligne, texte, code, alerte, fois) in enumerate(passages[:max_lignes]):
            out.append("%4d %s%-3s %s:%d  %s%s" % (i + 1, "  " * min(prof, 12), SIGNES.get(genre, "  "), rel, ligne, cp(texte, 150), " (%d fois de suite)" % fois if fois > 1 else ""))
        if len(passages) > max_lignes:
            out.append("     … %d autres passages dans le rapport HTML" % (len(passages) - max_lignes))
    else:
        out.append("")
        out.append("LE FILM PREVU (les %d premières étapes, sans rien exécuter)" % min(max_lignes, len(bilan.film.etapes)))
        for e in bilan.film.etapes[:max_lignes]:
            marque = " !" if e.alerte else ""
            note = ""
            if e.genre == "ecran" and e.note and int(e.note) > 1:
                note = " (%s affichages à la suite)" % e.note
            elif e.note and e.genre != "ecran":
                note = " [%s]" % e.note
            out.append("%4d %s%-3s %s:%d  %s%s%s" % (e.n, "  " * min(e.prof, 12), SIGNES.get(e.genre, "  "), e.fichier.rel, e.ligne, cp(e.texte, 150), note, marque))
        if len(bilan.film.etapes) > max_lignes:
            out.append("     … %d autres étapes dans le rapport HTML" % (len(bilan.film.etapes) - max_lignes))
    if bilan.bloomberg:
        out.append("")
        out.append("OU BLOOMBERG INTERVIENT")
        for f, l, phrase, code in bilan.bloomberg[:25]:
            out.append("  %s:%d  %s  |  %s" % (f.rel, l, phrase, cp(code, 70)))
    out.append("")
    out.append("Légende : >> départ   -> ouvre un fichier   <- retour   () appel   [] bibliothèque")
    out.append("          !! Bloomberg ou erreur   <f lit un fichier   DB base de données   == déjà chargé")
    return "\n".join(out)


CSS = """
:root{--fond:#f4f5f7;--carte:#fff;--encre:#1c2430;--doux:#5b6675;--trait:#dfe3e9;--bleu:#1f5fbf;--vert:#1b7f5a;--rouge:#b3261e;--ambre:#9a6200;--violet:#6a3fb5}
*{box-sizing:border-box}body{margin:0;background:var(--fond);color:var(--encre);font:15px/1.55 "Segoe UI",system-ui,-apple-system,Arial,sans-serif}
main{max-width:1060px;margin:0 auto;padding:24px 18px 80px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:19px;margin:34px 0 10px;padding-top:6px;border-top:2px solid var(--trait)}h3{font-size:15.5px;margin:0 0 4px}
p{margin:6px 0}.doux{color:var(--doux)}.petit{font-size:13px}
code,pre,.mono{font-family:Consolas,"Cascadia Mono",Menlo,monospace;font-size:13px}
code{background:#eef1f5;border-radius:4px;padding:1px 5px}
.carte{background:var(--carte);border:1px solid var(--trait);border-radius:10px;padding:14px 16px;margin:10px 0}
.alerte{border-left:5px solid var(--rouge)}.bon{border-left:5px solid var(--vert)}.info{border-left:5px solid var(--bleu)}
ul{margin:6px 0;padding-left:20px}li{margin:3px 0}
nav{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}nav a{background:var(--carte);border:1px solid var(--trait);border-radius:999px;padding:5px 12px;text-decoration:none;color:var(--bleu);font-size:13.5px}
.film{margin:0;padding:0;list-style:none}
.e{display:grid;grid-template-columns:44px 1fr;gap:8px;padding:6px 8px;border-radius:8px;border-left:4px solid var(--trait);background:var(--carte);margin:4px 0}
.e .n{color:var(--doux);font-size:12px;text-align:right;padding-top:2px}
.e .ou{font-size:12px;color:var(--doux)}.e .c{display:block;margin-top:2px;color:#2b3a4e;white-space:pre-wrap;word-break:break-word}
.e .t{font-weight:600}.e .note{color:var(--doux);font-style:italic;font-size:13px}
.e.g-ouvre,.e.g-depart,.e.g-main{border-left-color:var(--bleu)}.e.g-appel{border-left-color:var(--violet)}
.e.g-lib,.e.g-retient,.e.g-reglage,.e.g-deja,.e.g-retour,.e.g-saute{border-left-color:#b7c0cc}
.e.g-retour,.e.g-retient,.e.g-reglage,.e.g-deja,.e.g-saute{background:transparent}.e.g-retour .t,.e.g-retient .t,.e.g-reglage .t,.e.g-deja .t,.e.g-saute .t{font-weight:400;color:var(--doux)}
.e.g-bloomberg,.e.g-erreur,.e.al{border-left-color:var(--rouge);background:#fdf1f0}
.e.g-base,.e.g-web,.e.g-lit,.e.g-ecrit,.e.g-mail{border-left-color:var(--vert)}.e.g-ecran{border-left-color:var(--ambre)}.e.g-lance{border-left-color:var(--bleu);background:#eef4fd}
.e.g-si{border-left-color:var(--ambre);background:transparent}.e.g-si .t{font-weight:400;font-style:italic}
.badge{display:inline-block;font-size:11.5px;border-radius:999px;padding:0 8px;margin-right:6px;background:#eef1f5;color:var(--doux);font-weight:600}
.badge.r{background:#fbe3e1;color:var(--rouge)}.badge.v{background:#e0f3ea;color:var(--vert)}.badge.b{background:#e3edfb;color:var(--bleu)}
details{margin:2px 0}details>summary{cursor:pointer;list-style:none}details>summary::-webkit-details-marker{display:none}
details>summary .e{box-shadow:inset 0 0 0 1px var(--trait)}
details>summary .n::before{content:"▸ ";color:var(--bleu)}details[open]>summary .n::before{content:"▾ "}
.dedans{margin-left:22px;border-left:2px dashed var(--trait);padding-left:8px}
table{border-collapse:collapse;width:100%;background:var(--carte);border:1px solid var(--trait);border-radius:8px;overflow:hidden}
th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--trait);vertical-align:top;font-size:14px}th{background:#eef1f5;font-size:13px}
.arbre{font-family:Consolas,Menlo,monospace;font-size:13px;line-height:1.7;background:var(--carte);border:1px solid var(--trait);border-radius:10px;padding:12px 16px;white-space:pre-wrap}
.fiche h3 .mono{font-size:15px}.fiche .ordre{float:right;color:var(--doux);font-size:12.5px}
.pile{list-style:none;padding:0;margin:8px 0}.pile li{background:#fff;border:1px solid var(--trait);border-radius:8px;padding:6px 10px;margin:4px 0}
.pile li.dernier{border-color:var(--rouge);background:#fdf1f0}
footer{margin-top:40px;color:var(--doux);font-size:12.5px}
table{display:block;overflow-x:auto;max-width:100%}code{word-break:break-word;white-space:pre-wrap}
.e>span:last-child{min-width:0}.arbre{overflow-x:auto;white-space:pre}
@media (max-width:640px){main{padding:14px 10px 60px}.dedans{margin-left:6px;padding-left:5px}.e{grid-template-columns:30px 1fr;padding:5px 6px}h1{font-size:21px}}
@media print{nav{display:none}}
"""


def h(x):
    return html.escape(str(x), quote=True)


def etape_html(n, genre, rel, ligne, texte, code, note, alerte):
    cls = "e g-%s%s" % (genre, " al" if alerte else "")
    out = ['<div class="%s"><span class="n">%s</span><span>' % (cls, n)]
    out.append('<span class="ou"><span class="badge%s">%s</span>%s, ligne %d</span><br>' % (
        " r" if alerte or genre in ("bloomberg", "erreur") else "", h(NOMS_GENRES.get(genre, genre)), h(rel), ligne))
    out.append('<span class="t">%s</span>' % h(texte))
    if note:
        out.append(' <span class="note">(%s)</span>' % h(note))
    if code:
        out.append('<code class="c">%s</code>' % h(code))
    out.append("</span></div>")
    return "".join(out)


def film_html(lignes, ouvert=2):
    """lignes : (n, prof, genre, rel, ligne, texte, code, note, alerte). Les étapes plus profondes se replient."""
    out = []
    pile = []
    for i, l in enumerate(lignes):
        prof = l[1]
        while pile and pile[-1] >= prof:
            out.append("</div></details>")
            pile.pop()
        suivant = lignes[i + 1][1] if i + 1 < len(lignes) else -1
        bloc = etape_html(l[0], l[2], l[3], l[4], l[5], l[6], l[7], l[8])
        if suivant > prof:
            out.append('<details%s><summary>%s</summary><div class="dedans">' % (" open" if prof < ouvert else "", bloc))
            pile.append(prof)
        else:
            out.append(bloc)
    while pile:
        out.append("</div></details>")
        pile.pop()
    return "\n".join(out)


def rapport_html(bilan):
    p = bilan.p
    s = bilan.suivi
    film = bilan.film
    nom = os.path.basename(p.racine)
    o = []
    o.append('<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">')
    o.append('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">')
    o.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    o.append("<title>Carte du projet %s</title><style>%s</style></head><body><main>" % (h(nom), CSS))
    o.append("<h1>Carte du projet « %s »</h1>" % h(nom))
    o.append('<p class="doux">Fichier lancé : <code>%s</code> · %s · Python %s · %s</p>' % (
        h(p.depart.rel), h(datetime.datetime.now().strftime("%d/%m/%Y %H:%M")), h(sys.version.split()[0]),
        "exécution suivie" if s is not None else "carte seule : rien n'a été exécuté"))
    o.append('<p class="doux petit">Commande : <code>%s</code></p>' % h(bilan.commande))
    o.append("<nav>")
    if s is not None:
        o.append('<a href="#reel">Ce qui s\'est passé</a>')
    o.append('<a href="#bref">En bref</a><a href="#attention">Points d\'attention</a><a href="#film">Le film prévu</a><a href="#fichiers">Les fichiers</a><a href="#arbre">Qui va chercher qui</a><a href="#libs">Bibliothèques</a><a href="#lexique">Lexique</a></nav>')

    # ---- exécution réelle
    if s is not None:
        o.append('<h2 id="reel">Ce qui s\'est passé à l\'exécution</h2>')
        o.append('<div class="carte %s"><h3>%s</h3>' % ("bon" if s.fin[0] == "ok" else "alerte", h(s.fin[1])))
        if s.fin[2]:
            o.append('<p class="petit">Message d\'origine : <code>%s</code></p>' % h(s.fin[2]))
        if s.simules:
            o.append("<p>Bibliothèques remplacées par une doublure vide : %s. Les données qu'elles auraient fournies sont absentes : le déroulé reste juste, les résultats non.</p>" % ", ".join("<code>%s</code>" % h(x) for x in sorted(s.simules)))
        if s.pile_erreur and s.fin[0] != "ok":
            o.append("<p>Le chemin jusqu'à l'arrêt, du fichier lancé jusqu'à la ligne fautive :</p><ol class=\"pile\">")
            for i, (rel, ligne, fn, code, projet) in enumerate(s.pile_erreur):
                ou = "hors de toute fonction (au chargement du fichier)" if fn == "<module>" else "dans la fonction <code>%s</code>" % h(fn)
                o.append('<li class="%s"><span class="mono">%s</span>, ligne %d, %s%s<br><code>%s</code></li>' % (
                    "dernier" if i == len(s.pile_erreur) - 1 else "", h(rel), ligne, ou, "" if projet else " <span class=\"doux\">(dans une bibliothèque)</span>", h(code)))
            o.append("</ol>")
        o.append("</div>")
        o.append("<p>Fichiers du projet réellement exécutés, dans l'ordre : %s.</p>" % (" → ".join("<code>%s</code>" % h(x) for x in s.fichiers) or "aucun"))
        repete = sorted(((n, k) for k, n in s.total.items() if n > Suivi.MAX_PAR_FONCTION), reverse=True)[:12]
        if repete:
            o.append('<p class="doux petit">Fonctions appelées de nombreuses fois (seuls les %d premiers appels sont détaillés) : %s.</p>' % (
                Suivi.MAX_PAR_FONCTION, ", ".join("%s × %d" % (h(k[1]), n) for n, k in repete)))
        o.append("<h3>Le film réel</h3>")
        o.append('<p class="doux petit">Chaque ligne est un passage noté pendant l\'exécution. Ce qui est décalé vers la droite se passe « à l\'intérieur » de la ligne du dessus.</p>')
        lignes = [(i + 1, prof, genre, rel, ligne, texte, code, "%d fois de suite" % fois if fois > 1 else "", alerte)
                  for i, (genre, prof, rel, ligne, texte, code, alerte, fois) in enumerate(s.compacter())]
        o.append(film_html(lignes, ouvert=6))
        if s.coupe:
            o.append('<p class="doux">Le film a été coupé après %d passages.</p>' % Suivi.MAX_EVENEMENTS)

    # ---- en bref
    o.append('<h2 id="bref">En bref</h2><div class="carte info"><ul>')
    for ph in bilan.phrases():
        o.append("<li>%s</li>" % h(ph))
    o.append("</ul></div>")

    # ---- points d'attention
    o.append('<h2 id="attention">Points d\'attention</h2>')
    if bilan.bloomberg:
        o.append('<div class="carte alerte"><h3>Bloomberg : %s</h3><p>Sans accès, le programme s\'arrêtera au premier de ces endroits réellement atteint.</p><table><tr><th>Fichier</th><th>Ligne</th><th>Quoi</th><th>Code</th></tr>' % pluriel(len(bilan.bloomberg), "endroit"))
        for f, l, phrase, code in bilan.bloomberg[:80]:
            o.append("<tr><td class=\"mono\">%s</td><td>%d</td><td>%s</td><td><code>%s</code></td></tr>" % (h(f.rel), l, h(phrase), h(code)))
        o.append("</table></div>")
    else:
        o.append('<div class="carte bon"><h3>Aucun appel à Bloomberg repéré sur ce chemin</h3></div>')
    if bilan.absentes:
        o.append('<div class="carte alerte"><h3>Bibliothèques absentes de ce Python</h3><p>%s</p><p class="petit doux">Si l\'environnement du projet (<code>.venv</code>) n\'est pas activé dans ce terminal, cette liste est faussée : active-le, puis relance.</p></div>' % ", ".join("<code>%s</code>" % h(x) for x in bilan.absentes))
    if bilan.fautes:
        o.append('<div class="carte alerte"><h3>Fichiers que Python ne peut pas lire</h3><ul>%s</ul></div>' % "".join("<li><code>%s</code> : %s</li>" % (h(f.rel), h(f.erreur)) for f in bilan.fautes))
    autres = []
    for f in bilan.ordre:
        for l, genre, phrase, code, portee in f.reperes:
            if genre in ("base", "web", "lance", "mail"):
                autres.append((f, l, genre, phrase, code))
    if autres:
        o.append('<div class="carte"><h3>Ce que le programme fait vers l\'extérieur</h3><table><tr><th>Fichier</th><th>Ligne</th><th>Quoi</th><th>Code</th></tr>')
        for f, l, genre, phrase, code in autres[:120]:
            o.append("<tr><td class=\"mono\">%s</td><td>%d</td><td>%s</td><td><code>%s</code></td></tr>" % (h(f.rel), l, h(phrase), h(code)))
        o.append("</table></div>")

    # ---- film prévu
    o.append('<h2 id="film">Le film prévu</h2>')
    o.append('<p>Ce que Python fera, dans l\'ordre, en partant de <code>%s</code>. Rien n\'a été exécuté pour l\'écrire : c\'est une lecture du code. Les blocs « si… » sont montrés tous les deux, car on ne peut pas savoir à l\'avance lequel sera pris.</p>' % h(p.depart.rel))
    o.append('<p class="doux petit">Ce qui est décalé vers la droite se passe « à l\'intérieur » de la ligne du dessus. Clique sur une ligne pour replier ou déplier ce qu\'elle contient.</p>')
    lignes = []
    for e in film.etapes:
        note = e.note
        if e.genre == "ecran":
            note = ("%s affichages à la suite" % e.note) if e.note and int(e.note) > 1 else ""
        lignes.append((e.n, e.prof, e.genre, e.fichier.rel, e.ligne, e.texte, e.code, note, e.alerte))
    o.append(film_html(lignes, ouvert=5))
    if film.coupe:
        o.append('<p class="doux">Le film est coupé après %d étapes (option --max-etapes pour aller plus loin).</p>' % film.max_etapes)

    # ---- fichiers
    o.append('<h2 id="fichiers">Les fichiers, dans l\'ordre où ils entrent en scène</h2>')
    for i, f in enumerate(bilan.ordre):
        o.append('<div class="carte fiche"><span class="ordre">n° %d</span><h3><span class="mono">%s</span></h3><p class="doux">Rôle probable : %s. %s</p>' % (
            i + 1, h(f.rel), h(bilan.role(f)), pluriel(len(f.lignes), "ligne")))
        if f.docstring():
            o.append("<p>Ce qu'en dit son auteur : « %s »</p>" % h(f.docstring()))
        if f.erreur:
            o.append('<p class="badge r">illisible : %s</p>' % h(f.erreur))
        prend = []
        for imp in f.imports:
            for c in imp["cibles"]:
                if c["chaine"]:
                    quoi = ", ".join(c["symboles"]) if c["symboles"] else "le fichier entier"
                    ou = (" (seulement dans %s)" % imp["portee"]) if imp["portee"] else ""
                    prend.append("<li>dans <code>%s</code> : %s%s <span class=\"doux petit\">— ligne %d</span></li>" % (h(c["chaine"][-1].rel), h(cp(quoi, 140)), h(ou), imp["ligne"]))
        if prend:
            o.append("<p><b>Ce qu'il va chercher dans les autres fichiers du projet</b></p><ul>%s</ul>" % "".join(prend))
        fonctions = sorted((d for d in f.defs.values() if d.genre == "f"), key=lambda d: d.ligne)
        classes = sorted((d for d in f.defs.values() if d.genre == "c"), key=lambda d: d.ligne)
        if fonctions or classes:
            o.append("<p><b>Ce qu'il met à disposition</b></p><ul>")
            for d in fonctions[:60]:
                o.append("<li>la fonction <code>%s</code> <span class=\"doux petit\">— ligne %d%s</span></li>" % (h(d.nom), d.ligne, h(" — « " + d.doc + " »") if d.doc else ""))
            for d in classes[:40]:
                o.append("<li>la classe <code>%s</code>%s, qui sait faire : %s <span class=\"doux petit\">— ligne %d%s</span></li>" % (
                    h(d.nom), (" (bâtie sur %s)" % h(", ".join(d.bases))) if d.bases else "",
                    h(cp(", ".join(m for m in d.methodes if not m.startswith("_")) or "rien de public", 160)), d.ligne, h(" — « " + d.doc + " »") if d.doc else ""))
            o.append("</ul>")
        if f.reperes:
            groupes = {}
            for l, genre, phrase, code, portee in f.reperes:
                groupes.setdefault((genre, phrase), []).append((l, code, portee))
            o.append("<p><b>Ce qu'il lit, écrit ou contacte</b></p><ul>")
            for (genre, phrase), lst in sorted(groupes.items(), key=lambda x: x[1][0][0]):
                if genre == "ecran":
                    o.append("<li>%s : %s</li>" % (h(phrase), pluriel(len(lst), "endroit")))
                    continue
                for l, code, portee in lst[:12]:
                    o.append("<li>%s%s <span class=\"doux petit\">— ligne %d, %s</span><br><code>%s</code></li>" % (
                        '<span class="badge r">Bloomberg</span>' if genre == "bloomberg" else "", h(phrase), l, h("dans " + portee if portee else "dès le chargement du fichier"), h(code)))
                if len(lst) > 12:
                    o.append("<li class=\"doux\">… et %d autres</li>" % (len(lst) - 12))
            o.append("</ul>")
        if f.ext:
            o.append("<p class=\"petit doux\">Bibliothèques extérieures utilisées : %s</p>" % ", ".join(h(x) for x in sorted(f.ext)))
        o.append("</div>")
    if bilan.jamais:
        o.append('<div class="carte"><h3>Fichiers du projet que ce lancement n\'utilise pas (%d)</h3><p class="doux petit">Ils existent dans le dossier, mais rien, sur le chemin suivi, ne va les chercher. Ils servent peut-être à un autre lancement, ou à des tests.</p><p class="mono">%s</p></div>' % (
            len(bilan.jamais), h(cp(", ".join(f.rel for f in bilan.jamais), 2500))))

    # ---- arbre
    o.append('<h2 id="arbre">Qui va chercher qui</h2><p>Chaque fichier, et en dessous ceux qu\'il fait charger.</p><div class="arbre">')
    for prof, rel, role, marque in arbre_imports(bilan):
        o.append("%s%s  <span class=\"doux\">— %s%s</span>" % ("    " * prof + ("└─ " if prof else ""), h(rel), h(role), h(marque)))
    o.append("</div>")

    # ---- bibliothèques
    o.append('<h2 id="libs">Bibliothèques extérieures</h2><table><tr><th>Bibliothèque</th><th>Famille</th><th>Ce que c\'est</th><th>Dans ce Python</th><th>Utilisée par</th></tr>')
    ordre_fam = list(FAMILLES)
    for lib in sorted(bilan.libs, key=lambda x: (ordre_fam.index(p.famille(x)[0]), x.lower())):
        fam, desc, present = p.famille(lib)
        o.append('<tr><td class="mono">%s</td><td>%s</td><td>%s</td><td>%s</td><td class="petit">%s</td></tr>' % (
            h(lib), ('<span class="badge r">%s</span>' if fam in ("bloomberg", "interne") else "%s") % h(FAMILLES[fam]), h(desc),
            '<span class="badge v">présente</span>' if present else '<span class="badge r">absente</span>',
            h(cp(", ".join(f.rel for f, l in bilan.libs[lib]), 200))))
    o.append("</table>")

    # ---- lexique
    o.append('<h2 id="lexique">Lexique express</h2><div class="carte"><ul>'
             "<li><b>Importer</b> un fichier : aller y chercher quelque chose. La première fois, Python l'exécute en entier, de haut en bas ; ensuite il s'en souvient.</li>"
             "<li><b>Fonction</b> : une suite d'instructions qui porte un nom. La définir ne l'exécute pas ; il faut l'<b>appeler</b>.</li>"
             "<li><b>Classe</b> : un moule à objets. <b>Méthode</b> : une fonction rangée dans une classe.</li>"
             "<li><b>Bibliothèque</b> : du code écrit par d'autres, installé à part. <b>Fichier du projet</b> : du code écrit par l'équipe, dans ce dossier.</li>"
             "<li><b>Bloc principal</b> (<code>if __name__ == \"__main__\"</code>) : ce qui ne s'exécute que dans le fichier qu'on lance.</li>"
             "<li><b>Dès le chargement</b> : une instruction écrite hors de toute fonction s'exécute au moment même où le fichier est importé.</li>"
             "</ul></div>")
    o.append("<footer>Rapport produit par carte_projet.py %s, sans connexion réseau. Il cite le code du projet : c'est une information interne, à ne pas faire sortir.</footer>" % VERSION)
    o.append("</main></body></html>")
    return "\n".join(o)


# ------------------------------------------------------------------------------------------
# La ligne de commande
# ------------------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="carte_projet.py",
        description="Dresse la carte d'un projet Python : par où il commence, quels fichiers il met en jeu, dans quel ordre.",
        epilog="Exemples :  python carte_projet.py lancer_appli.py   |   python carte_projet.py lancer_appli.py --executer --simuler   |   "
               "pour transmettre des options au programme lancé, écris-les après deux tirets : python carte_projet.py run.py --executer -- --jour lundi")
    ap.add_argument("fichier", help="le fichier qu'on lance d'habitude (par exemple lancer_appli.py)")
    ap.add_argument("--executer", action="store_true", help="lance réellement le projet et note son déroulé (sinon : lecture seule)")
    ap.add_argument("--simuler", action="store_true", help="avec --executer : une bibliothèque absente est remplacée par une doublure vide, pour voir la suite")
    ap.add_argument("--sans", metavar="a,b", default="",
                    help="avec --executer : fait comme si ces bibliothèques étaient absentes, et les remplace par une doublure (exemple : --sans blpapi,xbbg)")
    ap.add_argument("--racine", help="le dossier du projet, s'il est mal deviné")
    ap.add_argument("--sortie", help="le fichier HTML à écrire (par défaut : dossier carte_projet de ton dossier personnel)")
    ap.add_argument("--profondeur", type=int, default=6, help="jusqu'où entrer dans les fonctions pour le film prévu (6 par défaut)")
    ap.add_argument("--max-etapes", type=int, default=2500, help="longueur maximale du film prévu")
    ap.add_argument("--duree", type=int, default=0, help="avec --executer : arrêter après ce nombre de secondes")
    ap.add_argument("--pas-ouvrir", action="store_true", help="ne pas ouvrir le rapport dans le navigateur")
    ap.add_argument("--version", action="version", version="carte_projet " + VERSION)
    brut = list(sys.argv[1:] if argv is None else argv)
    transmis = []
    if "--" in brut:                     # ce qui suit « -- » est destiné au programme lancé
        transmis = brut[brut.index("--") + 1:]
        brut = brut[:brut.index("--")]
    args = ap.parse_args(brut)
    args.arguments = transmis

    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(errors="replace")
        except Exception:
            pass

    if not os.path.isfile(args.fichier):
        print("Fichier introuvable : %s" % args.fichier)
        print("Donne le chemin du fichier que tu lances d'habitude, par exemple : python carte_projet.py lancer_appli.py")
        return 2
    if not args.fichier.endswith(".py"):
        print("Ce fichier n'est pas un fichier Python (.py) : %s" % args.fichier)
        return 2

    commande = "python carte_projet.py " + " ".join(sys.argv[1:] if argv is None else argv)
    print("Lecture du projet…")
    projet = Projet(args.fichier, args.racine)
    print("  dossier du projet : %s" % projet.racine)
    print("  %s lus%s" % (pluriel(len(projet.fichiers), "fichier Python", "fichiers Python"), " (limite atteinte : le reste est ignoré)" if projet.trop else ""))
    film = Film(projet, profondeur=max(1, args.profondeur), max_etapes=max(50, args.max_etapes)).lancer()

    suivi = None
    if args.executer:
        print("")
        print("Exécution suivie : le projet est réellement lancé. Ce qu'il affiche lui-même apparaît ci-dessous.")
        print("-" * 78)
        simuler = None
        sans = [x.strip() for x in args.sans.split(",") if x.strip()]
        if args.simuler or sans:
            simuler = sans
        suivi = Suivi(projet, simuler=simuler, arguments=args.arguments, duree=args.duree).lancer()
        print("-" * 78)

    bilan = Bilan(projet, film, suivi, commande)
    print("")
    print(rapport_terminal(bilan))

    if args.sortie:
        sortie = os.path.abspath(args.sortie)
    else:
        dossier = os.path.join(os.path.expanduser("~"), "carte_projet")
        horodatage = datetime.datetime.now().strftime("%Y%m%d_%H%M")
        base = re.sub(r"[^A-Za-z0-9_.-]+", "_", os.path.basename(projet.racine)) or "projet"
        sortie = os.path.join(dossier, "%s_%s_%s.html" % (base, os.path.splitext(os.path.basename(args.fichier))[0], horodatage))
    try:
        os.makedirs(os.path.dirname(sortie), exist_ok=True)
        with open(sortie, "w", encoding="utf-8") as f:
            f.write(rapport_html(bilan))
        print("")
        print("Rapport complet : %s" % sortie)
        if not args.pas_ouvrir:
            try:
                import pathlib
                import webbrowser
                webbrowser.open(pathlib.Path(sortie).as_uri())
            except Exception:
                pass
    except (OSError, IOError) as e:
        print("Le rapport HTML n'a pas pu être écrit (%s). Essaie l'option --sortie avec un autre dossier." % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
