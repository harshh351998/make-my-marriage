"""Unit & security tests for F1.2.2 provider-neutral email & Gmail SMTP adapter.

All tests mock SMTP interactions — zero real emails are ever sent, zero
network connections are opened, and zero real credentials are used.
"""

import asyncio
import io
import logging
import smtplib
import ssl
from typing import Any
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.email import (
    ConsoleDevEmailSender,
    DisabledEmailSender,
    GmailSMTPEmailSender,
    build_email_sender,
    build_password_reset_email_message,
    build_verification_email_message,
    send_email_off_loop,
)
from app.core.logging import redact_mapping, redact_string

TEST_APP_PW = "abcd efgh ijkl mnop"  # Synthetic placeholder — never a real credential.
TEST_TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcde"
TEST_OTP = "042917"


class _FakeSmtp:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        timeout: float,
        exc_on_starttls: Exception | None = None,
        exc_on_login: Exception | None = None,
        exc_on_send: Exception | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.exc_on_starttls = exc_on_starttls
        self.exc_on_login = exc_on_login
        self.exc_on_send = exc_on_send
        self.calls: list[tuple[str, Any]] = []
        self.sent_messages: list[Any] = []
        self.closed = False

    def __enter__(self) -> "_FakeSmtp":
        return self

    def __exit__(self, *_args: object) -> bool:
        self.closed = True
        return False

    def ehlo(self) -> tuple[int, bytes]:
        self.calls.append(("ehlo", None))
        return (250, b"ok")

    def starttls(self, *, context: ssl.SSLContext | None = None) -> tuple[int, bytes]:
        self.calls.append(("starttls", context))
        if self.exc_on_starttls is not None:
            raise self.exc_on_starttls
        return (220, b"ready")

    def login(self, user: str, password: str) -> tuple[int, bytes]:
        self.calls.append(("login", (user, password)))
        if self.exc_on_login is not None:
            raise self.exc_on_login
        return (235, b"accepted")

    def send_message(self, message: Any) -> dict[str, Any]:
        self.calls.append(("send_message", message["To"]))
        if self.exc_on_send is not None:
            raise self.exc_on_send
        self.sent_messages.append(message)
        return {}


def _gmail_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "_env_file": None,
        "app_env": "development",
        "web_origin": "http://localhost:3000",
        "email_adapter": "gmail_smtp",
        "email_from_address": "sender@example.test",
        "gmail_smtp_username": "sender@example.test",
        "gmail_smtp_app_password": TEST_APP_PW,
        "email_smtp_timeout_seconds": 7.5,
    }
    base.update(overrides)
    return Settings(**base)


def test_provider_selection_disabled_console_and_gmail_smtp() -> None:
    s_disabled = Settings(_env_file=None, app_env="development", email_adapter="disabled")
    assert isinstance(build_email_sender(s_disabled), DisabledEmailSender)
    res = build_email_sender(s_disabled).send_verification_email(
        recipient="u@example.test",
        raw_token=TEST_TOKEN,
        raw_otp=TEST_OTP,
    )
    assert res is not None
    assert res.status == "DISABLED"
    assert res.accepted is False

    s_console = Settings(
        _env_file=None,
        app_env="development",
        email_adapter="console",
        dev_email_sink_enabled=True,
    )
    assert isinstance(build_email_sender(s_console), ConsoleDevEmailSender)

    s_gmail = _gmail_settings()
    assert isinstance(build_email_sender(s_gmail), GmailSMTPEmailSender)


def test_console_adapter_returns_dev_sink_status_distinct_from_smtp() -> None:
    buf = io.StringIO()
    sender = ConsoleDevEmailSender(
        app_env="development",
        dev_email_sink_enabled=True,
        web_origin="http://localhost:3000",
        stream=buf,
    )
    res = sender.send_verification_email(
        recipient="u@example.test",
        raw_token=TEST_TOKEN,
        raw_otp=TEST_OTP,
    )
    assert res.provider == "console"
    assert res.status == "SENT_TO_DEV_SINK"
    assert res.accepted is True
    out = buf.getvalue()
    assert f"#token={TEST_TOKEN}" in out
    assert TEST_OTP in out

    msg = build_password_reset_email_message(
        web_origin="http://localhost:3000",
        recipient="u@example.test",
        raw_token=TEST_TOKEN,
    )
    res2 = sender.send(msg)
    assert res2.status == "SENT_TO_DEV_SINK"


def test_gmail_settings_fail_closed_when_incomplete_or_wrong_port() -> None:
    with pytest.raises(ValidationError, match="MMM_EMAIL_FROM_ADDRESS"):
        _gmail_settings(email_from_address=None)
    with pytest.raises(ValidationError, match="MMM_GMAIL_SMTP_USERNAME"):
        _gmail_settings(gmail_smtp_username=None)
    with pytest.raises(ValidationError, match="MMM_GMAIL_SMTP_APP_PASSWORD"):
        _gmail_settings(gmail_smtp_app_password="   ")
    with pytest.raises(ValidationError, match="port 587"):
        _gmail_settings(gmail_smtp_port=465)
    with pytest.raises(ValidationError, match="control characters"):
        _gmail_settings(email_from_name="Bad\r\nName")


def test_gmail_smtp_starttls_auth_and_accepted_status() -> None:
    created: list[_FakeSmtp] = []

    def factory(**kwargs: Any) -> _FakeSmtp:
        client = _FakeSmtp(**kwargs)
        created.append(client)
        return client

    sender = GmailSMTPEmailSender(
        web_origin="http://localhost:3000",
        from_address="sender@example.test",
        from_name="Make My Marriage",
        username="sender@example.test",
        app_password=TEST_APP_PW,
        timeout_seconds=8.0,
        smtp_factory=factory,
    )

    result = sender.send_verification_email(
        recipient="guest@example.test",
        raw_token=TEST_TOKEN,
        raw_otp=TEST_OTP,
    )

    # SMTP acceptance is explicitly NOT claimed as confirmed inbox delivery.
    assert result.provider == "gmail_smtp"
    assert result.status == "ACCEPTED_FOR_DELIVERY"
    assert result.accepted is True
    assert result.retryable is False
    assert result.message_id is not None

    assert len(created) == 1
    fake = created[0]
    assert fake.host == "smtp.gmail.com"
    assert fake.port == 587
    assert fake.timeout == 8.0
    assert fake.closed is True

    # Verify strict order: EHLO -> STARTTLS (verified SSL context) -> EHLO -> LOGIN -> SEND
    call_names = [name for name, _ in fake.calls]
    assert call_names == ["ehlo", "starttls", "ehlo", "login", "send_message"]
    tls_ctx = fake.calls[1][1]
    assert isinstance(tls_ctx, ssl.SSLContext)
    assert tls_ctx.check_hostname is True
    assert tls_ctx.verify_mode == ssl.CERT_REQUIRED
    # Spaces stripped from Gmail App Password.
    assert fake.calls[3][1] == ("sender@example.test", "abcdefghijklmnop")

    mime = fake.sent_messages[0]
    assert mime["To"] == "guest@example.test"
    assert "Verify your Make My Marriage email" in mime["Subject"]
    plain_part = mime.get_body(preferencelist=("plain",)).get_content()
    html_part = mime.get_body(preferencelist=("html",)).get_content()
    assert TEST_OTP in plain_part and f"#token={TEST_TOKEN}" in plain_part
    assert TEST_OTP in html_part and f"#token={TEST_TOKEN}" in html_part
    assert "#541C2B" in html_part and "#F5F0E8" in html_part


def test_gmail_smtp_password_reset_and_otp_templates_escape_and_use_fragments() -> None:
    ver_msg = build_verification_email_message(
        web_origin="http://localhost:3000",
        recipient="couple@example.test",
        raw_token=TEST_TOKEN,
        raw_otp=TEST_OTP,
    )
    assert ver_msg.kind == "email_verification"
    assert "10 minutes" in ver_msg.text_body
    assert "24 hours" in ver_msg.text_body
    assert f"/auth/verify-email#token={TEST_TOKEN}" in ver_msg.text_body
    assert TEST_OTP in ver_msg.text_body

    rst_msg = build_password_reset_email_message(
        web_origin="http://localhost:3000",
        recipient="couple@example.test",
        raw_token=TEST_TOKEN,
    )
    assert rst_msg.kind == "password_reset"
    assert "30 minutes" in rst_msg.text_body
    assert f"/auth/reset-password#token={TEST_TOKEN}" in rst_msg.text_body


@pytest.mark.parametrize(
    ("kwargs", "expected_status", "expected_code", "expected_retryable"),
    [
        (
            {"exc_on_login": smtplib.SMTPAuthenticationError(535, b"Bad credentials")},
            "FAILED_AUTH",
            "SMTP_AUTH_FAILED",
            False,
        ),
        (
            {"exc_on_starttls": ssl.SSLError("certificate verify failed")},
            "FAILED_CONNECTION",
            "SMTP_CONNECTION_FAILED",
            True,
        ),
        (
            {"exc_on_starttls": TimeoutError("timed out")},
            "FAILED_TIMEOUT",
            "SMTP_TIMEOUT",
            True,
        ),
        (
            {"exc_on_send": smtplib.SMTPRecipientsRefused({"bad@example.test": (550, b"No user")})},
            "FAILED_RECIPIENT_REJECTED",
            "SMTP_RECIPIENT_REJECTED",
            False,
        ),
        (
            {"exc_on_send": smtplib.SMTPConnectError(421, b"Service unavailable")},
            "FAILED_CONNECTION",
            "SMTP_CONNECTION_FAILED",
            True,
        ),
    ],
)
def test_gmail_smtp_classifies_failures_without_leaking_secrets_or_console_fallback(
    kwargs: dict[str, Any],
    expected_status: str,
    expected_code: str,
    expected_retryable: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sender = GmailSMTPEmailSender(
        web_origin="http://localhost:3000",
        from_address="sender@example.test",
        username="sender@example.test",
        app_password=TEST_APP_PW,
        smtp_factory=lambda **conn_kw: _FakeSmtp(**conn_kw, **kwargs),
    )
    res = sender.send_password_reset_email(recipient="bad@example.test", raw_token=TEST_TOKEN)

    assert res.accepted is False
    assert res.status == expected_status
    assert res.error_code == expected_code
    assert res.retryable is expected_retryable
    assert TEST_APP_PW not in repr(res)
    assert "abcdefghijklmnop" not in repr(res)
    assert TEST_TOKEN not in repr(res)
    # Zero silent fallback to console stdout sink!
    captured = capsys.readouterr()
    assert "[DEV EMAIL SINK" not in captured.out
    assert TEST_TOKEN not in captured.out


def test_gmail_smtp_header_injection_rejected() -> None:
    sender = GmailSMTPEmailSender(
        web_origin="http://localhost:3000",
        from_address="sender@example.test",
        username="sender@example.test",
        app_password=TEST_APP_PW,
        smtp_factory=Mock(side_effect=AssertionError("SMTP must not connect")),
    )
    with pytest.raises(ValueError, match="control characters"):
        sender.send_verification_email(
            recipient="a@example.test\r\nBcc: evil@example.test",
            raw_token=TEST_TOKEN,
            raw_otp=TEST_OTP,
        )


def test_send_email_off_loop_dispatches_via_thread() -> None:
    sender = GmailSMTPEmailSender(
        web_origin="http://localhost:3000",
        from_address="sender@example.test",
        username="sender@example.test",
        app_password=TEST_APP_PW,
        smtp_factory=lambda **kw: _FakeSmtp(**kw),
    )
    msg = build_verification_email_message(
        web_origin="http://localhost:3000",
        recipient="u@example.test",
        raw_token=TEST_TOKEN,
        raw_otp=TEST_OTP,
    )
    res = asyncio.run(send_email_off_loop(sender, msg))
    assert res.status == "ACCEPTED_FOR_DELIVERY"
    assert res.accepted is True


def test_log_redaction_covers_app_password_and_message_bodies(
    caplog: pytest.LogCaptureFixture,
) -> None:
    cleaned = redact_mapping(
        {
            "gmail_smtp_app_password": "secret-app-password",
            "text_body": f"code={TEST_OTP} token={TEST_TOKEN}",
            "html_body": f"<p>{TEST_OTP}</p>",
            "status": "ACCEPTED_FOR_DELIVERY",
        }
    )
    assert cleaned["gmail_smtp_app_password"] == "[REDACTED]"
    assert cleaned["text_body"] == "[REDACTED]"
    assert cleaned["html_body"] == "[REDACTED]"
    assert cleaned["status"] == "ACCEPTED_FOR_DELIVERY"
    assert "mysecret" not in redact_string("app_password=mysecret smtp_password=other")

    from app.modules.auth.service import _log_delivery_outcome

    sender = GmailSMTPEmailSender(
        web_origin="http://localhost:3000",
        from_address="sender@example.test",
        username="sender@example.test",
        app_password=TEST_APP_PW,
        smtp_factory=lambda **kw: _FakeSmtp(**kw),
    )
    with caplog.at_level(logging.INFO, logger="mmm.api"):
        res = sender.send_verification_email(
            recipient="private-person@example.test",
            raw_token=TEST_TOKEN,
            raw_otp=TEST_OTP,
        )
        _log_delivery_outcome("email_verification", res)

    assert "ACCEPTED_FOR_DELIVERY" in caplog.text
    assert "private-person@example.test" not in caplog.text
    assert TEST_OTP not in caplog.text
    assert TEST_TOKEN not in caplog.text
    assert "abcdefghijklmnop" not in caplog.text
