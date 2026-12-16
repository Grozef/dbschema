// layout() + check() sur des modeles minimaux et sur les fixtures (sans base ni navigateur : table de chasse Tahoma figee).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { layout, visibleColumns, shortType, packComponents, footprint } from '../../lib/layout.mjs';
import { check } from '../../lib/check.mjs';
import { mini, loadModel } from './helpers.mjs';

const ok = (lay) => { const r = check(lay); assert.ok(r.ok, JSON.stringify(r).slice(0, 600)); return r; };

test('une table seule', async () => {
  const lay = await layout(mini({ a: ['x'] }));
  assert.deepEqual(Object.keys(lay.tables), ['a']);
  assert.equal(lay.edges.length, 0);
  ok(lay);
});

test('deux tables liees : un lien, deux etiquettes', async () => {
  const lay = await layout(mini({ p: [], c: ['p_id'] }, [['c', 'p_id', 'p', 'id']]));
  assert.equal(lay.edges.length, 1);
  assert.deepEqual(lay.edges[0].labels.map((l) => l.text).sort(), ['0..N', '1']);
  ok(lay);
});

test('auto-reference tracee', async () => {
  const lay = await layout(mini({ t: ['parent_id'] }, [['t', 'parent_id', 't', 'id', '0..1']]));
  assert.equal(lay.edges.length, 1);
  assert.ok(lay.edges[0].points.length >= 2);
  ok(lay);
});

test('hub au-dela de K : liens en amorces, hub off : liens complets', async () => {
  const tables = { h: [] }, rels = [];
  for (let i = 0; i < 4; i++) { tables['t' + i] = ['h_id']; rels.push(['t' + i, 'h_id', 'h', 'id']); }
  const m = mini(tables, rels);
  const split = await layout(m, { hub: 3 });
  assert.deepEqual(split.hubs, ['h']);
  assert.equal(split.splits.length, 4);
  ok(split);
  const full = await layout(m, { hub: 'off' });
  assert.equal(full.splits.length, 0);
  assert.equal(full.edges.length, 4);
  ok(full);
});

test('mode names : table vers 3 hubs, amorces sans superposition (bug a 250 tables)', async () => {
  const tables = { h1: [], h2: [], h3: [] }, rels = [];
  for (const t of ['x', 'y']) { tables[t] = ['a', 'b', 'c']; ['h1', 'h2', 'h3'].forEach((h, k) => rels.push([t, 'abc'[k], h, 'id'])); }
  const lay = await layout(mini(tables, rels), { mode: 'names', hub: 1 });
  assert.deepEqual(lay.hubs.sort(), ['h1', 'h2', 'h3']);
  const x = lay.splits.filter((s) => s.from === 'x');
  assert.equal(new Set(x.map((s) => s.side)).size, x.length);  // au plus une amorce par cote
  ok(lay);
});

for (const mode of ['all', 'keys', 'names']) {
  test(`fixture edge-cases, mode ${mode} : controles OK`, async () => ok(await layout(loadModel('edge.model.json'), { mode })));
  test(`fixture demo, mode ${mode} : controles OK`, async () => ok(await layout(loadModel('demo.model.json'), { mode })));
}

test('fixture demo avec cadres par domaine : controles OK', async () => ok(await layout(loadModel('demo.model.json'), { mode: 'all', frames: true })));

// Agregat : 5 bases sans lien entre elles, une par cadre. ELK aligne les cadres sans lien sur une seule file (2476x19982 sur
// 5 bases reelles le 2026-12-16 ; ici 5 etoiles de 10 tables : 4130x1132 sans rangement, 2784x2032 avec) : les cadres sont
// ranges comme des composantes, cadre entier deplace avec ses tables.
test('cadres sans lien entre eux : ranges en paysage, chaque cadre contient ses tables, controles OK', async () => {
  const tables = {}, rels = [], groups = {};
  for (let g = 0; g < 5; g++) {
    groups['G' + g] = [];
    for (let i = 0; i < 10; i++) {
      const t = `g${g}_t${i}`;
      tables[t] = i ? ['p_id', 'x', 'y'] : ['a', 'b', 'c'];
      groups['G' + g].push(t);
      if (i) rels.push([t, 'p_id', `g${g}_t0`, 'id']);
    }
  }
  const lay = await layout(mini(tables, rels, groups), { mode: 'all', frames: true });
  ok(lay);
  assert.ok(lay.width / lay.height >= 0.5 && lay.width / lay.height <= 2, `${lay.width}x${lay.height}`);
  const fr = Object.entries(lay.groups);
  assert.equal(fr.length, 5);
  for (const [g, r] of fr) for (const t of groups[g]) {
    const b = lay.tables[t];
    assert.ok(b.x >= r.x && b.y >= r.y && b.x + b.w <= r.x + r.w && b.y + b.h <= r.y + r.h, `${t} hors de ${g}`);
  }
  for (const [g, a] of fr) for (const [h, b] of fr) if (g < h) assert.ok(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y, `${g} chevauche ${h}`);
});

// Etoile de 10 enfants (hub off : liens traces, une seule composante). NETWORK_SIMPLEX seul les empile dans une couche
// (490x2770) ; MIN_WIDTH etale les couches (4/2 : 1014x2113, -1/-1 : 1790x817, retenu). Prouve que MIN_WIDTH est essaye,
// pas que le minimum est choisi.
test('etoile de 10 enfants : couches etalees (MIN_WIDTH)', async () => {
  const tables = { p: [] }, rels = [];
  for (let i = 0; i < 10; i++) { tables['c' + i] = ['p_id', 'a', 'b', 'c', 'd', 'e']; rels.push(['c' + i, 'p_id', 'p', 'id']); }
  const lay = await layout(mini(tables, rels), { hub: 'off' });
  assert.ok(lay.height < lay.width * 3, `${Math.round(lay.width)}x${Math.round(lay.height)}`);
  ok(lay);
});

// Encombrement : a ecran 16:10 egal, la mise en page de plus petite surface gagne (l'ancien score max(largeur, hauteur x 1,6)
// les jugeait egales) ; un portrait de surface moindre perd contre un paysage.
test('footprint : les deux dimensions comptent, le portrait reste ecarte', () => {
  assert.ok(footprint(2811, 800) < footprint(2811, 1661));
  assert.ok(footprint(1700, 1750) < footprint(2800, 1750));
  assert.ok(footprint(1790, 817) < footprint(490, 2770));
});

// 6 tables liees + 2 sans lien. Score a une dimension : 1310x896 ; avec la surface : 1100x896 (meme hauteur, moins large).
test('mise en page de plus petite surface retenue a hauteur egale', async () => {
  const lay = await layout(mini({ t0: ['c0', 'c1', 'c2', 'c3', 'c4', 'c5'], t1: ['f0', 'c0', 'c1', 'c2'],
    t2: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7'], t3: ['f0', 'f1', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5'],
    t4: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5', 'c6'], t5: ['f0', 'c0'], s0: ['c0', 'c1', 'c2', 'c3'], s1: ['c0', 'c1', 'c2', 'c3', 'c4', 'c5'] },
  [['t1', 'f0', 't0', 'id'], ['t2', 'f0', 't1', 'id'], ['t3', 'f0', 't0', 'id'], ['t3', 'f1', 't0', 'id'], ['t4', 'f0', 't1', 'id'], ['t5', 'f0', 't2', 'id']]), { hub: 'off' });
  assert.ok(lay.width < 1200 && lay.height < 950, `${Math.round(lay.width)}x${Math.round(lay.height)}`);
  ok(lay);
});

// 8 tables liees, une seule composante (aucun rangement) : seul le choix entre les couches candidates joue. Deux candidats de
// meme largeur 1270 : 772 de haut pour l'ancien score (ecran 16:10 egal, premier garde), 731 avec la surface.
test('choix des couches : a largeur egale, le candidat le moins haut est retenu', async () => {
  const lay = await layout(mini({ t0: ['c0', 'c1', 'c2', 'c3'], t1: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4'], t2: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4'],
    t3: ['f0', 'c0'], t4: ['f0', 'c0', 'c1'], t5: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5', 'c6'], t6: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5'],
    t7: ['f0', 'f1', 'c0', 'c1', 'c2', 'c3', 'c4'] },
  [['t1', 'f0', 't0', 'id'], ['t2', 'f0', 't0', 'id'], ['t3', 'f0', 't0', 'id'], ['t4', 'f0', 't2', 'id'], ['t5', 'f0', 't1', 'id'], ['t6', 'f0', 't4', 'id'],
    ['t7', 'f0', 't6', 'id'], ['t7', 'f1', 't5', 'id']]), { hub: 'off' });
  assert.ok(lay.width < 1300 && lay.height < 750, `${Math.round(lay.width)}x${Math.round(lay.height)}`);
  ok(lay);
});

// 6 tables liees + 3 sans lien : le rangement dans les creux est garde s'il reduit l'encombrement (1010x819). Juge a l'ancien
// score, il etait annule et la mise en page d'ELK restait (1100x850).
test('rangement des tables sans lien garde quand il reduit la surface', async () => {
  const lay = await layout(mini({ t0: ['c0', 'c1', 'c2', 'c3', 'c4', 'c5'], t1: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5'], t2: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4'],
    t3: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4'], t4: ['f0', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5'], t5: ['f0', 'f1', 'c0', 'c1', 'c2', 'c3', 'c4', 'c5', 'c6', 'c7'],
    s0: ['c0', 'c1', 'c2', 'c3'], s1: ['c0', 'c1', 'c2', 'c3'], s2: ['c0', 'c1'] },
  [['t1', 'f0', 't0', 'id'], ['t2', 'f0', 't0', 'id'], ['t3', 'f0', 't1', 'id'], ['t4', 'f0', 't1', 'id'], ['t5', 'f0', 't2', 'id'], ['t5', 'f1', 't3', 'id']]), { hub: 'off' });
  assert.ok(lay.width < 1050 && lay.height < 835, `${Math.round(lay.width)}x${Math.round(lay.height)}`);
  ok(lay);
});

// Composante large (a en haut, b dessous a gauche : creux a droite de b, traverse par le lien b -> a) + table isolee s.
// L'ancien rangement en etageres la mettait sur une rangee sous la composante ; elle doit loger dans le creux, sans toucher
// table ni segment du lien.
test('packComponents : table isolee logee dans le creux de la grande composante', () => {
  const out = {
    tables: { a: { x: 40, y: 40, w: 2000, h: 100 }, b: { x: 40, y: 300, w: 300, h: 600 }, s: { x: 40, y: 1200, w: 200, h: 100 } },
    edges: [{ from: 'b', to: 'a', points: [[340, 330], [560, 330], [560, 140]] }], splits: [], width: 2080, height: 1340,
  };
  packComponents(out, [{ from: 'b', to: 'a' }]);
  const { a, b, s } = out.tables, pts = out.edges[0].points;
  const hit = (p, q) => p.x < q.x + q.w && q.x < p.x + p.w && p.y < q.y + q.h && q.y < p.y + p.h;
  assert.ok(s.y + s.h <= b.y + b.h, JSON.stringify(out.tables));
  const seg = (p, q) => ({ x: Math.min(p[0], q[0]), y: Math.min(p[1], q[1]), w: Math.abs(p[0] - q[0]) + 1, h: Math.abs(p[1] - q[1]) + 1 });
  assert.ok(!hit(s, a) && !hit(s, b), JSON.stringify(out.tables));
  assert.ok(pts.slice(1).every((q, k) => !hit(s, seg(pts[k], q))), JSON.stringify({ s, pts }));
  assert.ok(out.height <= 40 + 900 + 30 + 40 + 1, `hauteur ${out.height}`);
});

test('mise en page deterministe', async () => {
  const m = loadModel('demo.model.json');
  assert.deepEqual(await layout(m), await layout(m));
});

for (const mode of ['all', 'keys', 'names']) {
  test(`table, hub et groupe nommes __proto__ : cles ordinaires (mode ${mode})`, async () => {
    // le modele arrive par JSON.parse (cle propre "__proto__"), comme model.json ; bug reel : crash du mode names
    const tables = { zzproto: [] }, rels = [];
    for (let i = 0; i < 3; i++) { tables['c' + i] = ['p_id']; rels.push(['c' + i, 'p_id', 'zzproto', 'id']); }
    const m = JSON.parse(JSON.stringify(mini(tables, rels, { zzproto: ['zzproto', 'c0'] })).replaceAll('"zzproto"', '"__proto__"'));
    for (const hub of [2, 'off']) {
      const lay = await layout(m, { mode, hub, frames: true });
      assert.ok(Object.keys(lay.tables).includes('__proto__'));
      if (hub === 2) assert.deepEqual(lay.hubs, ['__proto__']);
      ok(lay);
    }
  });
}

test('visibleColumns : mode cles garde PK, FK et colonnes referencees', () => {
  const t = { columns: [{ name: 'id', pk: true }, { name: 'p_id', fk: true }, { name: 'iso' }, { name: 'libre' }] };
  assert.deepEqual(visibleColumns(t, 'keys', new Set(['x.iso'])).map((c) => c.name), ['id', 'p_id']);
  assert.equal(visibleColumns(t, 'all').length, 4);
  assert.equal(visibleColumns(t, 'names').length, 0);
});

for (const col of ['constructor', 'toString', '__proto__', 'hasOwnProperty']) {
  for (const mode of ['all', 'names']) {
    test(`colonne FK "${col}" (hub + auto-reference), mode ${mode} : controles OK (revue du 2026-11-18)`, async () => {
      const tables = { h: [] }, rels = [];
      for (let i = 0; i < 3; i++) { tables['t' + i] = [col]; rels.push(['t' + i, col, 'h', 'id']); }
      tables.s = [col];
      rels.push(['s', col, 's', 'id', '0..1']);
      ok(await layout(JSON.parse(JSON.stringify(mini(tables, rels))), { mode, hub: 2 }));
    });
  }
}

test('colonnes au nom numerique (2, 10) : ordre des lignes conserve, controles OK (N3, revue du 2026-11-18)', async () => {
  const lay = await layout(mini({ p: [], c: ['note', '10', '2'] }, [['c', '2', 'p', 'id']]));
  assert.deepEqual(lay.tables.c.rows, ['id', 'note', '10', '2']);
  ok(lay);
});

test('ENUM tres long : type affiche tronque, carte de largeur bornee (revue du 2026-11-18)', async () => {
  const m = mini({ t: ['etat'] });
  m.tables.t.columns[1].type = 'enum(' + Array.from({ length: 40 }, (_, i) => `'valeur_numero_${i}'`).join(',') + ')';
  const st = shortType(m.tables.t.columns[1]);
  assert.equal(st.length, 40);
  assert.ok(st.endsWith('…'));
  const lay = await layout(m);
  assert.ok(lay.tables.t.w < 450, lay.tables.t.w);
  ok(lay);
});

test("shortType : coupe par caracteres, jamais au milieu d'un emoji", () => {
  const st = shortType({ type: "enum('" + '😀'.repeat(60) + "')" });
  assert.equal([...st].length, 40);
  assert.ok(!/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/.test(st), 'paire de substitution coupee');
});

test('shortType : majuscules, sans UNSIGNED', () => {
  assert.equal(shortType({ type: 'int unsigned' }), 'INT');
  assert.equal(shortType({ type: 'varchar(20)' }), 'VARCHAR(20)');
});
