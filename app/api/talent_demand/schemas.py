from pydantic import BaseModel, Field


class AdminRefIn(BaseModel):
    """岗位创建人 / 更新人：调用方（meetchances-platform）已查好的管理员信息。"""

    id: int = 0
    name: str = Field(default="", max_length=100, description="显示名：姓名优先，缺失用邮箱")
    union_id: str | None = Field(
        default=None, max_length=100, description="飞书 union_id，用于换 open_id @ 人"
    )


class OperatorIn(BaseModel):
    """项目运营人员：只有姓名和邮箱，不 @，纯文本展示。"""

    name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=200)


class JobIn(BaseModel):
    id: int | None = None
    title: str = Field(default="", max_length=300)
    creator: AdminRefIn | None = None
    updater: AdminRefIn | None = None


class ProjectIn(BaseModel):
    id: int | None = None
    name: str = Field(default="", max_length=300)
    operators: list[OperatorIn] = Field(default_factory=list)


class NotifyRequest(BaseModel):
    """一条专家端问题反馈的通知内容。

    调用方在反馈写入多维表格成功后提交；本服务只负责渲染卡片并发送到飞书群。
    """

    record_id: str = Field(..., max_length=100, description="多维表格记录 ID")
    application_id: str = Field(default="", max_length=100, description="申请 ID，用于日志定位")
    detail: str = Field(default="", max_length=5000, description="反馈详情")
    need_contact: bool = Field(default=False, description="是否需要电话联系")
    phone_number: str | None = Field(default=None, max_length=100)
    talent_id: int = 0
    talent_name: str = Field(default="", max_length=100)
    job: JobIn | None = None
    project: ProjectIn | None = None
    source_channel: str | None = Field(default=None, max_length=100, description="专家来源渠道")


class NotifyResponse(BaseModel):
    ok: bool
    # 卡片是否真的发出去了；重试后仍失败为 false（接口本身仍返回 200）。
    sent: bool
