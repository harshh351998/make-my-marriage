"""Offline mocked unit tests for F1.2.3 Brevo transactional email adapter."""

import asyncio
import http.client
import io
import json
import logging
import ssl
import urllib.error
import urllib.request
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.email import (
    BrevoEmailSender,
    ConsoleDevEmailSender,
    DisabledEmailSender,
    EmailMessage,
    GmailSMTPEmailSender,
    _NoRedirectHandler,
    _RedirectBlockedError,
    build_email_sender,
    send_email_off_loop,
)
from app.core.logging import REDACTED, RedactingJsonFormatter, redact_mapping, redact_string
from app.modules.auth.service import _log_delivery_outcome


def _brevo_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_env": "development",
        "email_adapter": "brevo",
        "email_from_address": "no-reply@example.com",
        "email_from_name": "Make My Marriage",
        "email_timeout_seconds": 15.0,
        "email_smtp_timeout_seconds": 25.0,
        "brevo_api_url": "https://api.brevo.com/v3/smtp/email",
        "brevo_api_key": "xkeysib-synthetic-test-key-0123456789",
    }
    base.update(overrides)
    return Settings(**base)


def test_provider_selection_preserves_existing_adapters_and_selects_brevo() -> None:
    assert isinstance(
        build_email_sender(
            Settings(_env_file=None, app_env="development", email_adapter="disabled")
        ),
        DisabledEmailSender,
    )
    assert isinstance(
        build_email_sender(
            Settings(
                _env_file=None,
                app_env="development",
                email_adapter="console",
                dev_email_sink_enabled=True,
            )
        ),
        ConsoleDevEmailSender,
    )
    gmail = build_email_sender(
        Settings(
            _env_file=None,
            app_env="development",
            email_adapter="gmail_smtp",
            email_from_address="sender@example.com",
            gmail_smtp_username="sender@example.com",
            gmail_smtp_app_password="abcd efgh ijkl mnop",
            email_timeout_seconds=12.0,
            email_smtp_timeout_seconds=22.0,
        )
    )
    assert isinstance(gmail, GmailSMTPEmailSender)
    assert gmail._timeout_seconds == 22.0

    brevo = build_email_sender(_brevo_settings())
    assert isinstance(brevo, BrevoEmailSender)
    assert brevo._timeout_seconds == 15.0


def test_brevo_settings_fail_closed_and_timeout_bounds() -> None:
    # Missing API key / from address / invalid URL
    for overrides in (
        {"brevo_api_key": None},
        {"brevo_api_key": "   "},
        {"brevo_api_key": "bad key with space"},
        {"brevo_api_key": "bad\nkey"},
        {"email_from_address": None},
        {"email_from_address": "not-an-email"},
        {"brevo_api_url": ""},
        {"brevo_api_url": "http://api.brevo.com/v3/smtp/email"},
        {"brevo_api_url": "https://user:pass@api.brevo.com/v3/smtp/email"},
        {"brevo_api_url": "https://api.brevo.com/v3/smtp/email?foo=bar"},
        {"brevo_api_url": "https://api.brevo.com/v3/smtp/email#frag"},
        {"email_from_name": "Bad\r\nName"},
        {"email_timeout_seconds": 0},
        {"email_timeout_seconds": 61},
    ):
        with pytest.raises(ValidationError):
            _brevo_settings(**overrides)


def test_brevo_send_success_uses_strict_tls_multipart_and_templates() -> None:
    captured: list[tuple[urllib.request.Request, float, ssl.SSLContext]] = []

    def fake_post(
        request: urllib.request.Request,
        timeout: float,
        tls_context: ssl.SSLContext,
    ) -> tuple[int, bytes]:
        captured.append((request, timeout, tls_context))
        return 201, json.dumps({"messageId": "<msg-123@example.brevo>"}).encode("utf-8")

    sender = BrevoEmailSender(
        web_origin="https://app.example.com",
        from_address="no-reply@example.com",
        from_name="Make My Marriage",
        api_key="xkeysib-synthetic-secret-key",
        timeout_seconds=12.5,
        http_post=fake_post,
    )

    # Combined verification link (#token=) + 6-digit OTP
    ver_res = sender.send_verification_email(
        recipient="couple@example.com",
        raw_token="Abc_123-xyz",
        raw_otp="482910",
    )
    assert ver_res.provider == "brevo"
    assert ver_res.status == "ACCEPTED_FOR_DELIVERY"
    assert ver_res.accepted is True
    assert ver_res.retryable is False
    assert ver_res.error_code is None
    assert ver_res.message_id == "<msg-123@example.brevo>"

    req, timeout, tls_ctx = captured[0]
    assert req.get_method() == "POST"
    assert req.full_url == "https://api.brevo.com/v3/smtp/email"
    assert timeout == 12.5
    assert tls_ctx.verify_mode == ssl.CERT_REQUIRED
    assert tls_ctx.check_hostname is True
    assert req.get_header("Api-key") == "xkeysib-synthetic-secret-key"
    assert req.get_header("Accept") == "application/json"
    assert "application/json" in (req.get_header("Content-type") or "")

    assert req.data is not None
    ver_payload = json.loads(req.data.decode("utf-8"))
    assert ver_payload["sender"] == {"name": "Make My Marriage", "email": "no-reply@example.com"}
    assert ver_payload["to"] == [{"email": "couple@example.com"}]
    assert "482910" in ver_payload["textContent"]
    assert "482910" in ver_payload["htmlContent"]
    assert (
        "https://app.example.com/auth/verify-email#token=Abc_123-xyz" in ver_payload["textContent"]
    )
    assert (
        "https://app.example.com/auth/verify-email#token=Abc_123-xyz" in ver_payload["htmlContent"]
    )

    # Password reset template (#token= fragment) + replyTo
    reset_res = sender.send_password_reset_email(
        recipient="couple@example.com",
        raw_token="Reset_Tok-999",
    )
    assert reset_res.status == "ACCEPTED_FOR_DELIVERY"
    reset_payload = json.loads(captured[1][0].data.decode("utf-8"))  # type: ignore[union-attr]
    assert (
        "https://app.example.com/auth/reset-password#token=Reset_Tok-999"
        in reset_payload["htmlContent"]
    )
    assert (
        "https://app.example.com/auth/reset-password#token=Reset_Tok-999"
        in reset_payload["textContent"]
    )

    msg_with_reply = EmailMessage(
        kind="email_verification",
        recipient="guest@example.com",
        subject="Hello <world>",
        text_body="plain text",
        html_body="<p>html</p>",
        reply_to="support@example.com",
    )
    sender.send(msg_with_reply)
    reply_payload = json.loads(captured[2][0].data.decode("utf-8"))  # type: ignore[union-attr]
    assert reply_payload["replyTo"] == {"email": "support@example.com"}


@pytest.mark.parametrize(
    ("raw_status", "raw_body"),
    [
        (201, b""),
        (201, b"not-json"),
        (201, b"[]"),
        (201, b"{}"),
        (201, json.dumps({"messageId": ""}).encode("utf-8")),
        (201, json.dumps({"messageId": "   "}).encode("utf-8")),
        (201, json.dumps({"messageId": 12345}).encode("utf-8")),
        (201, json.dumps({"messageId": "bad\r\nid"}).encode("utf-8")),
        (201, json.dumps({"messageId": "x" * 300}).encode("utf-8")),
        (201, b'{"messageId":"' + b"a" * 5000 + b'"}'),
    ],
)
def test_brevo_rejects_ambiguous_2xx_without_valid_message_id(
    raw_status: int,
    raw_body: bytes,
) -> None:
    calls = 0

    def fake_post(
        request: urllib.request.Request,
        timeout: float,
        tls_context: ssl.SSLContext,
    ) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        return raw_status, raw_body

    sender = BrevoEmailSender(
        web_origin="https://app.example.com",
        from_address="no-reply@example.com",
        api_key="xkeysib-synthetic-key",
        http_post=fake_post,
    )
    result = sender.send_verification_email(recipient="u@example.com", raw_token="tok_123")
    assert calls == 1  # Never retries automatically
    assert result.accepted is False
    assert result.retryable is False
    assert result.status == "FAILED_UNKNOWN"
    assert result.error_code == "BREVO_INVALID_RESPONSE"
    assert result.message_id is None


@pytest.mark.parametrize(
    ("exc", "expected_status", "expected_retryable", "expected_code"),
    [
        (
            urllib.error.HTTPError(
                "https://api.brevo.com/v3/smtp/email",
                401,
                "Unauthorized",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"message":"invalid xkeysib-leak-secret for u@example.com"}'),
            ),
            "FAILED_AUTH",
            False,
            "BREVO_AUTH_FAILED",
        ),
        (
            urllib.error.HTTPError(
                "https://api.brevo.com/v3/smtp/email",
                403,
                "Forbidden",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"message":"forbidden"}'),
            ),
            "FAILED_AUTH",
            False,
            "BREVO_AUTH_FAILED",
        ),
        (
            urllib.error.HTTPError(
                "https://api.brevo.com/v3/smtp/email",
                402,
                "Payment Required",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"message":"quota exceeded"}'),
            ),
            "FAILED_REQUEST_REJECTED",
            False,
            "BREVO_QUOTA_EXHAUSTED",
        ),
        (
            urllib.error.HTTPError(
                "https://api.brevo.com/v3/smtp/email",
                429,
                "Too Many Requests",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"message":"rate limited"}'),
            ),
            "FAILED_RATE_LIMITED",
            True,
            "BREVO_RATE_LIMITED",
        ),
        (
            urllib.error.HTTPError(
                "https://api.brevo.com/v3/smtp/email",
                400,
                "Bad Request",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"message":"bad recipient secret@example.com"}'),
            ),
            "FAILED_REQUEST_REJECTED",
            False,
            "BREVO_REQUEST_REJECTED",
        ),
        (
            urllib.error.HTTPError(
                "https://api.brevo.com/v3/smtp/email",
                503,
                "Service Unavailable",
                hdrs=None,  # type: ignore[arg-type]
                fp=io.BytesIO(b'{"message":"server error"}'),
            ),
            "FAILED_CONNECTION",
            False,
            "BREVO_SERVER_ERROR",
        ),
        (
            TimeoutError("timed out"),
            "FAILED_TIMEOUT",
            False,
            "BREVO_TIMEOUT",
        ),
        (
            urllib.error.URLError(TimeoutError("socket timed out")),
            "FAILED_TIMEOUT",
            False,
            "BREVO_TIMEOUT",
        ),
        (
            ssl.SSLError("certificate verify failed"),
            "FAILED_CONNECTION",
            False,
            "BREVO_CONNECTION_FAILED",
        ),
        (
            urllib.error.URLError("connection refused"),
            "FAILED_CONNECTION",
            False,
            "BREVO_CONNECTION_FAILED",
        ),
        (
            http.client.RemoteDisconnected("remote closed"),
            "FAILED_CONNECTION",
            False,
            "BREVO_CONNECTION_FAILED",
        ),
        (
            _RedirectBlockedError(),
            "FAILED_CONNECTION",
            False,
            "BREVO_REDIRECT_BLOCKED",
        ),
    ],
)
def test_brevo_classifies_errors_without_retrying_or_leaking_secrets(
    exc: Exception,
    expected_status: str,
    expected_retryable: bool,
    expected_code: str,
) -> None:
    calls = 0

    def failing_post(
        request: urllib.request.Request,
        timeout: float,
        tls_context: ssl.SSLContext,
    ) -> tuple[int, bytes]:
        nonlocal calls
        calls += 1
        raise exc

    secret_key = "xkeysib-leak-secret"
    sender = BrevoEmailSender(
        web_origin="https://app.example.com",
        from_address="no-reply@example.com",
        api_key=secret_key,
        http_post=failing_post,
    )
    result = sender.send_verification_email(
        recipient="secret@example.com",
        raw_token="tok_sensitive",
        raw_otp="654321",
    )

    assert calls == 1  # Zero automatic retries
    assert result.provider == "brevo"
    assert result.accepted is False
    assert result.status == expected_status
    assert result.retryable is expected_retryable
    assert result.error_code == expected_code

    serialized = repr(result)
    assert secret_key not in serialized
    assert "secret@example.com" not in serialized
    assert "tok_sensitive" not in serialized
    assert "654321" not in serialized


def test_no_redirect_handler_blocks_api_key_forwarding() -> None:
    handler = _NoRedirectHandler()
    req = urllib.request.Request(
        "https://api.brevo.com/v3/smtp/email",
        headers={"api-key": "xkeysib-should-not-forward"},
    )
    with pytest.raises(_RedirectBlockedError):
        handler.redirect_request(req, None, 307, "Temporary Redirect", {}, "https://evil.example/")


def test_brevo_header_injection_rejected() -> None:
    sender = BrevoEmailSender(
        web_origin="https://app.example.com",
        from_address="no-reply@example.com",
        api_key="xkeysib-synthetic",
        http_post=lambda req, t, ctx: (201, b'{"messageId":"ok"}'),
    )
    with pytest.raises(ValueError):
        sender.send_verification_email(recipient="a@b.com\r\nInjected: 1", raw_token="tok_123")
    with pytest.raises(ValueError):
        sender.send(
            EmailMessage(
                kind="email_verification",
                recipient="a@b.com",
                subject="Bad\nSubject",
                text_body="x",
                html_body="<p>x</p>",
            )
        )


def test_brevo_send_email_off_loop_works() -> None:
    sender = BrevoEmailSender(
        web_origin="https://app.example.com",
        from_address="no-reply@example.com",
        api_key="xkeysib-synthetic",
        http_post=lambda req, t, ctx: (201, b'{"messageId":"<async-1>"}'),
    )
    msg = EmailMessage(
        kind="password_reset",
        recipient="u@example.com",
        subject="Reset",
        text_body="plain",
        html_body="<p>html</p>",
    )
    result = asyncio.run(send_email_off_loop(sender, msg))
    assert result.status == "ACCEPTED_FOR_DELIVERY"
    assert result.message_id == "<async-1>"


def test_logging_redacts_brevo_keys_headers_recipients_and_provider_responses(
    caplog: pytest.LogCaptureFixture,
) -> None:
    raw_api_key = "xkeysib-0123456789abcdef-secret"
    raw_smtp_key = "xsmtpsib-abcdef0123456789-secret"

    assert raw_api_key not in redact_string(f"api-key: {raw_api_key}")
    assert raw_api_key not in redact_string(f"failure with {raw_api_key}")
    assert raw_smtp_key not in redact_string(f"smtp {raw_smtp_key}")

    cleaned = redact_mapping(
        {
            "api-key": raw_api_key,
            "brevo_api_key": raw_api_key,
            "recipient": "private@example.com",
            "provider_response": '{"error":"bad"}',
            "response_body": "<html>secret</html>",
            "text_body": "OTP 123456",
            "html_body": "<p>OTP 123456</p>",
            "status": "ACCEPTED_FOR_DELIVERY",
        }
    )
    for key in (
        "api-key",
        "brevo_api_key",
        "recipient",
        "provider_response",
        "response_body",
        "text_body",
        "html_body",
    ):
        assert cleaned[key] == REDACTED
    assert cleaned["status"] == "ACCEPTED_FOR_DELIVERY"

    formatter = RedactingJsonFormatter()
    record = logging.LogRecord(
        name="mmm.api",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=f"header api-key: {raw_api_key} leaked {raw_smtp_key}",
        args=(),
        exc_info=None,
    )
    formatted = formatter.format(record)
    assert raw_api_key not in formatted
    assert raw_smtp_key not in formatted

    sender = BrevoEmailSender(
        web_origin="https://app.example.com",
        from_address="no-reply@example.com",
        api_key=raw_api_key,
        http_post=lambda req, t, ctx: (201, b'{"messageId":"<log-1>"}'),
    )
    with caplog.at_level(logging.INFO, logger="mmm.api"):
        res = sender.send_verification_email(
            recipient="private@example.com",
            raw_token="tok_secret_999",
            raw_otp="778899",
        )
        _log_delivery_outcome("email_verification", res)

    assert "provider=brevo" in caplog.text
    assert "status=ACCEPTED_FOR_DELIVERY" in caplog.text
    assert raw_api_key not in caplog.text
    assert "private@example.com" not in caplog.text
    assert "tok_secret_999" not in caplog.text
    assert "778899" not in caplog.text
