"""Network observations and policy. A skipped probe is never evidence of success."""
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from source import zapret_lite as core

MODES = ('stable', 'auto', 'manual')
SERVICES = ('YouTube', 'Twitch')
YT = ('www.youtube.com','i.ytimg.com','youtubei.googleapis.com','redirector.googlevideo.com')


def safe(job, on_error=None):
    try:
        return job()
    except Exception as exc:  # noqa: BLE001
        if on_error:
            try: on_error(exc)
            except Exception: pass
        return ('unknown', type(exc).__name__)


def network():
    # A single failed control host cannot trigger recovery.
    with ThreadPoolExecutor(3) as pool:
        return any(pool.map(lambda url: core.http_ok(url, timeout=4),
                            ('https://ya.ru/', 'https://www.microsoft.com/', 'https://www.wikipedia.org/')))


def youtube():
    def test(host):
        return core.http_get('https://' + host + '/generate_204', timeout=5, max_bytes=64)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(test, YT))
    for host, result in zip(YT, results):
        status = result['status']
        if status != 204:
            # Redirects, service errors and throttling are inconclusive.
            return ('unknown' if status else 'fail', host + ' · ' + (result['error'] or 'HTTP '+str(status)))
    return 'ok', '4 узла доступны · видеопоток не проверялся'


def twitch():
    channels = core.TWITCH_HLS_CHANNELS
    offset = int(time.monotonic() // 30) % len(channels)
    res = core._twitch_hls_probe(5, (channels + channels)[offset:offset+4])
    msg = res['detail'].split('https://')[0][:140]
    if res.get('skipped') or any(e in msg for e in ('HTTP 4','HTTP 5','некорректный ответ')):
        return 'unknown', msg
    return ('ok' if res['ok'] else 'fail'), msg


def check(discord=False, instagram=False, cancel=None, on_error=None):
    def web(url):
        r = core.http_get(url, timeout=5, max_bytes=512)
        return ('ok' if r['ok'] else 'unknown',r['error'] or 'HTTP '+str(r['status']))
    jobs = {'YouTube':youtube,'Twitch':twitch}
    if discord:
        jobs['Discord'] = lambda: web('https://discord.com/api/v10/gateway')
    if instagram:
        jobs['Instagram'] = lambda: web('https://www.instagram.com/')
    def measure(name, job):
        start = time.monotonic()
        status, detail = safe(job, (lambda exc: on_error(name, exc)) if on_error else None)
        return dict(status=status, detail=detail, ms=round(1000*(time.monotonic()-start)))
    if cancel is not None and cancel.is_set(): return {}
    pool = ThreadPoolExecutor(max_workers=len(jobs))
    futures = {pool.submit(measure, name, job): name for name, job in jobs.items()}
    pending = set(futures)
    out = {}
    try:
        while pending:
            if cancel is not None and cancel.is_set():
                for future in pending: future.cancel()
                return {}
            finished, pending = wait(pending, timeout=0.15, return_when=FIRST_COMPLETED)
            for future in finished:
                name = futures[future]
                try: out[name] = future.result()
                except Exception as exc:  # noqa: BLE001
                    if on_error:
                        try: on_error(name, exc)
                        except Exception: pass
                    out[name] = dict(status='unknown', detail=type(exc).__name__, ms=0)
        return {name: out[name] for name in jobs if name in out}
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def success(results):
    return all(results.get(s,{}).get('status')=='ok' for s in SERVICES)


class Policy:
    def __init__(self):
        self.failures = dict.fromkeys(SERVICES,0)
        self.since = time.monotonic()
        self.until = 0

    def observe(self, results, mode):
        now = time.monotonic()
        for service in SERVICES:
            status = results[service]['status']
            if status=='fail':
                self.failures[service]+=1
            elif status=='ok':
                self.failures[service]=0
        bad = [s for s in SERVICES if results[s]['status']=='fail']
        if bad:
            self.since = now
        interval = 30 if bad else (300 if success(results) and now-self.since>=600 else 60)
        threshold = {'auto':3, 'stable':5}.get(mode)
        if not threshold or now < self.until:
            return interval, []
        return interval,[s for s in bad if self.failures[s]>=threshold]


def stats(history, name, now, days=7):
    rows=[r for r in history if r[1]==name and now-r[0] <= days*86400]
    counts={}
    for i,s in enumerate(SERVICES,2):
        good=sum(row[i]=='ok' for row in rows)
        total=good+sum(row[i]=='fail' for row in rows)
        counts[s] = [good,total]
    return counts


def rank(history, name, now):
    # Small samples get a neutral prior. Rank by the weaker service.
    values=stats(history,name,now).values()
    return min((good+2)/(total+4) for good,total in values)
