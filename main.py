"""
astrbot_plugin_email_adapter - Email 邮件适配器插件入口
通过 IMAP/SMTP 实现邮箱收发消息，与 AstrBot 进行对话。
"""

from astrbot.api.star import Context, Star, register


@register(
    name="astrbot_plugin_email_adapter",
    author="AstrBot Community",
    desc="Email 邮件消息平台适配器，支持 IMAP 接收 + SMTP 发送，让 AstrBot 能用邮箱聊天。",
    version="0.1.0",
)
class EmailAdapterPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)

        # 导入适配器类，触发 @register_platform_adapter 装饰器注册
        from .email_adapter import EmailPlatformAdapter  # noqa: F401

        self.logger.info(
            "Email Adapter Plugin 已加载。请在 AstrBot WebUI 中添加 email 平台并配置。"
        )
