"""
DB-free checks for role guards, grace lifecycle and pass-reference parsing.
Run:  python -m tests.test_queue_rules     (or: pytest tests)
"""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException

from app.core.deps import get_current_citizen, get_current_staff
from app.models.queue_token import QueueToken, TokenStatus
from app.models.user import UserRole
from app.routers.queue import PASS_REF_PATTERN
from app.services.grace import MAX_GRACE_MINS, REPORT_WINDOW_MINS, extend_grace, start_grace


def _allowed(guard, role: UserRole) -> bool:
    try:
        asyncio.run(guard(current_user=SimpleNamespace(role=role)))
        return True
    except HTTPException as e:
        assert e.status_code == 403
        return False


def test_role_guards():
    assert _allowed(get_current_staff, UserRole.ADMINISTRATOR)
    assert _allowed(get_current_staff, UserRole.STAFF)
    assert not _allowed(get_current_staff, UserRole.STUDENT)
    assert not _allowed(get_current_staff, UserRole.CITIZEN)
    assert _allowed(get_current_citizen, UserRole.STUDENT)
    assert _allowed(get_current_citizen, UserRole.CITIZEN)
    assert not _allowed(get_current_citizen, UserRole.ADMINISTRATOR)


def test_grace_lifecycle():
    t = QueueToken(status=TokenStatus.WAITING)
    try:
        extend_grace(t, 5)
        raise AssertionError("waiting token must not be extendable")
    except ValueError:
        pass

    t.status = TokenStatus.SERVING
    start_grace(t)
    assert t.status == TokenStatus.GRACE_PERIOD
    assert t.grace_expiry - t.called_at == timedelta(minutes=REPORT_WINDOW_MINS)

    new_expiry = extend_grace(t, 60)  # asks for 60, gets capped
    assert new_expiry - t.called_at == timedelta(minutes=MAX_GRACE_MINS)
    try:
        extend_grace(t, 5)
        raise AssertionError("second extension past the cap must fail")
    except ValueError:
        pass


def test_pass_reference_parsing():
    ref = "CQ-1234-5678-2026"
    for scanned in (ref, f"https://civicqueue.in/verify/{ref}", f"CIVICQUEUE:A-025:{ref}:04"):
        assert PASS_REF_PATTERN.search(scanned).group(0) == ref
    assert PASS_REF_PATTERN.search("A-025") is None


def test_college_network_limit():
    from app.core.config import settings
    from app.core.rate_limit import check_register_limit

    def signups(ip: str) -> int:
        ok = 0
        try:
            for _ in range(400):
                check_register_limit(SimpleNamespace(client=SimpleNamespace(host=ip)))
                ok += 1
        except HTTPException as e:
            assert e.status_code == 429
        return ok

    old, settings.COLLEGE_NETWORKS = settings.COLLEGE_NETWORKS, ["203.0.113.0/24"]
    try:
        assert signups("203.0.113.7") == 300  # campus: higher, still limited
        assert signups("198.51.100.7") == 5   # everyone else
    finally:
        settings.COLLEGE_NETWORKS = old


def test_ai_status_never_invents_a_token():
    from app.services.rag import _status_text
    assert "no active token" in _status_text({})


def test_ai_reply_with_unknown_token_is_replaced():
    from app.services.rag import _drop_invented_tokens
    live = "Your token is **D-007**. Now serving: D-004"
    assert _drop_invented_tokens("You are **D-007**, now serving D-004.", live, "") == "You are **D-007**, now serving D-004."
    assert _drop_invented_tokens("You are A-001, go to Counter 09!", live, "") == live
    assert _drop_invented_tokens("Bring your marksheets.", live, "") == "Bring your marksheets."


def test_five_tokens_per_hour_per_user():
    from fastapi import HTTPException
    from app.core.rate_limit import join_limiter
    for _ in range(5):
        join_limiter.check("test-user-a")
    try:
        join_limiter.check("test-user-a")
        assert False, "6th token should be refused"
    except HTTPException as e:
        assert e.status_code == 429
    join_limiter.check("test-user-b")  # other students are not affected


def test_client_ip_trusts_render_header_only_on_render():
    import os
    from types import SimpleNamespace
    from app.core.rate_limit import client_ip
    req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.1"),
        headers={"cf-connecting-ip": "203.0.113.9", "x-forwarded-for": "6.6.6.6"},
    )
    old = os.environ.pop("RENDER", None)
    try:
        assert client_ip(req) == "10.0.0.1"     # elsewhere the header could be faked
        os.environ["RENDER"] = "true"
        assert client_ip(req) == "203.0.113.9"  # never X-Forwarded-For
    finally:
        os.environ.pop("RENDER", None)
        if old is not None:
            os.environ["RENDER"] = old


def test_signup_requires_real_contact_details():
    from pydantic import ValidationError
    from app.models.user import User
    from app.schemas.auth import UserRegister

    def signup(**extra):
        return UserRegister(name="A", email="a@b.com", password="longenough", **extra)

    for typed in ("9876501234", "09876501234", "+91 98765 01234", "919876501234", "98765-01234"):
        assert signup(phone=typed, location=" Nashik ").phone == "+91 9876501234"
    assert signup(phone="9876501234", location=" Nashik ").location == "Nashik"
    bad = [{}, {"phone": "9876501234"}, {"location": "Nashik"}, {"phone": "9876501234", "location": "  "}]
    bad += [{"phone": p, "location": "Nashik"} for p in ("", "12345", "1234567890", "98765012345", "abcdefghij")]
    for extra in bad:
        try:
            signup(**extra)
        except ValidationError:
            continue
        assert False, f"should be refused: {extra}"
    assert User.__table__.c.phone.default is None and User.__table__.c.location.default is None


def test_late_extension_is_refused():
    t = QueueToken(status=TokenStatus.SERVING)
    start_grace(t)
    t.called_at -= timedelta(minutes=4)
    t.grace_expiry -= timedelta(minutes=4)  # ended a minute ago, not yet cancelled
    try:
        extend_grace(t, 5)
        raise AssertionError("an expired grace period must not be extendable")
    except ValueError as e:
        assert "already over" in str(e)


def test_times_are_indian_on_any_server():
    from unittest.mock import patch
    from app.core import clock
    from app.services import token_generator
    utc = timezone.utc
    assert clock.to_ist(datetime(2026, 1, 5, 4, 30, tzinfo=utc)).strftime("%d %b, %I:%M %p") == "05 Jan, 10:00 AM"
    assert clock.to_ist(datetime(2026, 1, 5, 4, 30)).hour == 10  # naive = UTC
    # The day changes at midnight in India (18:30 UTC), not at midnight UTC (5:30 AM in India)
    for now, start in (
        (datetime(2026, 1, 5, 18, 29, tzinfo=utc), datetime(2026, 1, 4, 18, 30, tzinfo=utc)),
        (datetime(2026, 1, 5, 18, 31, tzinfo=utc), datetime(2026, 1, 5, 18, 30, tzinfo=utc)),
        (datetime(2026, 1, 6, 0, 1, tzinfo=utc), datetime(2026, 1, 5, 18, 30, tzinfo=utc)),
    ):
        with patch.object(token_generator, "now_ist", lambda: clock.to_ist(now)):
            assert token_generator.local_day_start() == start


def test_expiry_timer_sleeps_until_needed():
    from app.services.grace import MIN_WAIT_SECS, seconds_until_next_check
    now = datetime(2026, 1, 5, 6, 30, tzinfo=timezone.utc)  # 12:00 noon in India
    assert seconds_until_next_check(None, now) == 12 * 3600 + 1  # nothing pending: midnight
    assert seconds_until_next_check(now + timedelta(minutes=3), now) == 180
    assert seconds_until_next_check(now + timedelta(days=2), now) == 12 * 3600 + 1
    assert seconds_until_next_check(now - timedelta(minutes=1), now) == MIN_WAIT_SECS


def test_expiry_loop_retries_and_wakes():
    from unittest.mock import patch
    from app.services import grace
    checks = []

    async def check():
        checks.append(1)
        if len(checks) == 1:
            raise ConnectionError("database unreachable")

    async def nothing_pending():
        return None

    async def scenario():
        loop_task = asyncio.create_task(grace.token_expiry_loop())
        await asyncio.sleep(0.2)
        assert len(checks) == 2, "a failed check must be retried"
        await asyncio.sleep(0.2)
        assert len(checks) == 2, "with nothing pending it must stay asleep"
        grace.wake_expiry_loop()
        await asyncio.sleep(0.05)
        assert len(checks) == 3, "a grace change must wake it"
        loop_task.cancel()

    with patch.multiple(grace, expire_tokens_once=check, _next_grace_expiry=nothing_pending,
                        RETRY_SECS=0.05, _wake=asyncio.Event()), patch.object(grace.log, "exception"):
        asyncio.run(scenario())


def test_push_only_goes_to_real_push_services():
    import base64
    from pydantic import ValidationError
    from app.schemas.notification import PushSubscriptionIn
    b64 = lambda n: base64.urlsafe_b64encode(bytes(n)).decode().rstrip("=")

    def allowed(endpoint, p=65, a=16):
        try:
            PushSubscriptionIn(endpoint=endpoint, keys={"p256dh": b64(p), "auth": b64(a)})
            return True
        except ValidationError:
            return False

    for good in ("https://fcm.googleapis.com/fcm/send/x", "https://web.push.apple.com/x",
                 "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-pn1p.notify.windows.com/w/?token=x"):
        assert allowed(good), good
    for bad in ("http://fcm.googleapis.com/x", "https://localhost/x", "https://169.254.169.254/x",
                "https://evil.com/fcm.googleapis.com", "https://fcm.googleapis.com.evil.com/x",
                "https://fcm.googleapis.com@evil.com/x", "https://fcm.googleapis.com:8080/x"):
        assert not allowed(bad), bad
    assert not allowed("https://web.push.apple.com/x", p=10) and not allowed("https://web.push.apple.com/x", a=3)


def test_push_message_can_be_decrypted_by_the_browser():
    import base64
    import json
    from unittest.mock import patch
    import http_ece
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from app.services import push
    browser, auth = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
    b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
    pub = browser.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    sub = SimpleNamespace(endpoint="https://fcm.googleapis.com/x", p256dh=b64(pub), auth=b64(auth))
    with patch("requests.post") as post:
        post.return_value.status_code = 201
        assert push._send_one(sub, json.dumps({"title": "Your turn"})) is True
        sent = post.call_args.kwargs
        assert json.loads(http_ece.decrypt(sent["data"], private_key=browser, auth_secret=auth)) == {"title": "Your turn"}
        headers = {k.lower(): v for k, v in sent["headers"].items()}
        assert push.PUBLIC_KEY in headers["authorization"] and headers["urgency"] == "high"
        post.return_value.status_code = 410  # unsubscribed: drop the record
        assert push._send_one(sub, "{}") is False
        post.return_value.status_code = 500  # temporary: keep it
        assert push._send_one(sub, "{}") is True


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
