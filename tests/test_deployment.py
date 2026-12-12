from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.client import HTTPConnection
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from xml.etree import ElementTree

from deploy import release, trigger


class SiteTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'releases'
        self.root.mkdir()
        self.archive = self.root / 'site.tar.gz'
        self.files = {'index.html': b'home', 'app.js': b'script', 'style.css': b'css',
                      'assets/cover.webp': b'cover'}
        logs = patch.object(release.Site, 'log_message')
        logs.start()
        self.addCleanup(logs.stop)
        self.httpd = release.server(('127.0.0.1', 0), self.root)
        self.origin = 'http://%s:%d' % self.httpd.server_address
        self.client = build_opener(ProxyHandler({}))
        thread = Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def publish(self, run, sha='a' * 40):
        with tarfile.open(self.archive, 'w:gz', pax_headers={'comment': sha}) as bundle:
            for name, data in self.files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                bundle.addfile(info, io.BytesIO(data))
        digest = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        release.publish(self.archive, sha, str(run), digest, self.root, self.origin)

    def get(self, path):
        with self.client.open(self.origin + path, timeout=3) as response:
            return response.read()

    def visit(self):
        request = Request(self.origin + '/api/visits', method='POST')
        with self.client.open(request, timeout=3) as response:
            self.assertEqual(response.headers.get_content_type(), 'application/json')
            self.assertIn('no-store', response.headers['Cache-Control'])
            return json.load(response)

    def test_visits_across_releases_and_beijing_midnight(self):
        self.publish(1)
        with patch.object(release, 'datetime') as clock:
            now = datetime(2026, 1, 1, 15, 59, tzinfo=timezone.utc)
            clock.now.side_effect = lambda tz: now.astimezone(tz)
            self.assertEqual(self.visit(), {'today': 1, 'total': 1})
            self.publish(2)
            self.get('/')
            self.get('/healthz')
            self.assertEqual(self.visit(), {'today': 2, 'total': 2})
            now = datetime(2026, 1, 1, 16, tzinfo=timezone.utc)
            self.assertEqual(self.visit(), {'today': 1, 'total': 3})

    def test_concurrent_visits(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            visits = [pool.submit(self.visit) for _ in range(12)]
            self.assertEqual(sorted(v.result()['total'] for v in visits), list(range(1, 13)))

    def test_chunked_visit_through_tunnel(self):
        client = HTTPConnection(*self.httpd.server_address, timeout=3)
        self.addCleanup(client.close)
        client.request('POST', '/api/visits', body=iter(()), encode_chunked=True)
        response = client.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(json.load(response), {'today': 1, 'total': 1})
        client.request('GET', '/healthz')
        self.assertEqual(client.getresponse().read(), b'ok\n')
        client.request('POST', '/api/visits', body=iter([b'x']), encode_chunked=True)
        with client.getresponse() as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(self.visit()['total'], 2)

    def test_guarded_visit_endpoint(self):
        self.publish(1)
        self.assertEqual(self.visit(), {'today': 1, 'total': 1})
        for path in ('/visits.sqlite3', '/api/visits'):
            with self.assertRaises(HTTPError) as exc:
                self.get(path)
            self.assertEqual(exc.exception.code, 404)
            exc.exception.close()
        url = self.origin + '/api/visits'
        for request, status in [
            (Request(url, method='POST', headers={'Sec-Fetch-Site': 'cross-site'}), 403),
            (Request(url, data=b'unexpected'), 400),
        ]:
            with self.assertRaises(HTTPError) as exc:
                self.client.open(request, timeout=3)
            self.assertEqual(exc.exception.code, status)
            exc.exception.close()
        self.assertEqual(self.visit()['total'], 2)

    def test_versions_and_retries(self):
        self.publish(1)
        self.publish(1)
        self.publish(2, 'b' * 40)
        with self.assertRaises(ValueError):
            self.publish(1)
        with self.assertRaises(ValueError):
            self.publish(2, 'c' * 40)
        self.assertEqual(self.get('/revision.txt?v=2'), b'b' * 40 + b'\n')
        self.assertEqual(self.get('/'), b'home')
        for path in ['/assets/', '/.git/config', '/deploy/job.xml', '/assets/../index.html', '/games.json']:
            with self.assertRaises(HTTPError) as exc:
                self.get(path)
            self.assertEqual(exc.exception.code, 404)
            exc.exception.close()

    def test_bad_archives_cannot_replace_live_site(self):
        self.publish(1)
        with self.assertRaises(ValueError):
            release.publish(self.archive, 'a' * 40, '2', 'bad-checksum', self.root, self.origin)
        for name in ('../escape', 'assets/../../escape.svg', 'unknown.py'):
            self.files[name] = b'invalid'
            with self.assertRaises(ValueError):
                self.publish(2)
            del self.files[name]
        del self.files['style.css']
        with self.assertRaises(ValueError):
            self.publish(2)
        self.assertEqual(self.get('/revision.txt'), b'a' * 40 + b'\n')

    def test_origin_failure_rolls_back(self):
        self.publish(1)
        self.files['index.html'] = b'broken'
        with patch.object(release, 'verify', side_effect=RuntimeError('Origin failed')):
            with self.assertRaises(RuntimeError):
                self.publish(2, 'b' * 40)
        self.assertEqual(self.get('/'), b'home')
        self.assertEqual(self.get('/revision.txt'), b'a' * 40 + b'\n')

    def test_ci_rotates_its_own_releases_only(self):
        for run in range(5):
            self.publish(run)
        versions = sorted(p.name.split('-')[0] for p in self.root.iterdir()
                          if release.VERSION.fullmatch(p.name))
        self.assertEqual(versions, ['0', '2', '3', '4'])
        self.assertEqual(release.current(self.root), '4-' + 'a' * 40)

    def test_conditional_refresh_through_tunnel(self):
        self.publish(1)
        for path in ['/', '/revision.txt']:
            req = Request(self.origin + path, headers={'If-None-Match': '"old"'})
            with self.client.open(req, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertIn('no-store', response.headers['Cache-Control'])
        url = self.origin + '/assets/cover.webp'
        with self.client.open(url, timeout=3) as response:
            tag = response.headers['ETag']
        req = Request(url, headers={'If-None-Match': tag})
        with self.assertRaises(HTTPError) as exc:
            self.client.open(req, timeout=3)
        with exc.exception as response:
            self.assertEqual(response.code, 304)
            self.assertIsNone(response.headers.get('Content-Length'))
            self.assertEqual(response.read(), b'')


class TriggerTest(unittest.TestCase):
    def test_only_queue_id_is_taken_from_location(self):
        response = 'HTTP/1.1 201 Created\r\nLocation: http://localhost:18081/queue/item/15/\r\n'
        self.assertEqual(trigger.queue_url(response), trigger.CONTROLLER + '/queue/item/15')
        with self.assertRaises(RuntimeError):
            trigger.queue_url('location: /not-a-queue')

    def test_job_parameters(self):
        job = ElementTree.parse('deploy/job.xml')
        names = {node.text for node in job.findall('.//parameterDefinitions/*/name')}
        self.assertEqual(names, {'SOURCE_SHA', 'RUN_NUMBER', 'SITE_SHA256', 'site.tar.gz'})


if __name__ == '__main__':
    unittest.main()
