"""
email_event.py - Email 平台的消息事件
"""

from astrbot.core.platform.astr_message_event import AstrMessageEvent
from astrbot.core.platform.astrbot_message import AstrBotMessage
from astrbot.core.platform.platform_metadata import PlatformMetadata
from astrbot.api.platform import Platform


class EmailMessageEvent(AstrMessageEvent):
    """Email 平台的自定义消息事件。

    继承自 AstrMessageEvent，主要扩展了邮件特有的回复能力：
    通过 SMTP 发送纯文本 / HTML 回复邮件。
    """

    def __init__(
        self,
        message_str: str,
        message_obj: AstrBotMessage,
        platform_meta: PlatformMetadata,
        session_id: str,
        adapter_instance: Platform,
    ):
        super().__init__(message_str, message_obj, platform_meta, session_id)
        self.adapter_instance = adapter_instance
        """持有适配器实例引用，以便在事件处理流程中直接调用 send_by_session"""

    async def send(self, message_chain):
        """发送消息到 Email 平台。

        将 MessageChain 转换为纯文本，然后调用适配器的 send_by_session 方法。
        """
        plain_texts = []
        for comp in message_chain:
            if hasattr(comp, "text"):
                plain_texts.append(comp.text)
            elif hasattr(comp, "url"):
                plain_texts.append(f"[图片: {comp.url}]")

        text = "".join(plain_texts)
        if text.strip():
            await self.adapter_instance.send_by_session(
                self.session,
                message_chain,
            )
