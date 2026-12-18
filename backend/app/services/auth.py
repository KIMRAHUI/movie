"""비밀번호 해시(scrypt)와 로그인 토큰(JWT).

- 비밀번호는 무작위 salt와 함께 scrypt로 해시해서 저장한다 (원문은 어디에도 남기지 않는다).
- 로그인하면 사용자 id와 만료 시각을 담은 JWT를 발급하고, 요청마다 서명과 만료를 검사한다.
"""

import base64
import hashlib
import hmac
import os
from datetime import UTC, datetime, timedelta

import jwt

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
KEY_LENGTH = 32
ALGORITHM = "HS256"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=KEY_LENGTH)


def hash_password(password: str) -> str:
    """'scrypt$N$r$p$salt$해시' 형태의 문자열로 돌려준다."""
    salt = os.urandom(16)
    digest = _derive(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return "$".join(
        ["scrypt", str(SCRYPT_N), str(SCRYPT_R), str(SCRYPT_P), _b64(salt), _b64(digest)]
    )


def verify_password(password: str, stored: str) -> bool:
    """저장된 해시와 맞는지 확인한다. 시간차 공격을 피하려고 compare_digest로 비교한다."""
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


# 없는 닉네임으로 로그인할 때도 같은 시간을 쓰려고 미리 만들어 두는 가짜 해시
DUMMY_HASH = hash_password("not-a-real-password")


def create_access_token(user_id: int, secret_key: str, expires_in: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + expires_in}
    return jwt.encode(payload, secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str, secret_key: str) -> int | None:
    """유효한 토큰이면 사용자 id, 서명이 틀렸거나 만료되었으면 None."""
    try:
        payload = jwt.decode(token, secret_key, algorithms=[ALGORITHM])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
