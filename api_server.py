from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import os
from typing import Optional, Dict, Any, List
from utils.logger import get_logger

logger = get_logger(__name__)

app = FastAPI(title="GPT-Web-Bridge API", version="1.0.0")

# 添加 CORS 中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 允许所有来源
    allow_credentials=True,
    allow_methods=["*"],  # 允许所有 HTTP 方法
    allow_headers=["*"],  # 允许所有头部
)

# 确保 downloads 目录存在
os.makedirs("downloads", exist_ok=True)

# 挂载静态文件目录
app.mount("/files", StaticFiles(directory="downloads"), name="files")

# 全局变量存储 browser_handler 实例
browser_handler = None


class ChatRequest(BaseModel):
    """聊天请求模型"""
    message: str


class UploadRequest(BaseModel):
    """文件上传请求模型"""
    files: List[Dict[str, str]]


class ChatResponse(BaseModel):
    """聊天响应模型"""
    model: str
    message: list
    files: Optional[List[Dict[str, Any]]] = []


def set_browser_handler(handler):
    """
    设置全局 browser_handler 实例
    
    Args:
        handler: BrowserHandler 实例
    """
    global browser_handler
    browser_handler = handler
    logger.info("Browser handler 已设置")


@app.get("/ping")
async def ping():
    """
    健康检查接口
    
    Returns:
        服务状态信息
    """
    return {
        "status": "ok",
        "browser_ready": browser_handler is not None and browser_handler.page is not None
    }


@app.get("/chat/history")
async def get_chat_history():
    """
    获取历史聊天记录列表（最近15个）
    
    Returns:
        聊天列表，格式: [{"id": "/c/xxx", "title": "聊天标题"}, ...]
    """
    if not browser_handler:
        raise HTTPException(status_code=503, detail="浏览器未初始化")
    
    if not browser_handler.page:
        raise HTTPException(status_code=503, detail="浏览器页面未就绪")
    
    try:
        logger.info("开始获取历史聊天记录...")
        
        # 调用 browser_handler 获取聊天列表
        chat_list = await browser_handler.get_chat_list()
        
        logger.info(f"成功获取 {len(chat_list)} 个历史聊天记录")
        return {
            "status": "ok",
            "count": len(chat_list),
            "chats": chat_list
        }
        
    except Exception as e:
        logger.error(f"获取历史聊天记录失败: {e}")
        raise HTTPException(status_code=500, detail=f"获取历史记录失败: {str(e)}")


@app.post("/upload")
async def upload_files(request: UploadRequest):
    """
    独立的文件上传接口
    
    Args:
        request: 包含 files 列表的请求
    """
    if not browser_handler:
        raise HTTPException(status_code=503, detail="浏览器未初始化")
    
    if not browser_handler.page:
        raise HTTPException(status_code=503, detail="浏览器页面未就绪")
    
    try:
        logger.info(f"收到文件上传请求: {len(request.files)} 个文件")
        
        # 即使是独立上传，也建议在 BrowserHandler 层加锁防止冲突
        # 我们可以直接调用 browser_handler.upload_files 
        # 但要注意清理工作。原本 send_message_and_get_json 内部有 finally 清理。
        # 如果是独立接口，浏览器内部上传完其实文件就在 input 里了。
        
        # 这里我们修改 BrowserHandler 暴露一个更包装的方法或者直接调用其内部逻辑
        async with browser_handler.lock:
            temp_dir = await browser_handler.upload_files(request.files)
            # 注意：在网页版 ChatGPT 中，上传完后文件就在输入框上方了。
            # 通常不需要在这里立即清理 temp_dir，除非 upload_files 之后不再需要它。
            # Playwright 的 set_input_files 只要执行完，临时文件其实可以删了（浏览器已经读取了）
            import shutil
            import os
            if temp_dir and os.path.exists(temp_dir):
                shutil.rmtree(temp_dir)
                logger.info(f"上传完成，已清理临时目录: {temp_dir}")
                
        return {"status": "success", "message": f"成功上传 {len(request.files)} 个文件"}
        
    except Exception as e:
        logger.error(f"文件上传失败: {e}")
        raise HTTPException(status_code=500, detail=f"文件上传失败: {str(e)}")


@app.post("/chat", response_model=Dict[str, Any])
async def chat(request: ChatRequest):
    """
    聊天接口
    
    Args:
        request: 包含 message 的请求
        
    Returns:
        GPT 的完整 JSON 响应
    """
    if not browser_handler:
        raise HTTPException(status_code=503, detail="浏览器未初始化")
    
    if not browser_handler.page:
        raise HTTPException(status_code=503, detail="浏览器页面未就绪")
    
    try:
        logger.info(f"收到聊天请求: {request.message[:50]}...")
        
        # 调用 browser_handler 发送消息并获取 JSON 响应
        # 此时不再传递 files，因为已经通过 /upload 接口上传过了
        json_response = await browser_handler.send_message_and_get_json(request.message)
        
        logger.info("成功返回 JSON 响应")
        return json_response
        
    except Exception as e:
        logger.error(f"处理聊天请求失败: {e}")
        raise HTTPException(status_code=500, detail=f"处理请求失败: {str(e)}")


@app.get("/")
async def root():
    """
    根路径
    
    Returns:
        欢迎信息
    """
    return {
        "message": "GPT-Web-Bridge API 服务",
        "version": "1.2.0",
        "endpoints": {
            "POST /chat": "发送消息给 GPT 并获取 JSON 响应",
            "POST /upload": "独立上传文件到当前会话",
            "GET /chat/history": "获取最近15个历史聊天记录",
            "GET /ping": "健康检查"
        }
    }
