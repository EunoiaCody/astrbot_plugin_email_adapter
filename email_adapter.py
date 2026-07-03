"""
email_adapter.py - Email 消息平台适配器核心实现

基于 IMAP IDLE 实时监听收件箱，SMTP 发送回复。
支持 Gmail、QQ邮箱、163邮箱、Outlook 等主流邮箱服务。

遵循 AstrBot 官方 Platform 适配器规范。
"""

from __future__ import annotations

import asyncio
import email
import email.header
import email.utils
import time
import traceback
import uuid
from dataclasses import dataclass
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional

import aioimaplib
import aiosmtplib
from bs4 import BeautifulSoup

from astrbot import logger
from astrbot.api.event import MessageChain
from astrbot.api.message_components import Image, Plain
from astrbot.api.platform import (
    AstrBotMessage,
    MessageMember,
    MessageType,
    Platform,
    PlatformMetadata,
    register_platform_adapter,
)
from astrbot.core.platform.message_session import MessageSession as MessageSesion
from astrbot.core.platform.platform import PlatformStatus

from .email_event import EmailMessageEvent

# ══════════════════════════════════════════════════════════════════════
# 预置邮箱配置
# ══════════════════════════════════════════════════════════════════════

PRESETS: dict[str, dict] = {
    "gmail": {
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
    },
    "qq": {
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "smtp_host": "smtp.qq.com",
        "smtp_port": 587,
    },
    "163": {
        "imap_host": "imap.163.com",
        "imap_port": 993,
        "smtp_host": "smtp.163.com",
        "smtp_port": 465,
    },
    "outlook": {
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
    },
    "custom": {
        "imap_host": "",
        "imap_port": 993,
        "smtp_host": "",
        "smtp_port": 587,
    },
}

DEFAULT_CONFIG_TMPL = {
    "email_preset": "gmail",
    "email_address": "your_email@gmail.com",
    "email_password": "YOUR_APP_PASSWORD_OR_PASSWORD",
    "imap_host": "",
    "imap_port": 993,
    "smtp_host": "",
    "smtp_port": 587,
    "use_tls": True,
    "reply_mode": "whitelist",
    "allow_from": [],
    "check_interval_minutes": 0,
    "reply_prefix": "",
    "signature": "",
    "enable_html_reply": True,
}

# ══════════════════════════════════════════════════════════════════════
# 邮件原文缓存（用于构造回复的 In-Reply-To / References 头）
# ══════════════════════════════════════════════════════════════════════

@dataclass
class CachedEmail:
    message_id: str
    subject: str
    from_addr: str
    to_addr: str
    date: str


_cached_emails: dict[str, CachedEmail] = {}
_MAX_CACHE = 500


def _cache_put(key: str, val: CachedEmail) -> None:
    _cached_emails[key] = val
    while len(_cached_emails) > _MAX_CACHE:
        oldest = next(iter(_cached_emails))
        del _cached_emails[oldest]


def _cache_get(key: str) -> Optional[CachedEmail]:
    return _cached_emails.get(key)


# ══════════════════════════════════════════════════════════════════════
# 工具函数
# ══════════════════════════════════════════════════════════════════════

def _html_to_text(html: str) -> str:
    """将 HTML 转为纯文本。"""
    try:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "head"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return "\n".join(lines)
    except Exception:
        return html


def _decode_header(value: str) -> str:
    """解码 RFC 2047 编码的邮件头。"""
    if not value:
        return ""
    decoded_parts = email.header.decode_header(value)
    result = []
    for part, charset in decoded_parts:
        if isinstance(part, bytes):
            try:
                result.append(part.decode(charset or "utf-8", errors="replace"))
            except Exception:
                result.append(part.decode("utf-8", errors="replace"))
        else:
            result.append(str(part))
    return "".join(result)


# ══════════════════════════════════════════════════════════════════════
# 平台适配器
# ══════════════════════════════════════════════════════════════════════

@register_platform_adapter(
    "email",
    "Email 邮件适配器 — 通过 IMAP/SMTP 让 AstrBot 通过邮箱收发消息",
    default_config_tmpl=DEFAULT_CONFIG_TMPL,
    support_streaming_message=False,
)
class EmailPlatformAdapter(Platform):
    """Email 消息平台适配器。

    通过 IMAP IDLE 实时监听邮箱中新邮件，解析后投递给 AstrBot；
    通过 SMTP 发送回复邮件。
    """

    def __init__(
        self,
        platform_config: dict,
        platform_settings: dict,
        event_queue: asyncio.Queue,
    ) -> None:
        super().__init__(platform_config, event_queue)
        self.config: dict = {**DEFAULT_CONFIG_TMPL, **platform_config}
        self.settings: dict = platform_settings

        # 应用 preset
        preset_name = self.config.get("email_preset", "custom")
        preset = PRESETS.get(preset_name, PRESETS["custom"])
        for key in ("imap_host", "imap_port", "smtp_host", "smtp_port"):
            if not self.config.get(key):
                self.config[key] = preset.get(key, "")

        # 实例 ID
        instance_id = self.config.get("id") or f"email_{uuid.uuid4().hex[:8]}"
        self._metadata = PlatformMetadata(
            name="email",
            description="Email 邮件适配器",
            id=instance_id,
        )

        # 运行时
        self._imap: Optional[aioimaplib.IMAP4_SSL] = None
        self._stop_event = asyncio.Event()
        self._allow_all, self._allowed_senders = self._parse_allow_from()

        logger.info(
            f"[Email] 适配器 '{instance_id}' 初始化: "
            f"邮箱={self.config['email_address']}, "
            f"IMAP={self.config['imap_host']}:{self.config['imap_port']}, "
            f"SMTP={self.config['smtp_host']}:{self.config['smtp_port']}"
        )

    # ── 元数据 ──

    def meta(self) -> PlatformMetadata:
        return self._metadata

    # ── 白名单 ──

    def _parse_allow_from(self) -> tuple[bool, set]:
        """解析回复模式和白名单。

        reply_mode:
          - "all": 允许所有人
          - "whitelist": 仅允许 allow_from 列表中的邮箱（默认）
        """
        mode = self.config.get("reply_mode", "whitelist")
        if mode == "all":
            logger.info("[Email] 回复模式: 允许所有人")
            return True, set()

        # whitelist 模式
        allow = self.config.get("allow_from", [])
        if isinstance(allow, str):
            allow = [allow]
        allowed = {a.strip().lower() for a in allow if a and a.strip()}
        logger.info(f"[Email] 回复模式: 白名单 (共 {len(allowed)} 个邮箱)")
        return False, allowed

    def _is_allowed(self, from_addr: str) -> bool:
        if self._allow_all:
            return True
        return from_addr.strip().lower() in self._allowed_senders

    # ── 运行循环 ──

    async def run(self) -> None:
        """启动 IMAP 监听循环。"""
        self.status = PlatformStatus.RUNNING
        logger.info(f"[Email] 适配器 '{self._metadata.id}' 启动...")

        try:
            await self._connect_imap()
        except Exception as exc:
            logger.error(f"[Email] IMAP 连接失败: {exc}\n{traceback.format_exc()}")
            self.record_error(f"IMAP 连接失败: {exc}")
            self.status = PlatformStatus.ERROR
            return

        # 主循环
        while not self._stop_event.is_set():
            try:
                await self._idle_cycle()
            except asyncio.CancelledError:
                break
            except (aioimaplib.AioImapException, ConnectionError, OSError) as exc:
                logger.warning(f"[Email] 连接异常: {exc}，5 秒后重连...")
                await self._disconnect_imap()
                await asyncio.sleep(5)
                try:
                    await self._connect_imap()
                    self.clear_errors()
                except Exception as re_exc:
                    logger.error(f"[Email] 重连失败: {re_exc}")
                    self.record_error(f"重连失败: {re_exc}")
                    await asyncio.sleep(15)
            except Exception as exc:
                logger.error(f"[Email] 运行异常: {exc}\n{traceback.format_exc()}")
                self.record_error(f"运行异常: {exc}")
                await asyncio.sleep(30)

        await self._disconnect_imap()
        logger.info(f"[Email] 适配器 '{self._metadata.id}' 已停止。")

    async def terminate(self) -> None:
        self._stop_event.set()
        await self._disconnect_imap()
        self.status = PlatformStatus.STOPPED

    # ── IMAP 连接 ──

    async def _connect_imap(self) -> None:
        host = self.config["imap_host"]
        port = int(self.config["imap_port"])
        email_addr = self.config["email_address"]
        password = self.config["email_password"]

        logger.info(f"[Email] 连接 IMAP: {host}:{port}")
        self._imap = aioimaplib.IMAP4_SSL(host=host, port=port, timeout=30)
        await self._imap.wait_hello_from_server()

        resp = await self._imap.login(email_addr, password)
        if resp.result != "OK":
            raise Exception(f"IMAP 登录失败: {resp}")

        resp = await self._imap.select("INBOX")
        if resp.result != "OK":
            raise Exception(f"IMAP SELECT INBOX 失败: {resp}")

        # 先处理存量未读
        await self._process_unseen()

        logger.info(f"[Email] IMAP 连接成功，进入 IDLE 监听。")

    async def _disconnect_imap(self) -> None:
        if self._imap is None:
            return
        try:
            if self._imap.has_pending_idle():
                self._imap.idle_done()
        except Exception:
            pass
        try:
            await self._imap.close()
        except Exception:
            pass
        try:
            await self._imap.logout()
        except Exception:
            pass
        self._imap = None

    # ── IDLE 循环（aioimaplib 2.x API） ──

    async def _idle_cycle(self) -> None:
        """一轮 IDLE 循环：
        1. 发送 IDLE 命令
        2. 等待 push（新邮件通知）或超时
        3. 发送 DONE 退出 IDLE
        4. 处理新邮件
        """
        if self._imap is None or self._stop_event.is_set():
            return

        # 进入 IDLE
        await self._imap.idle()

        try:
            # 等待服务器推送（新邮件通知），默认 60 秒超时
            resp = await self._imap.wait_server_push(timeout=60)
        except asyncio.TimeoutError:
            resp = None
        finally:
            # 退出 IDLE 模式
            if self._imap.has_pending_idle():
                self._imap.idle_done()

        # 收到推送或超时后，检查新邮件
        await self._process_unseen()

    # ── 邮件处理 ──

    async def _process_unseen(self) -> None:
        """获取所有 UNSEEN 邮件并逐封处理（最多 10 封）。"""
        if self._imap is None:
            return
        try:
            resp = await self._imap.search("UNSEEN")
            if resp.result != "OK" or not resp.lines or not resp.lines[0]:
                return

            uids = resp.lines[0].split()
            if not uids:
                return
            uids = uids[:10]

            # 批量 fetch
            uid_str = b",".join(uids).decode()
            fetch_resp = await self._imap.fetch(uid_str, "(BODY.PEEK[])")
            if fetch_resp.result != "OK":
                return

            # 解析 fetch 结果：每封邮件占 2 行（FETCH 行 + 邮件体行）
            lines = fetch_resp.lines
            idx = 0
            while idx < len(lines):
                line = lines[idx]
                if isinstance(line, bytes) and line.startswith(b"* ") and b"FETCH" in line:
                    idx += 1
                    if idx < len(lines):
                        raw = lines[idx]
                        if isinstance(raw, bytes) and raw.strip() != b")":
                            await self._handle_raw_email(raw)
                idx += 1

        except Exception as exc:
            logger.debug(f"[Email] 检查 UNSEEN 出错: {exc}")

    async def _handle_raw_email(self, raw_bytes: bytes) -> None:
        """解析一封原始邮件，构造 AstrBotMessage 并提交事件。"""
        try:
            msg = email.message_from_bytes(raw_bytes)

            from_raw = msg.get("From", "")
            from_addr = email.utils.parseaddr(from_raw)[1] or from_raw
            from_name = email.utils.parseaddr(from_raw)[0] or from_addr
            subject = _decode_header(msg.get("Subject", ""))
            msg_id = (msg.get("Message-ID") or "").strip()

            if not from_addr:
                return

            # 白名单
            if not self._is_allowed(from_addr):
                logger.info(f"[Email] 忽略非白名单发件人: {from_addr}")
                return

            text_body = self._extract_body(msg)
            images = self._extract_images(msg)

            if not text_body and not images:
                return

            # 构造 AstrBotMessage
            abm = AstrBotMessage()
            abm.type = MessageType.FRIEND_MESSAGE
            abm.self_id = self._metadata.id
            abm.session_id = from_addr.lower()
            abm.message_id = msg_id or uuid.uuid4().hex
            abm.sender = MessageMember(user_id=from_addr, nickname=from_name)
            abm.message_str = text_body or "[图片]"
            abm.raw_message = None
            abm.timestamp = int(time.time())

            chain = []
            if text_body:
                chain.append(Plain(text=text_body))
            for img_path in images:
                chain.append(Image(file=img_path))
            abm.message = chain

            # 缓存
            _cache_put(
                from_addr.lower(),
                CachedEmail(
                    message_id=msg_id,
                    subject=subject,
                    from_addr=from_addr,
                    to_addr=msg.get("To", ""),
                    date=msg.get("Date", ""),
                ),
            )

            # 提交事件
            event = EmailMessageEvent(
                message_str=abm.message_str,
                message_obj=abm,
                platform_meta=self._metadata,
                session_id=abm.session_id,
                adapter_instance=self,
            )
            self.commit_event(event)

            logger.info(
                f"[Email] 收到 from={from_addr} "
                f"subject={subject[:50]} len={len(text_body) if text_body else 0}"
            )

        except Exception as exc:
            logger.error(f"[Email] 解析邮件失败: {exc}\n{traceback.format_exc()}")

    def _extract_body(self, msg: email.message.Message) -> str:
        """提取邮件正文（text/plain 优先，其次 text/html 转纯文本）。"""
        texts = []
        htmls = []

        for part in msg.walk():
            disp = str(part.get("Content-Disposition", "")).lower()
            if "attachment" in disp:
                continue
            ct = part.get_content_type()
            try:
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                charset = part.get_content_charset() or "utf-8"
                decoded = payload.decode(charset, errors="replace")
                if ct == "text/plain":
                    texts.append(decoded)
                elif ct == "text/html":
                    htmls.append(decoded)
            except Exception:
                continue

        if texts:
            return "\n".join(texts).strip()
        if htmls:
            return _html_to_text("\n".join(htmls)).strip()
        return ""

    def _extract_images(self, msg: email.message.Message) -> list[str]:
        """提取图片附件到临时目录。"""
        import tempfile

        images = []
        tmp_dir = Path(tempfile.gettempdir()) / "astrbot_email_images"
        tmp_dir.mkdir(parents=True, exist_ok=True)

        for part in msg.walk():
            if part.get_content_maintype() != "image":
                continue
            try:
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                filename = part.get_filename()
                if not filename:
                    ext = part.get_content_subtype() or "png"
                    filename = f"img_{uuid.uuid4().hex[:8]}.{ext}"
                path = tmp_dir / filename
                path.write_bytes(payload)
                images.append(str(path))
            except Exception:
                continue
        return images

    # ── 发送消息 ──

    async def send_by_session(
        self,
        session: MessageSesion,
        message_chain: MessageChain,
    ) -> None:
        """通过 SMTP 发送回复邮件。

        session.session_id 即为收件人邮箱地址。
        """
        recipient = session.session_id
        if not recipient or "@" not in recipient:
            logger.warning(f"[Email] 无效收件人: {recipient}")
            return

        # 提取纯文本
        texts = []
        for comp in message_chain:
            if hasattr(comp, "text"):
                texts.append(comp.text)
            elif hasattr(comp, "url"):
                texts.append(f"\n[图片: {comp.url}]\n")
        body = "".join(texts)
        if not body.strip():
            return

        # 前缀 & 签名
        prefix = self.config.get("reply_prefix", "").strip()
        sig = self.config.get("signature", "").strip()
        if prefix:
            body = f"{prefix}\n\n{body}"
        if sig:
            body = f"{body}\n\n-- \n{sig}"

        # 引用头
        cached = _cache_get(recipient.lower())
        in_reply = cached.message_id if cached else ""

        # 主题
        if cached and cached.subject:
            orig = cached.subject
            subj = orig if orig.lower().startswith("re:") else f"Re: {orig}"
        else:
            subj = "Re: AstrBot 回复"

        try:
            await self._smtp_send(
                to=recipient,
                subject=subj,
                body=body,
                in_reply_to=in_reply,
                references=in_reply,
            )
            logger.info(f"[Email] 已发送回复 to={recipient}")
        except Exception as exc:
            logger.error(
                f"[Email] 发送失败 to={recipient}: {exc}\n{traceback.format_exc()}"
            )

    async def _smtp_send(
        self,
        to: str,
        subject: str,
        body: str,
        in_reply_to: str = "",
        references: str = "",
    ) -> None:
        host = self.config["smtp_host"]
        port = int(self.config["smtp_port"])
        use_tls = bool(self.config.get("use_tls", True))
        from_addr = self.config["email_address"]
        password = self.config["email_password"]
        enable_html = bool(self.config.get("enable_html_reply", True))

        # MIME
        msg = MIMEMultipart("alternative") if enable_html else MIMEMultipart()
        msg["From"] = from_addr
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = email.utils.formatdate(localtime=True)
        msg["Message-ID"] = f"<astrbot.{uuid.uuid4().hex}@{from_addr.split('@')[-1]}>"
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
        if references:
            msg["References"] = references

        msg.attach(MIMEText(body, "plain", "utf-8"))
        if enable_html:
            html = (
                "<html><body>"
                f"<pre style='white-space:pre-wrap;font-family:inherit;'>{body}</pre>"
                "</body></html>"
            )
            msg.attach(MIMEText(html, "html", "utf-8"))

        # SMTP
        use_ssl = port == 465
        smtp = aiosmtplib.SMTP(hostname=host, port=port, use_tls=use_ssl)
        async with smtp:
            if not use_ssl and use_tls:
                await smtp.starttls()
            await smtp.login(from_addr, password)
            await smtp.send_message(msg)
