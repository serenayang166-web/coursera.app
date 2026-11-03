"""Password hashing (scrypt), JWT sessions, simple login throttling."""
import base64
import hashlib
import hmac
import os
import secrets
import time
import threading

import jwt

TOKEN_TTL = 60 * 60 * 10  # 10 hours
_secret = {"value": None}


def init_secret(value):
    _secret["value"] = value


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    n, r, p = 2 ** 14, 8, 1
    dk = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return "scrypt$%d$%d$%d$%s$%s" % (n, r, p, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored) -> bool:
    if not stored:
        return False
    try:
        _, n, r, p, salt, dk = stored.split("$")
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except Exception:
        return False


def make_token(user) -> str:
    now = int(time.time())
    return jwt.encode({"sub": str(user["id"]), "role": user["role"], "ep": int(user.get("session_epoch") or 0), "iat": now, "exp": now + TOKEN_TTL},
                      _secret["value"], algorithm="HS256")


def read_token(token: str):
    try:
        return jwt.decode(token, _secret["value"], algorithms=["HS256"])
    except Exception:
        return None


def new_secret() -> str:
    return secrets.token_urlsafe(48)


def check_password_policy(pw: str):
    if len(pw or "") < 10:
        return "Password must be at least 10 characters."
    if pw.lower() == pw or pw.upper() == pw or not any(ch.isdigit() for ch in pw):
        return "Password must mix upper and lower case letters and include a number."
    return None


class Throttle:
    """Lock a (ip, username) pair for 15 minutes after 6 failed logins."""

    def __init__(self, limit=6, window=900):
        self.limit, self.window, self.fails, self.lock = limit, window, {}, threading.Lock()

    def blocked(self, key):
        with self.lock:
            hits = [t for t in self.fails.get(key, []) if time.time() - t < self.window]
            self.fails[key] = hits
            return len(hits) >= self.limit

    def fail(self, key):
        with self.lock:
            self.fails.setdefault(key, []).append(time.time())

    def clear(self, key):
        with self.lock:
            self.fails.pop(key, None)


throttle = Throttle()


def generate_password():
    """A random password that satisfies the policy (16 chars, mixed case, digits)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(16))
        if not check_password_policy(pw):
            return pw
