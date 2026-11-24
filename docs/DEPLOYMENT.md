# 部署说明

## 正式适用方式

V1.0 面向 Windows 本机或同一局域网内的单机部署。后端默认监听 `0.0.0.0:8001`，前端开发服务默认使用 `5173`。

## 本机启动

在选定的 CPython 3.11 或 3.14 虚拟环境内安装运行依赖（清单会自动应用 `backend/constraints.txt`）：

```powershell
python -m pip install -r backend/requirements.txt
python -m pip check
```

测试使用额外的 `requirements-test.txt`，运行部署不要求安装 httpx 或审计工具。精确版本、支持范围与升级方式见 [依赖与配置维护](DEPENDENCIES.md)。

```powershell
powershell -File scripts\start_backend.ps1
powershell -File scripts\build_frontend.ps1
```

也可直接运行 `python backend\main.py` 和 `npm run dev`。

## 局域网

- `YUNXUN_HOST=0.0.0.0`。
- `YUNXUN_ALLOWED_ORIGINS` 必须列出实际前端来源。
- `VITE_YUNXUN_API_BASE_URL` 指向后端电脑的局域网地址。
- Windows 防火墙只开放实际使用的端口。

## 健康检查

- `/api/health`：运行状态和配置摘要。
- `/health/live`：进程存活。
- `/health/ready`：数据库连接、Schema 和核心表就绪。

健康检查只读取本机数据库和配置，不访问任何外部服务。

旧环境变量 `YUNXUN_REQUEST_TIMEOUT_SECONDS` 已移除，已有 `.env` 中残留的任何值均忽略，不阻止启动。它原先没有执行请求截止，不能作为服务端超时保证。前端 HTTP 客户端的 45 秒超时仍保留；客户端停止等待不意味着 SQLite 事务被取消。

## 数据库与备份

SQLite 默认位于 `backend/yunxun.db`。备份、恢复、迁移或删除前应停止后端写入。使用 `scripts/database_admin.py` 通过 SQLite Backup API 操作，不直接复制活动中的 WAL 数据库。

## 历史远程演示的排查参考（本轮未验收）

`.github/workflows/deploy-frontend.yml` 会在每次推送到 `main` 时自动部署静态前端；
**仓库没有对应后端自动部署配置**。当前远端服务、平台设置和可用性本轮未访问或核验，以下只是历史排查参考，不代表推荐或已验收的正式部署方式。
两边版本会自动漂移，所以上线后如果页面能打开但功能全空、或操作报错，先按下面顺序排查：

1. **确认后端跑的是最新代码。** 调用 `GET /api/health`，返回里应有当前 `app_name` 与 `app_version`；Schema 需查
   `GET /health/ready` 的 `checks.schema_version`（当前 12），不能误用 `/api/health` 的不存在字段。如果只有 `mode` / `ai_configured` / `available_models` 这类字段，
   说明可能仍是改造前的旧后端，应先由部署者核对版本。本轮不执行远端更新。
2. **确认允许来源与浏览器的 Origin 完全一致。** 浏览器发出的 `Origin` 里主机名一律
   是小写，例如 `https://ptppppp.github.io`。`YUNXUN_ALLOWED_ORIGINS` 里写了大小写混合的
   `https://PtPPPPP.github.io` 时，CORS 匹配会失败、浏览器会拦掉**所有** API 请求，
   表现是页面加载出来但一直连不上后端。代码已对配置值统一转小写来容忍这种写法，
   但仍建议按实际 Origin 的写法配置。
3. **确认 `VITE_YUNXUN_API_BASE_URL` 指向后端地址。** 它来自仓库
   `Settings → Secrets and variables → Actions → Variables`，未配置时前端会回退到
   `http://127.0.0.1:8001`。

若实际部署使用临时磁盘，实例重建可能丢失 SQLite。应由部署者核实持久化和备份，不可仅凭静态页面可打开就认定数据可靠；本轮未验收远端存储。真实台账仍以本机单机范围为准。

## 公网限制

仓库中的 GitHub Pages 工作流只部署静态前端。当前没有经过验收的公网后端、HTTPS、Nginx、容器、多实例、PostgreSQL 或集中监控方案；不得据此宣称已具备公网 SaaS 能力。

## 密码管理与本机恢复

Schema 11 为已有账号增加可空恢复码摘要列（当前基线为 Schema 100），启动时向前迁移并保留数据；升级前按上述流程备份。用户在「账号安全」自愿生成一次性恢复码并自行离线保管。密码与恢复码均丢失时，可信部署者须先线下核验身份，再使用 `python scripts/account_admin.py --database "C:\path\to\yunxun.db" --username farmer`，在本机交互终端隐藏输入新密码。仅操作现有、当前版本的数据库，不能给访客强行改身份，也没有 HTTP 管理重置入口。成功会撤销目标账号全部会话和恢复码；保留用户 ID 与业务数据。请限制数据库与备份文件的操作系统访问权限。操作步骤、历史账号规则及备份恢复对凭据的影响见 [密码与账号恢复](ACCOUNT_RECOVERY.md)。

## 回收站升级

当前基线 Schema 100 包含地块、台账的软删除时间与索引，既有数据默认正常可见。升级前仍按原工具备份，不删除数据库。回收站没有自动清理，资料占用数据库空间直至用户最终删除；它不提供整库恢复，历史已硬删除的数据也不能补回。操作与边界见 [地块与台账回收站](RECYCLE_BIN.md)。
