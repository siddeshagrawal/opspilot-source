"""Server-only session receipts. Browser logins never use backend bearer credentials."""
import hashlib
import hmac
import time


def authenticate_login(settings,role,password):
    secret=getattr(settings,role+'_login_password',None) if role in {'operator','reviewer'} else None
    return bool(secret and hmac.compare_digest(secret.get_secret_value().encode(),password.encode()))


def session_receipt(settings,role):
    expires=int(time.time())+8*3600
    payload=f'{role}:{expires}'
    signature=hmac.new(settings.app_auth_token.get_secret_value().encode(),payload.encode(),hashlib.sha256).hexdigest()
    return {'role':role,'expires':expires,'signature':signature}


def session_role(settings,receipt):
    if not isinstance(receipt,dict) or receipt.get('role') not in {'operator','reviewer'}:return None
    if not isinstance(receipt.get('expires'),int) or receipt['expires']<time.time():return None
    payload=f"{receipt['role']}:{receipt['expires']}"
    expected=hmac.new(settings.app_auth_token.get_secret_value().encode(),payload.encode(),hashlib.sha256).hexdigest()
    return receipt['role'] if hmac.compare_digest(expected,str(receipt.get('signature',''))) else None
