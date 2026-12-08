# 方案 A：可靠性改造与学习指南

本次保留 Vue、FastAPI、PostgreSQL、Redis、Celery 和模型调用方式。没有改变真实模型配置，也没有重写 RAG 或评分提示词。

## 改了什么

| 原行为 | 现在的行为 | 主要代码 |
| --- | --- | --- |
| 报告失败后只重新查询 | 明确重新投递生成；查询错误只重新查询 | `frontend/src/views/ReportView.vue` |
| 刷新匹配页重复计算 | 先读取已有状态，只有 idle 或显式重试才提交 | `frontend/src/utils/workflows.js` |
| 轮询可能重叠、卸载后重新启动 | 上次请求结束后再计时；卸载后永久停止 | `frontend/src/utils/polling.js` |
| 页面恢复后错误提示不消失、跳题跳回自己 | 成功清除错误，跳到其他未作答题目 | `frontend/src/views/InterviewView.vue` |
| 刷新丢失未提交回答 | 当前浏览器会话内按账号和面试保存草稿 | `frontend/src/views/InterviewView.vue` |
| 简历解析和出题失败只能重新创建 | 原记录提供重试入口 | `resumes.py` / `interviews.py` 路由 |
| 失败作答删除重建，可更改答案 | 保留同一份原回答重评；评分成功前不下发参考答案 | `interviews.py` 路由 |
| 多次请求可能生成多份结果 | 行锁、创建幂等键、任务执行令牌共同保护 | `task_service.py` / `ai_tasks.py` |
| 失败原因丢失，任务显示成功 | 记录实体、任务令牌、异常类型和定位栈；Celery 标记失败 | `ai_tasks.py` |
| 长时间等待模型仍占数据库连接 | 读快照、调用模型、写结果分别执行 | `services/` |
| Worker 复用其他事件循环的连接 | Worker 独立使用 NullPool；API 继续使用连接池 | `core/database.py` |
| 未考察的维度显示 0 分 | 新报告显示“未评估”（JSON 为 null） | `interview_service.py` / `DimensionBars.vue` |

## 任务状态如何工作

`ai_tasks` 表按 `(kind, entity_id)` 唯一记录一项业务操作。

1. API 在业务记录行锁保护下保存 pending 状态和随机投递令牌，并提交事务。
2. 在事务之外向 Celery 发送实体 ID 和投递令牌。
3. Worker 原子领取任务，把状态改为 running，并换成新的执行令牌。重复消息无法再领取。
4. Worker 读取业务快照后关闭数据库会话，再调用模型。
5. 结果写回时重新锁定业务记录与任务，确认执行令牌仍有效。业务结果与 completed 状态一起提交。
6. 短暂网络故障、模型接口 429 和 5xx 最多执行 3 次，每次自动重试更换令牌。格式错误等不可重试故障直接失败。
7. 用户手动重试失败任务时再次生成新令牌；旧任务即使迟到，也无法覆盖新任务结果。

创建面试支持 `Idempotency-Key` 请求头，同一用户的同一键只能对应同一组创建参数。前端在一次创建尝试遇到不确定错误时复用该键。两个不同键可以创建两场面试，这是预期行为。

## 超时与能力边界

- 队列等待期限为 15 分钟；一次执行期限为 11 分钟，长于 Celery 的 10 分钟硬超时。
- 查询简历、匹配、面试或报告时会检查过期状态，将其标为失败，用户可重试。无需额外运行 Celery Beat。
- 这是查询触发的恢复，用户不查询时不会主动扫描或告警。排队超过期限的任务也会失效，适合当前小规模部署。
- 数据库提交与队列投递仍是两个步骤。如果 API 恰好在两者之间退出，任务会等待到超时后由用户重试。没有引入企业级 Outbox 自动补投递。
- 令牌防止重复结果写入，不保证第三方模型恰好只收费一次：模型已经处理请求但响应丢失时，重试可能再次收费。
- 当前自动重试策略覆盖 LLM 的连接错误、超时、429、5xx；Embedding SDK 以普通 RuntimeError 返回的故障仍需手动重试。
- 已生成的历史报告保持原样；“未评估”只适用于新生成的报告。评分依据的重新设计属于方案 B。
- 未引入生产限流、计费、监控平台、多机文件存储等方案 C 内容。

## 升级运行

先停止旧版 API 和 Worker，避免旧进程在升级期间继续写入旧状态。保留数据库与上传目录，按现有方式备份数据库。

本地开发，在 `backend` 目录执行：

```bash
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
# 另一个终端
uv run celery -A app.tasks.celery_app:celery_app worker -l info
```

Docker Compose：

```bash
docker compose stop backend worker frontend
docker compose build backend worker frontend
docker compose run --rm backend alembic upgrade head
docker compose up -d
```

迁移 `0002_task_reliability.py` 新增任务表和面试创建幂等键，不删除简历或面试记录。升级时将旧版尚未完成的解析、匹配、出题、评分和报告操作标为失败，以便用新令牌安全重试。旧版队列消息没有令牌，新 Worker 会忽略它们。

本轮只在临时测试数据库验证了迁移，没有对你的实际业务数据库执行升级。

## 验证方式

前端在 `frontend` 目录执行：

```bash
npm test
npm run build
```

后端在 `backend` 目录执行：

```bash
# 无数据库时只运行纯逻辑用例，数据库测试会明确标记 skipped。
uv run python -m unittest discover -s tests -v

# 使用单独创建的测试数据库。注意：会清空指定测试库内的业务表！
TEST_DATABASE_URL='postgresql+asyncpg://测试用户名:测试密码@localhost:5432/interview_plan_a_test' \
  uv run python -m unittest discover -s tests -v
```

测试拒绝不以 `_test` 结尾的数据库名。不要把业务数据库改名后拿来测试。测试使用真实 PostgreSQL 事务与行锁；模型、题库检索和消息投递使用 Mock，不消耗 API 额度。题库向量表未纳入本轮集成测试，测试库无需安装 pgvector。

覆盖：并发创建、并发报告、重复回答、不可修改的失败回答、参考答案隐藏、越权、队列失败、过期结果隔离、有限重试、简历与出题恢复、数据库连接释放、Celery 连续事件循环、升级与回退。

## 建议阅读顺序

1. 看报告页的重试：理解“读取状态”和“触发操作”的区别。
2. 看轮询工具及测试：理解计时器、异步请求和组件销毁。
3. 看 `task_service.py`：理解状态转换、行锁和执行令牌。
4. 看 `interview_service.py`：理解为什么把模型调用移到数据库事务之外。
5. 看 `tests/test_reliability.py`：理解怎样构造重复请求、模拟故障，并验证数据一致性。

## 本轮验证结果

- 后端 21 项测试通过，包括真实 PostgreSQL 锁竞争、Celery 入口连续执行和新增迁移升级/回退。
- 前端 23 项测试通过，生产构建通过。
- 构建仍提示主包超过 500 kB、路由同时存在静态与动态导入；这些是后续打包优化项，不影响本轮构建通过。
- 未进行真实模型质量评测或生产环境负载测试。

## 上传 TXT / Markdown 后立即解析失败：模型未配置

如果容器设置 `AI_MOCK_MODE=false`，同时 `DEEPSEEK_API_KEY` 为空，文件即使已成功读取，也会在模型客户端初始化时失败。扩展名并不是这一错误的原因。

- Docker Compose 读取项目根目录 `.env`；本地从 `backend` 目录启动的服务读取 `backend/.env`。两份文件不会自动同步。
- 只演示和联调流程：将实际运行环境的 `AI_MOCK_MODE` 设置为 `true`。此时输出来自内置模板，不能用来评价真实简历解析或评分质量。
- 测试真实模型：保留 `AI_MOCK_MODE=false`，在本地填写 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`。这些是当前代码的配置变量名，不代表其他兼容服务会自动被识别或接入。
- 修改 Docker `.env` 后执行 `docker compose up -d --no-deps --force-recreate backend worker`；仅执行 `docker compose restart` 不会更新容器环境变量。修改源代码后还需先构建新镜像。
- 配置生效后，在原简历记录上点击“重试解析”，不需要反复上传同一文件。

代码现在会显示固定的缺失配置提示，并将任务错误码记录为 `llm_key_missing`；其他未知错误仍保持脱敏，避免泄露 API Key 和简历正文。
