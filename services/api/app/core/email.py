"""Provider-neutral email delivery foundation for auth challenges (F1.2.2).

Design notes:
- Raw verification tokens, password-reset tokens, and 6-digit OTPs exist ONLY in
  Python memory during post-commit delivery and are never written to PostgreSQL,
  structured JSON logs, exceptions, or API responses.
- Delivery status explicitly distinguishes `SENT_TO_DEV_SINK` (local terminal),
  `ACCEPTED_FOR_DELIVERY` (SMTP 250 / provider acceptance), and failure states.
  None of these adapters claims confirmed inbox delivery.
- Gmail SMTP uses Python standard-library `smtplib` over port 587 with STARTTLS
  and strict certificate/hostname verification (`ssl.create_default_context()`).
- FastAPI executes synchronous `def` auth endpoints in an AnyIO worker threadpool;
  `send_email_off_loop()` additionally supports future `async def` callers via
  `asyncio.to_thread()` so SMTP I/O never blocks the event loop.
"""

import asyncio
import html
import http.client
import json
import re
import smtplib
import ssl
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage as MimeEmailMessage
from email.utils import formataddr, make_msgid
from typing import Any, Literal, Protocol, TextIO
from urllib.parse import quote, urlsplit

from app.core.config import Settings

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_SAFE_OTP_RE = re.compile(r"^\d{6}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_MAX_PROVIDER_RESPONSE_BYTES = 4096
_MAX_MESSAGE_ID_LENGTH = 256

EmailKind = Literal["email_verification", "password_reset"]
DeliveryStatus = Literal[
    "DISABLED",
    "SENT_TO_DEV_SINK",
    "ACCEPTED_FOR_DELIVERY",
    "FAILED_AUTH",
    "FAILED_CONNECTION",
    "FAILED_TIMEOUT",
    "FAILED_RATE_LIMITED",
    "FAILED_REQUEST_REJECTED",
    "FAILED_RECIPIENT_REJECTED",
    "FAILED_CONFIG",
    "FAILED_UNKNOWN",
]


@dataclass(frozen=True)
class EmailMessage:
    """Provider-neutral outbound transactional email contract (never log bodies)."""

    kind: EmailKind
    recipient: str
    subject: str
    text_body: str
    html_body: str
    reply_to: str | None = None


@dataclass(frozen=True)
class EmailDeliveryResult:
    """Safe, secret-free delivery outcome metadata."""

    provider: str
    status: DeliveryStatus
    accepted: bool
    retryable: bool
    error_code: str | None = None
    message_id: str | None = None


class EmailSender(Protocol):
    """Low-level provider-neutral message submission contract."""

    def send(self, message: EmailMessage) -> EmailDeliveryResult: ...


class AuthEmailSender(Protocol):
    """Auth-layer contract preserving existing verification and reset call sites."""

    def send_verification_email(
        self,
        *,
        recipient: str,
        raw_token: str,
        raw_otp: str | None = None,
    ) -> EmailDeliveryResult | None: ...

    def send_password_reset_email(
        self,
        *,
        recipient: str,
        raw_token: str,
    ) -> EmailDeliveryResult | None: ...


def _clean_header_value(value: str, *, field: str) -> str:
    cleaned = value.strip()
    if not cleaned or _CONTROL_CHARS_RE.search(cleaned):
        raise ValueError(f"{field} contains invalid control characters.")
    return cleaned


def _validate_token(raw_token: str) -> str:
    if not _SAFE_TOKEN_RE.match(raw_token):
        raise ValueError("Token contains invalid characters for email output.")
    return raw_token


def _validate_otp(raw_otp: str | None) -> str | None:
    if raw_otp is not None and not _SAFE_OTP_RE.match(raw_otp):
        raise ValueError("OTP code contains invalid characters for email output.")
    return raw_otp


def _render_html_shell(
    *,
    heading: str,
    intro: str,
    body_html: str,
    security_note: str,
) -> str:
    """Render Make My Marriage editorial HTML email (no external images/assets)."""
    safe_heading = html.escape(heading)
    safe_intro = html.escape(intro)
    safe_note = html.escape(security_note)
    return (
        "<!DOCTYPE html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{safe_heading}</title></head>"
        '<body style="margin:0;padding:24px;background-color:#F5F0E8;'
        "color:#22201F;font-family:'Segoe UI',Arial,sans-serif;\">"
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0"'
        ' style="max-width:520px;margin:0 auto;background:#FFFFFF;'
        'border:1px solid #E3D9CB;border-radius:12px;overflow:hidden;">'
        '<tr><td style="height:4px;background:#541C2B;"></td></tr>'
        '<tr><td style="padding:28px 28px 24px 28px;">'
        '<p style="margin:0 0 8px 0;font-size:11px;letter-spacing:0.18em;'
        'text-transform:uppercase;color:#B49A69;">Make My Marriage</p>'
        f'<h1 style="margin:0 0 12px 0;font-family:Georgia,serif;font-size:26px;'
        f'font-weight:600;color:#22201F;">{safe_heading}</h1>'
        f'<p style="margin:0 0 18px 0;font-size:14px;line-height:1.55;color:#443F3C;">'
        f"{safe_intro}</p>"
        f"{body_html}"
        '<hr style="border:none;border-top:1px solid #E3D9CB;margin:24px 0 16px 0;">'
        f'<p style="margin:0;font-size:12px;line-height:1.5;color:#665F5A;">{safe_note}</p>'
        '<p style="margin:10px 0 0 0;font-size:11px;color:#7C746F;">'
        "This is a transactional account email from Make My Marriage.</p>"
        "</td></tr></table></body></html>"
    )


def build_verification_email_message(
    *,
    web_origin: str,
    recipient: str,
    raw_token: str,
    raw_otp: str | None = None,
) -> EmailMessage:
    """Build combined verification email (link `#token=` + optional 6-digit OTP)."""
    cleaned_recipient = _clean_header_value(recipient, field="Recipient address")
    if "@" not in cleaned_recipient:
        raise ValueError("Recipient address must be a valid email address.")
    origin = _clean_header_value(web_origin, field="Web origin").rstrip("/")
    token = _validate_token(raw_token)
    otp = _validate_otp(raw_otp)

    # OD-A05: URL fragment keeps token out of HTTP GET request lines and proxy logs.
    verify_url = f"{origin}/auth/verify-email#token={quote(token, safe='')}"
    safe_url = html.escape(verify_url, quote=True)

    if otp is not None:
        safe_otp = html.escape(otp)
        text_body = (
            "Thank you for joining Make My Marriage.\n\n"
            "Verify your email address using either option below:\n\n"
            f"Option 1 — Enter this 6-digit code (expires in 10 minutes):\n{otp}\n\n"
            "Option 2 — Open this verification link (expires in 24 hours):\n"
            f"{verify_url}\n\n"
            "Never share this code or link with anyone. If you did not create an "
            "account, you can safely ignore this email."
        )
        body_html = (
            '<div style="background:#F5F0E8;border:1px solid #B49A69;border-radius:10px;'
            'padding:14px 16px;text-align:center;margin:0 0 18px 0;">'
            '<p style="margin:0 0 4px 0;font-size:11px;letter-spacing:0.12em;'
            'text-transform:uppercase;color:#665F5A;">6-Digit Code (10 minutes)</p>'
            f'<p style="margin:0;font-family:monospace;font-size:28px;font-weight:700;'
            f'letter-spacing:0.25em;color:#22201F;">{safe_otp}</p></div>'
            '<p style="margin:0 0 18px 0;text-align:center;">'
            f'<a href="{safe_url}" style="display:inline-block;padding:12px 24px;'
            "background:#541C2B;color:#FAF7F2;text-decoration:none;border-radius:8px;"
            'font-size:14px;font-weight:600;">Verify Email Address</a></p>'
            '<p style="margin:0;font-size:12px;color:#665F5A;">'
            "The verification link expires in 24 hours and can only be used once.</p>"
        )
    else:
        text_body = (
            "Thank you for joining Make My Marriage.\n\n"
            "Open this verification link within 24 hours to activate your account:\n"
            f"{verify_url}\n\n"
            "Never share this link with anyone. If you did not create an account, "
            "you can safely ignore this email."
        )
        body_html = (
            '<p style="margin:0 0 18px 0;text-align:center;">'
            f'<a href="{safe_url}" style="display:inline-block;padding:12px 24px;'
            "background:#541C2B;color:#FAF7F2;text-decoration:none;border-radius:8px;"
            'font-size:14px;font-weight:600;">Verify Email Address</a></p>'
            '<p style="margin:0;font-size:12px;color:#665F5A;">'
            "The verification link expires in 24 hours and can only be used once.</p>"
        )

    return EmailMessage(
        kind="email_verification",
        recipient=cleaned_recipient,
        subject="Verify your Make My Marriage email",
        text_body=text_body,
        html_body=_render_html_shell(
            heading="Verify your email address",
            intro="Use either option below to confirm your email and activate your account.",
            body_html=body_html,
            security_note=(
                "Never share this verification code or link with anyone. "
                "If you did not register, you can safely ignore this email."
            ),
        ),
    )


def build_password_reset_email_message(
    *,
    web_origin: str,
    recipient: str,
    raw_token: str,
) -> EmailMessage:
    """Build single-use password reset email (`#token=` URL fragment, 30m TTL)."""
    cleaned_recipient = _clean_header_value(recipient, field="Recipient address")
    if "@" not in cleaned_recipient:
        raise ValueError("Recipient address must be a valid email address.")
    origin = _clean_header_value(web_origin, field="Web origin").rstrip("/")
    token = _validate_token(raw_token)

    reset_url = f"{origin}/auth/reset-password#token={quote(token, safe='')}"
    safe_url = html.escape(reset_url, quote=True)
    text_body = (
        "We received a request to reset the passphrase for your Make My Marriage account.\n\n"
        "Open this single-use link within 30 minutes to choose a new passphrase:\n"
        f"{reset_url}\n\n"
        "If you did not request a password reset, you can safely ignore this email — "
        "your passphrase has not changed."
    )
    body_html = (
        '<p style="margin:0 0 18px 0;text-align:center;">'
        f'<a href="{safe_url}" style="display:inline-block;padding:12px 24px;'
        "background:#541C2B;color:#FAF7F2;text-decoration:none;border-radius:8px;"
        'font-size:14px;font-weight:600;">Reset Passphrase</a></p>'
        '<p style="margin:0;font-size:12px;color:#665F5A;">'
        "This link expires in 30 minutes and can only be used once.</p>"
    )
    return EmailMessage(
        kind="password_reset",
        recipient=cleaned_recipient,
        subject="Reset your Make My Marriage passphrase",
        text_body=text_body,
        html_body=_render_html_shell(
            heading="Reset your passphrase",
            intro="We received a request to update the passphrase for your account.",
            body_html=body_html,
            security_note=(
                "If you did not request this reset, ignore this email — "
                "your passphrase has not been changed."
            ),
        ),
    )


class _AuthEmailMixin:
    """Shared AuthEmailSender helper delegating to `self.send(EmailMessage)`."""

    _web_origin: str

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        raise NotImplementedError

    def send_verification_email(
        self,
        *,
        recipient: str,
        raw_token: str,
        raw_otp: str | None = None,
    ) -> EmailDeliveryResult:
        message = build_verification_email_message(
            web_origin=self._web_origin,
            recipient=recipient,
            raw_token=raw_token,
            raw_otp=raw_otp,
        )
        return self.send(message)

    def send_password_reset_email(
        self,
        *,
        recipient: str,
        raw_token: str,
    ) -> EmailDeliveryResult:
        message = build_password_reset_email_message(
            web_origin=self._web_origin,
            recipient=recipient,
            raw_token=raw_token,
        )
        return self.send(message)


class DisabledEmailSender:
    """Safe default adapter when no email delivery sink is enabled."""

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        return EmailDeliveryResult(
            provider="disabled",
            status="DISABLED",
            accepted=False,
            retryable=False,
            error_code="EMAIL_DISABLED",
        )

    def send_verification_email(
        self,
        *,
        recipient: str,
        raw_token: str,
        raw_otp: str | None = None,
    ) -> EmailDeliveryResult:
        return EmailDeliveryResult(
            provider="disabled",
            status="DISABLED",
            accepted=False,
            retryable=False,
            error_code="EMAIL_DISABLED",
        )

    def send_password_reset_email(
        self,
        *,
        recipient: str,
        raw_token: str,
    ) -> EmailDeliveryResult:
        return EmailDeliveryResult(
            provider="disabled",
            status="DISABLED",
            accepted=False,
            retryable=False,
            error_code="EMAIL_DISABLED",
        )


class ConsoleDevEmailSender:
    """Local-development-only stdout sink (strictly fail-closed outside dev).

    Writes directly to stdout (bypassing structured `mmm.api` logs).
    Returns `SENT_TO_DEV_SINK` — never claims an email reached a real inbox.
    Raw token-bearing URLs and OTPs must NEVER be pasted into shared screenshots,
    chat transcripts, issues, PRs, or reports.
    """

    def __init__(
        self,
        *,
        app_env: str,
        dev_email_sink_enabled: bool,
        web_origin: str,
        stream: TextIO | None = None,
    ) -> None:
        if app_env != "development" or not dev_email_sink_enabled:
            raise RuntimeError(
                "ConsoleDevEmailSender refused to initialize outside explicitly "
                "enabled local development."
            )
        if _CONTROL_CHARS_RE.search(web_origin):
            raise ValueError("Invalid web origin for ConsoleDevEmailSender.")
        self._web_origin = web_origin.rstrip("/")
        self._stream = stream if stream is not None else sys.stdout

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        cleaned_recipient = _clean_header_value(message.recipient, field="Recipient address")
        cleaned_subject = _clean_header_value(message.subject, field="Subject")
        self._stream.write(
            "\n"
            "[DEV EMAIL SINK - LOCAL ONLY - DO NOT SHARE SCREENSHOTS OR LOGS]\n"
            f"Type: {message.kind}\n"
            f"To: {cleaned_recipient}\n"
            f"Subject: {cleaned_subject}\n"
            f"{message.text_body}\n"
            "[/DEV EMAIL SINK]\n"
        )
        self._stream.flush()
        return EmailDeliveryResult(
            provider="console",
            status="SENT_TO_DEV_SINK",
            accepted=True,
            retryable=False,
        )

    def _emit(
        self,
        *,
        kind: EmailKind,
        recipient: str,
        path: str,
        raw_token: str,
        raw_otp: str | None = None,
        use_fragment: bool = True,
    ) -> EmailDeliveryResult:
        cleaned_recipient = _clean_header_value(recipient, field="Recipient address")
        token = _validate_token(raw_token)
        otp = _validate_otp(raw_otp)

        separator = "#" if use_fragment else "?"
        url = f"{self._web_origin}{path}{separator}token={quote(token, safe='')}"
        otp_line = f"Verification Code (10 min): {otp}\n" if otp is not None else ""
        self._stream.write(
            "\n"
            "[DEV EMAIL SINK - LOCAL ONLY - DO NOT SHARE SCREENSHOTS OR LOGS]\n"
            f"Type: {kind}\n"
            f"To: {cleaned_recipient}\n"
            f"{otp_line}"
            f"Action URL: {url}\n"
            "[/DEV EMAIL SINK]\n"
        )
        self._stream.flush()
        return EmailDeliveryResult(
            provider="console",
            status="SENT_TO_DEV_SINK",
            accepted=True,
            retryable=False,
        )

    def send_verification_email(
        self,
        *,
        recipient: str,
        raw_token: str,
        raw_otp: str | None = None,
    ) -> EmailDeliveryResult:
        # OD-A05: use URL fragment (#token=...) so verification tokens stay out of GET logs.
        return self._emit(
            kind="email_verification",
            recipient=recipient,
            path="/auth/verify-email",
            raw_token=raw_token,
            raw_otp=raw_otp,
            use_fragment=True,
        )

    def send_password_reset_email(
        self,
        *,
        recipient: str,
        raw_token: str,
    ) -> EmailDeliveryResult:
        # OD-04: use URL fragment (#token=...) so reset tokens never hit GET access logs.
        return self._emit(
            kind="password_reset",
            recipient=recipient,
            path="/auth/reset-password",
            raw_token=raw_token,
            use_fragment=True,
        )


SmtpClientFactory = Callable[..., smtplib.SMTP]


class GmailSMTPEmailSender(_AuthEmailMixin):
    """Gmail SMTP adapter using stdlib `smtplib` with STARTTLS on port 587.

    Intended for local development only (no silent fallback to console mode).
    Credentials are never logged or embedded in returned results.
    """

    def __init__(
        self,
        *,
        web_origin: str,
        from_address: str,
        from_name: str = "Make My Marriage",
        host: str = "smtp.gmail.com",
        port: int = 587,
        username: str,
        app_password: str,
        timeout_seconds: float = 10.0,
        smtp_factory: SmtpClientFactory = smtplib.SMTP,
    ) -> None:
        cleaned_host = _clean_header_value(host, field="SMTP host")
        cleaned_from = _clean_header_value(from_address, field="From address")
        cleaned_name = _clean_header_value(from_name, field="From name")
        cleaned_user = _clean_header_value(username, field="SMTP username")
        cleaned_origin = _clean_header_value(web_origin, field="Web origin").rstrip("/")
        # Google displays 16-char App Passwords grouped with spaces; strip whitespace.
        cleaned_password = "".join(app_password.split())

        if "@" not in cleaned_from or "@" not in cleaned_user:
            raise ValueError("Gmail SMTP from_address and username must be valid emails.")
        if not cleaned_password:
            raise ValueError("Gmail SMTP App Password must not be empty.")
        if cleaned_host.lower() == "smtp.gmail.com" and port != 587:
            raise ValueError("Gmail SMTP requires port 587 with STARTTLS.")
        if timeout_seconds <= 0 or timeout_seconds > 60:
            raise ValueError("SMTP timeout must be between 0 and 60 seconds.")

        self._web_origin = cleaned_origin
        self._from_address = cleaned_from
        self._from_name = cleaned_name
        self._host = cleaned_host
        self._port = port
        self._username = cleaned_user
        self._app_password = cleaned_password
        self._timeout_seconds = timeout_seconds
        self._smtp_factory = smtp_factory

    def _build_mime(self, message: EmailMessage) -> tuple[MimeEmailMessage, str]:
        recipient = _clean_header_value(message.recipient, field="Recipient address")
        if "@" not in recipient:
            raise ValueError("Recipient address must be a valid email address.")
        subject = _clean_header_value(message.subject, field="Subject")
        sender_domain = self._from_address.rpartition("@")[2] or "localhost"
        msg_id = make_msgid(domain=sender_domain)

        mime = MimeEmailMessage()
        mime["Message-ID"] = msg_id
        mime["From"] = formataddr((self._from_name, self._from_address))
        mime["To"] = recipient
        mime["Subject"] = subject
        if message.reply_to:
            mime["Reply-To"] = _clean_header_value(message.reply_to, field="Reply-To address")

        mime.set_content(message.text_body)
        mime.add_alternative(message.html_body, subtype="html")
        return mime, msg_id

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        mime, msg_id = self._build_mime(message)
        # Strict certificate & hostname verification enabled by default.
        tls_context = ssl.create_default_context()
        try:
            with self._smtp_factory(
                host=self._host,
                port=self._port,
                timeout=self._timeout_seconds,
            ) as client:
                client.ehlo()
                client.starttls(context=tls_context)
                client.ehlo()
                client.login(self._username, self._app_password)
                client.send_message(mime)
        except smtplib.SMTPAuthenticationError:
            return EmailDeliveryResult(
                provider="gmail_smtp",
                status="FAILED_AUTH",
                accepted=False,
                retryable=False,
                error_code="SMTP_AUTH_FAILED",
            )
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused):
            return EmailDeliveryResult(
                provider="gmail_smtp",
                status="FAILED_RECIPIENT_REJECTED",
                accepted=False,
                retryable=False,
                error_code="SMTP_RECIPIENT_REJECTED",
            )
        except TimeoutError:
            return EmailDeliveryResult(
                provider="gmail_smtp",
                status="FAILED_TIMEOUT",
                accepted=False,
                retryable=True,
                error_code="SMTP_TIMEOUT",
            )
        except (
            ssl.SSLError,
            smtplib.SMTPConnectError,
            smtplib.SMTPServerDisconnected,
            OSError,
        ):
            return EmailDeliveryResult(
                provider="gmail_smtp",
                status="FAILED_CONNECTION",
                accepted=False,
                retryable=True,
                error_code="SMTP_CONNECTION_FAILED",
            )
        except smtplib.SMTPException:
            return EmailDeliveryResult(
                provider="gmail_smtp",
                status="FAILED_UNKNOWN",
                accepted=False,
                retryable=False,
                error_code="SMTP_ERROR",
            )

        # SMTP acceptance (250 OK) is NOT confirmed inbox delivery.
        return EmailDeliveryResult(
            provider="gmail_smtp",
            status="ACCEPTED_FOR_DELIVERY",
            accepted=True,
            retryable=False,
            message_id=msg_id,
        )


class _RedirectBlockedError(Exception):
    """Raised when an HTTP provider attempts a redirect (prevents api-key forwarding)."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Blocks all HTTP redirects so `api-key` headers are never forwarded."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise _RedirectBlockedError()


def _validate_https_api_url(value: str) -> str:
    cleaned = _clean_header_value(value, field="Brevo API URL")
    parsed = urlsplit(cleaned)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Brevo API URL must use https:// with an explicit host.")
    if parsed.username or parsed.password:
        raise ValueError("Brevo API URL must not contain credentials.")
    if parsed.query or parsed.fragment:
        raise ValueError("Brevo API URL must not contain a query or fragment.")
    return cleaned


HttpPostFn = Callable[[urllib.request.Request, float, ssl.SSLContext], tuple[int, bytes]]


def _default_brevo_post(
    request: urllib.request.Request,
    timeout_seconds: float,
    tls_context: ssl.SSLContext,
) -> tuple[int, bytes]:
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=tls_context),
        _NoRedirectHandler(),
    )
    with opener.open(request, timeout=timeout_seconds) as response:
        status = int(getattr(response, "status", response.getcode()))
        body = response.read(_MAX_PROVIDER_RESPONSE_BYTES + 1)
        return status, body


class BrevoEmailSender(_AuthEmailMixin):
    """Brevo transactional email REST adapter using Python stdlib HTTPS.

    Security & delivery invariants:
    - Enforces HTTPS with strict TLS certificate & hostname verification.
    - Disables HTTP redirects so the `api-key` header is never forwarded.
    - Accepts delivery ONLY on 2xx valid JSON responses with a non-empty `messageId`.
    - Never retries automatically and marks ambiguous outcomes `retryable=False`.
    - Never logs or exposes API keys, provider error bodies, recipients, or message bodies.
    """

    def __init__(
        self,
        *,
        web_origin: str,
        from_address: str,
        from_name: str = "Make My Marriage",
        api_key: str,
        api_url: str = "https://api.brevo.com/v3/smtp/email",
        timeout_seconds: float = 10.0,
        http_post: HttpPostFn = _default_brevo_post,
    ) -> None:
        cleaned_origin = _clean_header_value(web_origin, field="Web origin").rstrip("/")
        cleaned_from = _clean_header_value(from_address, field="From address")
        cleaned_name = _clean_header_value(from_name, field="From name")
        cleaned_url = _validate_https_api_url(api_url)
        cleaned_key = api_key.strip()

        if "@" not in cleaned_from:
            raise ValueError("Brevo from_address must be a valid email address.")
        if not cleaned_key or any(
            ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned_key
        ):
            raise ValueError("Brevo API key must be non-empty without whitespace or control chars.")
        if timeout_seconds <= 0 or timeout_seconds > 60:
            raise ValueError("Email timeout must be between 0 and 60 seconds.")

        self._web_origin = cleaned_origin
        self._from_address = cleaned_from
        self._from_name = cleaned_name
        self._api_url = cleaned_url
        self._api_key = cleaned_key
        self._timeout_seconds = timeout_seconds
        self._http_post = http_post

    def _build_request(self, message: EmailMessage) -> urllib.request.Request:
        recipient = _clean_header_value(message.recipient, field="Recipient address")
        if "@" not in recipient:
            raise ValueError("Recipient address must be a valid email address.")
        subject = _clean_header_value(message.subject, field="Subject")

        payload: dict[str, Any] = {
            "sender": {"name": self._from_name, "email": self._from_address},
            "to": [{"email": recipient}],
            "subject": subject,
            "textContent": message.text_body,
            "htmlContent": message.html_body,
        }
        if message.reply_to:
            reply_to = _clean_header_value(message.reply_to, field="Reply-To address")
            if "@" not in reply_to:
                raise ValueError("Reply-To address must be a valid email address.")
            payload["replyTo"] = {"email": reply_to}

        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return urllib.request.Request(
            url=self._api_url,
            data=body,
            method="POST",
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json; charset=utf-8",
                "api-key": self._api_key,
            },
        )

    @staticmethod
    def _parse_message_id(raw_body: bytes) -> str | None:
        if not raw_body or len(raw_body) > _MAX_PROVIDER_RESPONSE_BYTES:
            return None
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        if not isinstance(parsed, dict):
            return None
        message_id = parsed.get("messageId")
        if not isinstance(message_id, str):
            return None
        cleaned = message_id.strip()
        if (
            not cleaned
            or len(cleaned) > _MAX_MESSAGE_ID_LENGTH
            or _CONTROL_CHARS_RE.search(cleaned)
        ):
            return None
        return cleaned

    @staticmethod
    def _classify_http_status(status_code: int) -> EmailDeliveryResult:
        if 300 <= status_code < 400:
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_CONNECTION",
                accepted=False,
                retryable=False,
                error_code="BREVO_REDIRECT_BLOCKED",
            )
        if status_code in {401, 403}:
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_AUTH",
                accepted=False,
                retryable=False,
                error_code="BREVO_AUTH_FAILED",
            )
        if status_code == 402:
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_REQUEST_REJECTED",
                accepted=False,
                retryable=False,
                error_code="BREVO_QUOTA_EXHAUSTED",
            )
        if status_code == 429:
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_RATE_LIMITED",
                accepted=False,
                retryable=True,
                error_code="BREVO_RATE_LIMITED",
            )
        if 400 <= status_code < 500:
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_REQUEST_REJECTED",
                accepted=False,
                retryable=False,
                error_code="BREVO_REQUEST_REJECTED",
            )
        if 500 <= status_code < 600:
            # Ambiguous outcome: server may have queued before returning 5xx.
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_CONNECTION",
                accepted=False,
                retryable=False,
                error_code="BREVO_SERVER_ERROR",
            )
        return EmailDeliveryResult(
            provider="brevo",
            status="FAILED_UNKNOWN",
            accepted=False,
            retryable=False,
            error_code="BREVO_ERROR",
        )

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        request = self._build_request(message)
        # Strict certificate & hostname verification enabled by default.
        tls_context = ssl.create_default_context()
        try:
            status_code, raw_body = self._http_post(request, self._timeout_seconds, tls_context)
        except _RedirectBlockedError:
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_CONNECTION",
                accepted=False,
                retryable=False,
                error_code="BREVO_REDIRECT_BLOCKED",
            )
        except urllib.error.HTTPError as exc:
            try:
                status_code = int(exc.code)
            finally:
                # Discard provider error body without reading, logging, or exposing it.
                exc.close()
            return self._classify_http_status(status_code)
        except TimeoutError:
            # Ambiguous outcome: never auto-retry.
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_TIMEOUT",
                accepted=False,
                retryable=False,
                error_code="BREVO_TIMEOUT",
            )
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                return EmailDeliveryResult(
                    provider="brevo",
                    status="FAILED_TIMEOUT",
                    accepted=False,
                    retryable=False,
                    error_code="BREVO_TIMEOUT",
                )
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_CONNECTION",
                accepted=False,
                retryable=False,
                error_code="BREVO_CONNECTION_FAILED",
            )
        except (ssl.SSLError, http.client.HTTPException, OSError):
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_CONNECTION",
                accepted=False,
                retryable=False,
                error_code="BREVO_CONNECTION_FAILED",
            )

        if not (200 <= status_code < 300):
            return self._classify_http_status(status_code)

        message_id = self._parse_message_id(raw_body)
        if message_id is None:
            # Ambiguous 2xx response without valid JSON/messageId: reject acceptance.
            return EmailDeliveryResult(
                provider="brevo",
                status="FAILED_UNKNOWN",
                accepted=False,
                retryable=False,
                error_code="BREVO_INVALID_RESPONSE",
            )

        # Brevo API acceptance (2xx + messageId) is NOT confirmed inbox delivery.
        return EmailDeliveryResult(
            provider="brevo",
            status="ACCEPTED_FOR_DELIVERY",
            accepted=True,
            retryable=False,
            message_id=message_id,
        )


async def send_email_off_loop(
    sender: EmailSender,
    message: EmailMessage,
) -> EmailDeliveryResult:
    """Run synchronous SMTP/email submission off the FastAPI asyncio event loop."""
    return await asyncio.to_thread(sender.send, message)


@dataclass(frozen=True)
class CapturedEmail:
    kind: str
    recipient: str
    raw_token: str
    raw_otp: str | None = None


class InMemoryEmailSink:
    """Test-only adapter verifying `should_send=True -> 1 send`, `False -> 0 sends`."""

    def __init__(self) -> None:
        self.messages: list[CapturedEmail] = []
        self.rendered_messages: list[EmailMessage] = []

    def send(self, message: EmailMessage) -> EmailDeliveryResult:
        self.rendered_messages.append(message)
        return EmailDeliveryResult(
            provider="memory",
            status="SENT_TO_DEV_SINK",
            accepted=True,
            retryable=False,
        )

    def send_verification_email(
        self,
        *,
        recipient: str,
        raw_token: str,
        raw_otp: str | None = None,
    ) -> EmailDeliveryResult:
        self.messages.append(
            CapturedEmail(
                kind="email_verification",
                recipient=recipient,
                raw_token=raw_token,
                raw_otp=raw_otp,
            )
        )
        return EmailDeliveryResult(
            provider="memory",
            status="SENT_TO_DEV_SINK",
            accepted=True,
            retryable=False,
        )

    def send_password_reset_email(
        self,
        *,
        recipient: str,
        raw_token: str,
    ) -> EmailDeliveryResult:
        self.messages.append(
            CapturedEmail(kind="password_reset", recipient=recipient, raw_token=raw_token)
        )
        return EmailDeliveryResult(
            provider="memory",
            status="SENT_TO_DEV_SINK",
            accepted=True,
            retryable=False,
        )


def build_email_sender(settings: Settings) -> AuthEmailSender:
    """Construct the configured email adapter cleanly (never falls back to console)."""
    if settings.email_adapter == "disabled":
        return DisabledEmailSender()
    if settings.email_adapter == "console":
        return ConsoleDevEmailSender(
            app_env=settings.app_env,
            dev_email_sink_enabled=settings.dev_email_sink_enabled,
            web_origin=settings.web_origin,
        )
    if settings.email_adapter == "gmail_smtp":
        from_addr = (settings.email_from_address or "").strip()
        username = (settings.gmail_smtp_username or "").strip()
        app_password = (
            settings.gmail_smtp_app_password.get_secret_value()
            if settings.gmail_smtp_app_password is not None
            else ""
        )
        if not from_addr or not username or not "".join(app_password.split()):
            raise RuntimeError("Gmail SMTP configuration is incomplete.")
        return GmailSMTPEmailSender(
            web_origin=settings.web_origin,
            from_address=from_addr,
            from_name=settings.email_from_name,
            host=settings.gmail_smtp_host,
            port=settings.gmail_smtp_port,
            username=username,
            app_password=app_password,
            timeout_seconds=settings.email_smtp_timeout_seconds,
        )
    if settings.email_adapter == "brevo":
        from_addr = (settings.email_from_address or "").strip()
        api_key = (
            settings.brevo_api_key.get_secret_value() if settings.brevo_api_key is not None else ""
        )
        if not from_addr or not api_key.strip():
            raise RuntimeError("Brevo email adapter configuration is incomplete.")
        return BrevoEmailSender(
            web_origin=settings.web_origin,
            from_address=from_addr,
            from_name=settings.email_from_name,
            api_key=api_key,
            api_url=settings.brevo_api_url,
            timeout_seconds=settings.email_timeout_seconds,
        )
    raise RuntimeError(f"Unsupported email adapter: {settings.email_adapter!r}")
