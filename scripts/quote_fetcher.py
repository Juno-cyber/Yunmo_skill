#!/usr/bin/env python3
"""Quote fetcher — aggregate daily-quote APIs for the e-paper canvas.

Sources (all free, no API key):
  1. Hitokoto 一言   https://v1.hitokoto.cn/  (categories: d=文学 i=诗词 k=哲学 j=网易云 a=动画 b=漫画 h=影视 l=抖机灵)
  2. Jinrishici 今日诗词 https://v2.jinrishici.com/one.json  (with season/day-night tags)
  3. ICIBA 金山词霸每日一句 https://open.iciba.com/dsapi/  (English + Chinese note)

Dedup: checks ~/.hermes/yunmo_canvas/history.jsonl (last 14 days) — repeats are
skipped and the next source is tried. Falls back to the local content pool.

Usage:
  quote_fetcher.py                    # random source, best effort
  quote_fetcher.py --cat i            # hitokoto category i (诗词)
  quote_fetcher.py --source hitokoto|jinrishici|iciba|pool
  quote_fetcher.py --all              # try all sources, print each candidate
  quote_fetcher.py --raw              # print raw JSON line
"""
import argparse, json, os, random, re, sys, urllib.request, datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BUILTIN_POOL = os.path.join(os.path.dirname(SCRIPT_DIR), 'assets', 'quotes_fallback.json')
POOL = os.path.expanduser('~/.hermes/yunmo_canvas/content_pool.md')
HIST = os.path.expanduser('~/.hermes/yunmo_canvas/history.jsonl')
QLOG = os.path.expanduser('~/.hermes/yunmo_canvas/quote_log.jsonl')
MAX_HTTP_BYTES = 1024 * 1024
MAX_HISTORY_BYTES = 4 * 1024 * 1024

def log_quote(q):
    """Append a fetch record to the quote log (audit trail: proves real API calls)."""
    try:
        rec = {
            'ts': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'source': q.get('source', ''),
            'category': q.get('category', ''),
            'text': q.get('text', '')[:40],
        }
        os.makedirs(os.path.dirname(os.path.abspath(QLOG)), exist_ok=True)
        with open(QLOG, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        return True
    except OSError as exc:
        print(f'WARNING: quote audit log failed: {exc}', file=sys.stderr)
        return False

def http_get(url, timeout=8):
    req = urllib.request.Request(url, headers={'User-Agent': 'hermes-canvas/1.0'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_HTTP_BYTES + 1)
        if len(data) > MAX_HTTP_BYTES:
            raise ValueError('quote response exceeds 1 MiB')
        return data.decode('utf-8', errors='replace')

SEP = '-'  # ASCII hyphen — firmware font (u8g2 wqy gb2312) renders it reliably.
            # ⚠️ NOT U+00B7 (·): no glyph, dropped silently.
            # ⚠️ NOT U+30FB (・): renders tiny and cramped against the previous char.

def fmt_source(label, src):
    """Join a source label (e.g. 一言) and the work/author with the SEP dot.

    Guarantees the two parts never fuse into a separator-less string like
    「一言红楼梦」on screen. Strips stray punctuation so we don't get
    double dots (一言・・红楼梦) either.
    """
    src = (src or '').strip().strip('·・.。:：,，、;； ')
    if not src:
        return label
    return f'{label}{SEP}{src}'

def fetch_hitokoto(cat=None):
    url = 'https://v1.hitokoto.cn/?r=' + str(random.random())
    if cat:
        url += '&c=' + cat
    d = json.loads(http_get(url))
    text = d.get('hitokoto', '').strip()
    src = d.get('from') or d.get('from_who') or ''
    return {'text': text, 'source': fmt_source('一言', src), 'category': f'hitokoto:{cat or "any"}'}

def fetch_jinrishici():
    d = json.loads(http_get('https://v2.jinrishici.com/one.json'))
    data = d.get('data', {})
    text = data.get('content', '').strip()
    origin = data.get('origin', {}) or {}
    author = origin.get('author', '')
    dynasty = origin.get('dynasty', '')
    tags = data.get('matchTags', [])
    src = f'{dynasty} {author}'.strip()
    return {'text': text, 'source': fmt_source('诗词', src), 'category': 'jinrishici', 'tags': tags}

def fetch_iciba():
    d = json.loads(http_get('https://open.iciba.com/dsapi/'))
    en = d.get('content', '').strip()
    cn = d.get('note', '').strip()
    if len(cn) > 24:
        cn = cn[:24] + '…'
    text = cn or en
    return {'text': text, 'source': '每日一句', 'category': 'iciba'}

def fetch_pool():
    """Local fallback: user content pool first, then built-in assets/quotes_fallback.json."""
    if os.path.exists(POOL):
        lines = []
        with open(POOL, encoding='utf-8') as pool_file:
            for ln in pool_file:
                m = re.match(r'^- \[([^\]]+)\]\s*(.+)$', ln.strip())
                if m:
                    lines.append((m.group(2).strip(), m.group(1)))
        if lines:
            text, tag = random.choice(lines)
            return {'text': text, 'source': fmt_source('素材池', tag), 'category': 'pool'}
    if os.path.exists(BUILTIN_POOL):
        try:
            with open(BUILTIN_POOL, encoding='utf-8') as handle:
                items = json.load(handle)
            if isinstance(items, list) and items:
                pick = random.choice(items)
                text = str(pick.get('text', '')).strip()
                source = str(pick.get('source', '')).strip() or fmt_source('本地', pick.get('tag', ''))
                if text:
                    return {'text': text, 'source': source, 'category': 'pool'}
        except (OSError, ValueError):
            pass
    return {'text': '今天很安静。', 'source': '本地', 'category': 'pool'}

def parse_history_time(value):
    """Parse supported ISO-like timestamps from the history file."""
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip().replace('Z', '+00:00')
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone().replace(tzinfo=None)
    return parsed


def recent_texts(days=14, now=None):
    """Set of texts used in history within N days."""
    if days < 0:
        raise ValueError('days must be non-negative')
    if not os.path.exists(HIST):
        return set()
    now = now or datetime.datetime.now()
    cutoff = now - datetime.timedelta(days=days)
    out = set()
    with open(HIST, 'rb') as history_file:
        history_file.seek(0, os.SEEK_END)
        size = history_file.tell()
        start = max(0, size - MAX_HISTORY_BYTES)
        history_file.seek(start)
        if start:
            history_file.readline()  # discard a partial first record
        for raw_line in history_file:
            try:
                entry = json.loads(raw_line.decode('utf-8'))
                timestamp = parse_history_time(entry.get('ts'))
                text = entry.get('text')
                if timestamp is not None and timestamp >= cutoff and isinstance(text, str) and text:
                    out.add(text)
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError, TypeError):
                continue
    return out

def is_repeat(text, recent):
    if not text or len(text) < 3:
        return True
    if text in recent:
        return True
    # substring overlap (>=6 shared chars) counts as repeat
    for r in recent:
        if len(r) >= 6 and text[:6] in r:
            return True
    return False

def main():
    global HIST, POOL, QLOG
    ap = argparse.ArgumentParser()
    ap.add_argument('--cat', default=None)
    ap.add_argument('--source', default=None, choices=['hitokoto', 'jinrishici', 'iciba', 'pool'])
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--raw', action='store_true')
    ap.add_argument('--days', type=int, default=14, help='deduplication window in days')
    ap.add_argument('--history', default=HIST, help='history JSONL path')
    ap.add_argument('--pool', default=POOL, help='local fallback pool path')
    ap.add_argument('--log', default=QLOG, help='audit log JSONL path')
    args = ap.parse_args()

    if args.days < 0 or args.days > 3650:
        ap.error('--days must be between 0 and 3650')
    HIST, POOL, QLOG = args.history, args.pool, args.log
    recent = recent_texts(args.days)
    seen = set(recent)   # history + already-tried this run
    fetchers = []
    if args.source:
        fetchers = [{'hitokoto': fetch_hitokoto, 'jinrishici': fetch_jinrishici,
                     'iciba': fetch_iciba, 'pool': fetch_pool}[args.source]]
    else:
        fetchers = [
            lambda: fetch_hitokoto(args.cat or 'd'),
            lambda: fetch_hitokoto('i'),
            lambda: fetch_hitokoto('k'),
            fetch_jinrishici,
            fetch_iciba,
            fetch_pool,
        ]

    tried = []
    chosen = None
    for f in fetchers:
        try:
            q = f()
        except Exception as e:
            tried.append(('ERR', str(e)[:60]))
            continue
        if args.all:
            print(json.dumps(q, ensure_ascii=False))
            continue
        if q.get('text') and not is_repeat(q['text'], seen):
            chosen = q
            break
        seen.add(q.get('text', ''))
        tried.append(('DUP', q['text'][:20]))
    if args.all:
        return
    if chosen is None:
        chosen = fetch_pool()   # pool lines are curated; still dedup
        if is_repeat(chosen['text'], recent):
            chosen['text'] = chosen['text'] + '（换个说法）'
    chosen['used_recently'] = tried
    log_quote(chosen)   # audit trail
    if args.raw:
        print(json.dumps(chosen, ensure_ascii=False))
    else:
        print(f"「{chosen['text']}」 — {chosen['source']}")

if __name__ == '__main__':
    main()
