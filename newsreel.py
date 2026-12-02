#!/usr/bin/env python3
"""newsreel: cut a launch film from public-domain archive footage.

One file. Needs Python 3.9+, Pillow and ffmpeg/ffprobe on PATH. Every command works on a project
folder holding film.json (see `newsreel.py init`). Run `newsreel.py -h` or read AGENTS.md.
"""
import argparse, base64, json, os, re, shutil, subprocess, sys, threading, time
import urllib.error, urllib.parse, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

VERSION = '0.1.0'
UA = f'newsreel/{VERSION} (+https://github.com/a3ro-dev/newsreel)'
FPS = 24
PRE, WIN = 12, 28          # a window starts PRE s before the picked moment and runs WIN s
VO_LEAD = 6                # frames of picture before each line's voice
HARD_CUT, SOFT, SOFT_RUN = 10.0, 2.0, 5
DEFAULT_QUERY = 'collection:prelinger AND mediatype:movies AND licenseurl:*publicdomain*'
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- project

class Project:
    def __init__(self, d):
        self.dir = os.path.abspath(d)
        self.path = os.path.join(self.dir, 'film.json')
        if not os.path.exists(self.path):
            sys.exit(f'no film.json in {self.dir} (run: newsreel.py init {d})')
        self.film = json.load(open(self.path, encoding='utf-8'))

    def p(self, *a):
        out = os.path.join(self.dir, *a)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        return out

    def save(self):
        json.dump(self.film, open(self.path, 'w', encoding='utf-8'), indent=1, ensure_ascii=False)

    def lines(self):
        return self.film['lines']

    def line(self, n):
        return next(l for l in self.film['lines'] if l['n'] == int(n))

    def secret(self, name):
        if os.environ.get(name):
            return os.environ[name]
        envf = os.path.join(self.dir, '.env')
        if os.path.exists(envf):
            for raw in open(envf, encoding='utf-8'):
                k, _, v = raw.strip().partition('=')
                if k.strip() == name:
                    return v.strip().strip('"\'')
        sys.exit(f'{name} is not set: put it in the environment or in {envf} (keep .env out of git)')


def run(cmd, **kw):
    kw.setdefault('capture_output', True)
    kw.setdefault('text', True)
    if os.name == 'nt':
        kw.setdefault('creationflags', 0x08000000)  # CREATE_NO_WINDOW: no console popups
    return subprocess.run(cmd, **kw)


def duration(path):
    return float(run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path]).stdout)

# ---------------------------------------------------------------- archive.org (polite: UA, 3 at a time, retries)

_sem = threading.Semaphore(3)

def http(url, raw=False, timeout=90, data=None, headers=None):
    h = {'User-Agent': UA, **(headers or {})}
    for attempt in range(4):
        try:
            with _sem:
                req = urllib.request.Request(url, data=data, headers=h)
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    b = r.read()
            return b if raw else json.loads(b)
        except urllib.error.HTTPError as e:
            if attempt == 3 or e.code in (400, 401, 403, 404, 422):
                raise RuntimeError(f'HTTP {e.code} {url.split("?")[0]}: {e.read()[:300]!r}') from None
            time.sleep(30 if e.code == 429 else 3 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def pmap(fn, items):
    with ThreadPoolExecutor(3) as ex:
        return list(ex.map(fn, items))


def ia_search(q, rows=25):
    p = urllib.parse.urlencode({'q': q, 'fl[]': ['identifier', 'title', 'year', 'licenseurl', 'downloads'],
                                'rows': rows, 'output': 'json', 'sort[]': 'downloads desc'}, doseq=True)
    return http('https://archive.org/advancedsearch.php?' + p)['response']['docs']


def ia_meta(P, ident):
    cache = P.p('data', 'meta', ident + '.json')
    if not os.path.exists(cache):
        json.dump(http('https://archive.org/metadata/' + ident), open(cache, 'w'))
    d = json.load(open(cache))
    if not d.get('files'):
        sys.exit(f'archive.org has no item {ident}')
    return d


def ia_video(P, ident):
    fs = ia_meta(P, ident)['files']
    mp4 = [f for f in fs if f['name'].lower().endswith('.mp4')]
    best = next((f for f in mp4 if f.get('format') == 'h.264'), None) or (mp4[0] if mp4 else None)
    if not best:
        sys.exit(f'{ident} has no mp4 derivative')
    return 'https://archive.org/download/%s/%s' % (ident, urllib.parse.quote(best['name'])), best


def seconds(v):
    if v is None:
        return None
    parts = [float(x) for x in str(v).split(':')]
    s = 0.0
    for x in parts:
        s = s * 60 + x
    return s


def grab(url, t, out, length=None, extra=()):
    """ffmpeg seek + read from a URL or file; retried, since archive.org nodes drop connections."""
    cmd = ['ffmpeg', '-v', 'error', '-y']
    if url.startswith('http'):
        cmd += ['-user_agent', UA, '-rw_timeout', '60000000']
    cmd += ['-ss', f'{max(0, t):.3f}', '-i', url]
    cmd += (['-t', str(length)] if length else []) + list(extra) + [out]
    err = ''
    for _ in range(3):
        try:
            r = run(cmd, timeout=900)
            if r.returncode == 0 and os.path.exists(out):
                return True
            err = r.stderr[-300:]
        except subprocess.TimeoutExpired:
            err = 'timeout'
    print('FAIL', out, err)
    return False

# ---------------------------------------------------------------- commands: setup

TEMPLATE = {
    'title': 'my launch film',
    'product': 'myproduct',
    'link': 'github.com/me/myproduct',
    'archive_query': DEFAULT_QUERY,
    'lines': [
        {'n': 1, 'text': 'the hook line, said in the first two seconds.', 'terms': ['computer', 'office']},
        {'n': 2, 'text': 'the next line.', 'terms': ['filing', 'records']},
    ],
    'shots': {},
    'plan': {},
    'voice': {'provider': 'elevenlabs', 'voice': '', 'model': '', 'direction': 'calm, unhurried'},
    'music': {'file': '', 'url': '', 'credit': '', 'gain_db': -19, 'start': 0},
}


def cmd_init(a):
    os.makedirs(a.dir, exist_ok=True)
    fp = os.path.join(a.dir, 'film.json')
    if os.path.exists(fp):
        sys.exit(f'{fp} already exists')
    json.dump(TEMPLATE, open(fp, 'w'), indent=1)
    gi = os.path.join(a.dir, '.gitignore')
    if not os.path.exists(gi):
        open(gi, 'w').write('.env\ndata/\nclips/\n')
    print('wrote', fp, '(edit lines, then: newsreel.py search', a.dir + ')')


def cmd_doctor(a):
    ok = True
    for tool in ('ffmpeg', 'ffprobe'):
        print(f'{tool:10s}', shutil.which(tool) or 'MISSING'); ok &= bool(shutil.which(tool))
    try:
        import PIL; print(f'{"pillow":10s}', PIL.__version__)
    except ImportError:
        print('pillow     MISSING (pip install pillow)'); ok = False
    for opt in ('raea', 'earshot'):
        print(f'{opt:10s}', shutil.which(opt) or 'not found (optional)')
    sys.exit(0 if ok else 1)

# ---------------------------------------------------------------- commands: footage

def cmd_search(a):
    P = Project(a.dir); q = P.film.get('archive_query') or DEFAULT_QUERY
    only = set(a.lines or [])
    jobs = [(l['n'], f'{q} AND {field}:("{t}")') for l in P.lines() if not only or l['n'] in only
            for t in l.get('terms', []) for field in ('subject', 'title')]
    out = {}
    for (n, _), docs in pmap(lambda j: (j, ia_search(j[1])), jobs):
        for d in docs:
            e = out.setdefault(str(n), {}).setdefault(d['identifier'], {**d, 'hits': 0})
            e['hits'] += 1
    json.dump(out, open(P.p('data', 'candidates.json'), 'w'), indent=1)
    for l in P.lines():
        c = sorted(out.get(str(l['n']), {}).values(), key=lambda d: (-d['hits'], -(d.get('downloads') or 0)))
        print(f"\n{l['n']}. {l['text']}")
        for d in c[:a.top]:
            print(f"   {d['identifier']:32s} {str(d.get('year', '')):6s} hits {d['hits']}  {d.get('title', '')[:60]}")


def cmd_sheets(a):
    """Contact sheet of archive.org's own thumbnails, each labelled with its approximate second."""
    from PIL import Image, ImageDraw
    P = Project(a.dir)
    font = load_font(['arialbd.ttf', 'Arial Bold.ttf', 'DejaVuSans-Bold.ttf'], 22)
    for ident in a.ids:
        meta = ia_meta(P, ident)
        thumbs = sorted(f['name'] for f in meta['files'] if f.get('format') == 'Thumbnail')
        _, vid = ia_video(P, ident)
        length = seconds(vid.get('length')) or 0
        d = P.p('data', 'thumbs', ident, 'x')[:-2]
        def dl(name):
            out = os.path.join(d, os.path.basename(name))
            if not os.path.exists(out):
                open(out, 'wb').write(http('https://archive.org/download/%s/%s' % (ident, urllib.parse.quote(name)), raw=True))
        pmap(dl, thumbs)
        W, H, cols = 320, 240, 6
        rows = max(1, (len(thumbs) + cols - 1) // cols)
        sheet = Image.new('RGB', (cols * W, rows * H), 'black'); dr = ImageDraw.Draw(sheet)
        for k, name in enumerate(thumbs):
            im = Image.open(os.path.join(d, os.path.basename(name))).convert('RGB'); im.thumbnail((W, H - 4))
            x, y = (k % cols) * W, (k // cols) * H; sheet.paste(im, (x, y))
            t = (k + 0.5) * length / len(thumbs) if length else 0
            dr.text((x + 4, y + 4), f'~{t:.0f}s', fill='yellow', font=font, stroke_width=2, stroke_fill='black')
        out = P.p('data', 'sheets', ident + '.jpg'); sheet.save(out, quality=80)
        title = meta['metadata'].get('title'); year = meta['metadata'].get('year') or meta['metadata'].get('date')
        print(out, f'| {title} ({year}) | {length:.0f}s | {len(thumbs)} thumbs | {meta["metadata"].get("licenseurl", "no licence url")}')


def cmd_still(a):
    P = Project(a.dir)
    src = a.src if os.path.exists(a.src) else ia_video(P, a.src)[0]
    out = a.out or P.p('data', 'stills', f'{os.path.basename(a.src)}_{a.t:.1f}.png')
    if grab(src, a.t, out, extra=['-frames:v', '1']):
        print(out)


def cmd_frames(a):
    """One still per shot in film.json, then a grid to check the picks against the lines."""
    from PIL import Image, ImageDraw
    P = Project(a.dir); shots = P.film['shots']
    def one(lab):
        s = shots[lab]; out = P.p('data', 'frames', lab + '.jpg')
        if not os.path.exists(out):
            grab(ia_video(P, s['id'])[0], s['t'], out, extra=['-frames:v', '1', '-q:v', '2'])
        return lab
    pmap(one, sorted(shots))
    big = load_font(['arialbd.ttf', 'Arial Bold.ttf', 'DejaVuSans-Bold.ttf'], 48)
    small = load_font(['arial.ttf', 'Arial.ttf', 'DejaVuSans.ttf'], 28)
    by_line = {}
    for lab in sorted(shots):
        by_line.setdefault(int(shots[lab].get('line', lab[:2])), []).append(lab)
    FW, FH, PAD, TXT = 480, 360, 14, 56
    cols = max(len(v) for v in by_line.values())
    g = Image.new('RGB', (cols * (FW + PAD) + PAD, len(by_line) * (FH + TXT + PAD) + PAD), (18, 18, 18)); dr = ImageDraw.Draw(g)
    for r, n in enumerate(sorted(by_line)):
        y = PAD + r * (FH + TXT + PAD)
        dr.text((PAD, y + 12), f'{n}. {P.line(n)["text"]}'[:150], fill='white', font=small)
        for k, lab in enumerate(by_line[n]):
            fp = P.p('data', 'frames', lab + '.jpg')
            if not os.path.exists(fp):
                continue
            im = Image.open(fp).convert('RGB'); im.thumbnail((FW, FH)); x = PAD + k * (FW + PAD)
            g.paste(im, (x + (FW - im.width) // 2, y + TXT + (FH - im.height) // 2))
            dr.text((x + 10, y + TXT + 6), lab, fill='yellow', font=big, stroke_width=4, stroke_fill='black')
    out = P.p('data', 'frames-grid.jpg'); g.save(out, quality=85); print(out)


def scene_scores(path):
    r = run(['ffmpeg', '-v', 'error', '-i', path, '-vf', 'scdet=threshold=0:sc_pass=0,metadata=print:file=-', '-f', 'null', '-'])
    scores, t = [], None
    for line in r.stdout.splitlines():
        m = re.search(r'pts_time:([\d.]+)', line)
        if m:
            t = float(m.group(1))
        m = re.search(r'lavfi.scd.score=([\d.]+)', line)
        if m and t is not None:
            scores.append((round(t, 3), float(m.group(1))))
    return scores


def crop_of(path):
    r = run(['ffmpeg', '-v', 'info', '-i', path, '-vf', 'cropdetect=limit=24:round=2:reset=0', '-f', 'null', '-'])
    found = re.findall(r'crop=(\d+):(\d+):(\d+):(\d+)', r.stderr)
    return [int(v) for v in Counter(found).most_common(1)[0][0]] if found else None


def shot_bounds(meta):
    """The shot around the pick: hard cuts, plus both ends of a dissolve (a run of soft scores)."""
    sc = meta['scores']; p = meta['pick'] - meta['start']
    cuts = [t for t, s in sc if s >= HARD_CUT]; run_ = []
    for t, s in sc + [(None, 0)]:
        if t is not None and SOFT <= s < HARD_CUT:
            run_.append(t)
        else:
            if len(run_) >= SOFT_RUN:
                cuts += [run_[0], run_[-1]]
            run_ = []
    end = sc[-1][0] if sc else WIN
    return p, max([c for c in cuts if c <= p] + [0]), min([c for c in cuts if c > p] + [end])


def cmd_windows(a):
    """Pull a WIN s window around each shot's moment, find cuts/dissolves and burned-in bars, draw a 2 fps strip."""
    from PIL import Image, ImageDraw
    P = Project(a.dir); shots = P.film['shots']
    labels = a.labels or sorted(shots)
    font = load_font(['arial.ttf', 'Arial.ttf', 'DejaVuSans.ttf'], 14)
    def pull(lab):
        s = shots[lab]; start = max(0, s['t'] - PRE); out = P.p('data', 'src', lab + '.mp4')
        if not os.path.exists(out):
            grab(ia_video(P, s['id'])[0], start, out, length=WIN,
                 extra=['-an', '-c:v', 'libx264', '-crf', '14', '-preset', 'fast', '-pix_fmt', 'yuv420p'])
        if not os.path.exists(out):
            return lab, None
        w, h = [int(v) for v in run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                                     '-of', 'csv=p=0', out]).stdout.strip().split(',')[:2]]
        meta = {'label': lab, 'id': s['id'], 'start': start, 'pick': s['t'], 'w': w, 'h': h,
                'crop': crop_of(out), 'scores': scene_scores(out)}
        json.dump(meta, open(P.p('data', 'src', lab + '.json'), 'w'))
        sd = P.p('data', 'strip', lab, 'x')[:-2]
        run(['ffmpeg', '-v', 'error', '-y', '-i', out, '-vf', 'fps=2,scale=128:-2', os.path.join(sd, '%03d.jpg')])
        fs = sorted(os.listdir(sd)); p = meta['pick'] - start; c = 14; W, H = 128, 100
        strip = Image.new('RGB', (c * W, ((len(fs) + c - 1) // c) * H), 'black'); dr = ImageDraw.Draw(strip)
        for k, fn in enumerate(fs):
            x, y = (k % c) * W, (k // c) * H; strip.paste(Image.open(os.path.join(sd, fn)), (x, y)); t = k * 0.5 + 0.25
            dr.text((x + 2, y + 2), f'{t:.1f}', fill='red' if abs(t - p) < 0.3 else 'yellow', font=font)
        strip.save(P.p('data', 'strips', lab + '.jpg'))
        return lab, meta
    for lab, meta in pmap(pull, labels):
        if not meta:
            print(lab, 'FAILED'); continue
        p, x0, x1 = shot_bounds(meta)
        print(f'{lab} pick@{p:5.2f}s shot [{x0:5.2f}, {x1:5.2f}] len {x1 - x0:5.2f}s  strip: data/strips/{lab}.jpg')


def vo_path(P, n):
    return P.p('data', 'vo', f'{int(n):02d}.mp3')


def cmd_check_plan(a):
    """Each line's planned clips against its voice length, the pick and hidden cuts inside the clip."""
    P = Project(a.dir); plan = P.film['plan']; bad = 0
    for l in P.lines():
        n = l['n']; segs = plan.get(str(n), [])
        vo = duration(vo_path(P, n)) if os.path.exists(vo_path(P, n)) else 0
        need = max(3.0, len(l['text'].split()) / 2.5, vo + VO_LEAD / FPS + 0.25)  # lead before the voice + a tail after
        have = sum(b - x for _, x, b in segs)
        ok = segs and have >= need - 0.01; bad += not ok
        msg = f'L{n:2d} need {need:5.2f}s have {have:5.2f}s {"OK" if ok else "SHORT"}' + ('' if vo else ' (no VO yet)')
        for lab, x, b in segs:
            m = json.load(open(P.p('data', 'src', lab + '.json'))); p = m['pick'] - m['start']
            inside = [s for t, s in m['scores'] if x + 0.04 < t < b - 0.04]
            worst = max(inside) if inside else 0
            msg += f'  {lab}[{x}-{b}] pick{"+" if x <= p <= b else "-"} cut{"!" if worst >= HARD_CUT else " "}{worst:.1f}'
        print(msg)
    sys.exit(1 if bad else 0)


def cmd_clips(a):
    """Cut the plan into clean 1920x1080 24 fps clips: bars cropped, gate edges inset, no audio."""
    P = Project(a.dir); segs = []
    for n, ss in sorted(P.film['plan'].items(), key=lambda kv: int(kv[0])):
        for k, (lab, x, b) in enumerate(ss):
            m = json.load(open(P.p('data', 'src', lab + '.json'))); W, H = m['w'], m['h']
            cw, ch, cx, cy = m['crop'] or (W, H, 0, 0)
            if abs(cx - (W - cw - cx)) > 6 or abs(cy - (H - ch - cy)) > 6:  # one-sided crops are dark shots, not bars
                cw, ch, cx, cy = W, H, 0, 0
            i = 4
            out = P.p('clips', f'line{int(n):02d}-{k + 1}-{lab}.mp4'); frames = round((b - x) * FPS)
            vf = (f'crop={cw - 2 * i}:{ch - 2 * i}:{cx + i}:{cy + i},scale=1920:1080:force_original_aspect_ratio=increase:flags=lanczos,'
                  f'crop=1920:1080,setsar=1,fps={FPS}')
            r = run(['ffmpeg', '-v', 'error', '-y', '-ss', f'{x:.3f}', '-i', P.p('data', 'src', lab + '.mp4'), '-vf', vf,
                     '-frames:v', str(frames), '-an', '-c:v', 'libx264', '-preset', 'slow', '-crf', '18', '-g', '12',
                     '-pix_fmt', 'yuv420p', out])
            if r.returncode:
                sys.exit(r.stderr)
            segs.append({'line': int(n), 'label': lab, 'in': x, 'out': b, 'frames': frames,
                         'file': os.path.relpath(out, P.dir).replace('\\', '/')})
    json.dump(segs, open(P.p('data', 'segments.json'), 'w'), indent=1)
    print(len(segs), 'clips in', P.p('clips'))

# ---------------------------------------------------------------- commands: voice

OPENAI_VOICES = ['marin', 'cedar', 'alloy', 'ash', 'ballad', 'coral', 'echo', 'fable', 'nova', 'onyx', 'sage', 'shimmer', 'verse']
PROVIDERS = {
    'elevenlabs': ('ELEVENLABS_API_KEY', 'eleven_v4'),
    'openai': ('OPENAI_API_KEY', 'gpt-4o-mini-tts'),
    'gateway': ('AI_GATEWAY_API_KEY', 'elevenlabs/eleven-v4'),   # Vercel AI Gateway
    'files': (None, None),                                         # your own recordings in data/vo/NN.mp3
}


def synth(P, provider, voice, model, text, direction):
    key_name, default_model = PROVIDERS[provider]
    key = P.secret(key_name); model = model or default_model
    if provider == 'elevenlabs':
        body = {'text': f'[{direction}] {text}' if direction else text, 'model_id': model}
        return http(f'https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128', raw=True, timeout=180,
                    data=json.dumps(body).encode(), headers={'xi-api-key': key, 'Content-Type': 'application/json'})
    if provider == 'openai':
        body = {'model': model, 'voice': voice, 'input': text, 'response_format': 'mp3'}
        if direction:
            body['instructions'] = direction
        return http('https://api.openai.com/v1/audio/speech', raw=True, timeout=180, data=json.dumps(body).encode(),
                    headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    if provider == 'gateway':
        tagged = f'[{direction}] {text}' if direction and model.startswith('elevenlabs/') else text
        d = http('https://ai-gateway.vercel.sh/v4/ai/speech-model', timeout=180,
                 data=json.dumps({'text': tagged, 'voice': voice, 'outputFormat': 'mp3'}).encode(),
                 headers={'Authorization': 'Bearer ' + key, 'ai-gateway-protocol-version': '0.0.1',
                          'ai-speech-model-specification-version': '4', 'ai-model-id': model, 'Content-Type': 'application/json'})
        return base64.b64decode(d['audio'])
    sys.exit('provider "files": record each line yourself as data/vo/NN.mp3')


def cmd_voices(a):
    """List voices to offer the user. ElevenLabs needs its key; OpenAI's are fixed names."""
    P = Project(a.dir); prov = a.provider or P.film['voice']['provider']
    if prov == 'openai' or (prov == 'gateway' and (P.film['voice'].get('model') or '').startswith('openai/')):
        print('\n'.join(OPENAI_VOICES)); return
    if prov in ('elevenlabs', 'gateway'):
        key = P.secret('ELEVENLABS_API_KEY')
        vs = http('https://api.elevenlabs.io/v1/voices', headers={'xi-api-key': key})['voices']
        rows = []
        for v in vs:
            lab = v.get('labels') or {}
            desc = ', '.join(str(x) for x in (lab.get('gender'), lab.get('age'), lab.get('accent'), lab.get('descriptive') or lab.get('description'), lab.get('use_case') or lab.get('use case')) if x)
            rows.append({'voice_id': v['voice_id'], 'name': v['name'], 'about': desc, 'preview_url': v.get('preview_url')})
        if a.grep:
            rows = [r for r in rows if a.grep.lower() in (r['name'] + ' ' + r['about']).lower()]
        json.dump(rows, open(P.p('data', 'voices.json'), 'w'), indent=1)
        for r in rows:
            print(f"{r['voice_id']:24s} {r['name'][:28]:28s} {r['about'][:70]}")
        print(f'\n{len(rows)} voices, preview urls in data/voices.json')
        return
    print('provider "files": no voices to list, the user records the lines')


def cmd_audition(a):
    """The same line in several voices, saved side by side for the user to listen to and pick."""
    P = Project(a.dir); v = P.film['voice']; prov = a.provider or v['provider']
    l = P.line(a.line); text = l.get('say', l['text'])
    def one(voice):
        out = P.p('data', 'audition', f'{prov}-{re.sub(r"[^A-Za-z0-9_-]", "_", voice)}.mp3')
        try:
            open(out, 'wb').write(synth(P, prov, voice, a.model or v.get('model'), text, v.get('direction')))
            return out
        except Exception as e:
            return f'{voice}: FAILED {e}'
    for r in pmap(one, a.voices.split(',')):
        print(r)


def cmd_tts(a):
    P = Project(a.dir); v = P.film['voice']
    if v['provider'] == 'files':
        missing = [l['n'] for l in P.lines() if not os.path.exists(vo_path(P, l['n']))]
        sys.exit(f'record these lines as data/vo/NN.mp3: {missing}' if missing else 'all recordings present')
    if not v.get('voice'):
        sys.exit('film.json voice.voice is empty: run voices + audition and let the user pick')
    only = set(a.lines or [])
    def one(l):
        out = vo_path(P, l['n'])
        if os.path.exists(out) and not a.force:
            return l['n'], 'cached'
        try:
            open(out, 'wb').write(synth(P, v['provider'], v['voice'], v.get('model'), l.get('say', l['text']),
                                        l.get('direction', v.get('direction'))))
            return l['n'], f'{duration(out):.2f}s'
        except Exception as e:
            return l['n'], f'FAILED {e}'
    for n, msg in pmap(one, [l for l in P.lines() if not only or l['n'] in only]):
        print(f'line {n}: {msg}')

# ---------------------------------------------------------------- commands: edit

def music_file(P):
    m = P.film.get('music') or {}
    if m.get('file') and os.path.exists(os.path.join(P.dir, m['file'])):
        return os.path.join(P.dir, m['file'])
    if m.get('url'):
        out = P.p('media', 'music' + os.path.splitext(urllib.parse.urlparse(m['url']).path)[1])
        if not os.path.exists(out):
            open(out, 'wb').write(http(m['url'], raw=True, timeout=600))
        m['file'] = os.path.relpath(out, P.dir).replace('\\', '/'); P.save()
        return out
    return None


def build_timeline(P):
    segs = json.load(open(P.p('data', 'segments.json')))
    clips, lines, at = [], [], 0
    for l in P.lines():
        mine = [s for s in segs if s['line'] == l['n']]
        if not mine:
            sys.exit(f'line {l["n"]} has no clips (plan + clips first)')
        start = at
        for s in mine:
            clips.append({'src': s['file'], 'from': at, 'dur': s['frames'], 'line': l['n']}); at += s['frames']
        lines.append({'n': l['n'], 'text': l['text'], 'from': start, 'dur': at - start,
                      'vo': os.path.relpath(vo_path(P, l['n']), P.dir).replace('\\', '/')})
    mf = music_file(P)
    t = {'fps': FPS, 'clips': clips, 'lines': lines, 'total': at, 'vo_lead': VO_LEAD,
         'music': ({**P.film['music'], 'file': os.path.relpath(mf, P.dir).replace('\\', '/')} if mf else None)}
    json.dump(t, open(P.p('data', 'timeline.json'), 'w'), indent=1)
    return t


def ass_time(frames):
    cs = round(frames * 100 / FPS)
    return f'{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}'


def write_ass(t, path, vertical):
    # 16:9: bottom centre clear of the player bar. 9:16: under the picture band, clear of reels' side and bottom UI.
    W, H = (1080, 1920) if vertical else (1920, 1080)
    style = ('Style: S,Arial,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2.4,1,8,60,84,1404,1'
             if vertical else
             'Style: S,Arial,46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2.4,1,2,210,210,132,1')
    ev = [f'Dialogue: 0,{ass_time(l["from"])},{ass_time(l["from"] + l["dur"])},S,,0,0,0,,{{\\fad(170,170)}}{l["text"]}'
          for l in t['lines']]
    open(path, 'w', encoding='utf-8').write(
        f'[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n'
        '[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,'
        'Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n'
        f'{style}\n\n[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n' + '\n'.join(ev) + '\n')


def audio_graph(P, t, first_input):
    """Voice lines at their slots + music bed under them, summed. Returns (inputs, filter, label)."""
    total = t['total'] / FPS; ins, parts, labels = [], [], []
    for k, l in enumerate(t['lines']):
        ins += ['-i', os.path.join(P.dir, l['vo'])]
        ms = round((l['from'] + VO_LEAD) * 1000 / FPS)
        parts.append(f'[{first_input + k}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms}[v{k}]'); labels.append(f'[v{k}]')
    if t.get('music'):
        m = t['music']; i = first_input + len(t['lines'])
        ins += ['-ss', str(m.get('start', 0)), '-i', os.path.join(P.dir, m['file'])]
        parts.append(f'[{i}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.3f},volume={m.get("gain_db", -19)}dB,'
                     f'afade=t=in:d=1.5,afade=t=out:st={max(0, total - 3):.3f}:d=3[mus]'); labels.append('[mus]')
    parts.append(f'{"".join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,apad,atrim=0:{total:.3f}[mix]')
    return ins, ';'.join(parts), '[mix]'


def cmd_render(a):
    P = Project(a.dir); t = build_timeline(P); total = t['total'] / FPS
    rdir = P.p('data', 'render', 'x')[:-2]
    concat = os.path.join(rdir, 'concat.txt')
    open(concat, 'w').write(''.join(f"file '{os.path.join(P.dir, c['src']).replace(chr(92), '/')}'\n" for c in t['clips']))
    # pass 1: measure the mix's loudness so pass 2 can normalise it linearly to -14 LUFS / -1.5 dBTP
    ins, graph, lab = audio_graph(P, t, 0)
    r = run(['ffmpeg', '-hide_banner', '-nostats', *ins, '-filter_complex', graph + f';{lab}loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json[o]',
             '-map', '[o]', '-f', 'null', '-'])
    try:
        m = json.loads(r.stderr[r.stderr.rindex('{'):r.stderr.rindex('}') + 1])
    except ValueError:
        sys.exit('loudness pass failed:\n' + r.stderr[-800:])
    norm = (f'loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={m["input_i"]}:measured_TP={m["input_tp"]}:measured_LRA={m["input_lra"]}'
            f':measured_thresh={m["input_thresh"]}:offset={m["target_offset"]}:linear=true,aresample=48000')
    formats = ['landscape', 'vertical'] if a.format == 'both' else [a.format]
    for fmt in formats:
        vertical = fmt == 'vertical'
        write_ass(t, os.path.join(rdir, f'{fmt}.ass'), vertical)
        vf = ('[0:v]scale=1080:1080:force_original_aspect_ratio=increase,crop=1080:1080,pad=1080:1920:0:300:black,setsar=1,'
              if vertical else '[0:v]') + f'ass={fmt}.ass[vid]'
        ins, graph, lab = audio_graph(P, t, 1)
        out = P.p('deliver', f'{a.name}{"-vertical" if vertical else ""}.mp4')
        cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', concat, *ins,
               '-filter_complex', f'{vf};{graph};{lab}{norm}[aud]', '-map', '[vid]', '-map', '[aud]', '-t', f'{total:.3f}',
               '-r', str(FPS), '-c:v', 'libx264', '-preset', 'slow', '-crf', '19', '-tune', 'film', '-aq-mode', '3',
               '-maxrate', '8M', '-bufsize', '16M', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart', out]
        r = run(cmd, cwd=rdir)
        if r.returncode:
            sys.exit(r.stderr[-1500:])
        print(f'{out}  {total:.2f}s  {os.path.getsize(out) / 1e6:.1f} MB')


def cmd_raea(a):
    """Export the timeline + media as a raea project (raea.io), for a hand-tuned edit instead of `render`."""
    P = Project(a.dir); t = build_timeline(P); ed = P.p('edit', 'media', 'x')[:-2]
    for c in t['clips']:
        dst = os.path.join(ed, c['src']); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy2(os.path.join(P.dir, c['src']), dst)
    for l in t['lines']:
        dst = os.path.join(ed, l['vo']); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy2(os.path.join(P.dir, l['vo']), dst)
    if t.get('music'):
        dst = os.path.join(ed, t['music']['file']); os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(P.dir, t['music']['file']), dst)
    json.dump(t, open(P.p('edit', 'timeline.json'), 'w'), indent=1)
    for f in ('landscape.tsx', 'vertical.tsx'):
        shutil.copy2(os.path.join(HERE, 'templates', 'raea', f), P.p('edit', f))
    print('raea project in', P.p('edit'), '-> raea render edit/landscape.tsx -o out.mp4')

# ---------------------------------------------------------------- commands: package

def load_font(names, size):
    from PIL import ImageFont
    dirs = ['', 'C:/Windows/Fonts/', '/System/Library/Fonts/Supplemental/', '/Library/Fonts/',
            '/usr/share/fonts/truetype/dejavu/', '/usr/share/fonts/TTF/', '/usr/share/fonts/truetype/msttcorefonts/']
    for n in names:
        for d in dirs:
            try:
                return ImageFont.truetype(d + n, size)
            except OSError:
                pass
    return ImageFont.load_default(size)


def grade(im):
    from PIL import Image
    r, g, b = im.split()
    im = Image.merge('RGB', (r.point(lambda v: min(255, v * 1.06)), g, b.point(lambda v: v * 0.9)))  # warm
    return Image.blend(im, Image.effect_noise(im.size, 18).convert('RGB'), 0.06)                      # grain


def cmd_cover(a):
    """Reel cover (1080x1920) and/or X thumbnail (1920x1080) from a 16:9 still: picture, gradient to black, hook text."""
    from PIL import Image, ImageDraw
    P = Project(a.dir)
    src = Image.open(a.still).convert('RGB'); hook = a.hook.split('|'); ink = (8, 8, 10)
    HEAVY = ['ariblk.ttf', 'Arial Black.ttf', 'DejaVuSans-Bold.ttf']; BOLD = ['arialbd.ttf', 'Arial Bold.ttf', 'DejaVuSans-Bold.ttf']
    MONO = ['courbd.ttf', 'Courier New Bold.ttf', 'DejaVuSansMono-Bold.ttf']
    if a.format in ('reel', 'both'):
        s = 1200 / src.height; im = src.resize((round(src.width * s), 1200), Image.LANCZOS)
        cx = round((a.focus if a.focus is not None else src.width / 2) * s); cx = min(max(cx, 540), im.width - 540)
        cv = Image.new('RGB', (1080, 1920), ink); cv.paste(grade(im.crop((cx - 540, 0, cx + 540, 1200))), (0, 0))
        grad = Image.linear_gradient('L').resize((1080, 340))
        mask = Image.new('L', (1080, 1920), 0); mask.paste(grad, (0, 820)); mask.paste(255, (0, 1160, 1080, 1920))
        cv = Image.composite(Image.new('RGB', cv.size, ink), cv, mask); d = ImageDraw.Draw(cv)
        big = load_font(HEAVY, a.size or 104); x, y = 72, 1130
        if a.kicker:
            d.text((x, y - 70), a.kicker, font=load_font(MONO, 48), fill=(255, 196, 92))
        for line in hook:
            d.text((x, y), line, font=big, fill='white'); assert d.textlength(line, font=big) < 1080 - 2 * x, f'too wide: {line}'; y += round(big.size * 1.08)
        if a.tagline:
            d.text((x, y + 34), a.tagline, font=load_font(BOLD, 40), fill=(210, 210, 210))
        assert y + 34 + 48 < 1680, 'text runs out of the 3:4 profile-grid crop (y 240-1680): shorter hook or --size'
        out = P.p('deliver', 'reel-cover.png'); cv.save(out); print(out)
    if a.format in ('x', 'both'):
        im = grade(src.resize((1920, 1080), Image.LANCZOS)); cv = Image.new('RGB', (1920, 1080), ink); cv.paste(im.crop((300, 0, 1920, 1080)), (300, 0))
        mask = Image.linear_gradient('L').rotate(-90, expand=True).resize((450, 1080))  # 255 at left -> 0 at right
        full = Image.new('L', (1920, 1080), 0); full.paste(255, (0, 0, 600, 1080)); full.paste(mask, (600, 0))
        cv = Image.composite(Image.new('RGB', cv.size, ink), cv, full); d = ImageDraw.Draw(cv)
        big = load_font(HEAVY, a.size or 110); x, y = 96, 250
        if a.kicker:
            d.text((x, y - 80), a.kicker, font=load_font(MONO, 52), fill=(255, 196, 92))
        for line in hook:
            assert d.textlength(line, font=big) < 1000 - x, f'too wide for the dark side: {line}'
            d.text((x, y), line, font=big, fill='white'); y += round(big.size * 1.09)
        if a.tagline:
            d.text((x, y + 36), a.tagline, font=load_font(BOLD, 44), fill=(210, 210, 210))
        out = P.p('deliver', 'x-thumbnail.png'); cv.save(out); print(out)


def x_length(text):
    """X's weighted length: URLs count 23, most Latin text 1 per char, CJK/emoji 2."""
    text = re.sub(r'(https?://)?\b[\w-]+(\.[\w-]+)+\.?[a-z]{2,}(/\S*)?', 'u' * 23, text)
    def w(c):
        o = ord(c)
        return 1 if o <= 4351 or 8192 <= o <= 8205 or 8208 <= o <= 8223 or 8242 <= o <= 8247 else 2
    return sum(w(c) for c in text)


def cmd_count(a):
    """Weighted X length of each post in a file; posts are separated by a line of ---."""
    posts = [p.strip() for p in open(a.file, encoding='utf-8').read().split('\n---\n') if p.strip()]
    bad = 0
    for k, p in enumerate(posts, 1):
        n = x_length(p); bad += n > a.limit
        print(f'post {k}: {n}/{a.limit} {"OK" if n <= a.limit else "TOO LONG"} | {p[:60]!r}')
    sys.exit(1 if bad else 0)


def cmd_check(a):
    """Loudness, true peak, size and length of a delivered file."""
    r = run(['ffmpeg', '-hide_banner', '-nostats', '-i', a.file, '-af', 'loudnorm=print_format=json', '-f', 'null', '-'])
    m = json.loads(r.stderr[r.stderr.rindex('{'):r.stderr.rindex('}') + 1])
    v = run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,r_frame_rate',
             '-of', 'csv=p=0', a.file]).stdout.strip()
    lufs, tp = float(m['input_i']), float(m['input_tp'])
    print(f'{a.file}: {v}  {duration(a.file):.2f}s  {os.path.getsize(a.file) / 1e6:.1f} MB  {lufs:.1f} LUFS  {tp:.1f} dBTP')
    problems = [p for p, bad in [('loudness off -14 LUFS by more than 1 dB', abs(lufs + 14) > 1), ('true peak above -1 dBTP', tp > -1)] if bad]
    print('\n'.join(problems) or 'ok'); sys.exit(1 if problems else 0)

# ---------------------------------------------------------------- cli

def main():
    ap = argparse.ArgumentParser(prog='newsreel', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--version', action='version', version=VERSION)
    sub = ap.add_subparsers(dest='cmd', required=True)
    def c(name, fn, help_):
        s = sub.add_parser(name, help=help_); s.set_defaults(fn=fn); return s
    def proj(s):
        s.add_argument('dir', nargs='?', default='.', help='project folder with film.json (default: .)'); return s
    c('init', cmd_init, 'start a project folder with a film.json template').add_argument('dir')
    c('doctor', cmd_doctor, 'check ffmpeg, Pillow and the optional tools')
    s = proj(c('search', cmd_search, 'archive.org candidates for every line from its terms')); s.add_argument('--top', type=int, default=8); s.add_argument('--lines', type=int, nargs='*')
    s = c('sheets', cmd_sheets, 'contact sheets of archive.org items, thumbnails labelled with ~seconds'); s.add_argument('ids', nargs='+'); s.add_argument('--dir', default='.')
    s = c('still', cmd_still, 'one frame of an archive.org item or a local file'); s.add_argument('src'); s.add_argument('t', type=float); s.add_argument('-o', '--out'); s.add_argument('--dir', default='.')
    proj(c('frames', cmd_frames, 'a still per shot in film.json + a grid against the lines'))
    s = c('windows', cmd_windows, 'pull a 28 s window per shot, find cuts and bars, draw 2 fps strips'); s.add_argument('labels', nargs='*'); s.add_argument('--dir', default='.')
    proj(c('check-plan', cmd_check_plan, 'plan vs voice length, pick and hidden cuts'))
    proj(c('clips', cmd_clips, 'cut the plan into clean 1920x1080 clips'))
    s = proj(c('voices', cmd_voices, 'list the voices to offer the user')); s.add_argument('--provider', choices=list(PROVIDERS)); s.add_argument('--grep')
    s = c('audition', cmd_audition, 'one line in several voices, for the user to pick'); s.add_argument('voices', help='comma-separated voice ids/names')
    s.add_argument('--line', type=int, default=1); s.add_argument('--provider', choices=list(PROVIDERS)); s.add_argument('--model'); s.add_argument('--dir', default='.')
    s = proj(c('tts', cmd_tts, 'voice every line with the chosen voice')); s.add_argument('--lines', type=int, nargs='*'); s.add_argument('--force', action='store_true')
    s = proj(c('render', cmd_render, 'ffmpeg edit: 16:9 and/or 9:16 with subtitles, voice, music, -14 LUFS'))
    s.add_argument('--format', choices=['landscape', 'vertical', 'both'], default='both'); s.add_argument('--name', default='film')
    proj(c('raea', cmd_raea, 'export a raea project for a hand-tuned edit'))
    s = c('cover', cmd_cover, 'reel cover and/or X thumbnail from a still'); s.add_argument('still'); s.add_argument('--hook', required=True, help='lines split by |')
    s.add_argument('--kicker'); s.add_argument('--tagline'); s.add_argument('--focus', type=float, help='x in the still to centre the 9:16 crop on')
    s.add_argument('--size', type=int); s.add_argument('--format', choices=['reel', 'x', 'both'], default='both'); s.add_argument('--dir', default='.')
    s = c('count', cmd_count, 'X weighted length of posts in a file (split by ---)'); s.add_argument('file'); s.add_argument('--limit', type=int, default=280)
    c('check', cmd_check, 'loudness / peak / size of a delivered file').add_argument('file')
    a = ap.parse_args(); a.fn(a)


if __name__ == '__main__':
    main()
