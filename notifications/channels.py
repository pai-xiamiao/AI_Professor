from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Any, Dict, List, Optional

from . import keychain


SERVERCHAN_ACCOUNT = "serverchan-sendkey"
GMAIL_CLIENT_ACCOUNT = "gmail-oauth-client"
GMAIL_TOKEN_ACCOUNT = "gmail-oauth-token"


class ChannelError(RuntimeError):
    pass


@dataclass(frozen=True)
class SentEmail:
    message_id: str
    thread_id: str
    rfc_message_id: Optional[str]


@dataclass(frozen=True)
class IncomingEmail:
    message_id: str
    thread_id: str
    body: str


class ServerChan:
    def __init__(self, timeout_seconds: int = 10):
        self.timeout_seconds = timeout_seconds

    @property
    def configured(self) -> bool:
        return bool(keychain.get_secret(SERVERCHAN_ACCOUNT))

    def send(self, title: str, body: str) -> None:
        sendkey = keychain.get_secret(SERVERCHAN_ACCOUNT)
        if not sendkey:
            raise ChannelError("Server酱 SendKey 尚未配置")
        endpoint = f"https://sctapi.ftqq.com/{urllib.parse.quote(sendkey)}.send"
        data = urllib.parse.urlencode({"title": title, "desp": body}).encode("utf-8")
        request = urllib.request.Request(endpoint, data=data, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise ChannelError(f"Server酱请求失败：{type(exc).__name__}") from exc
        if int(payload.get("code", -1)) != 0:
            raise ChannelError(f"Server酱返回错误码：{payload.get('code')}")


def _google_imports() -> Dict[str, Any]:
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as exc:  # pragma: no cover - depends on local install
        raise ChannelError(
            "缺少 Gmail 依赖；请先安装 requirements.txt"
        ) from exc
    return {
        "Credentials": Credentials,
        "Request": Request,
        "InstalledAppFlow": InstalledAppFlow,
        "build": build,
    }


class GmailChannel:
    SCOPES = [
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.readonly",
    ]

    def __init__(self, sender: str, recipient: str):
        self.sender = sender
        self.recipient = recipient

    @property
    def configured(self) -> bool:
        return bool(keychain.get_secret(GMAIL_CLIENT_ACCOUNT)) and bool(
            keychain.get_secret(GMAIL_TOKEN_ACCOUNT)
        )

    @classmethod
    def authorize(cls, client_config_json: str) -> str:
        imports = _google_imports()
        config = json.loads(client_config_json)
        flow = imports["InstalledAppFlow"].from_client_config(config, cls.SCOPES)
        credentials = flow.run_local_server(port=0, access_type="offline", prompt="consent")
        return credentials.to_json()

    def _service(self) -> Any:
        imports = _google_imports()
        token_json = keychain.get_secret(GMAIL_TOKEN_ACCOUNT)
        if not token_json:
            raise ChannelError("Gmail 尚未授权")
        credentials = imports["Credentials"].from_authorized_user_info(
            json.loads(token_json), self.SCOPES
        )
        if credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(imports["Request"]())
            except Exception as exc:
                raise ChannelError("Gmail OAuth 刷新失败，需要重新授权") from exc
            keychain.set_secret(GMAIL_TOKEN_ACCOUNT, credentials.to_json())
        if not credentials.valid:
            raise ChannelError("Gmail OAuth 凭据无效，需要重新授权")
        return imports["build"]("gmail", "v1", credentials=credentials, cache_discovery=False)

    def send(
        self,
        subject: str,
        body: str,
        thread_id: Optional[str] = None,
        in_reply_to: Optional[str] = None,
    ) -> SentEmail:
        message = EmailMessage()
        message["To"] = self.recipient
        message["From"] = self.sender
        message["Subject"] = subject
        if in_reply_to:
            message["In-Reply-To"] = in_reply_to
            message["References"] = in_reply_to
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        payload: Dict[str, Any] = {"raw": raw}
        if thread_id:
            payload["threadId"] = thread_id
        try:
            service = self._service()
            sent = service.users().messages().send(userId="me", body=payload).execute()
            metadata = (
                service.users()
                .messages()
                .get(
                    userId="me",
                    id=sent["id"],
                    format="metadata",
                    metadataHeaders=["Message-ID"],
                )
                .execute()
            )
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError(f"Gmail 发送失败：{type(exc).__name__}") from exc
        headers = metadata.get("payload", {}).get("headers", [])
        rfc_id = next(
            (item.get("value") for item in headers if item.get("name", "").lower() == "message-id"),
            None,
        )
        return SentEmail(sent["id"], sent["threadId"], rfc_id)

    def replies(self, thread_id: str) -> List[IncomingEmail]:
        try:
            service = self._service()
            thread = (
                service.users()
                .threads()
                .get(userId="me", id=thread_id, format="full")
                .execute()
            )
        except ChannelError:
            raise
        except Exception as exc:
            raise ChannelError(f"Gmail 回复读取失败：{type(exc).__name__}") from exc

        incoming: List[IncomingEmail] = []
        for message in thread.get("messages", []):
            headers = {
                item.get("name", "").lower(): item.get("value", "")
                for item in message.get("payload", {}).get("headers", [])
            }
            if self.recipient.lower() not in headers.get("from", "").lower():
                continue
            body = self._plain_body(message.get("payload", {}))
            incoming.append(
                IncomingEmail(message["id"], message["threadId"], body)
            )
        return incoming

    @classmethod
    def _plain_body(cls, payload: Dict[str, Any]) -> str:
        if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
            encoded = payload["body"]["data"]
            return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode(
                "utf-8", errors="replace"
            )
        for part in payload.get("parts", []):
            value = cls._plain_body(part)
            if value:
                return value
        return ""

