"""Données des rubriques de l'onglet Marché : data/marche/{cycle,exces,macro,inities}.json.

Uniquement des sources publiques et gratuites, sans clé. Chaque rubrique est indépendante :
en cas d'échec, l'ancien fichier est gardé et sa date « maj » montre qu'il n'est plus à jour.
Lancé par .github/workflows/marche.yml.
"""
import csv, datetime as dt, io, json, os, subprocess, sys, time, urllib.request
import xml.etree.ElementTree as ET

RACINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
DOSSIER = os.path.join(RACINE, 'data', 'marche')
UA = 'portefeuille-app/1.0'
UTC = dt.timezone.utc


def get(url, timeout=60):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def lire(nom):
    try:
        with open(os.path.join(DOSSIER, nom + '.json')) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def jour(ts):
    return dt.datetime.fromtimestamp(ts, UTC).strftime('%Y-%m-%d')


# ---------- cycle du bitcoin (Bitstamp, une clôture par semaine depuis 2011) ----------
def cycle():
    prix, debut = {}, int(dt.datetime(2011, 9, 1, tzinfo=UTC).timestamp())
    while debut < time.time():
        o = json.loads(get(f'https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=86400&limit=1000&start={debut}'))['data']['ohlc']
        if not o:
            break
        prix.update({jour(int(x['timestamp'])): float(x['close']) for x in o})
        fin = int(o[-1]['timestamp']) + 86400
        if fin <= debut:
            break
        debut = fin
        time.sleep(.5)
    js = sorted(prix)
    if len(js) < 5000:
        raise ValueError(f'{len(js)} jours seulement')
    # clôtures du dimanche, plus la dernière connue ; moyenne sur les 200 dernières semaines
    sem = [d for d in js if dt.date.fromisoformat(d).weekday() == 6]
    if js[-1] != sem[-1]:
        sem.append(js[-1])
    v = [prix[d] for d in sem]
    m = [round(sum(v[i - 199:i + 1]) / 200, 2) if i >= 199 else None for i in range(len(v))]
    return {'src': 'Bitstamp', 'd': sem, 'p': [round(x, 2) for x in v], 'm': m}


# ---------- excès : peur et avidité (Alternative.me) ----------
def exces():
    r = json.loads(get('https://api.alternative.me/fng/?limit=0'))['data']
    par = {jour(int(x['timestamp'])): int(x['value']) for x in r}
    if len(par) < 300:
        raise ValueError(f'{len(par)} jours seulement')
    d = sorted(par)
    return {'src': 'Alternative.me', 'd': d, 'v': [par[x] for x in d]}


# ---------- macro (Réserve fédérale de Saint-Louis) ----------
def curl(url):
    # FRED fait attendre les clients Python plusieurs minutes, pas curl
    return subprocess.run(['curl', '-sSfL', '--max-time', '40', url], capture_output=True, text=True, check=True).stdout


def fred(serie, debut='2015-01-01'):
    rows = {}
    for r in csv.reader(io.StringIO(curl(f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={serie}&cosd={debut}'))):
        try:
            rows[str(dt.date.fromisoformat(r[0]))] = float(r[1])
        except (IndexError, ValueError):
            continue
    if len(rows) < 24:
        raise ValueError(f'{serie} : {len(rows)} valeurs')
    return rows


def sur_un_an(rows):
    out = {}
    for d, v in rows.items():
        av = rows.get(f'{int(d[:4]) - 1}{d[4:]}')
        if av:
            out[d] = round((v / av - 1) * 100, 2)
    return out


def macro():
    vieux, s, ok = lire('macro').get('s', {}), {}, 0
    for cle, serie, an, mois in [('taux', 'DFEDTARU', 0, 0), ('taux_bas', 'DFEDTARL', 0, 0), ('cpi', 'CPIAUCSL', 1, 1),
                                 ('cpi_core', 'CPILFESL', 1, 1), ('m2', 'M2SL', 1, 1), ('chomage', 'UNRATE', 0, 1),
                                 ('t10', 'DGS10', 0, 0)]:
        try:
            r = fred(serie)
            r = sur_un_an(r) if an else r
            ds = sorted(r)
            if not mois:  # séries quotidiennes : une valeur par semaine, chaque changement de taux, et la dernière
                ds = [d for i, d in enumerate(ds) if i == len(ds) - 1 or dt.date.fromisoformat(d).weekday() == 2
                      or (cle.startswith('taux') and i and r[ds[i - 1]] != r[d])]
            s[cle] = {'d': ds, 'v': [r[d] for d in ds]}
            ok += 1
        except Exception as e:
            print('ÉCHEC macro', cle, e, file=sys.stderr)
            if cle in vieux:
                s[cle] = vieux[cle]
        time.sleep(1)
    if not ok:
        raise RuntimeError('aucune série')
    return {'src': 'FRED', 's': s}


# ---------- achats et ventes des dirigeants (SEC, formulaire 4) ----------
def txt(n, chemin):
    x = n.find(chemin)
    return (x.text or '').strip() if x is not None and x.text else ''


def form4(cik, acc, doc):
    url = f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace("-", "")}/{doc.split("/")[-1]}'
    r = ET.fromstring(get(url))
    o = r.find('reportingOwner')
    qui, rel = txt(o, 'reportingOwnerId/rptOwnerName'), o.find('reportingOwnerRelationship')
    vrai = lambda c: rel is not None and txt(rel, c).lower() in ('1', 'true')
    role = (txt(rel, 'officerTitle') if vrai('isOfficer') else '') or ('Administrateur' if vrai('isDirector') else
            'Actionnaire à plus de 10 %' if vrai('isTenPercentOwner') else '')
    plan = txt(r, 'aff10b5One').lower() in ('1', 'true')
    cumul = {}
    for t in r.iterfind('nonDerivativeTable/nonDerivativeTransaction'):
        code = txt(t, 'transactionCoding/transactionCode')
        if code not in ('P', 'S'):  # achats et ventes en bourse seulement, pas les attributions ni les impôts
            continue
        q, p = txt(t, 'transactionAmounts/transactionShares/value'), txt(t, 'transactionAmounts/transactionPricePerShare/value')
        if not q or not p:
            continue
        k = (txt(t, 'transactionDate/value')[:10], code)
        a = cumul.setdefault(k, [0, 0])
        a[0] += float(q)
        a[1] += float(q) * float(p)
    return [{'d': d, 'c': c, 'n': qui, 'r': role, 'q': round(q), 'm': round(m), 'plan': int(plan)} for (d, c), (q, m) in cumul.items()]


def inities():
    with open(os.path.join(RACINE, 'data', 'fiches.json')) as f:
        fiches = json.load(f)['actifs']
    tickers = {v['ticker'].upper() for v in fiches.values() if v.get('type') == 'action' and v.get('ticker')}
    vieux, limite = lire('inities').get('a', {}), str(dt.date.today() - dt.timedelta(days=365))
    ciks = {x['ticker'].upper(): x['cik_str'] for x in json.loads(get('https://www.sec.gov/files/company_tickers.json')).values()}
    a, ok = {}, 0
    for t in sorted(tickers):
        if t not in ciks:
            continue
        try:
            rec = json.loads(get(f'https://data.sec.gov/submissions/CIK{int(ciks[t]):010d}.json'))['filings']['recent']
            faits = {k: v for k, v in vieux.get(t, {}).get('f', {}).items()}
            f = {}
            liste = [(acc, doc) for fm, acc, doc, d in zip(rec['form'], rec['accessionNumber'], rec['primaryDocument'], rec['filingDate'])
                     if fm == '4' and d >= limite]
            for acc, doc in liste[:250]:
                if acc not in faits:
                    time.sleep(.2)
                    try:
                        faits[acc] = form4(ciks[t], acc, doc)
                    except (ET.ParseError, AttributeError, ValueError) as e:
                        print('formulaire illisible', t, acc, e, file=sys.stderr)
                        continue
                f[acc] = faits[acc]
            a[t] = {'cik': ciks[t], 'f': f}
            ok += 1
        except Exception as e:
            print('ÉCHEC initiés', t, e, file=sys.stderr)
            if t in vieux:
                a[t] = vieux[t]
        time.sleep(.3)
    if not ok:
        raise RuntimeError('aucune société')
    return {'src': 'SEC', 'a': a}


def main():
    os.makedirs(DOSSIER, exist_ok=True)
    tout = {'cycle': cycle, 'exces': exces, 'macro': macro, 'inities': inities}
    ok = 0
    for nom in sys.argv[1:] or tout:
        try:
            d = tout[nom]()
        except Exception as e:
            print(f'::warning::Marché, {nom} : {type(e).__name__} {e}')
            continue
        vieux = lire(nom)
        ok += 1
        # « maj » ne bouge que si les données changent, « vu » donnerait un commit à chaque passage
        if {k: v for k, v in vieux.items() if k != 'maj'} == d:
            print(nom, 'inchangé')
            continue
        with open(os.path.join(DOSSIER, nom + '.json'), 'w') as f:
            json.dump({'maj': dt.datetime.now(UTC).strftime('%Y-%m-%dT%H:%MZ'), **d}, f, separators=(',', ':'), ensure_ascii=False)
        print(nom, 'à jour,', os.path.getsize(os.path.join(DOSSIER, nom + '.json')) // 1024, 'Ko')
    if not ok:
        sys.exit(1)


if __name__ == '__main__':
    main()
