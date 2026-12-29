"""KeyForge license management for Pro features.

License keys are self-contained, Ed25519-signed tokens of the form
``KF1.<base64url-payload>.<base64url-signature>`` and are verified **entirely
offline** against an embedded public key — the app never contacts the server to
check a licence. The server (https://sales.novareaction.com) is only needed to
*sell* keys. See E:/DEVELOPMENT/LicensingAPI (KeyForge) for the signing side.

Because a valid token cannot be produced without the server's private key, the
stored licence file needs no extra anti-tamper: editing the token just breaks the
signature. There is therefore no local "developer unlock" to keep out of git — to
run Pro locally, activate a real perpetual key minted from the server.
"""

import base64
import json
import os
import sys
import threading
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import nova_updater


# ---------------------------------------------------------------------------
# Public config (safe to embed/commit). Loaded from keyforge.config.json when
# present, falling back to these constants so a frozen build still works even if
# the JSON was not bundled.
# ---------------------------------------------------------------------------
_DEFAULT_CONFIG = {
    "product": "spectral",
    "publicKey": "PTB0KdyKVxfgcBj+nsyiXBJ8X9F47M49vn0VHS2Nd9U=",
    "serverUrl": "https://sales.novareaction.com",
    "tiers": {
        "free": [],
        "pro": ["advanced-views", "dsp", "peak-hold", "spectrogram", "multi-analyzer"],
    },
    "tierOrder": ["free", "pro"],
}

_TOKEN_PREFIX = "KF1"


def _app_dir() -> Path:
    """Directory to resolve bundled/adjacent resources from (source or frozen)."""
    if getattr(sys, "frozen", False):
        return Path(os.path.dirname(sys.executable))
    return Path(os.path.dirname(os.path.abspath(__file__)))


def _load_config() -> dict:
    """Load keyforge.config.json from any plausible location; else use defaults."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "keyforge.config.json")
    candidates.append(_app_dir() / "keyforge.config.json")
    candidates.append(Path(os.path.dirname(os.path.abspath(__file__))) / "keyforge.config.json")
    for path in candidates:
        try:
            if path.exists():
                with open(path, "r", encoding="utf-8") as fp:
                    cfg = json.load(fp)
                # Merge over defaults so a partial file can't break verification.
                merged = dict(_DEFAULT_CONFIG)
                merged.update({k: v for k, v in cfg.items() if v is not None})
                return merged
        except Exception:
            continue
    return dict(_DEFAULT_CONFIG)


_CONFIG = _load_config()
_PRODUCT = _CONFIG["product"]
_TIER_ORDER = _CONFIG.get("tierOrder", ["free", "pro"])
_TIER_FEATURES = _CONFIG.get("tiers", {})
_SERVER_URL = str(_CONFIG.get("serverUrl", "")).rstrip("/")

# Hosted checkout page for buying a Spectral Pro licence.
PURCHASE_URL = f"{_SERVER_URL}/checkout/{_PRODUCT}" if _SERVER_URL else ""


def _license_path() -> Path:
    return _app_dir() / "license.json"


def _b64url_decode(text: str) -> bytes:
    padded = text + "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(padded)


def _public_key() -> Ed25519PublicKey:
    raw = base64.b64decode(_CONFIG["publicKey"])
    return Ed25519PublicKey.from_public_bytes(raw)


@dataclass
class VerifyResult:
    valid: bool = False
    reason: str = ""
    payload: dict = field(default_factory=dict)


def verify_token(token: str, now: datetime | None = None) -> VerifyResult:
    """Verify a KF1 licence token fully offline against the embedded public key.

    Checks, in order: token shape, Ed25519 signature (over the exact encoded
    payload bytes that travel in the token), product match, and expiry.
    """
    now = now or datetime.now(timezone.utc)
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != _TOKEN_PREFIX:
        return VerifyResult(False, "malformed")
    _, encoded_payload, encoded_sig = parts

    try:
        signature = _b64url_decode(encoded_sig)
        _public_key().verify(signature, encoded_payload.encode("ascii"))
    except InvalidSignature:
        return VerifyResult(False, "bad-signature")
    except Exception:
        return VerifyResult(False, "bad-signature")

    try:
        payload = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
    except Exception:
        return VerifyResult(False, "malformed")

    if payload.get("product") != _PRODUCT:
        return VerifyResult(False, "wrong-product", payload)

    expires = payload.get("expires")
    if expires:
        try:
            exp_dt = datetime.fromisoformat(str(expires).replace("Z", "+00:00"))
            if exp_dt.tzinfo is None:
                exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt <= now:
                return VerifyResult(False, "expired", payload)
        except Exception:
            pass  # unparseable expiry — treat as non-expiring rather than lock out

    return VerifyResult(True, "", payload)


def _resolve_features(payload: dict) -> set[str]:
    feats = set(payload.get("features") or [])
    tier = payload.get("tier")
    if tier and tier in _TIER_FEATURES:
        feats.update(_TIER_FEATURES[tier])
    return feats


def _tier_at_least(payload: dict, minimum: str) -> bool:
    tier = payload.get("tier")
    if not tier:
        return False
    try:
        return _TIER_ORDER.index(tier) >= _TIER_ORDER.index(minimum)
    except ValueError:
        return False


@dataclass
class _LicenseData:
    token: str = ""
    # A key removed here (or revoked). Nova Updater keeps writing the account's key to
    # its file, so without this the same key would come straight back.
    ignored: str = ""


class LicenseManager:
    def __init__(self):
        self._data = _LicenseData()
        self._payload: dict = {}
        self._is_pro: bool = False
        self._status_message: str = ""
        self._busy: bool = False
        self._lock = threading.Lock()
        self._load()

    # ---- public state ----------------------------------------------------

    @property
    def is_pro(self) -> bool:
        return self._is_pro

    @property
    def status_message(self) -> str:
        return self._status_message

    @property
    def is_busy(self) -> bool:
        return self._busy

    @property
    def has_key(self) -> bool:
        return bool(self._data.token)

    @property
    def tier(self) -> str:
        return self._payload.get("tier", "") if self._is_pro else ""

    def has(self, feature: str) -> bool:
        """True if the active licence grants `feature` (offline UX gating)."""
        if not self._is_pro:
            return False
        return feature in _resolve_features(self._payload)

    def checkout_url(self) -> str:
        return PURCHASE_URL

    # ---- lifecycle -------------------------------------------------------

    def validate_on_startup(self):
        """Verify the saved key offline, then opportunistically check revocation.

        The offline verify is instant and authoritative; the revocation refresh is
        best-effort and NEVER deactivates a valid licence when offline.
        """
        if not self._data.token:
            self.adopt_nova_key()
            return
        result = verify_token(self._data.token)
        if result.valid and _tier_at_least(result.payload, "pro"):
            self._payload = result.payload
            with self._lock:
                self._is_pro = True
                self._status_message = "Pro licence active"
            # Fire-and-forget revocation check (safe offline).
            threading.Thread(target=self._refresh_revocation, daemon=True).start()
        else:
            # Stored key no longer verifies (tampered, wrong product, expired, or a
            # leftover key from the old licensing system) — clear it.
            self._payload = {}
            self._data = _LicenseData()
            self._delete_file()
            with self._lock:
                self._is_pro = False
            self.adopt_nova_key()

    def adopt_nova_key(self) -> bool:
        """Activate the key Nova Updater wrote for the signed-in person, if any.

        Called at startup and every few seconds while in free mode, so buying Pro
        unlocks a running app. Never replaces a working key.
        """
        if self._is_pro or self._busy:
            return False
        path = nova_updater.license_key_path()
        try:
            key = path.read_text(encoding="utf-8").strip() if path else ""
        except (OSError, ValueError):
            return False
        if not key or key == self._data.ignored:
            return False
        result = verify_token(key)
        if not result.valid or not _tier_at_least(result.payload, "pro"):
            return False
        self._data = _LicenseData(token=key)
        self._payload = result.payload
        self._save()
        with self._lock:
            self._is_pro = True
            self._status_message = "Pro licence active (from Nova Updater)"
        threading.Thread(target=self._refresh_revocation, daemon=True).start()
        return True

    def activate(self, license_key: str):
        """Activate a licence key. Verification is offline and instant."""
        if self._busy:
            return
        key = (license_key or "").strip()
        if not key:
            with self._lock:
                self._status_message = "Please enter a licence key."
            return

        self._busy = True
        self._status_message = "Checking..."
        try:
            result = verify_token(key)
            if not result.valid:
                with self._lock:
                    self._is_pro = False
                    self._status_message = f"Error: {self._reason_text(result.reason)}"
                return
            if not _tier_at_least(result.payload, "pro"):
                with self._lock:
                    self._is_pro = False
                    self._status_message = "This key does not include Pro."
                return
            self._data = _LicenseData(token=key)
            self._payload = result.payload
            self._save()
            with self._lock:
                self._is_pro = True
                self._status_message = "Licence activated!"
        finally:
            self._busy = False

    def deactivate(self):
        """Remove the licence from this machine (offline, instant)."""
        if self._busy or not self._data.token:
            return
        self._forget_key()
        with self._lock:
            self._is_pro = False
            self._status_message = "Licence removed"

    # ---- internals -------------------------------------------------------

    @staticmethod
    def _reason_text(reason: str) -> str:
        return {
            "malformed": "not a valid licence key",
            "bad-signature": "invalid licence key",
            "wrong-product": "this key is for a different product",
            "expired": "this licence has expired",
        }.get(reason, reason or "invalid licence key")

    def _refresh_revocation(self):
        """Best-effort: if the server lists this key's id as revoked, drop it.

        Never punishes the user when offline or the server is unreachable.
        """
        if not _SERVER_URL:
            return
        lic_id = self._payload.get("id")
        if not lic_id:
            return
        try:
            req = urllib.request.Request(
                f"{_SERVER_URL}/revocations", headers={"Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode())
            revoked = set(body.get("revoked") or [])
        except Exception:
            return  # offline / unreachable — leave the licence intact
        if lic_id in revoked:
            self._forget_key()
            with self._lock:
                self._is_pro = False
                self._status_message = "Licence revoked"

    def _forget_key(self):
        """Drop the current key and remember not to take it back from Nova Updater."""
        self._data = _LicenseData(ignored=self._data.token)
        self._payload = {}
        self._save()

    def _save(self):
        try:
            with open(_license_path(), "w", encoding="utf-8") as fp:
                data = {"token": self._data.token}
                if self._data.ignored:
                    data["ignored"] = self._data.ignored
                json.dump(data, fp, indent=2)
        except Exception as e:
            print(f"Failed to save license: {e}")

    def _load(self):
        path = _license_path()
        if not path.exists():
            return
        try:
            with open(path, "r", encoding="utf-8") as fp:
                data = json.load(fp)
            # New format: {"token": "KF1..."}. Old LemonSqueezy caches
            # ({"license_key": ...}) have no token and are simply ignored, so the
            # user re-activates with a KeyForge key.
            self._data.token = data.get("token", "")
            self._data.ignored = data.get("ignored", "")
        except Exception as e:
            print(f"Failed to load license: {e}")

    def _delete_file(self):
        try:
            path = _license_path()
            if path.exists():
                path.unlink()
        except Exception:
            pass
