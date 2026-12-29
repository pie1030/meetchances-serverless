"""专家端问题反馈通知的业务逻辑，不依赖 FastAPI。"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Iterable
from typing import Final

import httpx

from app.api.talent_demand.card import build_card
from app.api.talent_demand.schemas import AdminRefIn, NotifyRequest
from app.feishu import FeishuAPIError
from app.feishu_im import FeishuIMClient

logger = logging.getLogger(__name__)

# 发群重试间隔：飞书偶发限流或网络抖动时多试两次。
SEND_RETRY_DELAYS: Final = (1.0, 3.0)

# open_id 进程内缓存：函数实例会复用，省掉重复的通讯录查询。
# 换绑 / 可见范围变化最多滞后一个 TTL；解析失败负缓存 1 小时，避免反复打接口。
OPEN_ID_CACHE_TTL_SECONDS: Final = 7 * 86400
OPEN_ID_NEGATIVE_TTL_SECONDS: Final = 3600
# admin_id → (过期时刻 monotonic, open_id；None 表示解析失败)
_open_id_cache: dict[int, tuple[float, str | None]] = {}


def reset_open_id_cache() -> None:
    """清空 open_id 缓存（测试用）。"""
    _open_id_cache.clear()


async def resolve_admin_open_ids(
    client: FeishuIMClient, admins: Iterable[AdminRefIn]
) -> dict[int, str]:
    """管理员 id → 发群应用下的 open_id。

    解析失败的不在结果里（卡片退化为纯文本姓名）；没有 union_id 的跳过。
    """
    now = time.monotonic()
    result: dict[int, str] = {}
    for admin in admins:
        if not admin.id or not (admin.union_id or "").strip():
            continue
        cached = _open_id_cache.get(admin.id)
        if cached and now < cached[0]:
            if cached[1]:
                result[admin.id] = cached[1]
            continue
        open_id = await client.get_open_id_by_union_id(admin.union_id or "")
        if open_id:
            _open_id_cache[admin.id] = (now + OPEN_ID_CACHE_TTL_SECONDS, open_id)
            result[admin.id] = open_id
        else:
            _open_id_cache[admin.id] = (now + OPEN_ID_NEGATIVE_TTL_SECONDS, None)
            logger.warning(
                "未能解析管理员 open_id，卡片中仅显示姓名 admin_id=%s", admin.id
            )
    return result


async def notify_talent_demand(
    payload: NotifyRequest, *, client: FeishuIMClient, chat_id: str
) -> bool:
    """渲染卡片并发到指定群，返回是否发送成功。失败重试，不抛异常。"""
    admins: list[AdminRefIn] = []
    if payload.job is not None:
        admins.extend(a for a in (payload.job.creator, payload.job.updater) if a is not None)
    open_ids = await resolve_admin_open_ids(client, admins)
    card = build_card(payload, open_ids=open_ids)

    for attempt in range(len(SEND_RETRY_DELAYS) + 1):
        try:
            await client.send_card_to_chat(chat_id, card)
            return True
        except (FeishuAPIError, httpx.HTTPError) as exc:
            logger.warning(
                "反馈卡片发送失败（第 %s 次）application_id=%s：%r",
                attempt + 1,
                payload.application_id,
                exc,
            )
        except Exception:  # noqa: BLE001 - 通知失败不该让接口 500
            logger.exception(
                "反馈卡片发送异常 application_id=%s", payload.application_id
            )
            return False
        if attempt < len(SEND_RETRY_DELAYS):
            await asyncio.sleep(SEND_RETRY_DELAYS[attempt])

    logger.error(
        "反馈卡片重试后仍发送失败 application_id=%s chat_id=%s",
        payload.application_id,
        chat_id,
    )
    return False
