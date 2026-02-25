```markdown
# GPT-API-WebBridge
```


**GPT-API-WebBridge** 是一个高性能、低延迟的桥接工具，它利用 Playwright 自动化技术将 ChatGPT 网页端能力封装为标准化的 RESTful API。本项目旨在解决开发者在没有官方 API Key 时，需要稳定调用 ChatGPT Web 端功能（如多文件上传、图片识别、长文本交互）的痛点。

## ✨ 项目核心亮点

*   **智能上传检测机制**：针对生成式 AI 极其不稳定的 UI，自研了基于 **DOM 状态机** 的监测逻辑。通过精准捕捉并实时检测文件上传卡片中的 `svg.h-6.w-6` 加载状态，确保在所有附件完全就绪后才触发发送，彻底解决了“上传中点击发送导致失败”的顽疾。
*   **多文件/图片同步上传**：支持通过 API 一次性发送多个本地文件或图片，系统会自动处理模拟点击、文件选择拦截以及多文件并发上传的队列管理。
*   **双模式交互支持**：
    *   **CLI 主动控制**：交互式命令行工具，支持实时配置角色设定与服务启动。
    *   **GUI 桌面版**：基于 Tkinter 的图形界面，直观管理服务日志、历史会话切换及登录状态。
*   **模拟真实用户行为**：内置 Stealth 脚本，模拟真实的鼠标悬停（Hover）、随机间隔的模拟打字（Typewriter Mode）以及操作轨迹，有效提升自动化脚本的隐蔽性。
*   **结构化响应解析**：内置 BeautifulSoup 引擎，能够实时解析网页端的 HTML 内容并清洗为标准 JSON 格式，支持提取回复中的多媒体链接。

## 🛠️ 技术栈

*   **自动化核心**: Playwright (Chromium)
*   **接口框架**: FastAPI + Uvicorn
*   **后端逻辑**: Python 3.9+ (asyncio 异步编程)
*   **内容解析**: BeautifulSoup4
*   **桌面界面**: Tkinter

## 🚀 快速开始

### 1. 安装依赖
```bash
pip install -r requirements.txt
playwright install chrome
```

### 2. 初始化登录
本项目使用持久化浏览器上下文。首次使用请运行程序并完成 ChatGPT 页面登录：
```bash
python gpt_bridge_main.py
```

### 3. 运行模式
*   **命令行模式**: `python gpt_bridge_main.py` (选择选项 2 启动服务)
*   **GUI 模式**: `python gpt_bridge_gui.py`

### 4. 调用示例
服务默认运行在 `http://127.0.0.1:8000`。

```json
POST /v1/chat/completions
{
    "message": "请帮我分析附件中的数据",
    "files": [
        {"filename": "data.csv", "base64_content": "..."}
    ]
}
```

## 📂 项目结构描述

*   `browser_handler.py`: **核心层**。负责 Page 对象的生命周期、文件附件上传的精密等待逻辑。
*   `api_server.py`: **接口层**。封装标准 RESTful API，处理 Base64 文件流与浏览器队列的同步。
*   `gpt_bridge_gui.py`: **展现层**。提供服务状态监控、历史记录加载及可视化操作界面。
*   `utils/json_parser.py`: **数据层**。负责将非结构化的网页回复解析为结构化数据。


---

## 📝 免责声明

本项目仅供技术调研与学习使用，严禁用于任何商业用途。使用本项目及其代码请务必遵守相关平台的服务条款。
