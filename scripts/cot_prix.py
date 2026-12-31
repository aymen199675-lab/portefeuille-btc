"""Historique de prix quotidien (OHLC) des actifs du rapport COT, depuis 2018.

Source : Yahoo Finance (API chart). Un fichier par actif : data/cotpx/<clé>.json
{maj, src, j (jours depuis le 1/1/1970), o, h, l, c}. Lancé chaque jour par
.github/workflows/cot-prix.yml ; un actif en échec garde son ancien fichier.
"""
import json, os, sys, time, urllib.parse, urllib.request, datetime as dt

ACTIFS = {
    'BTC': 'BTC-USD', 'ETH': 'ETH-USD', 'SOL': 'SOL-USD', 'XRP': 'XRP-USD',
    'SP500': '^GSPC', 'NDX': '^NDX', 'VIX': '^VIX',
    'OR': 'GC=F', 'WTI': 'CL=F', 'DXY': 'DX-Y.NYB',
}
DEBUT = int(dt.datetime(2018, 1, 1, tzinfo=dt.timezone.utc).timestamp())
DOSSIER = os.path.join(os.path.dirname(__file__), '..', 'data', 'cotpx')
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'


def charger(sym):
    fin = int(time.time()) + 86400
    err = None
    for hote in ('query1', 'query2', 'query1'):
        url = (f'https://{hote}.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}'
               f'?period1={DEBUT}&period2={fin}&interval=1d&events=history')
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=30) as r:
                res = json.load(r)['chart']['result'][0]
            q = res['indicators']['quote'][0]
            out = {'j': [], 'o': [], 'h': [], 'l': [], 'c': []}
            for t, o, h, l, c in zip(res['timestamp'], q['open'], q['high'], q['low'], q['close']):
                if None in (o, h, l, c):
                    continue
                j = int(t // 86400)
                if out['j'] and out['j'][-1] == j:  # doublon (bougie du jour en cours)
                    for k in 'ohlc':
                        out[k].pop()
                    out['j'].pop()
                out['j'].append(j)
                for k, v in zip('ohlc', (o, h, l, c)):
                    out[k].append(float(f'{v:.6g}'))
            if len(out['j']) < 50:
                raise ValueError('trop peu de données')
            return out
        except Exception as e:  # on réessaie sur l'autre serveur
            err = e
            time.sleep(3)
    raise RuntimeError(f'{sym} : {err}')


def main():
    os.makedirs(DOSSIER, exist_ok=True)
    ok = 0
    for cle, sym in ACTIFS.items():
        try:
            d = charger(sym)
        except Exception as e:
            print('ÉCHEC', e, file=sys.stderr)
            continue
        d = {'maj': dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ'), 'src': sym, **d}
        with open(os.path.join(DOSSIER, cle + '.json'), 'w') as f:
            json.dump(d, f, separators=(',', ':'))
        ok += 1
        print(cle, sym, len(d['j']), 'jours')
        time.sleep(1)
    if not ok:
        sys.exit(1)


if __name__ == '__main__':
    main()
