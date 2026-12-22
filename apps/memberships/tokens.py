"""Opaque, hashed invitation tokens."""
import hashlib
import secrets


def make_invitation_token():
    return secrets.token_urlsafe(32)


def hash_invitation_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
