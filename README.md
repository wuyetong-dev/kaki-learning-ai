# 柿子智学

《基于大模型的智能伴学系统的设计与实现》面向大学生课后语文自主学习。学生可以导入自己的讲义和课件，安排每日学习时间，在课堂上随时提问，再根据作答结果调整后续练习。

## 在 Windows 上启动

准备 64 位 Python 3.11、Node.js 22.13 或更高版本和 npm。首次使用在项目根目录打开 PowerShell。

```powershell
py -3.11 -m venv .venv311
.\.venv311\Scripts\python.exe -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend ci --registry=https://registry.npmjs.org --replace-registry-host=always
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -NoBrowser
```

打开 [学生首页](http://127.0.0.1:5174/darya)。启动器运行 Vite 与 FastAPI，后端优先使用 8001 端口，必要时改用 18001。[健康检查](http://127.0.0.1:5174/api/health) 应返回 `kaki-edu-2` 和 `isolated=false`。

在本机双击 **打开产品管理端.cmd**，浏览器会通过一次性授权进入管理端。可查看使用统计、处理反馈、管理账号和公共资料、抽查教学内容及核对服务用量。

## 学习流程

1. 在首页选择「读这首诗」体验《泊船瓜洲》，或进入「我的课程」选课、上传课件。注册可保留本次访客进度。
2. 在「学习计划」核对章节、重点、空闲时段和截止日期，确认后从首页开始今日任务。
3. 进入课堂后点击「开始上课」。可暂停、切换字幕、放大板书，用文字或语音向先生提问。再次进入可接着上次的位置学习。
4. 交卷后，在「学习记录」中查看原答、讲评和待复习的内容。使用提示后可以再独立练习。

## 配置模型与语音

在运行启动器之前为后端进程设置环境变量。凭据保存在本机。

| 配置 | 用途 |
| --- | --- |
| `DOT_LLM_BASE` | OpenAI 兼容服务的 API 根路径，默认 `http://127.0.0.1:19101/v1` |
| `DOT_LLM_MODEL` | 服务支持的模型名，默认 `deepseek-v4.1-flash` |
| `DOT_LLM_API_KEY` | 按模型服务要求设置访问密钥 |
| `KAKI_SENSEVOICE_DIR` | 本机语音识别模型目录，默认 `.runtime/asr-sensevoice` |
| `KAKI_ASR_ENGINE` 和 `KAKI_WHISPER_MODEL` | 设为 `whisper` 时使用本机已缓存的 Whisper 模型，可指定模型名或目录 |

个性化备课、答疑和智能评阅依赖模型服务。网关需支持 `/chat/completions` 和 `/models`。部分环节在服务不可用时提供本地讲解或课内选择题。

麦克风转写需要在本机准备 [SenseVoiceSmall 2024-07-17 INT8](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html) 的 `model.int8.onnx` 与 `tokens.txt`，文件校验值见 [transcription.py](backend/edu/transcription.py)。也可使用已缓存的 Whisper。语音朗读优先使用在线 edge-tts，本机语音备用方案需要 Windows 简体中文语音和 PATH 中的 FFmpeg。

## 数据与测试

程序首次启动时创建 `backend/data/kaki-v2/learning.db`。账号、课件内容、计划、提交记录、语音缓存和本机配置保存在本地。运行隔离实例可在启动命令末尾加 `-Isolated`，使用 5175、18002 和独立的 `.runtime/edu-test` 目录。

```powershell
npm.cmd --prefix frontend run build
Push-Location backend
..\.venv311\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -p "test_edu_*.py"
Pop-Location
```

前端入口在 [frontend/src/main.tsx](frontend/src/main.tsx)，学生端和管理端分别加载。后端入口在 [backend/app_edu.py](backend/app_edu.py)。[课件分段](backend/edu/material_plan.py)、[学期排课](backend/edu/semester_planner.py)和[简答题评阅](backend/edu/open_practice.py)实现了从资料到计划、从作答到复习的主要逻辑。
