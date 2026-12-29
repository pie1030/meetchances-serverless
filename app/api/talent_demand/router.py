"""专家端问题反馈飞书通知路由。

由 meetchances-platform 后端在反馈写入多维表格成功后调用，把卡片发到飞书群。
接口挂在公网网关上，所以要求调用方带共享令牌（X-Notify-Token），防止被随手刷。
"""

from __future__ import annotations

import hmac
import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException

from app.api.talent_demand import service
from app.api.talent_demand.schemas import NotifyRequest, NotifyResponse
from app.feishu import DEFAULT_BASE_URL, FeishuConfigError
from app.feishu_im import FeishuIMClient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/talent-demand", tags=["talent-demand"])

# 发群用的是「专家向导」应用（与原「人才招聘」是同一个应用），凭证与官网模块
# 的不一样，所以单独用一套环境变量，不能复用 FEISHU_APP_ID / FEISHU_APP_SECRET。
APP_ID_ENV = "TALENT_DEMAND_FEISHU_APP_ID"
APP_SECRET_ENV = "TALENT_DEMAND_FEISHU_APP_SECRET"
# 令牌缺失时接口返回 503。
CHAT_ID_ENV = "TALENT_DEMAND_CHAT_ID"
NOTIFY_TOKEN_ENV = "TALENT_DEMAND_NOTIFY_TOKEN"


@dataclass(frozen=True)
class NotifyConfig:
    chat_id: str
    token: str


def get_notify_config() -> NotifyConfig:
    """按请求读取群与令牌配置，缺失时只让这个请求失败。"""
    chat_id = (os.getenv(CHAT_ID_ENV) or "").strip()
    token = (os.getenv(NOTIFY_TOKEN_ENV) or "").strip()
    missing = [
        name
        for name, value in ((CHAT_ID_ENV, chat_id), (NOTIFY_TOKEN_ENV, token))
        if not value
    ]
    if missing:
        logger.error("专家端反馈通知配置缺失：%s", "、".join(missing))
        raise HTTPException(status_code=503, detail="服务暂不可用")
    return NotifyConfig(chat_id=chat_id, token=token)


def verify_notify_token(
    config: Annotated[NotifyConfig, Depends(get_notify_config)],
    x_notify_token: Annotated[str | None, Header()] = None,
) -> NotifyConfig:
    if not x_notify_token or not hmac.compare_digest(x_notify_token, config.token):
        raise HTTPException(status_code=401, detail="未授权")
    return config


@lru_cache(maxsize=1)
def _client() -> FeishuIMClient:
    """只建一次，复用它缓存的 tenant_access_token。"""
    app_id = (os.getenv(APP_ID_ENV) or "").strip()
    app_secret = (os.getenv(APP_SECRET_ENV) or "").strip()
    missing = [
        name
        for name, value in ((APP_ID_ENV, app_id), (APP_SECRET_ENV, app_secret))
        if not value
    ]
    if missing:
        raise FeishuConfigError(f"缺少环境变量：{', '.join(missing)}")
    return FeishuIMClient(
        app_id=app_id,
        app_secret=app_secret,
        base_url=os.getenv("FEISHU_BASE_URL", DEFAULT_BASE_URL),
    )


def get_im_client() -> FeishuIMClient:
    try:
        return _client()
    except FeishuConfigError as exc:
        logger.error("飞书配置缺失：%s", exc)
        raise HTTPException(status_code=503, detail="服务暂不可用") from exc


@router.post("/notify", response_model=NotifyResponse, summary="发送专家端问题反馈通知卡片")
async def notify_talent_demand(
    payload: NotifyRequest,
    config: Annotated[NotifyConfig, Depends(verify_notify_token)],
    client: Annotated[FeishuIMClient, Depends(get_im_client)],
) -> NotifyResponse:
    sent = await service.notify_talent_demand(
        payload, client=client, chat_id=config.chat_id
    )
    return NotifyResponse(ok=True, sent=sent)
