"""飞书 IM / 通讯录客户端。

和 app/feishu.py 区分：那个读写多维表格，这个以应用身份做两件事——
往群发交互卡片（im/v1/messages）和按 union_id 查当前应用下的 open_id
（contact/v3/users）。两者共用同一套应用凭证与令牌缓存（FeishuAppClient）。

发群走应用身份而不是群机器人 Webhook：卡片里要 @ 人，Webhook 机器人做不到。
"""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import quote

import httpx

from app.feishu import FeishuAppClient

logger = logging.getLogger(__name__)


def _quote_id(value: str) -> str:
    """路径参数里的 ID 原样转义，避免用户数据拼出意外的路径。"""
    return quote(value, safe="")


class FeishuIMClient(FeishuAppClient):
    """以飞书应用身份发群卡片、查用户 open_id。"""

    async def get_open_id_by_union_id(self, union_id: str) -> str | None:
        """用 union_id 换取当前应用下的 open_id。

        失败（无权限、用户不在应用可见范围、网络异常等）返回 None，由调用方决定
        是否退化为纯文本姓名。
        """
        union_id = (union_id or "").strip()
        if not union_id:
            return None
        url = f"{self.base_url}/contact/v3/users/{_quote_id(union_id)}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(
                    url,
                    params={"user_id_type": "union_id"},
                    headers=await self._headers(),
                )
        except httpx.HTTPError as exc:
            logger.warning("查询 open_id 网络异常：%r", exc)
            return None

        try:
            payload: dict[str, Any] = response.json()
        except ValueError:
            logger.warning(
                "查询 open_id 失败：响应不是合法 JSON（HTTP %s）", response.status_code
            )
            return None
        if payload.get("code") != 0:
            logger.warning(
                "查询 open_id 失败：code=%s msg=%s",
                payload.get("code"),
                payload.get("msg"),
            )
            return None
        user = (payload.get("data") or {}).get("user") or {}
        open_id = user.get("open_id")
        return str(open_id) if open_id else None

    async def send_card_to_chat(self, chat_id: str, card: dict[str, Any]) -> None:
        """向群发送一张交互卡片，失败抛 FeishuAPIError 或 httpx.HTTPError。"""
        url = f"{self.base_url}/im/v1/messages"
        body = {
            "receive_id": chat_id,
            "msg_type": "interactive",
            # content 是字符串化的卡片 JSON，飞书不会替调用方序列化。
            "content": json.dumps(card, ensure_ascii=False),
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                url,
                params={"receive_id_type": "chat_id"},
                headers=await self._headers(),
                json=body,
            )
        self._parse(response, "发送群消息")
