"""aggregate.py sans base : validation du manifeste, fusion des modeles (prefixes, groupes, domaines, ordre, FK entre bases),
reecriture du SQL exporte."""
import json
import pytest
import aggregate


def write(tmp_path, data, name='m.json'):
    p = tmp_path / name
    p.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding='utf-8')
    return str(p)


OK = [{'label': 'A', 'prefix': 'a_', 'sql': 'a.sql'}, {'label': 'B', 'prefix': 'b_', 'db': 'base_b'}]


@pytest.mark.parametrize('data,msg', [
    ('{pas du json', 'illisible'),
    ({'sources': OK, 'autre': 1}, 'sans autre cle'),
    ([], 'sans autre cle'),
    ({'sources': OK[:1]}, 'au moins 2 sources'),
    ({'sources': [OK[0], {**OK[1], 'zz': 1}]}, 'inconnue'),
    ({'sources': [OK[0], {'label': 'B', 'prefix': 'b_'}]}, 'exactement une'),
    ({'sources': [OK[0], {**OK[1], 'sql': 'x.sql'}]}, 'exactement une'),
    ({'sources': [OK[0], {**OK[1], 'label': ''}]}, 'label obligatoire'),
    ({'sources': [OK[0], {**OK[1], 'prefix': 'B_'}]}, 'prefix'),
    ({'sources': [OK[0], {**OK[1], 'prefix': 'b`;'}]}, 'prefix'),
    ({'sources': [OK[0], {**OK[1], 'prefix': 'abcdefghijk'}]}, 'prefix'),
    ({'sources': [OK[0], {**OK[1], 'prefix': 'a_'}]}, 'deja utilise'),
    ({'sources': [OK[0], {**OK[1], 'label': 'A'}]}, 'deja utilise'),
    ({'sources': [OK[0], {**OK[1], 'trust_repo': 'oui'}]}, 'true ou false'),
    ({'sources': [OK[0], {**OK[1], 'db': 3}]}, 'nom de base'),
    ({'sources': [{**OK[0], 'groups': 3}, OK[1]]}, 'chemin'),
    ({'sources': [OK[0], {**OK[1], 'label': 'X\nDROP DATABASE prod; --'}]}, 'caractere de controle'),
    ({'sources': [OK[0], {**OK[1], 'label': 'X\x1b[31m'}]}, 'caractere de controle'),
    ({'sources': [{**OK[1], 'label': 'C', 'prefix': 'c_', 'db': 'BASE_B'}, OK[1]]}, 'deja declaree'),
], ids=['json', 'cle_racine', 'liste', 'une_source', 'cle_source', 'aucun_type', 'deux_types', 'label_vide', 'prefix_majuscule',
        'prefix_injection', 'prefix_long', 'prefix_double', 'label_double', 'trust_texte', 'db_nombre', 'groups_nombre',
        'label_retour_ligne', 'label_ansi', 'db_double'])
def test_manifeste_refuse(tmp_path, data, msg):
    with pytest.raises(SystemExit) as e:
        aggregate.load_manifest(write(tmp_path, data))
    assert msg in str(e.value)


def test_chemins_relatifs_au_manifeste(tmp_path):
    sub = tmp_path / 'sub'
    sub.mkdir()
    srcs = aggregate.load_manifest(write(sub, {'sources': [{**OK[0], 'groups': 'g.json'}, OK[1]]}))
    assert srcs[0]['sql'] == str(sub / 'a.sql') and srcs[0]['groups'] == str(sub / 'g.json')
    assert srcs[1]['db'] == 'base_b' and [s['kind'] for s in srcs] == ['sql', 'db']


def table(name, cols=('id',), nullable=()):
    return {'name': name, 'comment': '', 'indexes': [{'name': 'PRIMARY', 'unique': True, 'columns': ['id']}],
            'columns': [{'name': c, 'type': 'int', 'nullable': c in nullable, 'default': None, 'extra': '', 'comment': '',
                         'pk': c == 'id', 'fk': False, 'unique': False} for c in cols]}


def rel(name, frm, to, col):
    return {'name': name, 'from': frm, 'to': to, 'columns': [col], 'ref_columns': ['id'], 'on_update': 'RESTRICT',
            'on_delete': 'CASCADE', 'card_parent': '1', 'card_child': '0..N'}


def models():
    a = {'tables': {'users': table('users'), 'posts': table('posts', ('id', 'user_id'))},
         'relations': [rel('posts_user_fk', 'posts', 'users', 'user_id')], 'external_fks': [], 'external_relations': [],
         'groups': {'COMPTES': ['users'], 'CONTENU': ['posts']}}
    b = {'tables': {'users': table('users'), 'orders': table('orders', ('id', 'a_user'))},
         'relations': [], 'external_fks': ['orders.a_user -> base_a.users'], 'groups': {},
         'external_relations': [{**rel('orders_a_user_fk', 'orders', 'Users', 'a_user'), 'ref_schema': 'BASE_A'}]}
    return a, b


SRCS = [{'label': 'A', 'prefix': 'a_', 'kind': 'db', 'db': 'base_a'}, {'label': 'B', 'prefix': 'b_', 'kind': 'sql', 'sql': 'b.sql'}]


def merge(models, srcs=SRCS):
    return aggregate.merge(models, srcs)[0]


def test_fusion_prefixe_tables_relations_groupes():
    m = merge(list(models()))
    assert list(m['tables']) == ['a_posts', 'a_users', 'b_orders', 'b_users']  # trie : meme ordre qu'une source seule
    assert all(m['tables'][t]['name'] == t for t in m['tables'])
    r = next(r for r in m['relations'] if r['name'] == 'a_posts_user_fk')
    assert (r['from'], r['to']) == ('a_posts', 'a_users') and not r.get('cross')
    assert m['groups'] == {'A': ['a_users', 'a_posts'], 'B': ['b_users', 'b_orders']}
    assert m['domains'] == {'A': {'COMPTES': ['a_users'], 'CONTENU': ['a_posts']}, 'B': {}}
    assert m['source']['kind'] == 'aggregate' and [p['label'] for p in m['source']['parts']] == ['A', 'B']


def test_relations_triees():
    a, b = models()
    a['relations'].insert(0, rel('z_fk', 'users', 'posts', 'id'))
    m = merge([a, b])
    assert [(r['from'], r['name']) for r in m['relations']] == sorted((r['from'], r['name']) for r in m['relations'])


def test_sans_domaines_pas_de_cle():
    a, b = models()
    a['groups'] = {}
    assert 'domains' not in merge([a, b])


def test_fk_vers_une_base_de_l_agregat_dessinee():
    """B.orders.a_user -> BASE_A.Users, serveur insensible a la casse : relation entre bases, colonne marquee fk, FK reliee
    transmise a la reecriture du SQL."""
    m, xrefs = aggregate.merge(list(models()), SRCS)
    r = next(r for r in m['relations'] if r.get('cross'))
    assert (r['from'], r['to'], r['name']) == ('b_orders', 'a_users', 'b_orders_a_user_fk') and 'ref_schema' not in r
    assert 'case_sensitive' not in r
    assert next(c for c in m['tables']['b_orders']['columns'] if c['name'] == 'a_user')['fk']
    assert m['external_fks'] == [] and xrefs == {'a_': {}, 'b_': {('BASE_A', 'Users'): 'a_users'}}


def test_fk_serveur_sensible_a_la_casse_non_reliee():
    """lower_case_table_names=0 : BASE_A n'est pas base_a (comme extract.py, bug « Shop »/« shop »)."""
    a, b = models()
    b['external_relations'][0]['case_sensitive'] = True
    m, xrefs = aggregate.merge([a, b], SRCS)
    assert not any(r.get('cross') for r in m['relations']) and xrefs['b_'] == {}
    assert m['external_fks'] == ['b_orders.a_user -> BASE_A.Users']


def test_fk_vers_une_base_hors_agregat_reste_externe():
    srcs = [{**SRCS[0], 'kind': 'sql', 'sql': 'a.sql'}, SRCS[1]]  # base_a n'est plus une source db : rien a relier
    m = merge(list(models()), srcs)
    assert not any(r.get('cross') for r in m['relations'])
    assert m['external_fks'] == ['b_orders.a_user -> BASE_A.Users']
    assert not next(c for c in m['tables']['b_orders']['columns'] if c['name'] == 'a_user')['fk']


@pytest.mark.parametrize('what', ['table', 'contrainte'])
def test_nom_trop_long_refuse(what):
    a, b = models()
    long = 'x' * 63
    if what == 'table':
        a['tables'][long] = table(long)
    else:
        a['relations'].append(rel(long, 'posts', 'users', 'user_id'))
    with pytest.raises(SystemExit) as e:
        merge([a, b])
    assert what in str(e.value) and 'trop long' in str(e.value)


@pytest.mark.parametrize('case', ['prefixe_imbrique', 'casse'])
def test_table_en_double_apres_prefixe_refusee(case):
    """a_ + b_x et a_b_ + x donnent a_b_x ; a_ + Bx et a_ + bx (autre source) : meme table pour un MySQL insensible a la casse."""
    a, b = models()
    if case == 'prefixe_imbrique':
        srcs = [SRCS[0], {**SRCS[1], 'prefix': 'a_b_'}]
        a['tables']['b_x'] = table('b_x')
        b['tables']['x'] = table('x')
    else:
        srcs = [SRCS[0], {**SRCS[1], 'prefix': 'a_'}]
        a['tables'], a['relations'], a['groups'] = {'Bx': table('Bx')}, [], {}
        b['tables'], b['external_relations'] = {'bx': table('bx')}, []
    with pytest.raises(SystemExit) as e:
        aggregate.merge([a, b], srcs)
    assert 'table en double' in str(e.value)


def test_contrainte_en_double_apres_prefixe_refusee():
    a, b = models()
    srcs = [SRCS[0], {**SRCS[1], 'prefix': 'a_p'}]
    a['relations'].append(rel('ost_x', 'posts', 'users', 'user_id'))  # a_ + ost_x = a_ost_x
    b['relations'].append(rel('_ost_x', 'orders', 'users', 'id'))  # a_p + _ost_x ... = a_p_ost_x : distinct
    b['relations'].append(rel('osts_user_fk', 'orders', 'users', 'id'))  # a_p + osts_user_fk = a_posts_user_fk : collision
    with pytest.raises(SystemExit) as e:
        aggregate.merge([a, b], srcs)
    assert 'contrainte en double' in str(e.value) and 'a_posts_user_fk' in str(e.value)


DUMP = """/*!40101 SET NAMES utf8mb4 */;
CREATE TABLE `orders` (
  `id` int NOT NULL,
  `a_user` int NOT NULL,
  `ref` int DEFAULT NULL,
  `x` int DEFAULT NULL,
  `y` int DEFAULT NULL,
  `note` varchar(80) DEFAULT 'REFERENCES `x`' COMMENT 'voir CONSTRAINT `k` et REFERENCES `d`.`u`',
  `memo` text COMMENT 'cf.  CONSTRAINT `k2` FOREIGN KEY (`a`) REFERENCES `t2` (`id`) ;  CONSTRAINT `c2` CHECK ((1))',
  PRIMARY KEY (`id`),
  KEY `orders_a_user_fk` (`a_user`),
  CONSTRAINT `orders_a_user_fk` FOREIGN KEY (`a_user`) REFERENCES `BASE_A`.`Users` (`id`),
  CONSTRAINT `orders_ref_fk` FOREIGN KEY (`ref`) REFERENCES `orders` (`id`),
  CONSTRAINT `orders_x_fk` FOREIGN KEY (`x`) REFERENCES `ailleurs`.`t` (`id`),
  CONSTRAINT `orders_y_fk` FOREIGN KEY (`y`) REFERENCES `base_a`.`absente` (`id`),
  CONSTRAINT `orders_chk` CHECK ((`id` > 0))
) ENGINE=InnoDB COMMENT='REFERENCES `z`';
CREATE TABLE `odd``name` (
  `id` int NOT NULL
) ENGINE=InnoDB;
"""
XREFS = {('BASE_A', 'Users'): 'a_users'}


def test_reecriture_sql():
    out = aggregate.rewrite_sql(DUMP, SRCS[1], XREFS)
    assert out.startswith('-- ===== B (sql) =====\n')
    assert 'CREATE TABLE `b_orders` (' in out and 'CREATE TABLE `b_odd``name` (' in out
    assert 'CONSTRAINT `b_orders_a_user_fk` FOREIGN KEY (`a_user`) REFERENCES `a_users` (`id`)' in out  # FK reliee par merge
    assert 'CONSTRAINT `b_orders_ref_fk` FOREIGN KEY (`ref`) REFERENCES `b_orders` (`id`)' in out
    assert 'REFERENCES `ailleurs`.`t` (`id`)' in out  # autre base : inchange
    assert 'REFERENCES `base_a`.`absente` (`id`)' in out  # base de l'agregat mais FK non reliee : comme le modele
    assert 'CONSTRAINT `b_orders_chk` CHECK ((`id` > 0))' in out  # CHECK : nom prefixe
    assert 'KEY `orders_a_user_fk` (`a_user`)' in out  # nom d'index : propre a sa table, inchange


def test_reecriture_sql_ne_touche_pas_au_texte_des_valeurs():
    """DEFAULT, COMMENT de colonne et de table : du texte, jamais reecrit meme s'il contient REFERENCES ou CONSTRAINT."""
    out = aggregate.rewrite_sql(DUMP, SRCS[1], XREFS)
    assert "DEFAULT 'REFERENCES `x`' COMMENT 'voir CONSTRAINT `k` et REFERENCES `d`.`u`'," in out
    # clauses completes dans un commentaire : seule une ligne qui COMMENCE par une contrainte est de la structure
    assert "COMMENT 'cf.  CONSTRAINT `k2` FOREIGN KEY (`a`) REFERENCES `t2` (`id`) ;  CONSTRAINT `c2` CHECK ((1))'," in out
    assert "COMMENT='REFERENCES `z`';" in out


def test_reecriture_sql_contrainte_longue_ou_en_double_refusee():
    with pytest.raises(SystemExit) as e:
        aggregate.rewrite_sql('  CONSTRAINT `%s` CHECK ((1))\n' % ('c' * 63), SRCS[1], {})
    assert 'trop long' in str(e.value)
    cons = {}
    aggregate.rewrite_sql('  CONSTRAINT `k` CHECK ((1))\n', {**SRCS[0], 'prefix': 'b_'}, {}, cons)
    with pytest.raises(SystemExit) as e:
        aggregate.rewrite_sql('  CONSTRAINT `K` CHECK ((1))\n', SRCS[1], {}, cons)
    assert 'contrainte en double' in str(e.value)


def test_check_homonymes_d_une_meme_source_acceptes():
    """MariaDB nomme CONSTRAINT_1 le CHECK sans nom de chaque table : homonymes dans UNE source, valides sur son serveur."""
    dump = ('CREATE TABLE `t1` (\n  `a` int,\n  CONSTRAINT `CONSTRAINT_1` CHECK (`a` > 0)\n);\n'
            'CREATE TABLE `t2` (\n  `a` int,\n  CONSTRAINT `CONSTRAINT_1` CHECK (`a` > 0)\n);\n')
    out = aggregate.rewrite_sql(dump, SRCS[1], {}, {})
    assert out.count('CONSTRAINT `b_CONSTRAINT_1` CHECK') == 2
