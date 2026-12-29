"""把一条专家端问题反馈渲染成飞书卡片。

卡片文案、布局与原先写在 meetchances-platform 后端里的版本保持一致：
详情 → 提交专家 / 联系电话 → 关联岗位（创建人 / 更新人 @）→ 关联项目（项目运营人员）
→ 专家来源渠道 → 「打开反馈记录」按钮。

用卡片 JSON 1.0（config / header / elements 那套）：action 按钮与 <at> 在这套结构下
验过效果，别改成 2.0。
"""

from __future__ import annotations

import os
from typing import Any, Final
from urllib.parse import urlencode, urlparse, urlunparse

from app.api.talent_demand.schemas import (
    AdminRefIn,
    NotifyRequest,
    OperatorIn,
    ProjectIn,
)

# 详情在卡片里截断，全文在多维表格里。卡片请求体上限 20KB，正文再长群里也没人读。
CARD_DETAIL_MAX_CHARS: Final = 500


def _escape_lark_md(text: str) -> str:
    """转义 lark_md 里会被当成标签的尖括号，避免用户输入破坏卡片结构。"""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def format_operator(operator: OperatorIn) -> str:
    """运营人员展示名：有姓名带邮箱就「姓名（邮箱）」，只有一项就只显示那一项。"""
    name = (operator.name or "").strip()
    email = (operator.email or "").strip()
    if name and email and name != email:
        return f"{name}（{email}）"
    return name or email


def _mention(admin: AdminRefIn, open_ids: dict[int, str]) -> str:
    """能拿到 open_id 就 @，否则退化为纯文本姓名。"""
    open_id = open_ids.get(admin.id)
    if open_id:
        return f"<at id={open_id}></at>"
    return _escape_lark_md(admin.name)


def _md_div(content: str) -> dict[str, Any]:
    return {"tag": "div", "text": {"tag": "lark_md", "content": content}}


def _job_block(job: Any, open_ids: dict[int, str]) -> str:
    lines = [f"**关联岗位**：{_escape_lark_md(job.title)}"]
    parts: list[str] = []
    if job.creator:
        parts.append(f"创建人：{_mention(job.creator, open_ids)}")
    if job.updater:
        parts.append(f"更新人：{_mention(job.updater, open_ids)}")
    if parts:
        lines.append("｜".join(parts))
    return "\n".join(lines)


def _project_block(info: ProjectIn) -> str:
    lines = [f"**关联项目**：{_escape_lark_md(info.name)}"]
    if info.operators:
        operators = "、".join(
            _escape_lark_md(format_operator(operator)) for operator in info.operators
        )
        lines.append(f"项目运营人员：{operators}")
    return "\n".join(lines)


def record_url(record_id: str) -> str | None:
    """多维表格里这条记录的直达链接，没配置表格地址就返回 None。

    TALENT_DEMAND_BITABLE_URL 填表格视图 URL 原样即可，这里追加 record 参数定位到该行。
    """
    base = (os.getenv("TALENT_DEMAND_BITABLE_URL") or "").strip()
    if not base:
        return None
    parts = urlparse(base)
    query = f"{parts.query}&" if parts.query else ""
    return urlunparse(parts._replace(query=query + urlencode({"record": record_id})))


def build_card(
    payload: NotifyRequest,
    *,
    open_ids: dict[int, str],
) -> dict[str, Any]:
    elements: list[dict[str, Any]] = []

    detail = payload.detail.strip()
    if len(detail) > CARD_DETAIL_MAX_CHARS:
        detail = detail[:CARD_DETAIL_MAX_CHARS] + "…"
    elements.append(_md_div(f"**详情**\n{_escape_lark_md(detail)}"))

    base_lines = [
        f"**提交专家**：{_escape_lark_md(payload.talent_name)}（ID: {payload.talent_id}）",
        f"**联系电话**：{_escape_lark_md(payload.phone_number) if payload.phone_number else '未留'}",
    ]
    elements.append(_md_div("\n".join(base_lines)))

    if payload.job is not None:
        elements.append(_md_div(_job_block(payload.job, open_ids)))

    if payload.project is not None:
        elements.append(_md_div(_project_block(payload.project)))

    if payload.source_channel:
        elements.append(
            _md_div(f"**专家来源渠道**：{_escape_lark_md(payload.source_channel)}")
        )

    url = record_url(payload.record_id)
    if url:
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "打开反馈记录"},
                        "type": "primary",
                        "url": url,
                    }
                ],
            }
        )

    if payload.need_contact:
        title = "【问题反馈】需要电话联系"
        template = "red"
    else:
        title = "【问题反馈】无需联系"
        template = "blue"
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": template,
            "title": {"tag": "plain_text", "content": title},
        },
        "elements": elements,
    }
