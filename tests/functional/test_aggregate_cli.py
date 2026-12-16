"""--aggregate de bout en bout : demo.sql + edge-cases.sql, aller-retour du SQL fusionne, FK entre deux bases reelles (--db),
garde-fous de chaque source conserves."""
import json, os
import pytest
from conftest import FIX, ROOT, extract_cli, run


def manifest(path, sources):
    path.write_text(json.dumps({'sources': sources}), encoding='utf-8')
    return str(path)


def dbschema(bash, *args):
    return run([bash, os.path.join(ROOT, 'dbschema.sh'), 'all', *args])


@pytest.fixture(scope='module')
def agg(db, bash, tmp_path_factory):
    d = tmp_path_factory.mktemp('agg')
    m = manifest(d / 'm.json', [{'label': 'DEMO', 'prefix': 'd_', 'sql': os.path.join(FIX, 'demo.sql'), 'groups': os.path.join(FIX, 'demo.groups.json')},
                                {'label': 'EDGE', 'prefix': 'e_', 'sql': os.path.join(FIX, 'edge-cases.sql')}])
    code, out = dbschema(bash, '--aggregate', m, '--out', str(d / 'out'), '--name', 'AGG')
    return {'code': code, 'log': out, 'out': d / 'out', 'model': json.load(open(d / 'out' / '_build' / 'model.json', encoding='utf-8'))}


def test_agregat_construit(agg):
    assert agg['code'] == 0, agg['log'][-1500:]
    assert '-> OK' in agg['log'] and '[all-frames]' in agg['log']  # cadres d'office : un par base


def test_agregat_somme_des_sources(agg):
    demo = json.load(open(os.path.join(FIX, 'demo.model.json'), encoding='utf-8'))
    edge = json.load(open(os.path.join(FIX, 'edge.model.json'), encoding='utf-8'))
    m = agg['model']
    assert sorted(m['tables']) == sorted(['d_' + t for t in demo['tables']] + ['e_' + t for t in edge['tables']])
    assert len(m['relations']) == len(demo['relations']) + len(edge['relations'])
    assert set(m['groups']) == {'DEMO', 'EDGE'} and set(m['domains']['DEMO']) == set(json.load(open(os.path.join(FIX, 'demo.groups.json'))))


def test_html_filtre_domaines_et_cadres_par_base(agg):
    html = (agg['out'] / 'AGG.html').read_text(encoding='utf-8')
    assert '<select id="dom"' in html and '<optgroup label="DEMO">' in html and 'cadres par base' in html


def test_aller_retour_sql_fusionne(agg, tmp_path):
    """Le SQL fusionne s'execute seul et redonne le meme modele (memes tables, memes relations)."""
    code, out = extract_cli('--sql', str(agg['out'] / 'AGG.sql'), '--out', str(tmp_path / 'rt.json'))
    assert code == 0, out[-800:]
    rt = json.load(open(tmp_path / 'rt.json', encoding='utf-8'))
    assert sorted(rt['tables']) == sorted(agg['model']['tables'])
    key = lambda r: (r['from'], r['to'], tuple(r['columns']))
    assert sorted(map(key, rt['relations'])) == sorted(map(key, agg['model']['relations']))


@pytest.fixture
def two_bases(db):
    a, b = db.PREFIX + 'agg_a', db.PREFIX + 'agg_b'
    # b toujours supprimee avant a : sa FK reference a (MySQL refuse de supprimer une table referencee)
    drop = lambda: db.run('DROP DATABASE IF EXISTS `%s`; DROP DATABASE IF EXISTS `%s`' % (b, a))
    try:
        drop()
        db.run('CREATE DATABASE `%s`; CREATE DATABASE `%s`' % (a, b))
        db.run('CREATE TABLE `%s`.users (id INT PRIMARY KEY)' % a)
        db.run('CREATE TABLE `%s`.orders (id INT PRIMARY KEY, user_id INT NOT NULL, FOREIGN KEY fk_user (user_id) '
               'REFERENCES `%s`.users (id))' % (b, a))
        yield a, b
    finally:
        drop()


def test_fk_entre_deux_bases_dessinee(bash, tmp_path, two_bases):
    a, b = two_bases
    m = manifest(tmp_path / 'm.json', [{'label': 'A', 'prefix': 'a_', 'db': a}, {'label': 'B', 'prefix': 'b_', 'db': b}])
    code, out = dbschema(bash, '--aggregate', m, '--out', str(tmp_path / 'out'), '--name', 'X')
    assert code == 0, out[-1500:]
    assert 'dont 1 entre bases' in out
    r, = json.load(open(tmp_path / 'out' / '_build' / 'model.json', encoding='utf-8'))['relations']
    assert (r['from'], r['to'], r['card_parent'], r.get('cross')) == ('b_orders', 'a_users', '1', True)
    lay = json.load(open(tmp_path / 'out' / '_build' / 'layout_all.json', encoding='utf-8'))
    assert any(e['from'] == 'b_orders' and e['to'] == 'a_users' for e in lay['edges'])
    assert 'REFERENCES `a_users` (`id`)' in (tmp_path / 'out' / 'X.sql').read_text(encoding='utf-8')


def test_source_laravel_sans_trust_repo_refusee(bash, tmp_path):
    m = manifest(tmp_path / 'm.json', [{'label': 'A', 'prefix': 'a_', 'sql': os.path.join(FIX, 'edge-cases.sql')},
                                       {'label': 'L', 'prefix': 'l_', 'laravel': str(tmp_path)}])
    code, out = dbschema(bash, '--aggregate', m, '--out', str(tmp_path / 'out'), '--name', 'X')
    assert code != 0 and '--trust-repo' in out and 'source L refusee' in out, out[-800:]
    assert not (tmp_path / 'out' / 'X.html').exists()


def test_source_sql_dangereuse_refusee(db, bash, tmp_path):
    (tmp_path / 'bad.sql').write_text('USE mysql;\nCREATE TABLE t (id INT);\n', encoding='utf-8')
    m = manifest(tmp_path / 'm.json', [{'label': 'A', 'prefix': 'a_', 'sql': os.path.join(FIX, 'edge-cases.sql')},
                                       {'label': 'BAD', 'prefix': 'b_', 'sql': str(tmp_path / 'bad.sql')}])
    code, out = dbschema(bash, '--aggregate', m, '--out', str(tmp_path / 'out'), '--name', 'X')
    assert code != 0 and 'USE' in out and 'source BAD refusee' in out, out[-800:]
    assert 'Traceback' not in out, out[-800:]  # arret propre au code d'extract.py, pas un plantage sur son modele absent
    assert not (tmp_path / 'out' / '_build' / 'src_b_.json').exists()
