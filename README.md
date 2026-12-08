# AI 模拟面试平台（AI Mock Interview）

面向求职场景的 AI 模拟面试平台：用户上传简历后，系统通过 **简历解析 Agent** 提取结构化画像，
**岗位匹配 Agent** 推荐最适合的岗位方向，**出题 Agent** 结合 **题库 RAG（pgvector）** 生成贴合简历的
个性化面试题；面试结束后输出 **评分报告与改进建议**。

## 核心链路

```
上传简历(PDF/DOCX/TXT/MD)
   │  Celery 异步
   ▼
简历解析 Agent (DeepSeek) ──► 结构化画像 (技能/经历/项目/优势)
   │
   ▼
岗位匹配 Agent (DeepSeek) ──► 7 大方向匹配评分 + 推荐理由
   │
   ▼
出题 Agent：简历画像 + 题库 RAG (DashScope Embedding + pgvector) ──► 个性化面试题
   │
   ▼
模拟面试：逐题作答 ──► 答题评分 Agent (DeepSeek) ──► 分数 + 反馈 + 参考回答
   │
   ▼
报告生成 Agent (DeepSeek) + 维度聚合 ──► 总分 / 五维评分 / 优势 / 待改进 / 行动计划
```

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端 | FastAPI · SQLAlchemy 2.x（异步）· PostgreSQL · pgvector · Redis · Celery · Alembic · Uvicorn |
| AI / RAG / Agent | DeepSeek API（OpenAI 兼容协议，经 LangChain OpenAI 调用）· string.Template 提示词 / LangChain 文本切分· DashScope Embedding（text-embedding-v3）· RecursiveCharacterTextSplitter |
| 前端 | Vue 3 · Vite · Vue Router · Pinia · Axios · Element Plus |
| 工程与部署 | Docker / Docker Compose · Nginx · Linux |

## 快速开始（Docker Compose，推荐）

前置条件：已安装 Docker 与 Docker Compose。

```bash
# 首次配置
cp -n .env.example .env
# 分别运行两次 openssl rand -hex 32，将不同结果填入 .env 的 SECRET_KEY 和 POSTGRES_PASSWORD
# 使用真实模型时填入 DEEPSEEK_API_KEY 与 DASHSCOPE_API_KEY
# 没有 API Key？把 AI_MOCK_MODE=true，即可用内置模拟 AI 跑通全链路

docker compose up -d --build
```

启动完成后：

- 前端（Nginx）：http://localhost:8081
- 后端 API 文档（Swagger）：http://localhost:8000/api/docs
- 健康检查：http://localhost:8000/api/health

PostgreSQL 和 Redis 的宿主端口仅绑定本机回环地址。已有数据库卷轮换密码时，先在数据库中更新对应角色的密码，再同步更新 .env 并重建 API、Worker 和数据库容器。更换 SECRET_KEY 后已有用户需要重新登录。

首次启动会自动执行数据库迁移并导入种子数据（7 个岗位方向、49 道题库题目）。
使用流程：注册账号 → 上传简历 → 等待解析 → 岗位匹配 → 选择方向开始模拟面试 → 逐题作答 → 生成面试报告。

### 服务拓扑

```
浏览器 ──► frontend(Nginx:8081) ──/api──► backend(FastAPI:8000)
                                               │
                                               ├──► db(PostgreSQL+pgvector:5432)
                                               ├──► redis(:6379) ◄──► worker(Celery)
                                               └──► DeepSeek / DashScope API
```

## 本地开发（不使用 Docker）

需要本机已安装 PostgreSQL（含 pgvector 扩展）、Redis，以及 [uv](https://docs.astral.sh/uv/)。
后端依赖由 `pyproject.toml` + `uv.lock` 管理（`uv sync` 会按 `.python-version` 自动使用 Python 3.13）。

```bash
# 1. 数据库
createdb interview
psql -d interview -c "CREATE EXTENSION IF NOT EXISTS vector;"

# 2. 后端
cd backend
uv sync --locked                           # 自动创建 .venv 并安装依赖（锁定版本，无需手动装 Python）
cp -n ../.env.example .env                 # 首次配置时填入随机 SECRET_KEY 和本机数据库连接串，配置 API Key 或开启 Mock
uv run alembic upgrade head
uv run python scripts/seed_question_bank.py
uv run uvicorn app.main:app --reload                                   # 终端 A：API 服务
uv run celery -A app.tasks.celery_app:celery_app worker -l info        # 终端 B：任务队列

# 3. 前端
cd ../frontend
npm install
npm run dev    # http://localhost:5173（已配置 /api 代理到 :8000）
```

> 依赖管理说明：`pyproject.toml` 是唯一依赖来源；`uv.lock` 为锁定文件（提交到仓库保证可复现）；
> `requirements.txt` 由 `uv export --format requirements-txt --no-hashes` 自动生成，供 Docker 镜像内 `pip install` 使用，勿手动编辑。

## 环境变量

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `SECRET_KEY` | JWT 签名密钥，首次配置时生成 | - |
| `DATABASE_URL` | SQLAlchemy 异步连接串 | `postgresql+asyncpg://localhost:5432/interview` |
| `REDIS_URL` / `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` | Redis 缓存与队列 | 6379 的 db0/1/2 |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` | DeepSeek 大模型 | `deepseek-chat` |
| `DASHSCOPE_API_KEY` / `EMBEDDING_MODEL` / `EMBEDDING_DIMENSION` | 通义千问向量模型 | `text-embedding-v3` / 1024 |
| `AI_MOCK_MODE` | 无 Key 时用模拟 AI 跑通全链路 | `false` |
| `MAX_UPLOAD_SIZE_MB` | 简历大小上限 | 10 |

> ⚠️ 更换 Embedding 模型或维度后，需同步修改迁移脚本中的向量维度并执行 `python scripts/seed_question_bank.py --reset` 重建题库向量。

## API 一览（前缀 /api）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/auth/register` `/auth/login` | 注册 / 登录（返回 Bearer Token） |
| GET | `/auth/me` | 当前用户 |
| POST | `/resumes/upload` | 上传简历（异步解析，轮询 `parse_status`） |
| GET | `/resumes` `/resumes/{id}` | 简历列表 / 详情（含结构化解析结果） |
| DELETE | `/resumes/{id}` | 删除简历 |
| GET | `/jobs/directions` | 岗位方向目录（Redis 缓存） |
| POST | `/jobs/match/{resume_id}` | 发起岗位匹配（异步，轮询结果） |
| GET | `/jobs/match/{resume_id}` | 匹配结果（分数 + 理由 + 综合分析） |
| POST | `/interviews` | 创建面试会话（异步出题） |
| GET | `/interviews` `/interviews/{id}` | 面试列表 / 详情（题目 + 作答） |
| POST | `/interviews/{id}/answers` | 提交回答（异步评分） |
| POST | `/interviews/{id}/complete` | 完成面试（异步生成报告） |
| GET | `/interviews/{id}/report` | 面试报告（总分 / 五维 / 建议） |
| GET | `/question-bank/stats` | 题库统计 |

## 项目结构

```
├── backend/                     # FastAPI 后端
│   ├── app/
│   │   ├── core/                # 配置 / 数据库 / Redis / 安全 / 状态枚举
│   │   ├── models/              # SQLAlchemy 2.x 模型（含 pgvector 向量列）
│   │   ├── schemas/             # Pydantic Schema
│   │   ├── ai/                  # LLM/Embedding 客户端 + 5 个 Agent + 提示词 + Mock
│   │   ├── rag/                 # pgvector 检索 / 题库摄入 / 文本切分
│   │   ├── services/            # 业务编排（解析/匹配/出题/评分/报告）
│   │   ├── tasks/               # Celery 应用与 AI 异步任务
│   │   └── api/                 # 路由（auth/resumes/jobs/interviews/question-bank）
│   ├── alembic/                 # 数据库迁移
│   ├── scripts/                 # 种子数据导入（岗位 + 题库，幂等）
│   ├── data/                    # 岗位方向与题库种子 JSON
│   ├── pyproject.toml           # 依赖唯一来源（uv 管理）
│   ├── uv.lock                  # 依赖锁定文件（保证可复现）
│   ├── .python-version          # 本地开发 Python 版本（3.13）
│   └── requirements.txt         # 由 uv export 生成，供 Docker pip 使用
├── frontend/                    # Vue 3 前端（Nginx 托管 + /api 反代）
├── docker-compose.yml           # db + redis + backend + worker + frontend
└── .env.example                 # 环境变量模板
```

## 设计要点

- **异步任务编排**：所有 AI 调用（解析/匹配/出题/评分/报告）均在 Celery Worker 中执行，
  API 秒回，前端按状态轮询，避免长连接阻塞。
- **题库 RAG**：题库题目经 DashScope Embedding 向量化存入 pgvector；当前检索按岗位过滤后在 Python 中进行余弦排序，迁移中的 HNSW 索引尚未用于查询；
  出题时以「岗位方向 + 简历画像」为查询向量检索 Top-K 参考题，由 DeepSeek 定制改写或原创。
- **防作弊**：未作答前接口不下发参考答案与评分要点。
- **评分体系**：每题按 准确性(40%)/深度(35%)/表达(25%) 打分；报告维度（专业知识/项目经验/
  沟通表达/问题解决/综合素质）由题目分类映射聚合，叙事部分由报告 Agent 生成。
- **Mock 模式**：未配置 API Key 时开启 `AI_MOCK_MODE=true`，使用确定性模拟输出
  （特征哈希向量 + 模板化 LLM 结果），完整链路可演示、可联调。
- **幂等初始化**：容器启动自动执行 `alembic upgrade head` 与种子导入，重复执行安全。

## 后续优化方向

- [ ] 面试过程语音输入与流式（SSE）AI 追问
- [ ] 岗位 JD 抓取与实时匹配（扩展 RAG 数据源）
- [ ] 用户画像与面试历史的多轮复习计划
- [ ] 分布式追踪（OpenTelemetry）与 AI 调用成本监控
- [ ] 报告导出 PDF 与简历优化建议 Agent

## 方案 A：可靠性改造

已补充任务执行令牌、并发防重、有限重试、查询触发的超时恢复、短事务、页面恢复和测试。升级前请先阅读 [改造说明与运行步骤](docs/plan-a.md)，停止旧 API / Worker 后执行数据库迁移。历史报告不回写，新报告的未考察维度显示“未评估”。

## 方案 B：面试质量与评测

支持简历画像确认、面试画像快照、项目事实出题、分项评分及回答原文证据、每题一次可选追问练习，以及 10 题 / 30 份答案的小型评测集。升级方式、使用边界和阅读顺序见 [方案 B 改造说明](docs/plan-b.md)。
