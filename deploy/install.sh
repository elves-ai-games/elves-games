#!/usr/bin/env bash
# Install as the owner of ~/services/elves-games. Jenkins may only write releases.
set -euo pipefail
umask 077
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/usr/sbin:/bin"
root="$HOME/services/elves-games"
domain=games.kenshi.top
origin=http://127.0.0.1:8739
units="$HOME/.config/systemd/user"
tunnels="$HOME/.cloudflared"
config="$tunnels/elves-games.yml"
creds="$tunnels/elves-games.json"
[[ $EUID != 0 && $PWD == "$root/deploy" && -r "$tunnels/cert.pem" ]]
[[ $HOME =~ ^/home/[a-zA-Z0-9_-]+$ ]]
mkdir -p "$root/setup" "$root/releases" "$units"
exec 9>"$root/setup/install.lock"
flock -n 9 || { echo '门户安装已在运行。'; exit 1; }
if [[ ! -e "$root/setup/site-owner" ]]; then
  for f in "$config" "$creds" "$units/elves-games.service" "$units/elves-games-cloudflared.service"; do
    [[ ! -e "$f" ]] || { echo "Refusing to overwrite $f"; exit 1; }
  done
  python3 -IB -c 'import socket; socket.socket().bind(("127.0.0.1", 8739))'
  touch "$root/setup/site-owner"
fi
for dir in "$HOME" "$HOME/services"; do
  if ! getfacl -cp "$dir" | grep -q '^user:jenkins:..x'; then setfacl -m u:jenkins:--x "$dir"; fi
done
setfacl -m u:jenkins:--x "$root" "$root/deploy"
setfacl -m u:jenkins:r-- release.py
setfacl -m u:jenkins:rwx "$root/releases"

cat > "$units/elves-games.service" <<'UNIT'
[Unit]
Description=Elves Games portal
After=network.target

[Service]
ExecStart=/usr/bin/python3 -IB %h/services/elves-games/deploy/release.py serve
Restart=on-failure
RestartSec=3
NoNewPrivileges=yes

[Install]
WantedBy=default.target
UNIT

# Match the other game tunnels on this multi-interface host.
ip=$(ip -j -4 route show table main default | python3 -c '
import ipaddress, json, sys
route = min((r for r in json.load(sys.stdin) if r.get("prefsrc")), key=lambda r: r.get("metric",0))
print(ipaddress.IPv4Address(route["prefsrc"]))')
cat > "$units/elves-games-cloudflared.service" <<UNIT
[Unit]
Description=Cloudflare Tunnel for Elves Games
After=network-online.target elves-games.service
Wants=elves-games.service

[Service]
ExecStart=/usr/local/bin/cloudflared tunnel --no-autoupdate --config %h/.cloudflared/elves-games.yml --edge-ip-version 4 --edge-bind-address $ip --protocol http2 run
Restart=always
RestartSec=5
NoNewPrivileges=yes

[Install]
WantedBy=default.target
UNIT

systemctl --user daemon-reload
systemctl --user enable elves-games.service
systemctl --user restart elves-games.service
curl --disable --noproxy '*' --retry 5 --retry-connrefused -fsS "$origin/healthz"

# A first local release avoids exposing an empty origin while DNS propagates.
if [[ ! -L "$root/releases/current" ]]; then
  sha=${1:?Supply a bootstrap commit with setup/site.tar.gz}
  ( cd "$root/setup"
    digest=$(sha256sum site.tar.gz | cut -d' ' -f1)
    python3 -IB "$root/deploy/release.py" publish "$sha" 0 "$digest"
  )
fi
if [[ ! -s "$creds" ]]; then
  cloudflared tunnel create --credentials-file "$creds" elves-games
fi
id=$(python3 -c 'import json,sys,uuid; print(uuid.UUID(json.load(open(sys.argv[1]))["TunnelID"]))' "$creds")
cat > "$root/setup/tunnel.yml" <<YAML
tunnel: $id
credentials-file: $creds
ingress:
  - hostname: $domain
    service: $origin
  - service: http_status:404
YAML
cloudflared tunnel --config "$root/setup/tunnel.yml" ingress validate
install -m 600 "$root/setup/tunnel.yml" "$config"
systemctl --user enable elves-games-cloudflared.service
systemctl --user restart elves-games-cloudflared.service
if [[ ! -f "$root/setup/route" ]]; then
  cloudflared tunnel route dns "$id" "$domain"
  printf '%s %s\n' "$id" "$domain" > "$root/setup/route"
fi
curl --disable --noproxy '*' -fsS "$origin/revision.txt"
