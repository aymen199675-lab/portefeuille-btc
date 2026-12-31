"""Historique de prix quotidien (OHLC) des actifs du rapport COT, depuis 2018.

Un fichier par actif : data/cotpx/<clé>.json {maj, src, j (jours depuis le 1/1/1970), o, h, l, c}.
Lancé chaque nuit par .github/workflows/cot-prix.yml ; un actif en échec garde son ancien fichier.
Sources essayées dans l'ordre : Bitstamp puis Coinbase (cryptos), Stooq, puis Yahoo Finance.
"""
import csv, io, json, os, sys, time, urllib.parse, urllib.request, datetime as dt

# clé : liste de sources (type, symbole, inverse ?). « inverse » : le contrat CFTC cote l'inverse (yen, franc suisse en dollars).
ACTIFS = {
    'BTC': [('bitstamp', 'btcusd'), ('coinbase', 'BTC-USD'), ('yahoo', 'BTC-USD')],
    'ETH': [('bitstamp', 'ethusd'), ('coinbase', 'ETH-USD'), ('yahoo', 'ETH-USD')],
    'SOL': [('bitstamp', 'solusd'), ('coinbase', 'SOL-USD'), ('yahoo', 'SOL-USD')],
    'XRP': [('bitstamp', 'xrpusd'), ('coinbase', 'XRP-USD'), ('yahoo', 'XRP-USD')],
    # FRED (Réserve fédérale de Saint-Louis) : clôtures quotidiennes, sans clé
    'SP500': [('yahoo', '^GSPC'), ('fred', 'SP500')],
    'NDX': [('yahoo', '^NDX'), ('fred', 'NASDAQ100')],
    'RUT': [('yahoo', '^RUT'), ('stooq', '^rut')],
    'VIX': [('yahoo', '^VIX'), ('fred', 'VIXCLS')],
    # or : PAX Gold (jeton adossé à l'or physique) si les contrats à terme sont injoignables
    'OR': [('yahoo', 'GC=F'), ('bitstamp', 'paxgusd'), ('coinbase', 'PAXG-USD')],
    'AG': [('yahoo', 'SI=F'), ('stooq', 'xagusd')],
    'CU': [('yahoo', 'HG=F'), ('stooq', 'hg.f')],
    'WTI': [('yahoo', 'CL=F'), ('fred', 'DCOILWTICO')],
    # devises : taux de référence de la BCE (Frankfurter), indice du dollar recalculé avec sa formule officielle
    'DXY': [('yahoo', 'DX-Y.NYB'), ('frank', 'DXY')],
    'EUR': [('yahoo', 'EURUSD=X'), ('frank', 'EUR', True)],
    'GBP': [('yahoo', 'GBPUSD=X'), ('frank', 'GBP', True)],
    'JPY': [('yahoo', 'JPY=X', True), ('frank', 'JPY', True)],
    'CHF': [('yahoo', 'CHF=X', True), ('frank', 'CHF', True)],
}
DEBUT = dt.datetime(2018, 1, 1, tzinfo=dt.timezone.utc)
DOSSIER = os.path.join(os.path.dirname(__file__), '..', 'data', 'cotpx')
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'


def get(url, accept='application/json', ua=UA, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': ua, 'Accept': accept})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def jour(ts):
    return int(ts // 86400)


def bitstamp(pair):
    rows, start, fin = {}, int(DEBUT.timestamp()), time.time()
    while start < fin:
        j = json.loads(get(f'https://www.bitstamp.net/api/v2/ohlc/{pair}/?step=86400&limit=1000&start={start}'))
        data = j.get('data', {}).get('ohlc', [])
        if not data:
            break
        for x in data:
            rows[jour(int(x['timestamp']))] = tuple(float(x[k]) for k in ('open', 'high', 'low', 'close'))
        last = int(data[-1]['timestamp'])
        if last + 86400 <= start:
            break
        start = last + 86400
        time.sleep(.5)
    return rows


def coinbase(sym):
    rows, t, fin = {}, DEBUT, dt.datetime.now(dt.timezone.utc)
    while t < fin:
        t2 = min(t + dt.timedelta(days=299), fin)
        j = json.loads(get(f'https://api.exchange.coinbase.com/products/{sym}/candles?granularity=86400&start={t.isoformat()}&end={t2.isoformat()}'))
        for ts, lo, hi, op, cl, _v in j:  # [time, low, high, open, close, volume]
            rows[jour(ts)] = (op, hi, lo, cl)
        t = t2
        time.sleep(.4)
    return rows


def stooq(sym):
    d1, d2 = DEBUT.strftime('%Y%m%d'), (dt.date.today() + dt.timedelta(days=1)).strftime('%Y%m%d')
    txt = get(f'https://stooq.com/q/d/l/?s={urllib.parse.quote(sym)}&d1={d1}&d2={d2}&i=d', 'text/csv')
    rows = {}
    for r in csv.DictReader(io.StringIO(txt)):
        try:
            d = dt.datetime.strptime(r['Date'], '%Y-%m-%d').replace(tzinfo=dt.timezone.utc)
            rows[jour(d.timestamp())] = tuple(float(r[k]) for k in ('Open', 'High', 'Low', 'Close'))
        except (KeyError, ValueError):
            continue
    return rows


def yahoo(sym):
    fin = int(time.time()) + 86400
    res = json.loads(get(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}'
                         f'?period1={int(DEBUT.timestamp())}&period2={fin}&interval=1d'))['chart']['result'][0]
    q, rows = res['indicators']['quote'][0], {}
    for t, o, h, l, c in zip(res['timestamp'], q['open'], q['high'], q['low'], q['close']):
        if None not in (o, h, l, c):
            rows[jour(t)] = (o, h, l, c)
    return rows


def fred(serie):
    txt = get(f'https://fred.stlouisfed.org/graph/fredgraph.csv?id={serie}&cosd={DEBUT:%Y-%m-%d}', '*/*', 'curl/8.5.0', 120)
    rows = {}
    for r in csv.reader(io.StringIO(txt)):
        try:
            d = dt.datetime.strptime(r[0], '%Y-%m-%d').replace(tzinfo=dt.timezone.utc)
            v = float(r[1])
        except (IndexError, ValueError):
            continue
        rows[jour(d.timestamp())] = (v, v, v, v)
    return rows


_FX = {}


def taux_usd():
    """Taux BCE : unités de devise pour 1 dollar, par jour (EUR, JPY, GBP, CHF, CAD, SEK)."""
    if _FX:
        return _FX
    for an in range(DEBUT.year, dt.date.today().year + 1):
        j = json.loads(get(f'https://api.frankfurter.dev/v1/{an}-01-01..{an}-12-31?base=USD&symbols=EUR,JPY,GBP,CHF,CAD,SEK'))
        for d, r in j.get('rates', {}).items():
            _FX[jour(dt.datetime.strptime(d, '%Y-%m-%d').replace(tzinfo=dt.timezone.utc).timestamp())] = r
        time.sleep(.3)
    return _FX


def frank(dev):
    rows = {}
    for j, r in taux_usd().items():
        if dev == 'DXY':
            try:
                v = (50.14348112 * (1 / r['EUR']) ** -0.576 * r['JPY'] ** 0.136 * (1 / r['GBP']) ** -0.119
                     * r['CAD'] ** 0.091 * r['SEK'] ** 0.042 * r['CHF'] ** 0.036)
            except KeyError:
                continue
        elif dev in r:
            v = r[dev]
        else:
            continue
        rows[j] = (v, v, v, v)
    return rows


SOURCES = {'bitstamp': bitstamp, 'coinbase': coinbase, 'stooq': stooq, 'yahoo': yahoo, 'fred': fred, 'frank': frank}


def charger(srcs):
    errs, best = [], None
    for s in srcs:
        typ, sym, inv = s[0], s[1], (s[2] if len(s) > 2 else False)
        try:
            rows = SOURCES[typ](sym)
            if len(rows) < 50:
                raise ValueError(f'{len(rows)} jours seulement')
            out = {'src': f'{typ}:{sym}' + (' (inverse)' if inv else ''), 'j': [], 'o': [], 'h': [], 'l': [], 'c': []}
            if typ in ('fred', 'frank'):
                out['ligne'] = 1  # clôtures seules : affichées en ligne
            for j in sorted(rows):
                o, h, l, c = rows[j]
                if inv:  # 1/x : le haut devient le bas
                    o, h, l, c = 1 / o, 1 / l, 1 / h, 1 / c
                out['j'].append(j)
                for k, v in zip('ohlc', (o, h, l, c)):
                    out[k].append(float(f'{v:.6g}'))
            if best is None or len(out['j']) > len(best['j']):
                best = out
            if out['j'][0] <= jour(dt.datetime(2018, 4, 10, tzinfo=dt.timezone.utc).timestamp()):
                return out  # couvre tout l'historique COT : inutile d'essayer les autres
        except Exception as e:
            errs.append(f'{typ}:{sym} → {e}')
    if best:
        return best
    raise RuntimeError(' | '.join(errs))


def main():
    os.makedirs(DOSSIER, exist_ok=True)
    seules = sys.argv[1:]
    ok = 0
    for cle, srcs in ACTIFS.items():
        if seules and cle not in seules:
            continue
        try:
            d = charger(srcs)
        except Exception as e:
            print('ÉCHEC', cle, e, file=sys.stderr)
            continue
        d = {'maj': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), **d}
        with open(os.path.join(DOSSIER, cle + '.json'), 'w') as f:
            json.dump(d, f, separators=(',', ':'))
        ok += 1
        print(cle, d['src'], len(d['j']), 'jours')
    if not ok:
        sys.exit(1)


if __name__ == '__main__':
    main()
