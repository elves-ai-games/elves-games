#!/usr/bin/env bash
# Run once, on the host, as the login user. Keep the credential out of logs and argv.
set -euo pipefail
umask 077
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/usr/sbin:/bin"
repo=elves-ai-games/elves-games
root="$HOME/services/elves-games"
setup="$root/setup"
controller=/var/lib/jenkins
hooks="$controller/init.groovy.d"
hook="$hooks/97-elves-games-once.groovy"
token="$setup/trigger-token"
local_url=http://127.0.0.1:18081
cd "$root/deploy"
[[ $EUID != 0 && $HOME =~ ^/home/[a-zA-Z0-9_-]+$ && ! -L "$token" ]]
exec 9>"$setup/setup.lock"
flock -n 9 || { echo '另一个初始化进程正在执行。'; exit 1; }

check_idle() {
  python3 -IB - "$controller" <<'PY'
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

home = Path(sys.argv[1])
queue = home / 'queue.xml'
if queue.exists() and ET.parse(queue).findall('./items/*'):
    sys.exit('Jenkins 有排队的任务，未重启。请在空闲时再运行。')
for builds in (home / 'jobs').rglob('builds'):
    for run in builds.iterdir():
        if not run.name.isdigit() or not run.is_dir():
            continue
        record = run / 'build.xml'
        active = not ET.parse(record).findtext('result') if record.exists() else (run / 'log').exists()
        if active:
            sys.exit('Jenkins 仍有构建在运行，未重启。请在空闲时再运行。')
PY
}

preflight() {
  systemctl is-active --quiet jenkins
  test -r "$controller/plugins/matrix-auth/WEB-INF/lib/matrix-auth.jar"
  curl --disable --noproxy '*' -fsS -o /dev/null --max-time 8 "$local_url/login"
  gh api "repos/$repo/actions/secrets" --silent
  if [[ ! -s "$token" && ! -e "$setup/configured" ]]; then
    [[ ! -e "$setup/restart-requested" && ! -e "$controller/jobs/elves-games" ]] ||
      { echo '已执行过初始化。请检查 Jenkins 中的 elves-games 任务。'; exit 1; }
    check_idle
  fi
}

provision() (
  echo 'Jenkins 空闲时将重启一次，用于创建 elves-games 任务及其专用账号。'
  sudo -v
  check_idle
  sed "s|@ROOT@|$root|g" job.xml > "$setup/job.xml"
  sed "s|@ROOT@|$root|g" provision.groovy > "$setup/init.groovy"
  setfacl -m u:jenkins:--x "$setup"
  setfacl -m u:jenkins:r-- "$setup/job.xml"
  touch "$token"
  setfacl -m u:jenkins:rw- "$token"
  sudo -n test -d "$hooks" || sudo -n install -d -o jenkins -g jenkins -m 0750 "$hooks"
  scratch=$(sudo -n mktemp "$hooks/.elves-games.XXXXXXXX")
  cleanup() {
    if sudo -n test "$hook" -ef "$scratch"; then sudo -n rm -f -- "$hook"; fi
    sudo -n rm -f -- "$scratch"
  }
  trap cleanup EXIT
  trap 'exit 1' HUP INT TERM
  sudo -n install -o root -g jenkins -m 0640 "$setup/init.groovy" "$scratch"
  sudo -n ln -T -- "$scratch" "$hook"
  check_idle
  touch "$setup/restart-requested"
  sudo -n systemctl restart jenkins
  for ((i=0; i<120; i++)); do
    if [[ -s "$token" ]]; then exit 0; fi
    sleep 1
  done
  echo '未生成令牌，请检查 Jenkins 启动日志。' >&2
  exit 1
)

verify_token() (
  auth=$(mktemp "$setup/.netrc.XXXXXXXX")
  trap 'rm -f -- "$auth"' EXIT
  printf 'machine 127.0.0.1 login elves-games-actions password %s\n' "$(<"$token")" > "$auth"
  curl --disable --noproxy '*' --netrc-file "$auth" --fail --silent --show-error \
    --retry 5 --retry-connrefused --max-time 12 --output /dev/null "$local_url/job/elves-games/api/json"
)

case "$*" in
  '') preflight ;;
  --check) preflight; echo 'Jenkins 初始化预检通过。'; exit 0 ;;
  *) exit 2 ;;
esac
if [[ ! -e "$setup/configured" ]]; then
  if [[ ! -s "$token" ]]; then provision; fi
  verify_token
  gh secret set JENKINS_API_TOKEN --repo "$repo" < "$token"
  touch "$setup/configured"
fi
rm -f -- "$token"
setfacl -x u:jenkins "$setup"
gh variable set JENKINS_READY --repo "$repo" --body true
echo '门户部署任务已就绪，推送 main 分支或手动运行 Deploy Elves Games 即可发布。'
