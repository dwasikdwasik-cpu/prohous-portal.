#!/bin/bash
set -euo pipefail
umask 027
cd "$(dirname "$0")/.."
test "$(id -u)" = 0
test "$(systemctl is-enabled asterisk || true)" = masked
! systemctl is-active --quiet asterisk || exit 1
test ! -e /run/asterisk/asterisk.ctl
test ! -e /opt/ph-lab
id asterisk
d=$(mktemp -d /root/pbx-backup.XXXXXXXX)
cp -a /etc/asterisk "$d/"
echo "Backup $d"
for p in espeak-ng sox; do
 if ! command -v "$p" >/dev/null; then
  NEEDRESTART_MODE=l DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends --no-upgrade "$p"
 fi
done
b=/opt/ph-lab
install -d -m750 -g asterisk "$b" "$b/custom"
cp -a /etc/asterisk "$b/conf"
install -m640 -g asterisk pbx/extensions.conf "$b/conf/"
src=$PWD
(cd "$b/custom"; python3 "$src/pbx/prompts.py"; chgrp asterisk *.wav; soxi -D *.wav)
cd "$b/conf"
for f in extensions.ael extensions.lua extensions_custom.conf; do rm -f "$f"; done
printf '[general]\nenabled=no\n' | tee manager.conf http.conf ari.conf >/dev/null
printf '[general]\n' >sip.conf
: >pjsip.conf
printf '[general]\nformat=wav\nmaxmsg=50\nmaxsecs=120\nminsecs=2\nmailcmd=/bin/false\n[ph]\n100 => %s,ProHouse\n' "$(od -An -N4 -tu4 /dev/urandom | tr -d ' ')" >voicemail.conf
printf '[modules]\nautoload=yes\nnoload => pbx_ael.so\nnoload => pbx_lua.so\nnoload => chan_iax2.so\nnoload => chan_sip.so\nnoload => chan_mgcp.so\nnoload => chan_skinny.so\nnoload => res_snmp.so\n' >modules.conf
chgrp asterisk manager.conf http.conf ari.conf sip.conf pjsip.conf voicemail.conf modules.conf
sed -i 's|custom/|/opt/ph-lab/custom/|g' extensions.conf
cd "$src"
install -m640 -g asterisk app.py seed.json "$b/"
cd "$b"
runuser -u asterisk -- env JULIA_DB=:memory: REALTIME_MODEL=test python3 -c 'import app; assert "mikrocement" in app.config()["instructions"];print("Julia OK")'
systemd-run --unit=ph-lab --property=PrivateNetwork=yes --property=PrivateTmp=yes --property=NoNewPrivileges=yes --property=User=asterisk --property=Group=asterisk --property=RuntimeDirectory=asterisk --property=MemoryMax=384M --property=BindReadOnlyPaths="$b/conf:/etc/asterisk" /usr/sbin/asterisk -f -g
sleep 5
systemctl is-active ph-lab
asterisk -rx 'dialplan show ph-wejscie' | tail -2
asterisk -rx 'voicemail show users for ph'
