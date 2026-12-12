"""Serve and atomically publish the static portal on the host. Standard library only."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
import fcntl
import hashlib
import os
import re
import shutil
import sys
import tarfile
import tempfile

RELEASES = Path(__file__).resolve().parents[1] / 'releases'
ADDRESS = ('127.0.0.1', 8739)
ORIGIN = 'http://%s:%d' % ADDRESS
VERSION = re.compile(r'([0-9]{1,16})-([0-9a-f]{40})')
PAGES = {'index.html', 'style.css', 'app.js'}
ART = re.compile(r'assets/[a-z0-9_-]+\.(?:svg|webp)')
TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
         '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml',
         '.webp': 'image/webp', '.txt': 'text/plain; charset=utf-8'}
MAX_BYTES = 16 * 1024 * 1024


def unpack(archive, dest, sha):
    """Accept only ordinary site files. Never run any code from the upload."""
    with tarfile.open(archive, 'r:gz') as bundle:
        if bundle.pax_headers.get('comment') != sha:
            raise ValueError('Commit mismatch')
        remaining = MAX_BYTES
        missing = PAGES.copy()
        (dest / 'assets').mkdir()
        for member in bundle:
            if member.name == 'assets' and member.isdir():
                continue
            remaining -= member.size
            if (member.name not in PAGES and not ART.fullmatch(member.name)) or (
                    not member.isfile() or member.size <= 0 or remaining < 0):
                raise ValueError('Invalid site archive entry')
            missing.discard(member.name)
            with bundle.extractfile(member) as src, (dest / member.name).open('xb') as out:
                shutil.copyfileobj(src, out)
        if missing or not any((dest / 'assets').iterdir()):
            raise ValueError('Incomplete site')
    (dest / 'revision.txt').write_text(sha + '\n')


def current(root):
    try:
        name = os.readlink(root / 'current')
    except FileNotFoundError:
        return None
    if not VERSION.fullmatch(name):
        raise ValueError('Invalid release pointer')
    return name


def switch(root, name):
    if not name:
        (root / 'current').unlink(missing_ok=True)
        return
    next_link = root / '.next'
    next_link.unlink(missing_ok=True)
    next_link.symlink_to(name)
    next_link.replace(root / 'current')


def verify(directory, origin):
    client = build_opener(ProxyHandler({}))
    for path in directory.rglob('*'):
        if path.is_file():
            url = origin + '/' + ('' if path.name == 'index.html' else str(path.relative_to(directory)))
            with client.open(url, timeout=5) as response:
                if response.read(MAX_BYTES + 1) != path.read_bytes():
                    raise RuntimeError('Origin verification failed: ' + path.name)


def publish(archive, sha, run, digest, root=RELEASES, origin=ORIGIN):
    name = f'{run}-{sha}'
    if not VERSION.fullmatch(name):
        raise ValueError('Invalid run or commit')
    if Path(archive).stat().st_size > MAX_BYTES or hashlib.sha256(Path(archive).read_bytes()).hexdigest() != digest:
        raise ValueError('Archive checksum mismatch')
    lock = os.open(root, os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = current(root)
        if previous and int(previous.split('-')[0]) >= int(run) and previous != name:
            raise ValueError('Rejected stale or conflicting release')
        dest = root / name
        if not dest.exists():
            with tempfile.TemporaryDirectory(dir=root) as temp:
                stage = Path(temp) / name
                stage.mkdir()
                unpack(archive, stage, sha)
                stage.rename(dest)
        switch(root, name)
        try:
            verify(dest, origin)
        except Exception:
            switch(root, previous)
            raise
        # The site owner's initial release is read-only to Jenkins. Keep it
        # as a recovery copy and only rotate the versions created by CI.
        history = [p for p in root.iterdir() if VERSION.fullmatch(p.name)
                   and not p.name.startswith('0-') and p.is_dir() and not p.is_symlink() and p != dest]
        for old in sorted(history, key=lambda p: int(p.name.split('-')[0]), reverse=True)[2:]:
            if old.name != previous:
                shutil.rmtree(old)
        print('Published ' + name)
    finally:
        os.close(lock)


class PortalServer(ThreadingHTTPServer):
    # The tunnel may open one connection per asset on the initial page load.
    request_queue_size = 128


class Site(BaseHTTPRequestHandler):
    """Only expose a release's public files and two monitoring paths."""

    protocol_version = 'HTTP/1.1'
    timeout = 15

    def do_GET(self):
        path = self.path.partition('?')[0]
        name = 'index.html' if path == '/' else path.removeprefix('/')
        try:
            if path == '/healthz':
                data, mime = b'ok\n', 'text/plain'
            elif name in PAGES or name == 'revision.txt' or ART.fullmatch(name):
                root = self.server.releases
                release = current(root)
                if not release:
                    return self.send_error(503)
                path = root / release / name
                if path.resolve(strict=True) != path or not path.is_file():
                    return self.send_error(404)
                data, mime = path.read_bytes(), TYPES[path.suffix]
            else:
                return self.send_error(404)
        except (OSError, ValueError):
            return self.send_error(404)
        # Keep HTML and the release pointer fresh. A 304 has no body, and the
        # tunnel must not be told to expect the full representation's length.
        reusable = name not in ('index.html', 'healthz', 'revision.txt')
        tag = '"' + hashlib.sha256(data).hexdigest() + '"'
        cached = reusable and self.headers.get('If-None-Match') == tag
        self.send_response(304 if cached else 200)
        if not cached:
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(data)))
        if reusable:
            self.send_header('ETag', tag)
        self.send_header('Cache-Control', 'no-cache, no-transform' if reusable else 'no-store, no-transform')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        if not cached and self.command == 'GET':
            self.wfile.write(data)

    do_HEAD = do_GET


def server(address=ADDRESS, root=RELEASES):
    httpd = PortalServer(address, Site)
    httpd.releases = root.resolve()
    return httpd


if __name__ == '__main__':
    if sys.argv[1:] == ['serve']:
        server().serve_forever()
    elif len(sys.argv) == 5 and sys.argv[1] == 'publish':
        os.umask(0o022)
        publish('site.tar.gz', *sys.argv[2:])
    else:
        sys.exit('Usage: release.py serve | publish SHA RUN SHA256')
