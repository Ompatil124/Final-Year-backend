"""
Web Push: alerts that reach a phone while the site is closed or the screen is locked.

The signing key is derived from SECRET_KEY, so there is nothing extra to configure.
Changing SECRET_KEY changes it too; browsers then subscribe again at their next visit.
"""
import asyncio
import base64
import json
import logging

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from py_vapid import Vapid02
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.database import async_session_maker, read_session_maker
from app.models.push_subscription import PushSubscription

log = logging.getLogger("civicqueue")

TTL_SECS = 300  # a call older than this is useless, so the push service drops it
_P256_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def _signing_key() -> ec.EllipticCurvePrivateKey:
    seed = HKDF(hashes.SHA256(), 48, salt=None, info=b"civicqueue web push").derive(settings.SECRET_KEY.encode())
    return ec.derive_private_key(int.from_bytes(seed, "big") % (_P256_ORDER - 1) + 1, ec.SECP256R1())


_key = _signing_key()
PUBLIC_KEY = base64.urlsafe_b64encode(
    _key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
).decode().rstrip("=")
_vapid = Vapid02(private_key=_key)
# Push services want a contact address for the sender: the website itself.
_CONTACT = next((o.rstrip("/") for o in settings.CORS_ORIGINS if o.startswith("https://")), "https://example.com")


def _send_one(sub: PushSubscription, payload: str) -> bool:
    """Returns False when the browser has unsubscribed and the record can go."""
    try:
        webpush(
            {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
            payload,
            vapid_private_key=_vapid,
            vapid_claims={"sub": _CONTACT},
            ttl=TTL_SECS,
            headers={"Urgency": "high"},  # wakes a sleeping phone
            timeout=10,
        )
    except WebPushException as e:
        code = e.response.status_code if e.response is not None else None
        if code in (404, 410):
            return False
        log.warning("Push alert refused (status %s)", code)
    except Exception as e:
        log.warning("Push alert failed: %s", type(e).__name__)  # no details: they hold the private endpoint
    return True


async def _push_now(user_id: str, payload: str) -> None:
    try:
        async with read_session_maker() as db:
            subs = (await db.execute(
                select(PushSubscription).where(PushSubscription.user_id == user_id)
            )).scalars().all()
        alive = await asyncio.gather(*[asyncio.to_thread(_send_one, s, payload) for s in subs])
        gone = [s.id for s, ok in zip(subs, alive) if not ok]
        if gone:
            async with async_session_maker() as db:
                await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
                await db.commit()
    except Exception:
        log.exception("Push alerts could not be sent")


_tasks: set = set()


def push_to_user(user_id: str, title: str, body: str, tag: str) -> None:
    """
    Alerts every browser of this user, in the background. Call after db.commit().
    A newer alert with the same tag replaces the older one on the phone.
    """
    task = asyncio.create_task(_push_now(user_id, json.dumps({"title": title, "body": body, "tag": tag})))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
