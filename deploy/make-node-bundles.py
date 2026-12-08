"""Prepare private onboarding archives; never place these under web/static."""
import copy,io,json,os,pwd,subprocess,tarfile,secrets
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit

root=Path(__file__).resolve().parent.parent
config=json.loads(subprocess.check_output(['docker','compose','config','--format','json'],cwd=root))
env=config['services']['web']['environment']
master=subprocess.check_output(['tailscale','ip','-4'],text=True).strip().splitlines()[0]
parts=urlsplit(env['DATABASE_URL'])
database=urlunsplit((parts.scheme,f'{parts.username}:{parts.password}@{master}:55432',parts.path,'',''))
account=pwd.getpwnam('fat')
destination=Path(account.pw_dir)/'trend-onboarding'
destination.mkdir(mode=0o700,exist_ok=True)
os.chmod(destination,0o700);os.chown(destination,account.pw_uid,account.pw_gid)
credentials_file=destination/'node-credentials.json'
credentials=json.loads(credentials_file.read_text()) if credentials_file.exists() else {}
base=dict(image='trend-lab:local',restart='unless-stopped',env_file='node.env',
    read_only=True,tmpfs=['/tmp:size=32m'],cap_drop=['ALL'],
    security_opt=['no-new-privileges:true'],mem_limit='384m',
    logging=dict(driver='json-file',options={'max-size':'10m','max-file':'3'}))
roles={2:[('crawler','crawler','all'),('monitor','monitor',None)],
       3:[('crawler','crawler','all'),('media','media',None)],
       4:[('crawler','crawler','all'),('web','web',None),('notifier','notifier',None)]}
start='''#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
if tailscale ip -4 2>/dev/null | grep -qx '100.95.10.103'; then
  printf 'Dang o server chinh. Hay exit SSH va chay tren VM cua thanh vien.\\n' >&2
  exit 1
fi
docker compose up -d --no-build --remove-orphans
printf '\\nNODE DANG CHAY. Ctrl+C chi thoat xem log, khong tat dich vu.\\n'
printf 'Xem ket noi va bo dem: http://100.95.10.103:8080/logs\\n'
docker compose ps
trap 'printf "\\nDa thoat log. Worker van chay nen.\\n"; exit 0' INT TERM
docker compose logs --follow --tail 8 --timestamps
'''
install='''#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
if tailscale ip -4 2>/dev/null | grep -qx '100.95.10.103'; then
  printf 'Khong cai goi node phu tren server chinh. Hay exit SSH truoc.\\n' >&2
  exit 1
fi
chmod 600 node.env
chmod 755 start.sh
docker compose version
docker compose config -q
sudo ln -sfn "$PWD/start.sh" /usr/local/bin/trend-start
touch "$HOME/.bash_aliases"
if ! grep -qxF "alias start='trend-start'" "$HOME/.bash_aliases"; then
  printf "\\nalias start='trend-start'\\n" >> "$HOME/.bash_aliases"
fi
docker compose up -d --no-build --remove-orphans
printf '\\nDa cai xong. Chay: source ~/.bash_aliases ; start\\n'
'''
for node,services in roles.items():
    username=f'trend_node{node}'
    password=credentials.setdefault(str(node),secrets.token_urlsafe(32))
    # Separate service logins, never the server's SSH user or PostgreSQL owner.
    sql=f"""DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='{username}') THEN
        CREATE ROLE {username} LOGIN PASSWORD '{password}'; END IF; END $$;
        GRANT CONNECT ON DATABASE trend TO {username};
        GRANT USAGE ON SCHEMA public TO {username};
        GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO {username};
        GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO {username};"""
    subprocess.run(['docker','compose','exec','-T','db','psql','-v','ON_ERROR_STOP=1','-U','trend','-d','trend'],
        input=sql,text=True,stdout=subprocess.DEVNULL,check=True,cwd=root)
    values={key:env[key] for key in ['YOUTUBE_API_KEY','COUNTRY','POLL_SECONDS','FAST_POLL_SECONDS','FAST_VIDEO_LIMIT',
        'BACKGROUND_VIDEO_LIMIT','RETENTION_DAYS','MIN_TREND_SCORE','OLLAMA_MODEL','NTFY_TOPIC'] if key in env}
    values.update(DATABASE_URL=f'postgresql://{username}:{password}@{master}:55432/trend',NODE_ID=str(node))
    if node==4:
        values.update({key:env[key] for key in ['NTFY_URL','NTFY_TOKEN','PUBLIC_URL'] if key in env})
    compose=dict(name=f'trend-node{node}',services={})
    for name,role,mode in services:
        service=copy.deepcopy(base)
        service['environment']=dict(ROLE=role,WORKER_ID=f'node{node}-{name}',NODE_ID=str(node))
        if mode:service['environment']['CRAWLER_MODE']=mode
        service['command']=['python','-m','app.monitor' if role=='monitor' else 'app.runner']
        if role=='web':
            service['command']=['python','-m','uvicorn','app.web:app','--host','0.0.0.0','--port','8080','--no-access-log']
            service['ports']=['8080:8080']
        compose['services'][name]=service
    assert all('\n' not in str(value) for value in values.values())
    contents={'compose.yaml':json.dumps(compose,indent=2),
        'node.env':'\n'.join(f'{key}={value}' for key,value in values.items())+'\n',
        'start.sh':start,'install.sh':install}
    archive=destination/f'trend-node{node}.tar.gz'
    with tarfile.open(archive,'w:gz') as tar:
        for name,text in contents.items():
            data=text.encode();info=tarfile.TarInfo(name);info.size=len(data)
            info.mode=0o600 if name=='node.env' else 0o755 if name.endswith('.sh') else 0o644
            tar.addfile(info,io.BytesIO(data))
    os.chmod(archive,0o600);os.chown(archive,account.pw_uid,account.pw_gid)
    print(f'Prepared node {node}: {archive} (private)')
credentials_file.write_text(json.dumps(credentials))
os.chmod(credentials_file,0o600)
os.chown(credentials_file,account.pw_uid,account.pw_gid)
