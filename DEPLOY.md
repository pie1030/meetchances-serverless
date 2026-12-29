# 部署到火山引擎 Web 应用函数

目标运行时：**Native Python 3.12 / x86_64**，通过 API 网关提供公网访问。

本仓库是多功能 Serverless 仓库，整个 `app/` 作为一个函数部署，所有模块共用一个
入口与一个网关地址。新增模块不需要改动本文档描述的流程。

## 一、打包

```bash
./package.sh          # 生成 dist/meetchances-serverless.zip
./verify_package.sh   # 在 linux/amd64 容器里跑一遍（需 Docker）
```

`verify_package.sh` 在 Linux 容器里只用「代码包 + 环境变量」启动，没有 `.venv`
也没有 `.env`，并刻意用非 8000 端口——若 `run.sh` 没读平台注入的
`_BYTEFAAS_RUNTIME_PORT`，探活就会失败。有 `.env` 时会额外真写一条记录（跑完需
手动删除），没有也能验证启动与 CORS。

包内结构对齐官方模版 `vefaas-native-python3.12-default`：

```
meetchances-serverless.zip
├── run.sh            # 入口：设 PYTHONPATH、绑 0.0.0.0、读平台注入端口
├── app/              # 业务代码（含 main.py、api/ 各模块）
├── requirements.txt  # 由 uv.lock 导出，仅运行时依赖
└── site-packages/    # vendored 依赖，函数运行时不执行 pip install
```

刻意**不含** `.env`、`tests/`、`__pycache__`：密钥通过控制台环境变量注入，不入代码包。

### 两种打包模式

```bash
./package.sh              # cross：在 Mac 上直接下目标平台 wheel，默认
MODE=docker ./package.sh  # 在 linux/amd64 容器内真实安装（需 Docker）
```

`cross` 模式用 `uv pip install --python-platform x86_64-manylinux2014 --only-binary :all:`，
保证绝不在本机编译——本机编译会产出 arm64 Mach-O，函数运行时直接崩。若某依赖只
提供源码分发导致 cross 失败，改用 `MODE=docker`。

打包最后一步会正面断言每个扩展模块都是目标架构的 ELF（当前 7 个）。只黑名单
`*darwin*.so` 不够：ARM Linux 的 `.so` 文件名里同样带 `linux`，会蒙混过关并在
x86_64 运行时崩溃。

## 二、控制台配置

### 环境变量

| 变量 | 说明 |
|---|---|
| `FEISHU_APP_ID` | 飞书应用凭证，开放平台 → 凭证与基础信息 |
| `FEISHU_APP_SECRET` | 同上。**只在控制台配置，不入代码包、不进 Git** |
| `FEISHU_APP_TOKEN` | 目标多维表格的 app_token |
| `FEISHU_TABLE_ID` | 目标数据表的 table_id |
| `FEISHU_BOT_WEBHOOK_URL` | 可选。通知群的自定义机器人 Webhook。**等同凭证，同样只在控制台配置** |
| `FEISHU_BOT_WEBHOOK_SECRET` | 可选。仅当机器人「安全设置」里开了签名校验时才配；没开却配上，请求反而会被拒收 |
| `FEISHU_BITABLE_VIEW_URL` | 可选。卡片上「查看记录」按钮的跳转地址，填表格视图 URL 原样即可 |
| `FEISHU_BASE_URL` | 可选。飞书开放平台域名，默认 `https://open.feishu.cn`，仅私有化部署需要 |
| `TALENT_DEMAND_FEISHU_APP_ID` | 「专家向导」应用凭证（与 `FEISHU_APP_ID` 不是同一个应用） |
| `TALENT_DEMAND_FEISHU_APP_SECRET` | 同上。**只在控制台配置，不入代码包、不进 Git** |
| `TALENT_DEMAND_CHAT_ID` | 反馈通知目标群 `chat_id` |
| `TALENT_DEMAND_NOTIFY_TOKEN` | 与 meetchances-platform 后端约定的共享令牌，请求头 `X-Notify-Token` 必须一致 |
| `TALENT_DEMAND_BITABLE_URL` | 可选。反馈表格视图地址，卡片「打开反馈记录」按钮拼 `&record={record_id}`；不配不出按钮 |

`FEISHU_APP_TOKEN` / `FEISHU_TABLE_ID` 取值见表格 URL：
`/base/<FEISHU_APP_TOKEN>?table=<FEISHU_TABLE_ID>`。

官网模块前四个是必需的，缺任意一个 `POST /contact` 会返回 503（`/health` 不受影响）。
标注「可选」的四个不配也能正常收表单，只是少掉对应能力：没有 `FEISHU_BOT_WEBHOOK_URL`
就不发群通知。反馈通知模块的四个 `TALENT_DEMAND_*` 必需变量缺任意一个，
`POST /talent-demand/notify` 返回 503。

反馈通知的应用（「专家向导」）需开通发消息与通讯录用户信息读取权限、已发布版本，
且机器人被拉进 `TALENT_DEMAND_CHAT_ID` 对应的群。

飞书侧前置条件：应用已开通多维表格读写权限、已发布版本，并被加为目标表格的
**可编辑**协作者。三者缺一都会在写入时报权限错误。

### 启动命令

```
./run.sh
```

端口不要写死。`run.sh` 按 `_BYTEFAAS_RUNTIME_PORT` → `PORT` → `8000` 取值，
第一个才是火山引擎实际注入的变量名。

## 三、部署后验证

当前网关地址：`https://s55opee5micflbukgsh18.apigateway-cn-beijing.volceapi.com`

```bash
BASE=https://s55opee5micflbukgsh18.apigateway-cn-beijing.volceapi.com

curl $BASE/health
# {"status":"ok"}

# 一面千识官网
curl -X POST $BASE/contact \
  -H "Content-Type: application/json" \
  -H "Origin: https://meetchances.com" \
  -d '{"name":"验证-勿删","company":"测试","contact":"t@example.com","requirement":"验证"}'
# {"ok":true,"record_id":"rec...","source":"一面千识官网"}

# 智能知识官网（多一个 job_title）
curl -X POST $BASE/contact \
  -H "Content-Type: application/json" \
  -H "Origin: https://human-intelligence.cn" \
  -d '{"name":"验证-勿删","job_title":"测试","company":"测试","contact":"t@example.com"}'
# {"ok":true,"record_id":"rec...","source":"智能知识官网"}

# 必填校验：智能知识官网缺 job_title 应返回 422
curl -X POST $BASE/contact \
  -H "Content-Type: application/json" \
  -H "Origin: https://human-intelligence.cn" \
  -d '{"name":"验证","company":"测试","contact":"t@example.com"}'
# {"detail":"缺少必填项：职位"}

# 未授权 Origin 应无 access-control-allow-origin 头
curl -sD- -o /dev/null -X OPTIONS $BASE/contact \
  -H "Origin: https://evil.example.com" \
  -H "Access-Control-Request-Method: POST" | grep -i access-control-allow-origin

# 专家端反馈通知：不带令牌应返回 401
curl -X POST $BASE/talent-demand/notify \
  -H "Content-Type: application/json" \
  -d '{"record_id":"rec_test"}'
# {"detail":"未授权"}

# 专家端反馈通知：带令牌会真发一张卡片到 TALENT_DEMAND_CHAT_ID 对应的群
curl -X POST $BASE/talent-demand/notify \
  -H "Content-Type: application/json" \
  -H "X-Notify-Token: $TALENT_DEMAND_NOTIFY_TOKEN" \
  -d '{"record_id":"rec_test","application_id":"deploy-check","detail":"部署验证，可忽略","need_contact":false,"talent_id":0,"talent_name":"部署验证"}'
# {"ok":true,"sent":true}
```

上面几条覆盖了本地测不到的部分。真实域名的 `Origin` 判定必须在部署后验，本地
localhost 一律判成「未知来源」、只校验姓名和联系方式，所以各站真正的必填规则在本地
测不出来。测试环境（`human-intelligence.xpertiise.com`）要确认两件事：`Origin` 判定成
「智能知识官网（测试）」，以及该站的必填规则（姓名、职位、联系方式、公司）确实生效。
