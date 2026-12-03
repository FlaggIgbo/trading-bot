import base64
import os
import time
from typing import Dict, Optional
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding


def load_private_key(key_path: Optional[str] = None, key_content: Optional[str] = None):
    """Load an RSA or Ed25519 private key from a file or string."""
    if key_path and os.path.exists(key_path):
        with open(key_path, "rb") as f:
            return serialization.load_pem_private_key(f.read(), password=None)
    if key_content:
        pem_bytes = key_content.replace("\\n", "\n").encode("utf-8")
        return serialization.load_pem_private_key(pem_bytes, password=None)
    return None


def sign_ws_message(private_key, timestamp_ms: str, path: str = "/trade-api/ws/v2") -> str:
    """Sign Kalshi WebSocket handshake string: timestamp + GET + path."""
    message = f"{timestamp_ms}GET{path}".encode("utf-8")

    if isinstance(private_key, ed25519.Ed25519PrivateKey):
        sig = private_key.sign(message)
        return base64.b64encode(sig).decode("utf-8")

    sig = private_key.sign(
        message,
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
        hashes.SHA256(),
    )
    return base64.b64encode(sig).decode("utf-8")


def build_kalshi_ws_headers(
    api_key_id: str,
    private_key_path: str,
    ws_url: str,
    private_key_content: Optional[str] = None,
) -> Dict[str, str]:
    """Return auth headers for Kalshi WebSocket connection."""
    private_key = load_private_key(private_key_path, private_key_content)
    if not api_key_id or private_key is None:
        return {}

    timestamp_ms = str(int(time.time() * 1000))
    path = urlparse(ws_url).path or "/trade-api/ws/v2"
    signature = sign_ws_message(private_key, timestamp_ms, path)

    return {
        "KALSHI-ACCESS-KEY": api_key_id,
        "KALSHI-ACCESS-TIMESTAMP": timestamp_ms,
        "KALSHI-ACCESS-SIGNATURE": signature,
    }
