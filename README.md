# KAKI Learning AI · 个性化 AI 学习平台

> 一个多智能体驱动的学习系统：对话式学习 + 自适应学习路线 + 沉浸式冒险游戏 + 教学视频生成 + 完整管理后台。

**这个项目的核心不是"接个大模型做个聊天框"，而是解决一个问题：怎么让 AI 真的知道一个学生现在卡在哪。**

前端 React 18 + Vite + TypeScript + Ant Design，后端 FastAPI + Python，
深度集成 DeepSeek 等 LLM。双主题视觉体系（柿子暖纸 / 海岸蓝灰）。

---

## 核心功能

| 模块 | 说明 |
|---|---|
| **AI 对话学习** | 多轮对话辅导，支持上传资料、OCR、语音输入 |
| **个性化学习路线** | 依据学习状态动态规划，证据驱动调整——能回答"为什么这样学" |
| **沉浸式冒险学习** | 场景化游戏机制：动态地点、自由选路、答错补救、Boss 挑战、奖励结算 |
| **画图对话学习** | 注册画像引导 + 绘本式学习对话 |
| **教学视频生成** | 云端文生视频、代码实验室 |
| **搜索与证据** | 学习资料检索，回答附「资料依据」卡片，来源可溯 |
| **管理后台** | 用户、学习质量、任务下发、公告、系统状态与审计 |
| **双主题** | KAKI（柿子暖纸）与 Ocean（海岸蓝灰）两套视觉体系 |

## 快速开始

**环境要求**：Python 3.11、Node.js 20+

### 一键启动（Windows）

```powershell
.\start.ps1      # 首次会自动建虚拟环境、装依赖，完成后打开 http://127.0.0.1:5174/
.\stop.ps1       # 关闭服务
```

### 手动启动

```bash
# 后端
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py

# 前端
cd frontend
npm install
npm run dev
```

### 配置

复制 `.env.example` 为 `.env`，填入：

| 变量 | 说明 |
|---|---|
| `SECRET_KEY` | 强随机字符串，至少 32 位 |
| `DEEPSEEK_API_KEY` | 到 [platform.deepseek.com](https://platform.deepseek.com) 获取 |
| `MODE` | 开发用 `development`，正式用 `production` |

> ⚠️ 密钥只放 `.env`，不要写进源码或提交到版本库。

## 架构

```
kaki-learning-ai/
├── backend/                    # FastAPI
│   ├── app.py                  # 入口
│   ├── agents/                 # 智能体层
│   ├── routers/                # API 路由
│   ├── services/               # 业务服务
│   │   ├── blackboard/         # 黑板协作（多智能体共享工作区）
│   │   └── ...
│   ├── game_agent/             # 冒险学习的游戏智能体
│   ├── graph/                  # 学习状态图
│   ├── schemas/                # Pydantic 模型
│   ├── database/               # 数据访问
│   └── skills/                 # 能力扩展
├── frontend/
│   ├── src/
│   │   ├── features/           # 功能模块
│   │   │   ├── tide/           # 对话主界面
│   │   │   └── blackboard/     # 黑板教学板
│   │   ├── admin/              # 管理后台页面
│   │   ├── components/         # 通用组件
│   │   ├── layouts/            # 布局
│   │   ├── stores/             # 状态管理
│   │   └── api/                # 接口封装
│   └── public/
│       └── ai-workspace/       # 学习工作区（冒险场景、角色立绘、脚本）
└── *.ps1                       # 启动/诊断/健康检查脚本
```

## 设计要点

**多智能体黑板协作**
`services/blackboard/` 是一块共享工作区：多个智能体在上面写各自的中间结论，彼此可读。
一个好答案往往需要「出题者」「解题者」「讲解者」三种角色分头干活再合流，黑板是它们握手的地方。

**学习路线的可解释性**
路线不是一次性生成的静态清单。学生每答一次，状态图（`graph/`）就更新一次，
路线跟着调整。关键是每一步调整都能说清楚依据——不然学生只会觉得「AI 又在胡说」。

**沉浸式冒险不是贴皮**
`game_agent/` 独立于对话系统：地点解锁、选路分支、答错后的补救剧情、Boss 战的难度曲线，
都是用它自己的状态机跑的。学习内容通过接口注入，不是把题目硬编码在关卡里。

## 开发者文档

见 `AGENTS.md`（工程约定与模块边界）。

## 许可

MIT
