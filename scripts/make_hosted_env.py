"""Generate distinct local deployment credentials without printing them. Never overwrites."""
from pathlib import Path
import secrets


def main():
    target=Path('deploy/hosted.env.local')
    if target.exists():raise SystemExit('Deployment file already exists; not overwritten')
    text=Path('deploy/hosted.env.example').read_text()
    for key in ('APP_AUTH_TOKEN','REVIEWER_AUTH_TOKEN','OPERATOR_LOGIN_PASSWORD','REVIEWER_LOGIN_PASSWORD'):
        text=text.replace(key+'=\n',key+'='+secrets.token_urlsafe(32)+'\n')
    target.write_text(text,encoding='utf-8')
    try:target.chmod(0o600)
    except OSError:pass
    print('Created ignored deploy/hosted.env.local. Inspect privately; share only the scoped login password, never backend tokens.')


if __name__=='__main__':main()
