"""Ventes à découvert par action (FINRA, Equity Short Interest), deux relevés par mois.

Passe par l'API officielle de FINRA avec un identifiant « Public » gratuit (secrets GitHub FINRA_ID et FINRA_SECRET).
Ses conditions autorisent la rediffusion gratuite et non commerciale, en citant FINRA comme source et propriétaire.
Produit data/shorts.json : {maj, d: [dates des positions], A: [[ticker, nom, secteur, [actions vendues à découvert par date], volume moyen/jour, jours pour racheter, division ?]]}
Lancé par .github/workflows/shorts.yml. Seuls les relevés manquants sont demandés.
"""
import base64, csv, datetime as dt, html, io, json, os, re, sys, time, urllib.error, urllib.request

FICHIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'shorts.json')
UA = 'portefeuille-app/1.0'
JETON = os.environ.get('FINRA_URL_JETON', 'https://ews.fip.finra.org/fip/rest/ews/oauth2/access_token?grant_type=client_credentials')
API = os.environ.get('FINRA_URL_API', 'https://api.finra.org')
JEU = 'group/otcMarket/name/consolidatedShortInterest'
TICKERS = os.environ.get('SEC_TICKERS', 'https://www.sec.gov/files/company_tickers.json')
SP500 = os.environ.get('SP500', 'https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv')
RELEVES, TAILLE = 24, 1500  # un an d'historique, 1 500 plus grandes sociétés
SECT = {'Information Technology': 'STEC', 'Financials': 'SFIN', 'Health Care': 'SSAN', 'Communication Services': 'SCOM', 'Industrials': 'SIND',
        'Consumer Staples': 'SCBA', 'Consumer Discretionary': 'SCDI', 'Energy': 'SENE', 'Utilities': 'SUTI', 'Materials': 'SMAT', 'Real Estate': 'SIMM'}
PAS_SOCIETE = re.compile(r'\b(ETF|ETN|ISHARES|SPDR|GRAYSCALE|PROSHARES|BITCOIN|ETHEREUM|FUNDS?|GOLD TRUST|SILVER TRUST|QQQ|BULLION)\b', re.I)
FORME = re.compile(r'[,\s]+(INC|CORP|CORPORATION|CO|COMPANY|LLC|LP|L\.P|LTD|PLC|N\.?V|S\.?A|HOLDINGS?|/[A-Z]{2,3}/?)\.?$', re.I)


def http(url, corps=None, entetes=None, essais=4):
    h = {'User-Agent': UA, 'Accept': 'application/json', **(entetes or {})}
    data = None
    if corps is not None:
        data = json.dumps(corps).encode() if corps else b''
        h['Content-Type'] = 'application/json'
    for n in range(essais):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=120) as r:
                return r.read().decode('utf-8', 'replace'), r.headers
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404) or n == essais - 1:
                raise RuntimeError(f'HTTP {e.code} sur {url.split("?")[0]} : {e.read()[:300]!r}') from None
        except OSError:
            if n == essais - 1:
                raise
        time.sleep(5 * (n + 1))


def norm(t):
    return re.sub(r'[^A-Z0-9]', '', t.upper())


def joli(n):
    n = html.unescape(n).strip()
    for _ in range(3):
        c = FORME.sub('', n).strip(' ,.&')
        if len(c) < 2:
            break
        n = c
    return ' '.join(m if len(m) < 3 or not re.search('[AEIOUY]', m) else m.capitalize() for m in n.split()) if n.upper() == n else n


def societes():
    """ticker normalisé → (ticker, nom, secteur), de la plus grande société à la plus petite"""
    sp = {norm(r['Symbol']): (r['Symbol'].replace('-', '.'), r['Security'], SECT.get(r['GICS Sector'], '')) for r in csv.DictReader(io.StringIO(http(SP500)[0]))}
    out = {}
    for x in json.loads(http(TICKERS)[0]).values():  # la SEC range ce fichier par taille
        t = x['ticker'].upper()
        k = norm(t)
        if k in out or PAS_SOCIETE.search(x['title']) or re.search(r'-(P[A-Z]?|WT[A-Z]?|WS|UN|U|RI)$', t):
            continue
        if k in sp:
            out[k] = sp[k]
        elif len(out) < TAILLE:
            out[k] = (t.replace('-', '.'), joli(x['title']), '')
    for k, v in sp.items():
        out.setdefault(k, v)
    return out


def dates_possibles():
    """dates de relevé théoriques : le 15 et la fin du mois, ou le jour ouvré précédent"""
    out, a = [], dt.date.today()
    for m in range(a.year * 12 + a.month - 1, a.year * 12 + a.month - 1 - RELEVES // 2 - 1, -1):
        y, mo = m // 12, m % 12 + 1
        fin = dt.date(y + mo // 12, mo % 12 + 1, 1) - dt.timedelta(days=1)
        for d in (fin, dt.date(y, mo, 15)):
            while d.weekday() > 4:
                d -= dt.timedelta(days=1)
            if d < a:
                out.append(d.isoformat())
    return out


def dates(aut):
    try:
        j = json.loads(http(f'{API}/partitions/{JEU}', entetes=aut)[0])
        l = sorted(set(re.findall(r'\d{4}-\d\d-\d\d', json.dumps(j))), reverse=True)
        if l:
            return l[:RELEVES]
    except (RuntimeError, ValueError, OSError) as e:
        print('partitions indisponibles, dates calculées :', e)
    return dates_possibles()[:RELEVES]


def releve(d, aut):
    rows, off = [], 0
    while True:
        txt, h = http(f'{API}/data/{JEU}', {'limit': 5000, 'offset': off,
                      'fields': ['symbolCode', 'currentShortPositionQuantity', 'averageDailyVolumeQuantity', 'daysToCoverQuantity', 'stockSplitFlag', 'settlementDate'],
                      'compareFilters': [{'fieldName': 'settlementDate', 'fieldValue': d, 'compareType': 'EQUAL'}]}, aut)
        l = json.loads(txt) if txt.strip() else []
        rows += l
        off += len(l)
        total = int(h.get('Record-Total') or 0)
        if not l or (total and off >= total) or (not total and len(l) < 5000):
            return [x for x in rows if str(x.get('settlementDate', d))[:10] == d]
        time.sleep(.2)


def main():
    ident, secret = os.environ.get('FINRA_ID', '').strip(), os.environ.get('FINRA_SECRET', '').strip()
    if not ident or not secret:
        print('Identifiant FINRA absent (secrets FINRA_ID et FINRA_SECRET) : rien à faire.')
        return
    try:
        with open(FICHIER) as f:
            vieux = json.load(f)
    except (OSError, ValueError):
        vieux = {'d': [], 'A': []}
    b = base64.b64encode(f'{ident}:{secret}'.encode()).decode()
    aut = {'Authorization': 'Bearer ' + json.loads(http(JETON, {}, {'Authorization': 'Basic ' + b})[0])['access_token']}
    soc = societes()
    print(len(soc), 'sociétés')
    hist = {d: {} for d in vieux['d']}  # date → ticker normalisé → actions vendues à découvert
    dern = {}
    for l in vieux['A']:
        for d, q in zip(vieux['d'], l[3]):
            if q is not None:
                hist[d][norm(l[0])] = q
        dern[norm(l[0])] = l[4:]
    neuf = False
    for d in sorted(x for x in dates(aut) if x not in hist):
        r = releve(d, aut)
        print(d, len(r), 'lignes')
        if len(r) < 1000:  # pas encore publié
            continue
        neuf = True
        hist[d] = {}
        plus_recent = d == max(hist)
        for x in r:
            k = norm(x['symbolCode'] or '')
            if k not in soc or x['currentShortPositionQuantity'] is None:
                continue
            split = x.get('stockSplitFlag') == 'S'
            if split:  # division d'actions : les chiffres d'avant ne sont plus comparables
                for d2 in hist:
                    if d2 < d:
                        hist[d2].pop(k, None)
            hist[d][k] = int(x['currentShortPositionQuantity'])
            if plus_recent:
                dern[k] = [int(x['averageDailyVolumeQuantity'] or 0), x['daysToCoverQuantity'] or 0, int(split)]
    if not neuf:
        print('déjà à jour')
        return
    D = sorted(hist)[-RELEVES:]
    A = [[t, n, s, [hist[d].get(k) for d in D], *dern[k]] for k, (t, n, s) in soc.items() if k in hist[D[-1]] and k in dern]
    if len(A) < 300:
        raise SystemExit(f'seulement {len(A)} actions reconnues : fichier non remplacé')
    with open(FICHIER, 'w') as f:
        json.dump({'maj': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'src': 'FINRA', 'd': D, 'A': A}, f, ensure_ascii=False, separators=(',', ':'))
    print(len(A), 'actions,', len(D), 'relevés, dernier', D[-1])


if __name__ == '__main__':
    main()
