#!/usr/bin/env bash
# dbschema : schema de BDD relationnelle -> HTML interactif + PNG + SQL (+ mise en page Workbench).
# Usage :
#   dbschema.sh all  (--sql F | --laravel DIR | --db NOM) --out DIR --name NOM [--groups F.json] [--cards F.json] [--frames]
#                    [--hub K|off] [--title "..."] [--mwb MODELE.mwb] [--trust-repo] [--keep-framework]
#   dbschema.sh all  --aggregate MANIFESTE.json --out DIR --name NOM [--hub K|off] [--title "..."]   plusieurs bases, une couleur par base
#   dbschema.sh test [options pytest]   tests du skill : node:test (tests/js) puis pytest (ex. -m unit, -m "not perf")
# Ecritures BDD : uniquement dans des bases jetables zz_dbschema_* (supprimees en fin d'extraction, meme en erreur).
# Workbench n'est jamais lance (mono-instance : un --run-script part dans la session ouverte de l'utilisateur).
set -euo pipefail
SKILL="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
die() { echo "dbschema: $*" >&2; exit 2; }
# python3 s'il tourne vraiment (sous Windows, python3 est souvent le raccourci du Microsoft Store), sinon python ; 3.10 minimum (3.9 en fin de vie, et pytest corrige exige 3.10)
PY=()
for p in python3 python; do
  if "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then PY=("$p" -I); break; fi
done
[ ${#PY[@]} -gt 0 ] || die "Python 3.10+ introuvable (python3 ou python)"

cmd="${1:-}"; shift || true
case "$cmd" in
  test)
    # pytest hors -I : il peut etre installe dans le site utilisateur (pip install --user -r requirements-dev.txt)
    "${PY[0]}" -c 'import pytest' 2>/dev/null || die "pytest absent : pip install -r $SKILL/requirements-dev.txt"
    [ -d "$SKILL/node_modules/elkjs" ] || (cd "$SKILL" && npm ci --ignore-scripts --no-audit --no-fund >/dev/null) || die "npm ci a echoue"
    node --test "$SKILL"/tests/js/*.test.mjs || exit 1
    cd "$SKILL" && exec "${PY[0]}" -m pytest "$@" ;;
  all) ;;
  *) sed -n '2,9p' "$0"; exit 2 ;;
esac

src=() out="" name="" groups="" cards="" frames="" hub="" title="" mwb="" trust="" keep="" agg=""
while [ $# -gt 0 ]; do
  case "$1" in
    --sql|--laravel|--db) [ ${#src[@]} -eq 0 ] || die "une seule source (${src[0]} deja donnee, puis $1)"; src=("$1" "$2"); shift 2 ;;
    --aggregate) agg="$2"; shift 2 ;;
    --keep-framework) keep="--keep-framework"; shift ;;
    --out) out="$2"; shift 2 ;;
    --name) name="$2"; shift 2 ;;
    --groups) groups="$2"; shift 2 ;;
    --cards) cards="$2"; shift 2 ;;
    --frames) frames="--frames"; shift ;;
    --hub) hub="--hub=$2"; shift 2 ;;
    --trust-repo) trust="--trust-repo"; shift ;;
    --title) title="$2"; shift 2 ;;
    --mwb) mwb="$2"; shift 2 ;;
    *) die "option inconnue : $1" ;;
  esac
done
if [ -n "$agg" ]; then
  # sources, groupes, cartes, --trust-repo et --keep-framework sont dans le manifeste, par source
  [ ${#src[@]} -eq 0 ] || die "--aggregate exclut ${src[0]} (les sources sont dans le manifeste)"
  for o in "$groups:--groups" "$cards:--cards" "$trust:--trust-repo" "$keep:--keep-framework"; do
    [ "${o%:*}" = "" ] || die "--aggregate : ${o##*:} se donne par source dans le manifeste"
  done
  [ -z "$mwb" ] || die "--aggregate : --mwb refuse (le modele Workbench n'a pas les noms prefixes)"
  frames="--frames"  # un cadre par base
else
  [ ${#src[@]} -eq 2 ] || die "source manquante (--sql | --laravel | --db | --aggregate)"
fi
[[ "$name" =~ ^[A-Za-z0-9._-]+$ && "$name" != .* ]] || die "--name : lettres, chiffres, . _ - seulement (pas de chemin)"
[[ -z "$hub" || "$hub" =~ ^--hub=([0-9]+|off)$ ]] || die "--hub : un nombre ou off"
[ -n "$out" ] && [ -n "$name" ] || die "--out et --name obligatoires"
[ -d "$SKILL/node_modules/elkjs" ] || (cd "$SKILL" && npm ci --ignore-scripts --no-audit --no-fund >/dev/null) || die "npm ci a echoue dans $SKILL"
# manifeste valide AVANT de creer le dossier de sortie (un manifeste refuse ne laisse rien)
[ -z "$agg" ] || "${PY[@]}" "$SKILL/lib/aggregate.py" "$agg" --check || exit 2
mkdir -p "$out/_build"
debut="$out/_build/.debut"; : > "$debut"  # repere de date : un livrable plus ancien vient d'une execution precedente

echo "== extraction"
if [ -n "$agg" ]; then
  "${PY[@]}" "$SKILL/lib/aggregate.py" "$agg" --build "$out/_build" --out "$out/_build/model.json" --sql-out "$out/$name.sql"
else
  "${PY[@]}" "$SKILL/lib/extract.py" "${src[@]}" --out "$out/_build/model.json" --sql-out "$out/$name.sql" ${groups:+--groups "$groups"} ${cards:+--cards "$cards"} ${trust:+"$trust"} ${keep:+"$keep"}
fi

echo "== mise en page, controles, rendus"
node "$SKILL/lib/build.mjs" "$out/_build/model.json" "$out" "$name" ${frames:+"$frames"} ${hub:+"$hub"} --title="${title:-$name}"

echo "== Workbench"
"${PY[@]}" "$SKILL/lib/workbench.py" script "$out/_build/layout_all.json" "$out/${name}_workbench_layout.py"
if [ -n "$mwb" ]; then
  "${PY[@]}" "$SKILL/lib/workbench.py" patch "$out/_build/layout_all.json" "$mwb" "$out/${name}_layout.mwb"
fi
echo "== livrables"
ls -la "$out" | grep -v "_build"
if [ "$out/$name.png" -nt "$debut" ]; then
  echo "RAPPEL : LIRE $out/$name.png (outil Read) avant d'annoncer quoi que ce soit."
else
  echo "PNG NON PRODUIT par cette execution : $out/$name.png absent ou ancien (ne pas le lire comme le resultat). Verifier le HTML."
fi
