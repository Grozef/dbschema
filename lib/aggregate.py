"""Agregat de plusieurs bases en un seul model.json : chaque source est extraite par extract.py (sa base jetable, ses garde-fous),
puis les modeles sont fusionnes, tables prefixees par source.

  python aggregate.py MANIFESTE.json --build DIR --out model.json [--sql-out schema.sql]

Manifeste : {"sources": [{"label": "BOUTIQUE", "prefix": "shop_", "laravel": "chemin", "trust_repo": true, "groups": "g.json"},
                         {"label": "COMPTA", "prefix": "cpt_", "db": "compta"}, ...]}
Par source : exactement une de sql | db | laravel ; groups, cards, trust_repo, keep_framework facultatifs. Chemins relatifs : depuis
le dossier du manifeste. groups = couleur et cadre par source ; les groupes de chaque source deviennent ses domaines (filtre du HTML).
"""
import argparse, json, os, re, subprocess, sys

KINDS = ('sql', 'db', 'laravel')
KEYS = {'label', 'prefix', 'groups', 'cards', 'trust_repo', 'keep_framework', *KINDS}
PREFIX_RE = re.compile(r'^[a-z][a-z0-9_]{0,9}\Z')
CTRL = re.compile('[\x00-\x1f\x7f\x85\u2028\u2029]')  # comme extract.py : un label est ecrit dans le SQL et sur le terminal
MAX_NAME = 64  # identifiants MySQL
ID = r'`((?:[^`]|``)+)`'  # identifiant entre backticks tel que mysqldump l'ecrit (backtick double)
# lignes de contrainte de mysqldump seulement (jamais le texte d'un DEFAULT ou d'un COMMENT) : FK et CHECK
FK_LINE = re.compile(r'^(  CONSTRAINT )' + ID + r'( FOREIGN KEY \((?:`(?:[^`]|``)+`(?:, ?)?)+\) REFERENCES )(?:' + ID + r'\.)?' + ID, re.M)
CK_LINE = re.compile(r'^(  CONSTRAINT )' + ID + r'(?= CHECK )', re.M)
unq = lambda s: s.replace('``', '`')
bq = lambda s: '`' + s.replace('`', '``') + '`'


def load_manifest(path):
    try:
        m = json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError) as e:
        sys.exit('manifeste illisible : %s' % e)
    if not isinstance(m, dict) or set(m) != {'sources'}:
        sys.exit('manifeste : objet {"sources": [...]} attendu, sans autre cle')
    srcs = m['sources']
    if not isinstance(srcs, list) or len(srcs) < 2:
        sys.exit('manifeste : au moins 2 sources (une seule : utiliser --sql, --db ou --laravel)')
    base = os.path.dirname(os.path.abspath(path))
    labels, prefixes, dbs = set(), set(), set()
    for i, s in enumerate(srcs, 1):
        where = 'source %d' % i
        if not isinstance(s, dict):
            sys.exit('%s : objet attendu' % where)
        unknown = sorted(set(s) - KEYS)
        if unknown:
            sys.exit('%s : cle(s) inconnue(s) %s' % (where, ', '.join(unknown)))
        kinds = [k for k in KINDS if k in s]
        if len(kinds) != 1:
            sys.exit('%s : exactement une de sql | db | laravel' % where)
        label, prefix = s.get('label'), s.get('prefix')
        if not isinstance(label, str) or not label.strip():
            sys.exit('%s : label obligatoire' % where)
        if CTRL.search(label):
            sys.exit('%s : label refuse (caractere de controle : retour a la ligne, tabulation, echappement...)' % where)
        if not isinstance(prefix, str) or not PREFIX_RE.match(prefix):
            sys.exit('%s : prefix %r invalide (minuscule, puis minuscules, chiffres, _ ; 10 caracteres max)' % (where, prefix))
        if label in labels or prefix in prefixes:
            sys.exit('%s : label ou prefix deja utilise (%s, %s)' % (where, label, prefix))
        labels.add(label); prefixes.add(prefix)
        for k in ('trust_repo', 'keep_framework'):
            if k in s and not isinstance(s[k], bool):
                sys.exit('%s : %s doit valoir true ou false' % (where, k))
        s['kind'] = kinds[0]
        for k in ('sql', 'laravel', 'groups', 'cards'):
            if k in s:
                if not isinstance(s[k], str):
                    sys.exit('%s : %s doit etre un chemin' % (where, k))
                s[k] = os.path.join(base, s[k])
        if s['kind'] == 'db':
            if not isinstance(s['db'], str):
                sys.exit('%s : db doit etre un nom de base' % where)
            if s['db'].lower() in dbs:
                sys.exit('%s : base %s deja declaree' % (where, s['db']))
            dbs.add(s['db'].lower())
    return srcs


def extract(s, build):
    """extract.py tel quel pour une source : ses refus et ses codes de sortie (2, 3) remontent sans changement."""
    out, sql = os.path.join(build, 'src_%s.json' % s['prefix']), os.path.join(build, 'src_%s.sql' % s['prefix'])
    cmd = [sys.executable, '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'extract.py'),
           '--' + s['kind'], s[s['kind']], '--out', out, '--sql-out', sql]
    for k in ('groups', 'cards'):
        if k in s:
            cmd += ['--' + k, s[k]]
    if s.get('trust_repo'):
        cmd.append('--trust-repo')
    if s.get('keep_framework'):
        cmd.append('--keep-framework')
    print('-- source %s (%s %s)' % (s['label'], s['kind'], os.path.basename(s[s['kind']])), file=sys.stderr, flush=True)
    r = subprocess.run(cmd)
    if r.returncode:
        print('dbschema: source %s refusee ou en echec' % s['label'], file=sys.stderr)
        sys.exit(r.returncode)
    return json.load(open(out, encoding='utf-8')), open(sql, encoding='utf-8').read()


def pname(prefix, name, what):
    n = prefix + name
    if len(n) > MAX_NAME:
        sys.exit('%s trop long apres prefixe (%d > %d) : %s' % (what, len(n), MAX_NAME, n))
    return n


def same(a, b, sensitive):
    """noms de bases ou de tables : comme le serveur les compare (lower_case_table_names=0 : sensible a la casse)"""
    return a == b if sensitive else a.lower() == b.lower()


def merge(models, srcs):
    """Modeles fusionnes. Renvoie aussi, par prefixe de source, les FK entre bases reliees : {(base, table): table prefixee},
    seules reecrites dans le SQL (une FK non reliee garde sa reference base.table, comme dans le modele)."""
    out = {'tables': {}, 'relations': [], 'external_fks': [], 'groups': {}, 'domains': {},
           'source': {'kind': 'aggregate', 'parts': [{'label': s['label'], 'kind': s['kind'], 'name': os.path.basename(str(s[s['kind']]))}
                                                     for s in srcs]}}
    dbs = [(s, m) for s, m in zip(srcs, models) if s['kind'] == 'db']
    xrefs, seen, cons = {}, {}, {}

    def unique(name, where, reg, what):
        # deux prefixes dont l'un commence l'autre (a_ + b_x, a_b_ + x) ou deux casses d'un meme nom (MySQL insensible) : refus
        k = name.lower()
        if k in reg:
            sys.exit('%s en double apres prefixe : %s (%s) et %s (%s)' % (what, reg[k][1], reg[k][0], name, where))
        reg[k] = (where, name)

    for s, m in zip(srcs, models):
        p = s['prefix']
        xrefs[p] = {}
        for t, T in m['tables'].items():
            n = pname(p, t, 'table')
            unique(n, s['label'], seen, 'table')
            out['tables'][n] = {**T, 'name': n}
        for r in m['relations']:
            n = pname(p, r['name'], 'contrainte')
            unique(n, s['label'], cons, 'contrainte')
            out['relations'].append({**r, 'name': n, 'from': p + r['from'], 'to': p + r['to']})
        out['groups'][s['label']] = [p + t for t in m['tables']]
        out['domains'][s['label']] = {g: [p + t for t in ts] for g, ts in (m.get('groups') or {}).items()}
        for e in m.get('external_relations', []):
            sens = e.get('case_sensitive', False)
            hit = next(((d, dm) for d, dm in dbs if same(d['db'], e['ref_schema'], sens)), None)
            to = next((t for t in hit[1]['tables'] if same(t, e['to'], sens)), None) if hit else None
            if to is None:
                out['external_fks'].append('%s.%s -> %s.%s' % (p + e['from'], ','.join(e['columns']), e['ref_schema'], e['to']))
                continue
            T = out['tables'][p + e['from']]
            for c in T['columns']:
                if c['name'] in e['columns']:
                    c['fk'] = True
            n = pname(p, e['name'], 'contrainte')
            unique(n, s['label'], cons, 'contrainte')
            rel = {k: v for k, v in e.items() if k not in ('ref_schema', 'case_sensitive')}
            out['relations'].append({**rel, 'name': n, 'from': p + e['from'], 'to': hit[0]['prefix'] + to, 'cross': True})
            xrefs[p][(e['ref_schema'], e['to'])] = hit[0]['prefix'] + to
    # meme ordre qu'une source seule (extract.py lit information_schema par nom de table, puis de contrainte) : ELK depend de
    # l'ordre ; l'ordre du manifeste donnait 6540x9489 au lieu de 6288x6143 sur 5 bases reelles (2026-12-16)
    out['tables'] = dict(sorted(out['tables'].items()))
    out['relations'].sort(key=lambda r: (r['from'], r['name']))
    if not any(out['domains'].values()):
        del out['domains']
    return out, xrefs


def rewrite_sql(sql, s, xrefs, cons=None):
    """Prefixe les identifiants d'un dump mysqldump (--no-data, --skip-comments), sur ses lignes de structure seulement :
    CREATE TABLE, et lignes CONSTRAINT (FK : nom + table referencee ; CHECK : nom). REFERENCES `base`.`table` : reecrit
    seulement si merge a relie cette FK (xrefs), sinon inchange. cons : noms de contraintes deja pris par une AUTRE source (refus).
    Doublons d'une meme source acceptes : elle est deja valide sur son serveur (MariaDB nomme CONSTRAINT_1 le CHECK sans nom de
    CHAQUE table)."""
    p, cons = s['prefix'], cons if cons is not None else {}

    def cname(n):
        full = pname(p, unq(n), 'contrainte')
        other = cons.get(full.lower())
        if other is not None and other != s['label']:
            sys.exit('contrainte en double apres prefixe : %s (%s et %s)' % (full, other, s['label']))
        cons[full.lower()] = s['label']
        return bq(full)

    def fk(m):
        if m.group(4) is not None:
            to = xrefs.get((unq(m.group(4)), unq(m.group(5))))
            target = bq(to) if to else m.string[m.start(4) - 1:m.end(5) + 1]  # FK non reliee : `base`.`table` d'origine
        else:
            target = bq(p + unq(m.group(5)))
        return m.group(1) + cname(m.group(2)) + m.group(3) + target
    sql = re.sub(r'^CREATE TABLE ' + ID, lambda m: 'CREATE TABLE ' + bq(p + unq(m.group(1))), sql, flags=re.M)
    sql = FK_LINE.sub(fk, sql)
    sql = CK_LINE.sub(lambda m: m.group(1) + cname(m.group(2)), sql)
    return '-- ===== %s (%s) =====\n%s' % (s['label'], s['kind'], sql)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('manifest'); ap.add_argument('--build'); ap.add_argument('--out'); ap.add_argument('--sql-out')
    ap.add_argument('--check', action='store_true', help='valide le manifeste seulement (avant toute ecriture)')
    a = ap.parse_args()
    srcs = load_manifest(a.manifest)
    if a.check:
        return
    if not (a.build and a.out):
        sys.exit('--build et --out obligatoires')
    got = [extract(s, a.build) for s in srcs]
    model, xrefs = merge([m for m, _ in got], srcs)
    if a.sql_out:
        cons = {}
        text = '\n'.join(rewrite_sql(sql, s, xrefs[s['prefix']], cons) for (_, sql), s in zip(got, srcs))
        with open(a.sql_out, 'w', encoding='utf-8') as f:
            f.write(text)
    for x in model['external_fks']:
        print('FK vers une base hors agregat, non dessinee : ' + x, file=sys.stderr)
    json.dump(model, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    cross = sum(1 for r in model['relations'] if r.get('cross'))
    print('agregat : sources=%d tables=%d relations=%d (dont %d entre bases) groupes=%d' % (
        len(srcs), len(model['tables']), len(model['relations']), cross, len(model['groups'])))


if __name__ == '__main__':
    main()
