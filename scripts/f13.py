"""Positions des institutionnels (formulaires 13F de la SEC) sur les sociétés cotées aux États-Unis.

Source : jeux de données trimestriels « Form 13F Data Sets » de la SEC, un trimestre de positions par fichier.
Produit data/13f/index.json (la liste) et data/13f/a/<TICKER>.json (le détail d'une action).
Lancé par .github/workflows/f13.yml ; ne refait rien si le dernier fichier de la SEC est déjà traité (sauf --force).

Règles de calcul :
- actions détenues en direct seulement : ni options (put/call), ni obligations ;
- valeur = nombre d'actions × prix médian déclaré (des gérants se trompent d'unité) ;
- l'évolution ne compare que les gérants qui ont déposé aux deux trimestres, divisions d'actions corrigées.
"""
import csv, datetime as dt, glob, html, io, json, os, re, statistics, sys, time, urllib.request, zipfile
from collections import defaultdict

RACINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
DOSSIER = os.path.join(RACINE, 'data', '13f')
UA = 'portefeuille-app/1.0'
PAGE = 'https://www.sec.gov/data-research/sec-markets-data/form-13f-data-sets'
NB_TRIM = 9            # 9 trimestres de positions = 8 évolutions
MIN_VAL, MIN_GER = 1e9, 100
MOIS = {m: i + 1 for i, m in enumerate('jan feb mar apr may jun jul aug sep oct nov dec'.split())}
csv.field_size_limit(10 ** 9)


def get(url, essais=4):
    for n in range(essais):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'}), timeout=300) as r:
                return r.read()
        except Exception as e:
            if getattr(e, 'code', 0) == 404 or n == essais - 1:
                raise
            time.sleep(5 * (n + 1))


def date_sec(s):
    """31-DEC-2025 ou 2025-12-31 → date"""
    s = s.strip()
    if re.match(r'\d{4}-', s):
        return dt.date.fromisoformat(s[:10])
    j, m, a = s.split('-')
    return dt.date(int(a), MOIS[m.lower()[:3]], int(j))


def jeux():
    """[(fin de la fenêtre de dépôt, url)], du plus récent au plus ancien"""
    t, out = get(PAGE).decode('utf-8', 'replace'), {}
    for u in re.findall(r'href="([^"]+form13f\.zip)"', t):
        m = re.search(r'(\d\d)([a-z]{3})(\d{4})-(\d\d)([a-z]{3})(\d{4})_form13f', u.lower())
        if m:
            out[dt.date(int(m[6]), MOIS[m[5]], int(m[4]))] = u if u.startswith('http') else 'https://www.sec.gov' + u
    return sorted(out.items(), reverse=True)


def fin_trim(d):
    """dernier trimestre civil terminé avant la date d"""
    return dt.date(d.year, (d.month - 1) // 3 * 3 + 1, 1) - dt.timedelta(days=1)


# ---------- correspondance CUSIP → ticker (fichiers « fails-to-deliver » de la SEC) ----------
def cusips(per):
    noms = {}
    d = dt.date(per.year, per.month, 1)
    for k in range(-1, 3):
        m0 = d.year * 12 + d.month - 1 + k
        for moitie in 'ab':
            f = f'cnsfails{m0 // 12}{m0 % 12 + 1:02d}{moitie}.zip'
            try:
                z = zipfile.ZipFile(io.BytesIO(get(f'https://www.sec.gov/files/data/fails-deliver-data/{f}')))
            except Exception as e:
                print('  fails absent', f, e)
                continue
            for l in z.read(z.namelist()[0]).decode('latin-1').splitlines()[1:]:
                p = l.split('|')
                if len(p) > 2 and len(p[1]) == 9 and p[2]:
                    noms[p[1].upper()] = norm(p[2])
            time.sleep(.2)
    return noms


def norm(t):
    return re.sub(r'[^A-Z0-9]', '', t.upper())


PAS_SOCIETE = re.compile(r'\b(ETF|ETN|ISHARES|SPDR|GRAYSCALE|PROSHARES|BITCOIN|ETHEREUM|ETHER|SOLANA|XRP|FUND|FUNDS|GOLD TRUST|SILVER TRUST|PHYSICAL|BULLION|WISDOMTREE .*TRUST|INVESCO (DB|CURRENCY).*)\b', re.I)


def societes():
    """ticker normalisé → (ticker, nom) des sociétés qui publient des comptes trimestriels à la SEC"""
    ciks, an = set(), dt.date.today()
    fin = fin_trim(an)
    for _ in range(4):
        try:
            j = json.loads(get(f'https://data.sec.gov/api/xbrl/frames/us-gaap/Assets/USD/CY{fin.year}Q{(fin.month - 1) // 3 + 1}I.json'))
            ciks |= {x['cik'] for x in j['data']}
            print('comptes', fin, len(j['data']))
        except Exception as e:
            print('comptes absents', fin, e)
        fin = fin_trim(fin)
    out = {}
    for x in json.loads(get('https://www.sec.gov/files/company_tickers.json')).values():
        t = x['ticker'].upper()
        if x['cik_str'] in ciks and not PAS_SOCIETE.search(x['title']) and not re.search(r'-(P[A-Z]?|WT[A-Z]?|WS|UN|U|RI)$', t):
            out.setdefault(norm(t), (t.replace('-', '.'), x['title']))
    return out


# ---------- gérants ----------
FAM = [(re.compile(a), n) for a, n in [
    (r'^VANGUARD', 'Vanguard'), (r'^BLACKROCK', 'BlackRock'), (r'^STATE STREET', 'State Street'),
    (r'^(FMR LLC|FIDELITY MANAGEMENT)', 'Fidelity'), (r'^GEODE CAPITAL', 'Geode Capital'),
    (r'^(CAPITAL (WORLD|RESEARCH|INTERNATIONAL) |CAPITAL GROUP)', 'Capital Group'), (r'^MORGAN STANLEY', 'Morgan Stanley'),
    (r'^(JPMORGAN|J\.?P\.? ?MORGAN)', 'JPMorgan'), (r'^GOLDMAN SACHS', 'Goldman Sachs'), (r'^(BANK OF AMERICA|MERRILL LYNCH)', 'Bank of America'),
    (r'^(T\.? ?ROWE|PRICE T ROWE)', 'T. Rowe Price'), (r'^NORGES BANK', 'Norges Bank (fonds norvégien)'), (r'^NORTHERN TRUST', 'Northern Trust'),
    (r'^(BANK OF NEW YORK|BNY)', 'BNY Mellon'), (r'^UBS ', 'UBS'), (r'^INVESCO', 'Invesco'), (r'^CHARLES SCHWAB', 'Charles Schwab'),
    (r'^(WELLS FARGO)', 'Wells Fargo'), (r'^CITADEL ADV', 'Citadel'), (r'^BERKSHIRE HATHAWAY', 'Berkshire Hathaway (Buffett)'),
    (r'^AMUNDI', 'Amundi'), (r'^LEGAL & GENERAL', 'Legal & General'), (r'^BARCLAYS', 'Barclays'), (r'^DEUTSCHE BANK', 'Deutsche Bank'),
    (r'^ROYAL BANK OF CANADA', 'Royal Bank of Canada'), (r'^DIMENSIONAL FUND', 'Dimensional'), (r'^WELLINGTON MANAGEMENT', 'Wellington'),
    (r'^FRANKLIN RESOURCES', 'Franklin Templeton'), (r'^ALLIANCEBERNSTEIN', 'AllianceBernstein'), (r'^SUSQUEHANNA', 'Susquehanna'),
    (r'^JANE STREET', 'Jane Street'), (r'^MILLENNIUM MANAGEMENT', 'Millennium'), (r'^D\.? ?E\.? SHAW', 'D. E. Shaw'),
    (r'^TWO SIGMA', 'Two Sigma'), (r'^RENAISSANCE TECH', 'Renaissance'), (r'^AQR CAPITAL', 'AQR'), (r'^BRIDGEWATER', 'Bridgewater'),
    (r'^TEACHERS INSURANCE|^NUVEEN|^TIAA', 'Nuveen (TIAA)'), (r'^BNP PARIBAS', 'BNP Paribas'), (r'^HSBC', 'HSBC'), (r'^CITIGROUP', 'Citigroup'),
    (r'^JANUS HENDERSON', 'Janus Henderson'), (r'^MASSACHUSETTS FINANCIAL', 'MFS'), (r'^PRIMECAP', 'Primecap'), (r'^SWISS NATIONAL BANK', 'Banque nationale suisse')]]
SIGLES = {'LLC', 'LP', 'LLP', 'USA', 'US', 'UK', 'AG', 'SA', 'NV', 'PLC', 'AB', 'AS', 'II', 'III', 'IV', 'MFS', 'PNC', 'TD', 'CI', 'IBM', 'GE', 'CVS', 'UPS', 'AES', 'KKR', 'CME', 'NRG', 'CSX', 'EOG', 'PPL', 'HP', 'EQT', 'CF', 'CDW', 'KLA', 'TJX', 'MSCI', 'ON', 'AT&T', 'AMC', 'RTX', 'APA', 'DTE', 'WEC', 'CMS', 'ITT', 'PG&E', 'BNY', 'CIBC', 'ING'}
FORME = re.compile(r'[,\s]+(INC|CORP|CORPORATION|CO|COMPANY|LLC|L\.L\.C|LP|L\.P|LTD|LTD LIABILITY CO|PLC|LLP|N\.?V|S\.?A|HOLDINGS?|/?[A-Z]{2}/|/NEW/?)\.?$', re.I)


def joli(n):
    n = html.unescape(n).strip()
    n = re.sub(r'\s*[/\\](?:[A-Z]{2,4}|NEW)[/\\]?\s*$', '', n)
    for _ in range(3):
        n2 = FORME.sub('', n).strip(' ,.&')
        if len(n2) < 2:
            break
        n = n2
    if n.upper() == n:
        n = ' '.join(m if m in SIGLES or not re.search('[AEIOUY]', m) else m.capitalize() for m in n.split())
    return n


def gerant(cik, nom):
    """(identifiant, nom affiché) : les entités d'un même groupe sont réunies"""
    u = html.unescape(nom).upper().strip()
    for rx, n in FAM:
        if rx.search(u):
            return n, n
    return 'c' + str(int(cik)), joli(nom)


# ---------- lecture d'un trimestre ----------
def tsv(z, nom):
    f = next(n for n in z.namelist() if n.upper().endswith(nom))
    return csv.DictReader(io.TextIOWrapper(z.open(f), 'utf-8', 'replace'), delimiter='\t', quoting=csv.QUOTE_NONE)


def trimestre(url, per, sym, garde):
    """ticker → {gérant: actions}, prix médians, gérants déposants"""
    z = zipfile.ZipFile(io.BytesIO(get(url)))
    titre = {r['ACCESSION_NUMBER']: r for r in tsv(z, 'COVERPAGE.TSV')}
    parcik = defaultdict(list)
    for r in tsv(z, 'SUBMISSION.TSV'):
        if r['SUBMISSIONTYPE'].startswith('13F-HR') and date_sec(r['PERIODOFREPORT']) == per:
            c = titre.get(r['ACCESSION_NUMBER'], {})
            rest = 'RESTATEMENT' in (c.get('AMENDMENTTYPE') or '').upper()
            orig = r['SUBMISSIONTYPE'] == '13F-HR'
            parcik[r['CIK']].append((date_sec(r['FILING_DATE']), r['ACCESSION_NUMBER'], orig or rest, c.get('FILINGMANAGER_NAME') or r['CIK']))
    acc, noms = {}, {}
    for cik, l in parcik.items():
        l.sort()
        i = max((k for k, x in enumerate(l) if x[2]), default=0)  # une version corrigée remplace la précédente
        for x in l[i:]:
            g, n = gerant(cik, x[3])
            acc[x[1]], noms[g] = g, n
    brut, prix, total = defaultdict(list), defaultdict(list), defaultdict(float)
    for r in tsv(z, 'INFOTABLE.TSV'):
        g = acc.get(r['ACCESSION_NUMBER'])
        if g is None or r['PUTCALL'] or r['SSHPRNAMTTYPE'].upper() != 'SH':
            continue
        t = sym.get(r['CUSIP'].upper().zfill(9))
        if t not in garde:
            continue
        try:
            q, v = float(r['SSHPRNAMT']), float(r['VALUE'])
        except ValueError:
            continue
        if q > 0:
            brut[t].append((g, q, v))
            if v > 0:
                prix[t].append(v / q)
    pos, px, faux = {}, {}, defaultdict(set)
    for t, l in brut.items():
        if len(prix[t]) < 5:
            continue
        m = px[t] = statistics.median(prix[t])
        d = defaultdict(float)
        for g, q, v in l:
            r = v / q / m
            # prix cohérent, ou valeur en milliers (les actions restent justes) ; sinon ligne inexploitable si elle pèse
            if .4 < r < 2.5 or .0004 < r < .0025 or q * m < 1e6:
                d[g] += q
            else:
                faux[t].add(g)
        pos[t] = dict(d)
        for g, q in d.items():
            total[g] += q * m
    print(per, len(acc), 'dépôts', len(noms), 'gérants', len(pos), 'actions ; lignes écartées', sum(map(len, faux.values())))
    print('  ', ' | '.join(f'{noms[g]} {v / 1e9:.0f}' for g, v in sorted(total.items(), key=lambda x: -x[1])[:45]))
    return {'per': per, 'pos': pos, 'px': px, 'noms': noms, 'faux': faux, 'total': total}


DIVISIONS = [x for n in (1.5, 2, 2.5, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 50, 100) for x in (n, 1 / n)]


def division(a, b, pa, pb):
    """rapport de division d'actions entre deux trimestres (1 si aucune)"""
    r = [b[g] / a[g] for g in a if g in b]
    if len(r) < 20:
        return 1
    m = statistics.median(r)
    for k in DIVISIONS:
        if abs(m / k - 1) < .06 and .4 < pb * k / pa < 2.5:
            return k
    return 1


def evolution(T0, T1, t):
    """évolution d'une action entre deux trimestres, à gérants constants"""
    a, b = T0['pos'].get(t, {}), T1['pos'].get(t, {})
    if not b:
        return None
    p = T1['px'][t]
    k = division(a, b, T0['px'][t], p) if a else 1
    faux = T0['faux'].get(t, set()) | T1['faux'].get(t, set())
    s0 = s1 = 0
    n = {'up': 0, 'dn': 0, 'nv': 0, 'so': 0}
    mv = []
    for g in a.keys() | b.keys():
        if g in faux or g not in T0['noms'] or g not in T1['noms']:
            continue
        x, y = a.get(g, 0) * k, b.get(g, 0)
        s0 += x
        s1 += y
        if not x:
            n['nv'] += 1
        elif not y:
            n['so'] += 1
        elif y > x * 1.001:
            n['up'] += 1
        elif y < x * .999:
            n['dn'] += 1
        if x != y:
            mv.append((g, (y - x) * p, (y / x - 1) * 100 if x else None))
    neuf = s0 < s1 * .2  # cotation récente : l'évolution n'a pas de sens
    return {'k': k, 'pct': None if neuf or not s0 else (s1 / s0 - 1) * 100, 'net': (s1 - s0) * p, **n, 'mv': mv}


def sig(x, n=4):
    return None if x is None else float(f'{x:.{n}g}') if abs(x) < 1e6 else int(float(f'{x:.{n}g}'))


def main():
    liste = jeux()
    if not liste:
        raise SystemExit('aucun fichier 13F trouvé sur la page de la SEC')
    print('dernier fichier', liste[0])
    try:
        with open(os.path.join(DOSSIER, 'index.json')) as f:
            vu = json.load(f)['src']
    except (OSError, ValueError, KeyError):
        vu = ''
    src = liste[0][1].rsplit('/', 1)[-1]
    if src == vu and '--force' not in sys.argv:
        print('déjà à jour')
        return
    liste = [(fin_trim(d), u) for d, u in liste[:NB_TRIM]][::-1]
    garde = societes()
    print(len(garde), 'sociétés')
    sym = {}
    for per, _ in liste:
        sym.update(cusips(per))
    print(len(sym), 'CUSIP')
    T0, hist, ev, nb, prec = None, defaultdict(list), {}, {}, {}
    for per, url in liste:
        T1 = trimestre(url, per, sym, garde)
        if T0:
            ev = {t: e for t in T1['pos'] if (e := evolution(T0, T1, t))}
            for t, e in ev.items():
                hist[t].append([per.isoformat(), sig(e['pct'], 3), sig(e['net'])])
                if e['k'] != 1:
                    print('   division', t, per, round(e['k'], 3))
            nb, prec = {t: len(x) for t, x in T0['pos'].items()}, T0['noms']
        T0 = T1
    A, dossier = [], os.path.join(DOSSIER, 'a')
    os.makedirs(dossier, exist_ok=True)
    for f in glob.glob(os.path.join(dossier, '*.json')):
        os.remove(f)
    for t, pos in T1['pos'].items():
        p, e = T1['px'][t], ev.get(t)
        val = sum(pos.values()) * p
        if not e or val < MIN_VAL or len(pos) < MIN_GER:
            continue
        tk, nom = garde[t][0], joli(garde[t][1])
        evol = {g: pc for g, _, pc in e['mv']}
        nouveaux = {g for g, _, pc in e['mv'] if pc is None}
        det = [[T1['noms'][g], sig(q * p), None if g not in prec or g not in evol and g in T1['faux'].get(t, ()) else 'N' if g in nouveaux else sig(evol.get(g, 0), 3)]
               for g, q in sorted(pos.items(), key=lambda x: -x[1])[:15]]
        mv = sorted(e['mv'], key=lambda x: x[1])
        ligne = lambda x: [T1['noms'][x[0]], sig(x[1]), 'N' if x[2] is None else sig(x[2], 3)]
        d = {'t': tk, 'n': nom, 'per': T1['per'].isoformat(), 'val': sig(val), 'px': sig(p), 'nb': len(pos), 'nb0': nb.get(t, 0),
             'pct': sig(e['pct'], 3), 'net': sig(e['net']), 'up': e['up'], 'dn': e['dn'], 'nv': e['nv'], 'so': e['so'],
             'h': hist[t], 'top': det, 'ach': [ligne(x) for x in mv[::-1][:10] if x[1] > 0], 'ven': [ligne(x) for x in mv[:10] if x[1] < 0]}
        with open(os.path.join(dossier, tk + '.json'), 'w') as f:
            json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
        A.append([tk, nom, d['val'], d['pct'], d['net'], d['nb'], e['up'] + e['nv'], e['dn'] + e['so']])
    A.sort(key=lambda x: -x[2])
    with open(os.path.join(DOSSIER, 'index.json'), 'w') as f:
        json.dump({'maj': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'src': src, 'per': T1['per'].isoformat(),
                   'prec': liste[-2][0].isoformat(), 'ger': len(T1['noms']), 'A': A}, f, ensure_ascii=False, separators=(',', ':'))
    print(len(A), 'actions écrites')


if __name__ == '__main__':
    main()
