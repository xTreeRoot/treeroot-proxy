#!/usr/bin/env python3
"""NAS web + private SMB transport. Reuses the project's verified SSH and DNS profile."""
import argparse
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import zipfile

from manage import ROOT, load_configuration, ssh, scp

PRIVATE = ROOT / 'private/nas-public-20261205'
DOMAIN = 'nas.treeroot.top'
NAS_DIR = '/Users/Shared/OpenList/.nas-tunnel'


def remote(config, code, payload=None):
    result = subprocess.run(ssh(config, 'python3 -c ' + shlex.quote(code)), input=json.dumps(payload) if payload is not None else None,
                            text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def nas_command(args, command, *, content=None):
    options = ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10']
    if args.nas_control:
        options += ['-S', args.nas_control]
    return subprocess.run(['ssh', *options, args.nas_user + '@' + args.nas_host, command],
                          input=content, text=True, capture_output=True, check=True).stdout.strip()


ROOT_PREPARE = r"""
import json,os,pwd,grp,secrets,shutil,socket,stat,subprocess,sys
from pathlib import Path
data=json.load(sys.stdin)
backup=Path('/root/treeroot-ops/nas/baseline-20261205');backup.mkdir(parents=True,mode=0o700,exist_ok=True)
for name,path in [('config.json','/etc/treeroot/config.json'),('Caddyfile','/etc/caddy/Caddyfile')]:
 if not (backup/name).exists():shutil.copy2(path,backup/name);(backup/name).chmod(0o600)
for name in ['treeroot-nas-relay','treeroot-nas-mount']:
 try:account=pwd.getpwnam(name)
 except KeyError:
  subprocess.run(['useradd','--system','--create-home','--home-dir','/var/lib/'+name,'--shell','/usr/sbin/nologin',name],check=True);account=pwd.getpwnam(name)
 if account.pw_dir!='/var/lib/'+name:raise RuntimeError('Unexpected existing tunnel account')
 home=Path(account.pw_dir);home.mkdir(mode=0o750,exist_ok=True);os.chown(home,account.pw_uid,account.pw_gid)
 directory=home/'.ssh';directory.mkdir(mode=0o700,exist_ok=True);directory.chmod(0o700);os.chown(directory,account.pw_uid,account.pw_gid)
 file=directory/'authorized_keys'
 key=data['relay_public'] if name.endswith('relay') else data['mount_public']
 if not key.startswith('ssh-ed25519 ') or '\n' in key:raise RuntimeError('Invalid public key')
 restrictions='restrict,port-forwarding,'+('permitlisten="127.0.0.1:19944",permitlisten="127.0.0.1:19945"' if name.endswith('relay') else 'permitopen="127.0.0.1:19946"')
 old=file.read_text() if file.exists() else ''
 lines=[line for line in old.splitlines() if not line.endswith('treeroot-nas-managed')]
 file.write_text('\n'.join(lines+[restrictions+' '+ ' '.join(key.split()[:2])+' treeroot-nas-managed'])+'\n');file.chmod(0o600);os.chown(file,account.pw_uid,account.pw_gid)
dropin=Path('/etc/ssh/sshd_config.d/45-treeroot-nas.conf')
if dropin.exists() and not (backup/'sshd-nas.conf').exists():shutil.copy2(dropin,backup/'sshd-nas.conf')
dropin.write_text('''Match User treeroot-nas-relay
    AuthenticationMethods publickey
    PasswordAuthentication no
    AllowTcpForwarding remote
    PermitListen 127.0.0.1:19944 127.0.0.1:19945
    GatewayPorts no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTTY no
    MaxSessions 0
Match User treeroot-nas-mount
    AuthenticationMethods publickey
    PasswordAuthentication no
    AllowTcpForwarding local
    PermitOpen 127.0.0.1:19946
    GatewayPorts no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTTY no
    MaxSessions 0
Match all
''');dropin.chmod(0o600)
check=subprocess.run(['/usr/sbin/sshd','-t'],capture_output=True,text=True)
if check.returncode:
 if (backup/'sshd-nas.conf').exists():shutil.copy2(backup/'sshd-nas.conf',dropin)
 else:dropin.unlink()
 raise RuntimeError('SSH validation failed: '+check.stderr)
subprocess.run(['systemctl','reload','ssh'],check=True)
p=Path('/etc/treeroot/config.json');old=p.stat();cfg=json.loads(p.read_text())
cfg.update(nas_domain='nas.treeroot.top',nas_upstream='127.0.0.1:19944',nas_smb_listen='127.0.0.1:19946',nas_smb_upstream='127.0.0.1:19945',nas_mount_archive='/var/lib/treeroot/nas/TreeRoot-NAS-Mac.zip')
cfg.setdefault('nas_gate_key',secrets.token_urlsafe(48));cfg.setdefault('nas_enabled',True);cfg.setdefault('nas_smb_enabled',True)
candidate=p.with_suffix('.nas-next');candidate.write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\n');candidate.chmod(stat.S_IMODE(old.st_mode));os.chown(candidate,old.st_uid,old.st_gid);os.replace(candidate,p)
folder=Path('/var/lib/treeroot/nas');folder.mkdir(mode=0o750,exist_ok=True);os.chown(folder,0,grp.getgrnam('treeroot').gr_gid);folder.chmod(0o750)
key=Path('/etc/ssh/ssh_host_ed25519_key.pub').read_text().split()
print(json.dumps({'prepared':True,'backup':str(backup),'known_hosts':data['host']+',nas.treeroot.top '+key[0]+' '+key[1]+'\n'}))
"""


def client_bundle(host, known_hosts):
    key = PRIVATE / 'mount-client-ed25519'
    if not key.exists():
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'treeroot-nas-mount', '-f', str(key)], check=True)
    script = r'''#!/bin/bash
set -eu
cd "$(dirname "$0")"
BASE="$HOME/.treeroot-nas"
mkdir -p "$BASE" "$HOME/Library/LaunchAgents"
chmod 700 "$BASE"
cp id_ed25519 "$BASE/id_ed25519"
cp known_hosts "$BASE/known_hosts"
chmod 600 "$BASE/id_ed25519" "$BASE/known_hosts"
PLIST="$HOME/Library/LaunchAgents/local.treeroot.nas.mount.plist"
/usr/bin/plutil -create xml1 "$PLIST" 2>/dev/null || true
cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>local.treeroot.nas.mount</string><key>ProgramArguments</key><array><string>/usr/bin/ssh</string><string>-NT</string><string>-o</string><string>BatchMode=yes</string><string>-o</string><string>ExitOnForwardFailure=yes</string><string>-o</string><string>ServerAliveInterval=20</string><string>-o</string><string>ServerAliveCountMax=3</string><string>-o</string><string>StrictHostKeyChecking=yes</string><string>-o</string><string>UserKnownHostsFile=$BASE/known_hosts</string><string>-i</string><string>$BASE/id_ed25519</string><string>-L</string><string>127.0.0.1:1445:127.0.0.1:19946</string><string>treeroot-nas-mount@nas.treeroot.top</string></array><key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>15</integer><key>StandardOutPath</key><string>$BASE/tunnel.log</string><key>StandardErrorPath</key><string>$BASE/tunnel.log</string></dict></plist>
PLIST
chmod 600 "$PLIST"
/usr/bin/plutil -lint "$PLIST"
/bin/launchctl bootout "gui/$(id -u)/local.treeroot.nas.mount" 2>/dev/null || true
/bin/launchctl bootstrap "gui/$(id -u)" "$PLIST"
for i in {1..15}; do
  if /usr/bin/nc -z 127.0.0.1 1445; then /usr/bin/open 'smb://127.0.0.1:1445/NAS'; exit 0; fi
  sleep 1
done
echo '连接失败，日志：~/.treeroot-nas/tunnel.log'
read -r -p '按回车退出'
exit 1
'''
    disconnect = '#!/bin/bash\n/bin/launchctl bootout "gui/$(id -u)/local.treeroot.nas.mount" 2>/dev/null || true\n'
    manual = '# Mac 远程挂载\n\n1. 解压，双击“连接 NAS.command”。\n2. 访达选择“注册用户”，输入 NAS 的 macOS 账号（xugenyin）和系统密码，不是 OpenList 网页密码。\n3. 挂载地址：`smb://127.0.0.1:1445/NAS`。\n\n连接器登录桌面后自动启动、掉线重连。NAS 与服务器都在线时才能访问。\n连接包含专用挂载密钥，不要转发；它不能登录服务器 Shell，也不能访问其他转发端口。\n“断开连接.command”停止加密通道，保留密钥。网页地址：`https://nas.treeroot.top`。\n'
    output = PRIVATE / 'TreeRoot-NAS-Mac.zip'
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content, mode in [('连接 NAS.command', script.encode(), 0o755), ('断开连接.command', disconnect.encode(), 0o755), ('id_ed25519', key.read_bytes(), 0o600), ('known_hosts', known_hosts.encode(), 0o600), ('使用说明.md', manual.encode(), 0o600)]:
            entry = zipfile.ZipInfo(name); entry.external_attr = (0o100000 | mode) << 16; archive.writestr(entry, content)
    output.chmod(0o600)
    return key, output


def prepare(args, config):
    PRIVATE.mkdir(parents=True, mode=0o700, exist_ok=True); PRIVATE.chmod(0o700)
    nas_command(args, f'mkdir -p {NAS_DIR}; chmod 700 {NAS_DIR}; test -f {NAS_DIR}/id_ed25519 || ssh-keygen -q -t ed25519 -N "" -C treeroot-nas-relay -f {NAS_DIR}/id_ed25519; cat {NAS_DIR}/id_ed25519.pub')
    relay_public = nas_command(args, f'cat {NAS_DIR}/id_ed25519.pub')
    key, _ = client_bundle(config['host'], '')
    result = remote(config, ROOT_PREPARE, {'host': config['host'], 'relay_public': relay_public, 'mount_public': key.with_suffix('.pub').read_text().strip()})
    _, archive = client_bundle(config['host'], result['known_hosts'])
    subprocess.run(scp(config, str(archive), config['ssh_user'] + '@' + config['host'] + ':/var/lib/treeroot/nas/TreeRoot-NAS-Mac.zip'), check=True)
    subprocess.run(ssh(config, 'chown root:treeroot /var/lib/treeroot/nas/TreeRoot-NAS-Mac.zip; chmod 640 /var/lib/treeroot/nas/TreeRoot-NAS-Mac.zip'), check=True)
    nas_command(args, f'cat > {NAS_DIR}/known_hosts; chmod 600 {NAS_DIR}/known_hosts', content=result['known_hosts'])
    script = '''#!/bin/sh
set -eu
DIR=/Users/Shared/OpenList/.nas-tunnel
LOCK="$DIR/run.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  OLD=$(cat "$LOCK/pid" 2>/dev/null || true)
  if [ -n "$OLD" ] && kill -0 "$OLD" 2>/dev/null; then exit 0; fi
  rm -f "$LOCK/pid"; rmdir "$LOCK" 2>/dev/null || true
  mkdir "$LOCK" 2>/dev/null || exit 0
fi
echo $$ > "$LOCK/pid"
exec /usr/bin/ssh -NT -o BatchMode=yes -o IdentitiesOnly=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=12 -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$DIR/known_hosts" -i "$DIR/id_ed25519" -R 127.0.0.1:19944:192.168.1.12:5244 -R 127.0.0.1:19945:192.168.1.12:445 treeroot-nas-relay@__VPS_HOST__
'''.replace('__VPS_HOST__', config['host'])
    nas_command(args, f'cat > {NAS_DIR}/connect.sh; chmod 700 {NAS_DIR}/connect.sh', content=script)
    old = nas_command(args, 'crontab -l 2>/dev/null || true')
    backup = PRIVATE / 'nas-crontab.before';
    if not backup.exists(): backup.write_text(old + '\n'); backup.chmod(0o600)
    lines = [line for line in old.splitlines() if '# treeroot-nas-tunnel' not in line]
    lines.append(f'* * * * * {NAS_DIR}/connect.sh >{NAS_DIR}/cron.log 2>&1 # treeroot-nas-tunnel')
    nas_command(args, 'crontab -', content='\n'.join(lines) + '\n')
    started = nas_command(args, f'nohup {NAS_DIR}/connect.sh >{NAS_DIR}/tunnel.log 2>&1 </dev/null & echo $!')
    result.pop('known_hosts');result.update(nas_started_pid=started, client_bundle=str(archive))
    (PRIVATE / 'prepare.json').write_text(json.dumps(result, indent=2) + '\n'); print(json.dumps(result, ensure_ascii=False))


PUBLISH = r'''
import grp,json,os,re,shutil,subprocess
from pathlib import Path
cfg=json.loads(Path('/etc/treeroot/config.json').read_text());p=Path('/etc/caddy/Caddyfile');old=p.read_text()
start='# BEGIN TreeRoot NAS';end='# END TreeRoot NAS'
block=start+'\nnas.treeroot.top {\n    forward_auth 127.0.0.1:19991 {\n        uri /api/nas/gate\n        header_up Host nas.treeroot.top\n        header_up X-TreeRoot-NAS-Gate '+cfg['nas_gate_key']+'\n    }\n    reverse_proxy 127.0.0.1:19944\n    header Strict-Transport-Security "max-age=31536000"\n}\n'+end+'\n'
if start in old:new=re.sub(re.escape(start)+r'.*?'+re.escape(end)+r'\n?',lambda _:block,old,flags=re.S)
elif re.search(r'^\s*nas\.treeroot\.top\s*\{',old,re.M):raise RuntimeError('Unmanaged NAS Caddy site exists')
else:new=old.rstrip()+'\n\n'+block
candidate=p.with_name('Caddyfile.nas-next');candidate.write_text(new);candidate.chmod(0o640);os.chown(candidate,0,grp.getgrnam('caddy').gr_gid)
check=subprocess.run(['/usr/local/bin/caddy','validate','--config',str(candidate),'--adapter','caddyfile'],capture_output=True,text=True)
if check.returncode:raise RuntimeError('Caddy validation failed: '+check.stderr)
backup=Path('/root/treeroot-ops/nas/Caddyfile.pre-publish');shutil.copy2(p,backup);backup.chmod(0o600);os.replace(candidate,p)
try:subprocess.run(['systemctl','reload','caddy'],check=True)
except Exception:shutil.copy2(backup,p);subprocess.run(['systemctl','reload','caddy'],check=True);raise
print(json.dumps({'caddy_validated':True,'caddy_reloaded':True,'domain':'nas.treeroot.top'}))
'''


def dns(config):
    common = ['aliyun', 'alidns']
    response = json.loads(subprocess.check_output(common + ['DescribeDomainRecords', '--profile', config['aliyun_profile'], '--DomainName', 'treeroot.top', '--RRKeyWord', 'nas', '--PageSize', '100'], text=True))
    records = [r for r in response.get('DomainRecords', {}).get('Record', []) if r['RR'] == 'nas']
    a = [r for r in records if r['Type'] == 'A']
    if any(r['Type'] in ('CNAME', 'AAAA') for r in records) or len(a) > 1: raise RuntimeError('Conflicting NAS DNS records require review')
    before = PRIVATE / 'dns.before.json'
    if not before.exists(): before.write_text(json.dumps(records, ensure_ascii=False, indent=2) + '\n')
    command = common + (['UpdateDomainRecord', '--RecordId', a[0]['RecordId']] if a else ['AddDomainRecord', '--DomainName', 'treeroot.top'])
    result = json.loads(subprocess.check_output(command + ['--profile', config['aliyun_profile'], '--RR', 'nas', '--Type', 'A', '--Value', config['host'], '--TTL', str(config['dns_ttl'])], text=True))
    record = {'domain': DOMAIN, 'value': config['host'], 'record_id': result['RecordId'], 'ttl': config['dns_ttl']}
    (ROOT / 'deploy/nas.json').write_text(json.dumps(record, indent=2) + '\n'); print(json.dumps(record))


def main():
    parser = argparse.ArgumentParser();parser.add_argument('action', choices=['prepare', 'dns', 'publish']);parser.add_argument('--nas-host', default='192.168.1.12');parser.add_argument('--nas-user', default='xugenyin');parser.add_argument('--nas-control')
    args = parser.parse_args();config = load_configuration()
    if args.action == 'prepare': prepare(args, config)
    elif args.action == 'dns': dns(config)
    else: print(json.dumps(remote(config, PUBLISH)))


if __name__ == '__main__': main()
