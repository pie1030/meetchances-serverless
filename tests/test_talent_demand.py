"""专家端问题反馈通知：卡片内容、open_id 解析、发送重试、鉴权。"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.talent_demand import service
from app.api.talent_demand.card import CARD_DETAIL_MAX_CHARS, build_card
from app.api.talent_demand.schemas import NotifyRequest
from app.feishu import FeishuAPIError
from tests.conftest import StubIMClient

AUTH = {"X-Notify-Token": "test-token"}

PAYLOAD: dict[str, Any] = {
    "record_id": "rec123",
    "application_id": "app-1",
    "detail": "飞书群链接点击无效",
    "need_contact": True,
    "phone_number": "13800000000",
    "talent_id": 42,
    "talent_name": "本地测试专家",
    "job": {
        "id": 1,
        "title": "测试岗位-后端工程师",
        "creator": {"id": 10, "name": "张三", "union_id": "on_a"},
        "updater": {"id": 11, "name": "李四", "union_id": "on_b"},
    },
    "project": {
        "id": 2,
        "name": "投放增长众测",
        "operators": [{"name": "测试运营", "email": "operator-test@example.com"}],
    },
    "source_channel": "朋友推荐",
}


def md_contents(card: dict[str, Any]) -> list[str]:
    """卡片里所有 lark_md 文本，用于断言显示了什么。"""
    return [
        element["text"]["content"]
        for element in card["elements"]
        if element.get("tag") == "div" and element["text"]["tag"] == "lark_md"
    ]


def card_text(card: dict[str, Any]) -> str:
    return "\n".join(md_contents(card))


# ---------------- 卡片内容 ----------------


def test_card_contains_the_original_layout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "TALENT_DEMAND_BITABLE_URL",
        "https://meetchances.feishu.cn/wiki/QAzrwNplMid3uxkkgVMcznfMneg?table=tblmmBpnv8M6lAPH",
    )
    card = build_card(NotifyRequest(**PAYLOAD), open_ids={})
    blocks = md_contents(card)

    assert blocks[0] == "**详情**\n飞书群链接点击无效"
    assert blocks[1] == (
        "**提交专家**：本地测试专家（ID: 42）\n**联系电话**：13800000000"
    )
    assert blocks[2] == (
        "**关联岗位**：测试岗位-后端工程师\n创建人：张三｜更新人：李四"
    )
    assert blocks[3] == (
        "**关联项目**：投放增长众测\n项目运营人员：测试运营（operator-test@example.com）"
    )
    assert blocks[4] == "**专家来源渠道**：朋友推荐"
    assert card["elements"][-1] == {
        "tag": "action",
        "actions": [
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": "打开反馈记录"},
                "type": "primary",
                "url": "https://meetchances.feishu.cn/wiki/QAzrwNplMid3uxkkgVMcznfMneg?table=tblmmBpnv8M6lAPH&record=rec123",
            }
        ],
    }
    assert card["elements"][-1]["tag"] == "action"


def test_header_color_reflects_need_contact() -> None:
    red = build_card(NotifyRequest(**PAYLOAD), open_ids={})
    blue = build_card(NotifyRequest(**{**PAYLOAD, "need_contact": False}), open_ids={})

    assert red["header"]["template"] == "red"
    assert red["header"]["title"]["content"] == "【问题反馈】需要电话联系"
    assert blue["header"]["template"] == "blue"
    assert blue["header"]["title"]["content"] == "【问题反馈】无需联系"


def test_card_mentions_admins_with_open_id_and_falls_back_to_name() -> None:
    card = build_card(
        NotifyRequest(**PAYLOAD), open_ids={10: "ou_a", 11: "ou_b"}
    )

    job_line = md_contents(card)[2]
    assert "<at id=ou_a></at>" in job_line
    assert "<at id=ou_b></at>" in job_line
    assert "张三" not in job_line

    fallback = build_card(NotifyRequest(**PAYLOAD), open_ids={10: "ou_a"})
    fallback_line = md_contents(fallback)[2]
    assert "<at id=ou_a></at>" in fallback_line
    assert "更新人：李四" in fallback_line


def test_card_without_optional_sections(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TALENT_DEMAND_BITABLE_URL", raising=False)
    payload = NotifyRequest(
        record_id="rec1",
        detail="只填了详情",
        talent_id=7,
        talent_name="王五",
        phone_number=None,
    )
    card = build_card(payload, open_ids={})
    blocks = md_contents(card)

    assert blocks == [
        "**详情**\n只填了详情",
        "**提交专家**：王五（ID: 7）\n**联系电话**：未留",
    ]
    # 没有表格地址配置时不出按钮
    assert card["elements"][-1]["tag"] == "div"


def test_long_detail_is_truncated() -> None:
    payload = NotifyRequest(record_id="rec1", detail="长" * 5000)
    card = build_card(payload, open_ids={})

    detail = md_contents(card)[0].removeprefix("**详情**\n")
    assert len(detail) == CARD_DETAIL_MAX_CHARS + 1
    assert detail.endswith("…")


def test_angle_brackets_are_escaped() -> None:
    payload = NotifyRequest(
        record_id="rec1",
        detail="<at id=ou_x></at> 注入",
        talent_name="<b>专家</b>",
    )
    card = build_card(payload, open_ids={})
    text = card_text(card)

    assert "<at id=ou_x>" not in text
    assert "&lt;at id=ou_x&gt;&lt;/at&gt;" in text
    assert "&lt;b&gt;专家&lt;/b&gt;" in text


def test_card_contains_no_emoji() -> None:
    emoji = re.compile(
        "[\U0001f300-\U0001faff\U00002600-\U000027bf\U0001f000-\U0001f2ff]"
    )
    card = build_card(NotifyRequest(**PAYLOAD), open_ids={})
    assert not emoji.search(card_text(card))
    for element in card["elements"]:
        assert element["tag"] != "plain_text"


def test_record_button_uses_configured_bitable_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "TALENT_DEMAND_BITABLE_URL",
        "https://example.feishu.cn/base/appX?table=tblY",
    )
    card = build_card(NotifyRequest(record_id="rec9"), open_ids={})
    button = card["elements"][-1]["actions"][0]
    assert button["url"] == "https://example.feishu.cn/base/appX?table=tblY&record=rec9"


# ---------------- open_id 解析 ----------------


def test_resolve_admin_open_ids_uses_cache_after_first_lookup(
    demand: StubIMClient,
) -> None:
    from app.api.talent_demand.schemas import AdminRefIn

    demand.open_ids = {"on_a": "ou_a"}
    admins = [
        AdminRefIn(id=10, name="张三", union_id="on_a"),
        AdminRefIn(id=12, name="无union"),
    ]

    first = asyncio.run(service.resolve_admin_open_ids(demand, admins))
    second = asyncio.run(service.resolve_admin_open_ids(demand, admins))

    assert first == {10: "ou_a"}
    assert second == {10: "ou_a"}
    assert demand.queries == ["on_a"]  # 第二次命中缓存，不再查


def test_resolve_admin_open_ids_negative_cache(
    demand: StubIMClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.talent_demand.schemas import AdminRefIn

    admins = [AdminRefIn(id=11, name="李四", union_id="on_b")]
    assert asyncio.run(service.resolve_admin_open_ids(demand, admins)) == {}
    assert asyncio.run(service.resolve_admin_open_ids(demand, admins)) == {}

    assert demand.queries == ["on_b"]
    # 负缓存过期后会重试
    monkeypatch.setattr(service, "OPEN_ID_NEGATIVE_TTL_SECONDS", 0)
    service.reset_open_id_cache()
    asyncio.run(service.resolve_admin_open_ids(demand, admins))
    assert demand.queries == ["on_b", "on_b"]


# ---------------- 发送与重试 ----------------


def test_notify_retries_then_succeeds(
    demand: StubIMClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "SEND_RETRY_DELAYS", (0.0, 0.0))
    demand.errors = [
        FeishuAPIError("限流", code=99991400),
        httpx.ConnectTimeout("timed out"),
    ]

    sent = asyncio.run(
        service.notify_talent_demand(
            NotifyRequest(**PAYLOAD), client=demand, chat_id="oc_x"
        )
    )

    assert sent is True
    assert demand.attempts == 3
    assert len(demand.sent) == 1
    chat_id, card = demand.sent[0]
    assert chat_id == "oc_x"
    assert card["header"]["template"] == "red"


def test_notify_gives_up_after_retries(
    demand: StubIMClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "SEND_RETRY_DELAYS", (0.0, 0.0))
    demand.errors = [FeishuAPIError("boom", code=1)] * 3

    sent = asyncio.run(
        service.notify_talent_demand(
            NotifyRequest(**PAYLOAD), client=demand, chat_id="oc_x"
        )
    )

    assert sent is False
    assert demand.attempts == 3
    assert demand.sent == []


# ---------------- 接口 ----------------


def test_notify_requires_token(api: TestClient, demand: StubIMClient) -> None:
    resp = api.post("/talent-demand/notify", json=PAYLOAD)
    assert resp.status_code == 401

    resp = api.post(
        "/talent-demand/notify", json=PAYLOAD, headers={"X-Notify-Token": "wrong"}
    )
    assert resp.status_code == 401
    assert demand.sent == []


def test_notify_sends_card_with_auth(api: TestClient, demand: StubIMClient) -> None:
    demand.open_ids = {"on_a": "ou_a", "on_b": "ou_b"}

    resp = api.post("/talent-demand/notify", json=PAYLOAD, headers=AUTH)

    assert resp.status_code == 200, resp.text
    assert resp.json() == {"ok": True, "sent": True}
    assert len(demand.sent) == 1
    chat_id, card = demand.sent[0]
    assert chat_id == "oc_stub"
    text = card_text(card)
    assert "<at id=ou_a></at>" in text
    assert "<at id=ou_b></at>" in text
    assert "本地测试专家" in text


def test_notify_reports_unsent_without_failing_request(
    api: TestClient, demand: StubIMClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "SEND_RETRY_DELAYS", (0.0, 0.0))
    demand.errors = [FeishuAPIError("boom", code=1)] * 3

    resp = api.post("/talent-demand/notify", json=PAYLOAD, headers=AUTH)

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "sent": False}


def test_notify_validates_payload(api: TestClient, demand: StubIMClient) -> None:
    resp = api.post("/talent-demand/notify", json={"detail": "缺 record_id"}, headers=AUTH)

    assert resp.status_code == 422
    assert demand.sent == []


def test_notify_returns_503_when_config_missing(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TALENT_DEMAND_CHAT_ID", raising=False)
    monkeypatch.delenv("TALENT_DEMAND_NOTIFY_TOKEN", raising=False)

    resp = api.post("/talent-demand/notify", json=PAYLOAD, headers=AUTH)

    assert resp.status_code == 503
