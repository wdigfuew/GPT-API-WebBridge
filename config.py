import json
import os

# API 服务配置
API_HOST = "0.0.0.0"
API_PORT = 8800

# 浏览器配置
USER_DATA_DIR = "./playwright_data"
CHATGPT_URL = "https://chatgpt.com"
SETTINGS_FILE = "settings.json"
MODELS_CACHE_FILE = "models_cache.json"

def load_settings():
    """加载设置"""
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_settings(key, value):
    """保存设置"""
    settings = load_settings()
    settings[key] = value
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"保存设置失败: {e}")

# 系统指令模板
SYSTEM_PROMPT_TEMPLATE = """
{character_setting}

从现在开始，你的所有回复必须以以下 JSON 格式：
{{
    "model": "gpt-5.2-thinking",
    "message": [
        {{"type": "text", "text": "你的回复内容"}},
        {{"type": "math", "latex": "LaTeX公式", "display": true}},
        {{"type": "table", "columns": ["列1", "列2"], "rows": [["数据1", "数据2"]]}},
        {{"type": "canvas", "name": "文档名", "content": "内容"}}
    ]
}}

"""
