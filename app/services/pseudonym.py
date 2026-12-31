import hmac


def pseudonym(secret: bytes, platform: str, account: str) -> str | None:
    if not account:
        return None
    if not secret:
        raise ValueError("missing secret")
    return hmac.digest(secret, (platform + "\0" + account).encode(), "sha256").hex()
