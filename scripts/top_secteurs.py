"""Les 10 plus grosses capitalisations de chaque secteur du S&P 500 → data/top-secteurs.json

Secteurs : liste publique des sociétés du S&P 500 (secteurs GICS). Ordre : fichier des sociétés de la SEC,
rangé de la plus grosse capitalisation à la plus petite. Lancé chaque semaine par .github/workflows/top-secteurs.yml.
"""
import csv, datetime as dt, io, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shorts import SECT, SP500, TICKERS, http, norm

FICHIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'top-secteurs.json')


def main():
    sp = {norm(r['Symbol']): r for r in csv.DictReader(io.StringIO(http(SP500)[0]))}
    S, vus = {k: [] for k in SECT.values()}, set()
    for rang, x in enumerate(json.loads(http(TICKERS)[0]).values(), 1):
        r = sp.get(norm(x['ticker']))
        if not r or x['cik_str'] in vus:  # une seule ligne par société (Alphabet a deux actions cotées)
            continue
        vus.add(x['cik_str'])
        l = S[SECT[r['GICS Sector']]]
        if len(l) < 10:
            l.append([r['Symbol'].replace('-', '.'), r['Security'].split(' (')[0]])
            print(rang, r['GICS Sector'], r['Symbol'], r['Security'])
    if any(len(l) < 10 for l in S.values()):
        raise SystemExit('un secteur est incomplet : fichier non remplacé')
    try:
        with open(FICHIER) as f:
            vieux = json.load(f)
    except (OSError, ValueError):
        vieux = {}
    with open(FICHIER, 'w') as f:
        json.dump({'maj': dt.date.today().isoformat(), 'S': S}, f, ensure_ascii=False, separators=(',', ':'))
    print('classement', 'inchangé' if vieux.get('S') == S else 'mis à jour')


if __name__ == '__main__':
    main()
