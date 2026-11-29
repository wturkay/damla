"""AES-256-GCM helpers shared by the GitHub worker and the local app.

File format: 12-byte nonce + ciphertext + 16-byte tag.
Key: base64 of 32 random bytes (env DAMLA_KEY on the runner, config on the PC).

CLI:
  python crypt.py enc IN OUT
  python crypt.py dec IN OUT
  python crypt.py open TOKEN      -> prints decrypted JSON payload
"""
import base64
import json
import os
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _key(key_b64=None):
    return base64.b64decode(key_b64 or os.environ["DAMLA_KEY"])


def seal(data: bytes, key_b64=None) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_key(key_b64)).encrypt(nonce, data, None)


def unseal(blob: bytes, key_b64=None) -> bytes:
    return AESGCM(_key(key_b64)).decrypt(blob[:12], blob[12:], None)


def seal_json(obj, key_b64=None) -> str:
    return base64.urlsafe_b64encode(seal(json.dumps(obj).encode(), key_b64)).decode()


def unseal_json(token: str, key_b64=None):
    return json.loads(unseal(base64.urlsafe_b64decode(token), key_b64))


def seal_file(src, dst, key_b64=None):
    with open(src, "rb") as f:
        data = f.read()
    with open(dst, "wb") as f:
        f.write(seal(data, key_b64))


def unseal_file(src, dst, key_b64=None):
    with open(src, "rb") as f:
        data = f.read()
    with open(dst, "wb") as f:
        f.write(unseal(data, key_b64))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "enc":
        seal_file(sys.argv[2], sys.argv[3])
    elif cmd == "dec":
        unseal_file(sys.argv[2], sys.argv[3])
    elif cmd == "open":
        print(json.dumps(unseal_json(sys.argv[2])))
    else:
        sys.exit("usage: crypt.py enc|dec|open ...")
