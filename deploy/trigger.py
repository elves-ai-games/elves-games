"""Upload the tested tree, watch only our queue item, then check the public release."""
from pathlib import Path
from urllib.parse import urlsplit
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time

CONTROLLER = 'https://jenkins.kenshi.top'
SITE = 'https://games.kenshi.top'
JOB = CONTROLLER + '/job/elves-games'
CURL = ['curl', '--disable', '--proto', '=https', '--silent', '--show-error',
        '--http1.1', '--connect-timeout', '10', '--max-time', '50']


def queue_url(headers):
    values = re.findall(r'(?im)^location:[ \t]*([^\r\n]+)', headers)
    path = urlsplit(values[-1]).path if values else ''
    if not re.fullmatch('/queue/item/[0-9]+/?', path):
        raise RuntimeError('Missing Jenkins queue ID')
    return CONTROLLER + path.rstrip('/')


def poll(curl, url, field):
    deadline = time.monotonic() + 480
    while time.monotonic() < deadline:
        response = subprocess.run([*curl, '--fail', url + '/api/json'], capture_output=True)
        if response.returncode == 0:
            data = json.loads(response.stdout)
            if data.get('cancelled'):
                raise RuntimeError('Jenkins cancelled the build')
            if data.get(field) is not None:
                return data[field]
        time.sleep(4)
    raise TimeoutError('Timed out waiting for ' + url)


def build(sha, token, tmp):
    archive = tmp / 'site.tar.gz'
    subprocess.run(['git', 'archive', '--format=tar.gz', '-o', archive, sha,
                    '--', 'index.html', 'app.js', 'style.css', 'assets'], check=True)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    auth = tmp / 'netrc'
    auth.touch(mode=0o600)
    auth.write_text(f'machine {urlsplit(CONTROLLER).hostname} login elves-games-actions password {token}\n')
    curl = [*CURL, '--netrc-file', auth]
    headers = tmp / 'headers'
    status = subprocess.check_output([
        *curl, '--dump-header', headers, '--output', '/dev/null', '--write-out', '%{http_code}',
        '--form-string', 'SOURCE_SHA=' + sha,
        '--form-string', 'RUN_NUMBER=' + os.environ['GITHUB_RUN_NUMBER'],
        '--form-string', 'SITE_SHA256=' + digest,
        '--form', f'site.tar.gz=@{archive}', JOB + '/buildWithParameters'
    ], text=True)
    if status != '201':
        raise RuntimeError('Jenkins enqueue failed with HTTP ' + status)
    queue = queue_url(headers.read_text())
    number = int(poll(curl, queue, 'executable')['number'])
    url = JOB + '/' + str(number)
    print('Following ' + url, flush=True)
    result = poll(curl, url, 'result')
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
        print(f'[Jenkins #{number}]({url}/) · {result} · [精灵游戏厅]({SITE}/)', file=summary)
    if result != 'SUCCESS':
        raise SystemExit('Jenkins reported ' + result)


def verify_public(sha):
    expected = {'/revision.txt': (sha + '\n').encode(), '/': Path('index.html').read_bytes(),
                '/app.js': Path('app.js').read_bytes(), '/style.css': Path('style.css').read_bytes()}
    for attempt in range(8):
        for path, body in expected.items():
            url = f'{SITE}{path}?rev={sha}&v={attempt}'
            response = subprocess.run([*CURL, '--fail', '--max-time', '10', url], capture_output=True)
            if response.returncode or response.stdout != body:
                break
        else:
            print(f'Public release verified: {sha}')
            return
        time.sleep(5)
    raise SystemExit('Site mismatch at ' + path)


if __name__ == '__main__':
    secret = os.environ.pop('JENKINS_API_TOKEN', '')
    if not re.fullmatch('[a-zA-Z0-9]+', secret):
        raise SystemExit('Missing or invalid Jenkins API token')
    sha = os.environ['GITHUB_SHA']
    if subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() != sha:
        raise SystemExit('Unexpected checkout')
    with tempfile.TemporaryDirectory() as tmp:
        build(sha, secret, Path(tmp))
    verify_public(sha)
