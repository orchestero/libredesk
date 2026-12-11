#!/usr/bin/env python3
"""Build Orchestero's Libredesk: upstream release binary + our asset patches (white-label for end users) re-stuffed,
as the local image orchestero/libredesk:<VERSION>.

  python3 infra/libredesk/fork/build.py [--check]

Why assets only: every end-user-visible "Libredesk" string lives in the files Libredesk embeds with stuffbin
(widget loader, widget/admin index + manifests, public web/email templates, the PoweredBy component, i18n). The Go
code is unchanged, so we take the signed-off upstream release binary (sha256 pinned below), replace the embedded zip
and append the stuffbin ID again. Each patch must match exactly COUNT times or the build fails (an upstream bump
that moves a string is caught, never silently skipped).

AGPL-3.0 (no section-7 additional terms in upstream LICENSE, checked 2026-12-10): the modified program is offered
to its network users at https://support.orchestero.com/static/public/licenses.html, which links the Corresponding
Source tarball built here (upstream source at the tag + this fork directory) and served by the same binary.
"""
import hashlib, io, json, os, struct, subprocess, sys, tarfile, tempfile, urllib.request, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
UPSTREAM = '2.10.0'
FORK_REV = 'orch.11'
VERSION = f'{UPSTREAM}-{FORK_REV}'
IMAGE = f'orchestero/libredesk:{VERSION}'
BASE_IMAGE = 'libredesk/libredesk:v2.10.0@sha256:84a1640e169a0aa67c985b3530a8c7790171480ad6ddc6b8d53efb4467b478d2'
REL = f'https://github.com/abhinavxd/libredesk/releases/download/v{UPSTREAM}/libredesk_{UPSTREAM}_linux_amd64.tar.gz'
REL_SHA = 'aa4a4416ac55d780b44d72c3a845a508cea79fa3c4a3b67ffbc663a30b4f4e2a'
SRC = f'https://github.com/abhinavxd/libredesk/archive/refs/tags/v{UPSTREAM}.tar.gz'
SRC_NAME = f'libredesk-{VERSION}-source.tar.gz'
# public source repository (AGPL-3.0 section 13): push mirror of git.orchestero.com/orchestero/libredesk
# (infra/forgejo/mirrors.json); branch `orchestero` = this fork directory on the upstream tag, `widget-media` = widget
SOURCE_REPO = 'https://github.com/orchestero/libredesk'
CACHE = os.environ.get('LIBREDESK_FORK_CACHE', '/var/cache/libredesk-fork')
BRAND = 'Support'
# Chat widget built from source (orchestero/libredesk branch widget-media = v2.10.0 + widget/*.patch: voice notes,
# photo compression, upload progress/retry/cancel, mic permission on the frame, no vendor name in the frame, attach
# and voice before the first message, Escape closes the chat, a visitor's email inline above the composer before
# the first message, no heartbeat while the tab is hidden so the desk sees the visitor leave). The built frontend/dist/widget tree + static/widget.min.js replace upstream's embedded widget; the patches ship in the
# Corresponding Source.
WIDGET_DIST = os.path.join(HERE, 'widget', 'widget-dist-c5d133e.tar.gz')
WIDGET_SHA = '8d6cd6ee479d3bdbc8676ba6972b3ccdc67c7a387d02d9e988d64929358ef0ab'
ICON = os.path.join(HERE, 'assets', 'orchestero-icon.png')  # company mark (orchestero.com apple-touch-icon, 180 px)
BUBBLE = '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200" viewBox="0 0 24 24"><path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" fill="{c}"/></svg>'

# Extra widget languages (owner 2026-12-11: Vietnamese product sites showed an English chat). i18n/<code>.json here =
# our translation of what the chat widget shows, layered on upstream en-US.json (so every other key stays English);
# the server lists and serves them like upstream languages. An inbox uses one via `language` (libredesk-ops).
LOCALES = {'vi-VN': 'Tiếng Việt'}


def locale_files(files, problems):
    base = json.loads(files['/i18n/en-US.json'])
    out = {}
    for code, name in LOCALES.items():
        t = json.load(open(os.path.join(HERE, 'i18n', f'{code}.json')))
        moved = sorted(set(t['upstream']) - set(base))
        if moved:  # an upstream bump renamed a key: fix the translation instead of shipping a dead one
            problems.append(f'i18n {code}: not in upstream en-US: {", ".join(moved[:5])}')
        out[f'/i18n/{code}.json'] = json.dumps({**base, **t['upstream'], **t['widget'], '_.code': code, '_.name': name},
                                               ensure_ascii=False, indent=2).encode()
    return out


# (embedded path, old, new, exact count). End-user surfaces first; agent UI strings that show on public pages after.
PATCHES = [
    # (widget loader + widget frame: white-label in the widget source, see WIDGET_DIST)
    ('/frontend/dist/main/manifest.webmanifest', '"name": "libredesk"', f'"name": "{BRAND}"', 1),
    ('/frontend/dist/main/manifest.webmanifest', '"short_name": "libredesk"', f'"short_name": "{BRAND}"', 1),
    # "Powered by libredesk" component (widget: also switched off per inbox; main: login page footer)
    ('/frontend/dist/main/assets/PoweredBy-4uUPGdvU.js', 'href:"https://libredesk.io/"', 'href:"https://orchestero.com/"', 1),
    ('/frontend/dist/main/assets/PoweredBy-4uUPGdvU.js', 'motion-reduce:transition-none"},"libredesk",-1)', 'motion-reduce:transition-none"},"Orchestero",-1)', 1),
    ('/frontend/dist/main/assets/UserLoginView-UTPnZAoY.js', '||"libredesk")', f'||"{BRAND}")', 1),
    # tab title before sign-in ("Sign in - libredesk"): fall back to the public site name, then the brand
    ('/frontend/dist/main/assets/index-CAs1mLfl.js', 'm["app.site_name"])||"libredesk"',
     f'm["app.site_name"])||(ee().public_config||{{}})["app.site_name"]||"{BRAND}"', 1),
    # team sign-in = Cloudflare Access (owner 2026-12-10): with password login off and exactly one OIDC provider,
    # the sign-in page goes straight to it (not after an OIDC error, so a refused login cannot loop)
    ('/frontend/dist/main/assets/UserLoginView-UTPnZAoY.js', 'z(async()=>{U(),F()});',
     'z(async()=>{const x=f.currentRoute.value.query.error;U(),F();const s=w.public_config||{};'
     '!x&&s["auth.local_login_enabled"]===!1&&V.value.length===1&&P(V.value[0])});', 1),
    # agent UI (owner 2026-12-11): a conversation deleted while open (404) leaves the list and the view with one
    # toast; contact name falls back to email, then "Visitor #<id>" (never "undefined undefined"); email/phone rows
    # only with a value; the list preview is the last customer/agent message, never an internal note; test chats
    # (pre-chat email @example.com, every automated check uses one) stay out of people's lists
    ('/frontend/dist/main/assets/websocket-k0-a0FZb.js',
     "catch(i){f.errorMessage=N(i).message,I.emit(E.SHOW_TOAST,{variant:\"destructive\",description:f.errorMessage})}finally{s.release()}}async function It(",
     "catch(i){f.errorMessage=N(i).message;if(((i&&i.response)||{}).status===404){Z.delete(e);o.data&&(o.data=o.data.filter(x=>x.uuid!==e));Ee(e)&&Me.replace(Me.currentRoute.value.path.replace(/\\/conversation\\/[^/]+\\/?$/,\"\"));const n=Date.now();if(n-(window.__lcGone||0)<5e3)return;window.__lcGone=n}I.emit(E.SHOW_TOAST,{variant:\"destructive\",description:f.errorMessage})}finally{s.release()}}async function It(", 1),
    ('/frontend/dist/main/assets/websocket-k0-a0FZb.js',
     "catch(T){I.emit(E.SHOW_TOAST,{variant:\"destructive\",description:N(T).message})}",
     "catch(T){((T&&T.response)||{}).status===404||I.emit(E.SHOW_TOAST,{variant:\"destructive\",description:N(T).message})}", 2),
    ('/frontend/dist/main/assets/websocket-k0-a0FZb.js',
     "((t=f.data)==null?void 0:t.contact.first_name)+\" \"+((s=f.data)==null?void 0:s.contact.last_name):\"\"",
     "(f.data.contact?([f.data.contact.first_name,f.data.contact.last_name].filter(x=>x&&x!==\"undefined\").join(\" \")||f.data.contact.email||\"Visitor #\"+f.data.contact.id):\"\"):\"\"", 1),
    ('/frontend/dist/main/assets/websocket-k0-a0FZb.js',
     "return t?`${t.contact.first_name} ${t.contact.last_name}`:\"\"",
     "return t?(t.contact?([t.contact.first_name,t.contact.last_name].filter(x=>x&&x!==\"undefined\").join(\" \")||t.contact.email||\"Visitor #\"+t.contact.id):\"\"):\"\"", 1),
    ('/frontend/dist/main/assets/ConversationDetailView-Bfa2_x4Q.js',
     "i(((re=(H=o.value)==null?void 0:H.contact)==null?void 0:re.first_name)+\" \"+((E=(C=o.value)==null?void 0:C.contact)==null?void 0:E.last_name))",
     "i(((o.value||{}).contact?([(o.value||{}).contact.first_name,(o.value||{}).contact.last_name].filter(x=>x&&x!==\"undefined\").join(\" \")||(o.value||{}).contact.email||\"Visitor #\"+(o.value||{}).contact.id):\"\"))", 1),
    ('/frontend/dist/main/assets/ConversationDetailView-Bfa2_x4Q.js',
     "i(((V=(Y=o.value)==null?void 0:Y.contact)==null?void 0:V.first_name)+\" \"+((_=(K=o.value)==null?void 0:K.contact)==null?void 0:_.last_name))",
     "i(((o.value||{}).contact?([(o.value||{}).contact.first_name,(o.value||{}).contact.last_name].filter(x=>x&&x!==\"undefined\").join(\" \")||(o.value||{}).contact.email||\"Visitor #\"+(o.value||{}).contact.id):\"\"))", 1),
    ('/frontend/dist/main/assets/ConversationDetailView-Bfa2_x4Q.js',
     "u(\"div\",Pu,[a(e(ka),",
     "((o.value||{}).contact||{}).email?(s(),p(\"div\",{key:\"lcmail\",class:\"flex gap-2 items-center\"},[a(e(ka),", 1),
    ('/frontend/dist/main/assets/ConversationDetailView-Bfa2_x4Q.js',
     "i(e(f)(\"conversation.sidebar.notAvailable\")),1))]),u(\"div\",Bu,[a(e(Wn),{size:\"16\",class:\"text-muted-foreground flex-shrink-0\"}),u(\"span\",Fu,i(b.value),1)]),",
     "i(e(f)(\"conversation.sidebar.notAvailable\")),1))])):w(\"\",!0),((o.value||{}).contact||{}).phone_number?(s(),p(\"div\",{key:\"lcphone\",class:\"flex gap-2 items-center\"},[a(e(Wn),{size:\"16\",class:\"text-muted-foreground flex-shrink-0\"}),u(\"span\",Fu,i(b.value),1)])):w(\"\",!0),", 1),
    ('/frontend/dist/main/assets/InboxLayout-CnRJ_tD9.js',
     "const o=u.conversation.last_message||\"\";",
     "const o=u.conversation.last_interaction||u.conversation.last_message||\"\";", 1),
    ('/frontend/dist/main/assets/websocket-k0-a0FZb.js',
     "s&&(s.last_message=t.text_content||t.content||qe(t.attachments),s.last_message_at=t.created_at,s.last_message_sender=t.sender_type)}",
     "s&&(s.last_message=t.text_content||t.content||qe(t.attachments),s.last_message_at=t.created_at,s.last_message_sender=t.sender_type,!t.private&&t.type!==\"activity\"&&(s.last_interaction=s.last_message))}", 1),
    ('/frontend/dist/main/assets/websocket-k0-a0FZb.js',
     "e=e.filter(Re),[...e].sort(",
     "e=e.filter(Re).filter(t=>!/@example\\.(com|org|net)$/i.test((t.contact||{}).email||\"\")),[...e].sort(", 1),
    # public web pages (CSAT, help center) + mails
    ('/static/public/web-templates/index.html', 'Powered by <a target="_blank" rel="noreferrer" href="https://libredesk.io/">libredesk</a>', '', 1),
    ('/static/public/web-templates/help/classic/layout.html', ' <a target="_blank" rel="noreferrer" href="https://libredesk.io/">libredesk</a>', ' <a target="_blank" rel="noreferrer" href="https://orchestero.com/">Orchestero</a>', 1),
    ('/static/public/web-templates/help/docs/layout.html', ' <a target="_blank" rel="noreferrer" href="https://libredesk.io/">libredesk</a>', ' <a target="_blank" rel="noreferrer" href="https://orchestero.com/">Orchestero</a>', 1),
    ('/static/email-templates/base.html', '<span>Powered by <a href="https://libredesk.io/" target="_blank" style="color: #71717a; text-decoration: none;">libredesk</a></span>', '<span></span>', 1),
    ('/static/email-templates/welcome.html', 'Welcome to libredesk', 'Welcome', 1),
    ('/i18n/en-US.json', '"globals.messages.welcomeToLibredesk": "Welcome to Libredesk"', '"globals.messages.welcomeToLibredesk": "Welcome"', 1),
]


def fetch(url, sha=None):
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, os.path.basename(url))
    if not os.path.exists(p):
        with urllib.request.urlopen(url, timeout=120) as r, open(p + '.part', 'wb') as f:
            f.write(r.read())
        os.replace(p + '.part', p)
    if sha and hashlib.sha256(open(p, 'rb').read()).hexdigest() != sha:
        sys.exit(f'build: sha256 mismatch for {url}')
    return p


def ff(args):
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args], check=True)


def images(work):
    """Replacement images: plain chat bubble for the widget launcher (upstream's has their star mark), the company
    icon for favicons, login logo and PWA icons."""
    icon = ICON
    out = {}
    for c, name in (('white', 'launcher-logo.png'), ('black', 'launcher-logo-black.png')):
        svg = os.path.join(work, f'b-{c}.svg')
        open(svg, 'w').write(BUBBLE.format(c=c))
        ff(['-i', svg, '-frames:v', '1', os.path.join(work, name)])
        out[f'/static/public/{name}'] = open(os.path.join(work, name), 'rb').read()
    for app in ('main', 'widget'):
        for name, size in (('images/logo.png', 128), ('images/pwa-icon-192.png', 192), ('images/pwa-icon-512.png', 512)):
            p = os.path.join(work, f'{app}-{os.path.basename(name)}')
            ff(['-i', icon, '-vf', f'scale={size}:{size}:flags=lanczos', '-frames:v', '1', p])
            out[f'/frontend/dist/{app}/{name}'] = open(p, 'rb').read()
        p = os.path.join(work, f'{app}-favicon.ico')
        ff(['-i', icon, '-vf', 'scale=32:32:flags=lanczos', '-frames:v', '1', '-f', 'ico', p])
        out[f'/frontend/dist/{app}/favicon.ico'] = open(p, 'rb').read()
    return out


LOGOS = os.path.join(HERE, 'assets', 'logos')


def logo_files():
    """Each product's logo/app icon (256 px PNG from the product's site/repo), the chat header and bot avatar
    (libredesk-ops inboxes / avatars): /static/public/logos/<products.json id>.png."""
    ids = [p['id'] for p in json.load(open(os.path.join(HERE, '..', 'products.json')))['products']]
    missing = [i for i in ids if not os.path.exists(os.path.join(LOGOS, f'{i}.png'))]
    if missing:
        sys.exit(f'build: no logo for {", ".join(missing)} (fork/assets/logos/<id>.png)')
    return {f'/static/public/logos/{i}.png': open(os.path.join(LOGOS, f'{i}.png'), 'rb').read() for i in ids}


def unstuff(binary):
    tail = binary[-24:]
    if tail[:8] != b'stuffbin':
        sys.exit('build: upstream binary has no stuffbin ID')
    bl, zl = struct.unpack('>QQ', tail[8:])
    return binary[:bl], zipfile.ZipFile(io.BytesIO(binary[bl:bl + zl]))


def licenses_html(src_url):
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Licenses</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#18181b}}
code{{background:#f4f4f5;padding:1px 4px;border-radius:4px}}</style></head><body>
<h1>Licenses</h1>
<p>The chat service on this host runs a modified version of <a href="https://github.com/abhinavxd/libredesk">Libredesk</a>
{UPSTREAM}, Copyright its authors, licensed under the
<a href="https://www.gnu.org/licenses/agpl-3.0.html">GNU Affero General Public License v3.0</a>.
You can redistribute and/or modify it under the terms of that license. It comes with no warranty.</p>
<p>Corresponding Source of the running version ({VERSION}): <a href="{src_url}">{SRC_NAME}</a>
(upstream source at tag v{UPSTREAM} plus our modifications and build script).</p>
<p>Source repository: <a href="{SOURCE_REPO}">{SOURCE_REPO.removeprefix('https://')}</a> (branch <code>orchestero</code>:
build script and asset patches; branch <code>widget-media</code>: chat widget source).</p>
</body></html>
'''


def corresponding_source(dest):
    """Upstream source tarball at the tag + this fork directory (patches + build script) in one tar.gz."""
    up = fetch(SRC)
    with tarfile.open(dest, 'w:gz') as out:
        with tarfile.open(up) as t:
            for m in t.getmembers():
                f = t.extractfile(m) if m.isfile() else None
                out.addfile(m, f)
        for root, _, files in os.walk(HERE):
            for fn in sorted(files):
                if fn.endswith(('.pyc',)):
                    continue
                full = os.path.join(root, fn)
                out.add(full, arcname=os.path.join(f'libredesk-{UPSTREAM}', 'orchestero-fork', os.path.relpath(full, HERE)))


def widget_files():
    if hashlib.sha256(open(WIDGET_DIST, 'rb').read()).hexdigest() != WIDGET_SHA:
        sys.exit('build: widget dist sha256 mismatch')
    out = {}
    with tarfile.open(WIDGET_DIST) as t:
        for m in t.getmembers():
            if not m.isfile():
                continue
            if m.name.startswith('dist/widget/'):
                out['/frontend/' + m.name] = t.extractfile(m).read()
            elif m.name == 'static/widget.min.js':
                out['/static/widget.js'] = t.extractfile(m).read()
    if '/static/widget.js' not in out or '/frontend/dist/widget/index.html' not in out:
        sys.exit('build: widget dist incomplete')
    return out


def build(check=False):
    rel = fetch(REL, REL_SHA)
    with tarfile.open(rel) as t:
        binary = t.extractfile('libredesk').read()
    head, z = unstuff(binary)
    files = {n: z.read(n) for n in z.namelist() if not n.startswith('/frontend/dist/widget/')}
    files.update(widget_files())
    names = [n for n in z.namelist() if n in files] + sorted(k for k in files if k not in z.namelist())
    problems = []
    for path, old, new, count in PATCHES:
        d = files.get(path)
        if d is None:
            problems.append(f'missing file {path}')
            continue
        n = d.count(old.encode())
        if n != count:
            problems.append(f'{path}: expected {count}x {old[:50]!r}, found {n}')
            continue
        files[path] = d.replace(old.encode(), new.encode())
    if '/i18n/en-US.json' in files:
        files.update(locale_files(files, problems))
    if problems:
        sys.exit('build: patches do not apply:\n  ' + '\n  '.join(problems))
    if check:
        logo_files()
        print(f'fork: {len(PATCHES)} patches apply to upstream {UPSTREAM}; widget {os.path.basename(WIDGET_DIST)} ok; '
              f'languages {", ".join(LOCALES)} ok')
        return 0
    work = tempfile.mkdtemp(prefix='libredesk-fork-')
    for k, v in images(work).items():
        if k not in files:
            sys.exit(f'build: image {k} not in upstream assets')
        files[k] = v
    files.update(logo_files())
    src = os.path.join(work, SRC_NAME)
    corresponding_source(src)
    files[f'/static/public/source/{SRC_NAME}'] = open(src, 'rb').read()
    files['/static/public/licenses.html'] = licenses_html(f'/static/public/source/{SRC_NAME}').encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as nz:
        for n in names + sorted(k for k in files if k not in names):
            info = z.getinfo(n) if n in z.namelist() else zipfile.ZipInfo(n, date_time=(2026, 12, 10, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            nz.writestr(info, files[n])
    zb = buf.getvalue()
    out = head + zb + b'stuffbin' + struct.pack('>QQ', len(head), len(zb))
    open(os.path.join(work, 'libredesk'), 'wb').write(out)
    os.chmod(os.path.join(work, 'libredesk'), 0o755)
    with open(os.path.join(work, 'Dockerfile'), 'w') as f:
        f.write(f'FROM {BASE_IMAGE}\nCOPY libredesk /libredesk/libredesk\n'
                f'LABEL org.opencontainers.image.version="{VERSION}" '
                f'org.opencontainers.image.source="{SOURCE_REPO}" '
                f'org.opencontainers.image.licenses="AGPL-3.0-only"\n')
    subprocess.run(['docker', 'build', '-q', '-t', IMAGE, work], check=True, stdout=subprocess.DEVNULL)
    v = subprocess.run(['docker', 'run', '--rm', '--entrypoint', './libredesk', IMAGE, '--version'],
                       capture_output=True, text=True)
    subprocess.run(['rm', '-rf', work])
    print(f'built {IMAGE} ({len(PATCHES)} patches, source {SRC_NAME}); {(v.stdout or v.stderr).strip().splitlines()[0][:80]}')
    return 0


if __name__ == '__main__':
    sys.exit(build('--check' in sys.argv[1:]))
