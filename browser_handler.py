import asyncio
import os
import base64
import shutil
import time
import glob
from datetime import datetime
from playwright.async_api import async_playwright, Page, BrowserContext, Playwright
from utils.logger import get_logger
from utils.json_parser import parse_gpt_response_to_json
from config import USER_DATA_DIR, CHATGPT_URL, SYSTEM_PROMPT_TEMPLATE
from typing import Dict, Any, Optional, List

logger = get_logger(__name__)


class BrowserHandler:
    """
    浏览器操作封装类
    负责浏览器启动、页面操作、消息发送和接收
    """
    
    def __init__(self):
        self.playwright: Optional[Playwright] = None
        self.browser_context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._initialized = False
        self.lock = asyncio.Lock()  # 并发锁
        self.download_dir = "downloads"
        self.pending_downloads = []
        
        # 确保下载目录存在
        os.makedirs(self.download_dir, exist_ok=True)
    
    @classmethod
    async def create(cls, start_url: Optional[str] = None) -> 'BrowserHandler':
        """
        创建并初始化 BrowserHandler 实例
        
        Args:
            start_url: 启动时直接访问的 URL (可选)
            
        Returns:
            初始化完成的 BrowserHandler 实例
        """
        handler = cls()
        await handler._start_browser(start_url)
        return handler
    
    async def _start_browser(self, start_url: Optional[str] = None):
        """启动浏览器并导航"""
        try:
            logger.info("正在启动 Playwright...")
            self.playwright = await async_playwright().start()
            
            # 使用持久化上下文（保持登录状态）
            logger.info(f"正在启动浏览器（User Data Dir: {USER_DATA_DIR}）...")
            self.browser_context = await self.playwright.chromium.launch_persistent_context(
                user_data_dir=USER_DATA_DIR,
                headless=False,
                viewport={"width": 1280, "height": 720},
                channel="chrome",  # 使用本机 Chrome
                args=["--disable-blink-features=AutomationControlled"],
                accept_downloads=True  # 允许下载
            )
            
            # 获取或创建页面
            if self.browser_context.pages:
                self.page = self.browser_context.pages[0]
                logger.info("复用现有标签页")
            else:
                self.page = await self.browser_context.new_page()
                logger.info("创建新标签页")
            
            # 注册下载监听
            self.page.on("download", lambda d: asyncio.create_task(self.handle_download(d)))
            
            # 导航
            target_url = start_url if start_url else CHATGPT_URL
            logger.info(f"正在导航到 {target_url}")
            
            # 总是执行 goto 以确保在正确的页面，除非完全匹配
            current_url = self.page.url
            if target_url not in current_url:
                await self.page.goto(target_url, timeout=60000)
                await asyncio.sleep(2)  # 等待页面加载
            else:
                logger.info("当前页面已在目标 URL")
            
            logger.info("浏览器就绪")
            
        except Exception as e:
            logger.error(f"启动浏览器失败: {e}")
            raise
    
    async def initialize_with_character(self, character_setting: str):
        """
        发送系统指令初始化角色，并丢弃首次回复
        
        Args:
            character_setting: 人物性格设定
        """
        try:
            # 构造系统指令
            system_prompt = SYSTEM_PROMPT_TEMPLATE.format(character_setting=character_setting)
            logger.info("正在发送系统指令...")
            logger.debug(f"系统指令: {system_prompt[:100]}...")
            
            # 发送系统指令
            await self._fill_message_input(system_prompt)
            await self._click_send_button()
            
            # 等待生成完成
            logger.info("等待 GPT 确认...")
            await self._wait_for_completion()
            
            # 丢弃首次回复（不获取内容）
            logger.info("系统指令已发送，首次回复已丢弃，上下文建立完成")
            self._initialized = True
            
        except Exception as e:
            logger.error(f"初始化角色失败: {e}")
            raise

    async def handle_download(self, download):
        """处理文件下载事件"""
        try:
            suggested_filename = download.suggested_filename
            logger.info(f"检测到文件下载: {suggested_filename}")
            
            # 保存到 downloads 目录
            file_path = os.path.join(self.download_dir, suggested_filename)
            await download.save_as(file_path)
            logger.info(f"文件已保存: {file_path}")
            
            # 记录到当前上下文
            self.pending_downloads.append({
                "type": "file",
                "path": os.path.abspath(file_path),
                "url": f"/files/{suggested_filename}",
                "name": suggested_filename
            })
            
            # 清理旧文件
            self._cleanup_downloads()
            
        except Exception as e:
            logger.error(f"处理下载失败: {e}")

    def _cleanup_downloads(self):
        """清理下载目录，保留最近 10 个文件"""
        try:
            files = glob.glob(os.path.join(self.download_dir, "*"))
            # 按修改时间排序 (旧 -> 新)
            files.sort(key=os.path.getmtime)
            
            if len(files) > 10:
                for f in files[:-10]:
                    try:
                        os.remove(f)
                        logger.info(f"清理旧文件: {f}")
                    except Exception as e:
                        logger.warning(f"无法删除文件 {f}: {e}")
        except Exception as e:
            logger.error(f"清理文件失败: {e}")

    async def _download_images_from_html(self, html_content: str):
        """从 HTML 中解析并下载图片 (主要针对 DALL-E 生成图)"""
        from bs4 import BeautifulSoup
        try:
            soup = BeautifulSoup(html_content, "html.parser")
            images = soup.find_all("img")
            
            for img in images:
                src = img.get("src", "")
                if not src: continue
                
                # 过滤条件
                if "icon" in src or "avatar" in str(img.get("class", [])):
                    continue
                
                # 尝试下载
                content = None
                ext = "png"
                
                try:
                    if src.startswith("blob:"):
                        # 处理 Blob URL
                        base64_data = await self.page.evaluate("""async (url) => {
                            const response = await fetch(url);
                            const blob = await response.blob();
                            return new Promise((resolve) => {
                                const reader = new FileReader();
                                reader.onloadend = () => resolve(reader.result);
                                reader.readAsDataURL(blob);
                            });
                        }""", src)
                        
                        if base64_data and "," in base64_data:
                            header, data = base64_data.split(",", 1)
                            content = base64.b64decode(data)
                            if "image/jpeg" in header: ext = "jpg"
                            elif "image/webp" in header: ext = "webp"
                            
                    elif "oaiusercontent.com" in src or "sandbox" in src:
                        # 处理特定外部链接
                        resp = await self.page.request.get(src)
                        if resp.status == 200:
                            content = await resp.body()
                            
                    if content:
                        # 生成文件名
                        filename = f"img_{int(time.time()*1000)}_{os.urandom(2).hex()}.{ext}"
                        filepath = os.path.join(self.download_dir, filename)
                        
                        with open(filepath, "wb") as f:
                            f.write(content)
                            
                        logger.info(f"图片已下载: {filepath}")
                        
                        self.pending_downloads.append({
                            "type": "image",
                            "path": os.path.abspath(filepath),
                            "url": f"/files/{filename}",
                            "name": filename,
                            "original_src": src
                        })
                        
                        self._cleanup_downloads()
                        
                except Exception as e:
                    logger.warning(f"下载图片资源失败 {src}: {e}")
                    
        except Exception as e:
            logger.error(f"解析图片失败: {e}")
    
    async def _fill_message_input(self, message: str):
        """填入消息内容，但不发送"""
        if not self.page:
            raise Exception("浏览器未初始化")
        
        try:
            # 定位输入框
            input_box = self.page.locator("textarea[id='prompt-textarea']")
            if not await input_box.is_visible():
                input_box = self.page.locator("div[contenteditable='true']")
            
            if not await input_box.is_visible():
                raise Exception("无法找到输入框")
            
            # 确保输入框获得焦点
            await input_box.click()
            await asyncio.sleep(0.5)
            
            # 填入消息 (使用 typewriter 模式，避免 fill 清空可能已上传的附件)
            # await input_box.fill(message) # fill 会清空输入框
            await input_box.press_sequentially(message, delay=10) # 模拟打字，保留附件
            await asyncio.sleep(0.5)
            logger.info("消息内容已填入")
            
        except Exception as e:
            logger.error(f"填入消息失败: {e}")
            raise

    async def _click_send_button(self):
        """点击发送按钮"""
        if not self.page:
            raise Exception("浏览器未初始化")
            
        try:
            input_box = self.page.locator("textarea[id='prompt-textarea']") # Fallback for enter key
            
            # 发送（优先点击发送按钮） - 增强重试逻辑
            send_btn = self.page.locator("button[data-testid='send-button']")
            
            # 循环检测并点击
            max_retries = 5
            for i in range(max_retries):
                if await send_btn.is_visible():
                    if await send_btn.is_disabled():
                         if i < max_retries - 1:
                            logger.info(f"发送按钮不可用，等待中... ({i+1}/{max_retries})")
                            await asyncio.sleep(1)
                            continue
                    
                    logger.info("点击发送按钮...")
                    await send_btn.hover()
                    await asyncio.sleep(0.2)
                    await send_btn.click()
                    return # 成功点击
                
                await asyncio.sleep(0.5)

            # Fallback
            logger.info("未找到发送按钮或点击超时，尝试回车发送")
            await input_box.press("Enter")
            
            logger.info("发送动作已执行")
            
        except Exception as e:
            logger.error(f"点击发送按钮失败: {e}")
            raise

    async def _send_message(self, message: str):
        """旧的发送消息方法 (保留兼容性，或供内部简单调用)"""
        await self._fill_message_input(message)
        await self._click_send_button()
    
    async def _wait_for_completion(self):
        """等待 GPT 生成完成"""
        await asyncio.sleep(2)  # 等待开始生成
        
        no_change_count = 0
        max_no_change = 20  # 最多等待 10 秒无变化
        
        while True:
            # 检查是否正在生成
            is_generating = await self._is_generating()
            
            if not is_generating:
                no_change_count += 1
            else:
                no_change_count = 0
            
            # 如果连续多次检测到未生成，认为完成
            if no_change_count > max_no_change:
                break
            
            await asyncio.sleep(0.5)
        
        logger.info("生成完成")
    
    async def _is_generating(self) -> bool:
        """
        检查是否正在生成（通过"停止生成"按钮存在判断）
        
        Returns:
            True 如果正在生成，False 否则
        """
        try:
            stop_btn = self.page.locator("button[aria-label='Stop generating']")
            return await stop_btn.is_visible()
        except:
            return False
    
    async def _get_latest_response_html(self) -> str:
        """
        获取最新的助手回复的 HTML 内容
        
        Returns:
            助手回复的 HTML 字符串
        """
        try:
            # 定位最新的助手回复（包括 Canvas）
            last_response = self.page.locator(
                "div[data-message-author-role='assistant'], div[id^='textdoc-message-']"
            ).last
            
            if not await last_response.is_visible():
                raise Exception("未找到助手回复")
            
            # 获取 HTML 内容
            html_content = await last_response.inner_html()
            return html_content
            
        except Exception as e:
            logger.error(f"获取回复失败: {e}")
            raise
    
    async def upload_files(self, files: List[Dict[str, str]]) -> str:
        """
        处理文件上传 (通过 UI 交互 + 拦截文件选择器)
        1. 创建临时目录 & 保存文件
        2. 点击 "+" 按钮
        3. 拦截文件选择器事件并传入文件
        4. 等待上传完成
        
        Args:
            files: 文件列表，每个元素包含 'filename' and 'base64_content'
            
        Returns:
            temp_dir: 临时目录路径，用于后续清理
        """
        if not files:
            return None

        try:
            # 1. 准备临时文件
            req_id = f"req_{int(time.time() * 1000)}"
            temp_dir = os.path.join("temp_data", req_id)
            os.makedirs(temp_dir, exist_ok=True)
            logger.info(f"创建临时目录: {temp_dir}")
            
            file_paths = []
            for file_info in files:
                filename = file_info.get("filename")
                b64_content = file_info.get("base64_content")
                if not filename or not b64_content: continue
                
                file_path = os.path.join(temp_dir, filename)
                try:
                    with open(file_path, "wb") as f:
                        f.write(base64.b64decode(b64_content))
                    file_paths.append(os.path.abspath(file_path))
                except Exception as e:
                    logger.error(f"保存文件 {filename} 失败: {e}")
            
            if not file_paths:
                return temp_dir
                
            logger.info(f"准备上传 {len(file_paths)} 个文件...")

            # 2. UI 交互上传 (拦截 file chooser)
            try:
                # 定义触发文件选择器的操作
                async with self.page.expect_file_chooser(timeout=30000) as fc_info: # 增加超时以容纳 sleep
                    # A. 点击 "+" 号按钮
                    plus_btn = self.page.locator('button[data-testid="composer-plus-btn"]')
                    if not await plus_btn.is_visible():
                        # 回退选择器
                        plus_btn = self.page.locator('button[aria-label="Attach files"], button[aria-label="添加文件等"]')
                    
                    if not await plus_btn.is_visible():
                        raise Exception("找不到上传按钮 (+)")
                        
                    logger.info("正在 Hover 上传按钮 (+)...")
                    await plus_btn.hover()
                    logger.info("等待 3秒 (User Request)...")
                    await asyncio.sleep(3)
                    
                    logger.info("点击上传按钮...")
                    await plus_btn.click()
                    
                    # B. 等待菜单出现并点击 "上传"
                    # 菜单项 selector
                    menu_item_selector = '[role="menuitem"]'
                    await self.page.wait_for_selector(menu_item_selector, timeout=5000)
                    
                    logger.info("菜单已出现，等待 3秒...")
                    await asyncio.sleep(3)
                    
                    # 优先寻找包含 "上传" 或 "Upload" 的项
                    upload_item = self.page.locator(menu_item_selector).filter(has_text="上传")
                    if await upload_item.count() == 0:
                        upload_item = self.page.locator(menu_item_selector).filter(has_text="Upload")
                    
                    # 如果没找到特定文本，默认点击第一个 (通常是上传本机文件)
                    if await upload_item.count() == 0:
                        logger.warning("未找到明确的'上传'菜单项，尝试点击第一个菜单项")
                        upload_item = self.page.locator(menu_item_selector).first
                    
                    logger.info("正在 Hover 上传菜单项...")
                    await upload_item.hover()
                    logger.info("等待 3秒 (User Request)...")
                    await asyncio.sleep(3)
                    
                    logger.info("点击上传菜单项...")
                    await upload_item.click()
                
                # 3. 传入文件
                file_chooser = await fc_info.value
                await file_chooser.set_files(file_paths)
                logger.info("已拦截文件选择器并注入文件")

            except Exception as e:
                logger.error(f"UI 上传交互失败: {e}")
                raise

            # 4. 等待上传完成
            # 关键步骤：先等待附件出现在界面上 (证明上传动作已被识别)
            logger.info("等待附件元素出现在 UI 中...")
            try:
                 # [UPDATED] 包含用户指定的特定容器类
                 attachment_selector = 'div.group.text-token-text-primary.relative.inline-block.text-sm, [data-testid^="attachment-"]'
                 
                 # 等待至少一个附件出现 (短超时，因为有些文件很小)
                 await self.page.wait_for_selector(attachment_selector, timeout=15000)
                 logger.info("✓ 检测到附件元素出现")
                 
                 # =========================================================
                 # [UPDATED] 用户指定验证逻辑：检查特定容器内的 svg.h-6.w-6
                 # =========================================================
                 try:
                     # 组合选择器：在文件容器内寻找 Spinner
                     # 容器: div.group.text-token-text-primary.relative.inline-block.text-sm
                     # Spinner: svg.h-6.w-6
                     container_class = "div.group.text-token-text-primary.relative.inline-block.text-sm"
                     spinner_selector = f"{container_class} svg.h-6.w-6"
                     
                     logger.info(f"检查上传状态 (Selector: {spinner_selector})...")
                     
                     # 循环检查直到 Spinner 数量为 0
                     # 设置一个总超时，防止无限循环
                     start_time = time.time()
                     while True:
                         spinner_count = await self.page.locator(spinner_selector).count()
                         
                         if spinner_count == 0:
                             # 再次确认 (Double check) 防止瞬间闪烁
                             await asyncio.sleep(0.5)
                             if await self.page.locator(spinner_selector).count() == 0:
                                 break
                         
                         if time.time() - start_time > 120: # 120秒超时
                             logger.warning("等待文件上传 Spinner 消失超时")
                             break
                             
                         logger.info(f"当前仍有 {spinner_count} 个文件正在上传/处理中...")
                         await asyncio.sleep(1)
                         
                     logger.info("✓ 所有上传加载动画已结束 (Spinner count = 0)")

                 except Exception as e:
                     logger.warning(f"加载动画检测过程异常 (非致命): {e}")
                 # =========================================================

            except Exception as e:
                logger.warning(f"未检测到附件元素 (可能是选择器变化或上传极快): {e}")

            # 5. 再等待按钮变为可用 (二次确认)
            logger.info(f"最终确认: 等待 Send 按钮就绪...")
            
            send_btn = self.page.locator('[data-testid="send-button"]')
            
            try:
                # 稍微缓冲
                await asyncio.sleep(0.5)
                
                if await send_btn.is_visible():
                     # 这里的 wait_for state="enabled" 是 Playwright 的核心等待
                     await send_btn.wait_for(state="enabled", timeout=60000)
                     logger.info("验证成功: Send 按钮已就绪")
                else:
                    logger.warning("验证警告: 找不到 Send 按钮，跳过按钮状态等待")
                
                # 额外缓冲
                await asyncio.sleep(0.5)
                
            except Exception as e:
                logger.error(f"等待 Send 按钮就绪超时或失败: {e}")
                pass
                
            return temp_dir
                
            return temp_dir
            
        except Exception as e:
            logger.error(f"文件上传流程失败: {e}")
            raise

    async def send_message_and_get_json(self, message_text: str, files: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        """
        发送文本消息给 GPT (可选带文件)，等待完整响应，提取并返回 JSON
        
        Args:
            message_text: 要发送的消息文本
            files: 可选文件列表
            
        Returns:
            符合 demo.json 格式的 JSON 对象
        """
        if not self._initialized:
            logger.warning("浏览器未经过角色初始化，将直接发送消息")
        
        temp_dir = None
        
        # 清空上一轮的下载记录
        self.pending_downloads = []
        
        # 使用锁确保串行处理
        async with self.lock:
            try:
                # 1. 先填写文本消息
                if message_text:
                    await self._fill_message_input(message_text)
                
                # 2. 如果有文件，处理上传
                if files:
                    temp_dir = await self.upload_files(files)
                
                # 3. 点击发送
                await self._click_send_button()
                
                # 3. 等待生成完成
                await self._wait_for_completion()
                
                # 4. 获取回复的 HTML
                html_content = await self._get_latest_response_html()
                
                # 5. 下载响应中的图片
                await self._download_images_from_html(html_content)
                
                # 6. 解析为 JSON 格式
                json_response = parse_gpt_response_to_json(html_content)
                
                # 7. 注入文件列表
                if self.pending_downloads:
                    json_response["files"] = self.pending_downloads
                else:
                    json_response["files"] = []
                
                logger.info(f"成功获取 JSON 响应（message 数量: {len(json_response.get('message', []))}, files: {len(self.pending_downloads)}）")
                return json_response
                
            except Exception as e:
                logger.error(f"发送消息并获取 JSON 失败: {e}")
                return {
                    "model": "error",
                    "message": [
                        {
                            "type": "text",
                            "text": f"处理消息时发生错误: {str(e)}"
                        }
                    ]
                }
            finally:
                # 清理临时文件
                if temp_dir and os.path.exists(temp_dir):
                    try:
                        shutil.rmtree(temp_dir)
                        logger.info(f"清理临时目录: {temp_dir}")
                    except Exception as e:
                        logger.warning(f"清理临时目录失败: {e}")
    
    async def get_chat_list(self) -> list:
        """
        获取侧边栏聊天列表（最近15个）
        逻辑：先在历史容器中找 -> 找不到则尝试打开边栏 -> 再次寻找
        """
        if not self.page:
            raise Exception("浏览器未初始化")
        
        try:
            # 辅助函数：执行链接抓取
            async def extract_links():
                # 策略 1: 优先查找 #history
                history_container = self.page.locator("#history")
                
                # 如果 #history 不可见，尝试点击 "你的聊天" / "Your Chats" 展开按钮
                if not await history_container.is_visible():
                    logger.debug("#history 不可见，尝试寻找并点击 '你的聊天' 展开按钮")
                    try:
                        # 定位展开按钮: 包含 "你的聊天" 或 "Your chats" 的 h2 所在的 button
                        # 结构: button > h2(你的聊天)
                        expand_btn = self.page.locator('button:has(h2:has-text("你的聊天")), button:has(h2:has-text("Your chats"))').first
                        
                        if await expand_btn.is_visible():
                            # 只有当 aria-expanded="false" 时才点击，或者直接点击
                            is_expanded = await expand_btn.get_attribute("aria-expanded")
                            if is_expanded != "true":
                                logger.info("点击展开 '你的聊天' 列表...")
                                await expand_btn.click()
                                await asyncio.sleep(0.5) # 等待展开
                    except Exception as e:
                        logger.warning(f"尝试展开历史记录失败: {e}")

                # 策略 2: 再次检查 #history
                if await history_container.is_visible():
                    links = history_container.locator("a[href^='/c/']")
                    logger.debug("从 #history 容器抓取链接")
                    return await process_links(links)

                # 策略 3: 兼容性 - 寻找 nav 里的链接 (Fallback)
                links = self.page.locator("nav a[href^='/c/']")
                logger.debug("尝试从 nav 抓取链接")
                return await process_links(links)

            async def process_links(links_locator):
                count = await links_locator.count()
                results = []
                
                results = []
                
                for i in range(count):
                    try:
                        if i >= 15:  # 限制为最近15个聊天
                            break
                        
                        item = links_locator.nth(i)
                        # 查找标题（优先找 .truncate 内部文本，避免抓到多余按钮文字）
                        title_el = item.locator(".truncate")
                        if await title_el.count() > 0:
                            title = await title_el.inner_text()
                        else:
                            title = await item.inner_text()
                            
                        href = await item.get_attribute("href")
                        
                        # 清理标题
                        title = title.replace("\n", " ").strip()
                        
                        if href and href not in [r['id'] for r in results]:
                            results.append({
                                "id": href,
                                "title": title or "无标题会话"
                            })
                    except:
                        pass
                
                return results
            
            # 1. 直接尝试获取
            chats = await extract_links()
            
            # 2. 如果没找到，并且存在“打开边栏”按钮（根据截图1），则点击它
            if not chats:
                try:
                    # 优先寻找 aria-label="打开边栏"（截图1内容）
                    toggle_btn = self.page.locator("button[aria-label='打开边栏'], button[data-testid='open-sidebar-button']")
                    if await toggle_btn.is_visible():
                        logger.info("侧边栏未显示，尝试点击‘打开边栏’按钮...")
                        await toggle_btn.click()
                        await asyncio.sleep(1.5) # 等待动画
                        chats = await extract_links()
                except Exception as e:
                    logger.warning(f"展开侧边栏失败: {e}")
            
            logger.info(f"获取到 {len(chats)} 个聊天会话")
            return chats
            
        except Exception as e:
            logger.error(f"获取聊天列表失败: {e}")
            return []

    async def get_current_chat_id(self) -> str:
        """获取当前页面聊天的 ID (URL 路径)"""
        if not self.page:
            return ""
        
        try:
            url = self.page.url
            if "/c/" in url:
                # 提取 /c/xxxx-xxxx
                path = "/c/" + url.split("/c/")[-1].split("?")[0]
                return path
        except:
            pass
        return ""
    
    async def switch_chat(self, chat_id: str):
        """
        切换到指定的聊天会话
        
        Args:
            chat_id: 聊天 ID（URL 路径，如 "/c/xxx"）
        """
        if not self.page:
            raise Exception("浏览器未初始化")
        
        try:
            target_url = f"https://chatgpt.com{chat_id}"
            logger.info(f"切换到会话: {target_url}")
            
            await self.page.goto(target_url, timeout=30000)
            await asyncio.sleep(2)  # 等待页面加载
            
            logger.info("✓ 会话切换成功")
            
        except Exception as e:
            logger.error(f"切换会话失败: {e}")
            raise
    
    async def create_new_chat(self):
        """
        创建新的聊天会话
        """
        if not self.page:
            raise Exception("浏览器未初始化")
        
        try:
            # 尝试使用快捷键
            await self.page.keyboard.press("Control+Shift+O")
            await asyncio.sleep(1)
            logger.info("✓ 已创建新聊天")
            
        except Exception as e:
            # 降级：直接访问首页
            try:
                await self.page.goto("https://chatgpt.com/", timeout=30000)
                await asyncio.sleep(2)
                logger.info("✓ 已创建新聊天（通过 URL）")
            except Exception as e2:
                logger.error(f"创建新聊天失败: {e2}")
                raise
    
    async def close(self):
        """关闭浏览器"""
        try:
            if self.browser_context:
                await self.browser_context.close()
            if self.playwright:
                await self.playwright.stop()
            logger.info("浏览器已关闭")
        except Exception as e:
            logger.warning(f"关闭浏览器时出错: {e}")

    # ================= 新增功能：模型发现与切换 =================

    async def _safe_click(self, locator, delay=0.2):
        """
        执行安全的点击操作：Hover -> Delay -> Click
        用于解决动态菜单触发不稳定的问题
        
        Args:
            locator: 元素定位器
            delay: 悬停后的等待时间 (秒)
        """
        try:
            await locator.hover()
            await asyncio.sleep(delay)  # 等待前端响应
            await locator.click()
        except Exception as e:
            logger.error(f"安全点击失败: {e}")
            raise

    async def scan_available_models(self) -> list:
        """
        扫描当前所有可用模型
        1. 激活模型菜单
        2. 遍历一级菜单
        3. 遍历折叠菜单 (Legacy/传统模型) - 延迟 500ms
        4. 返回扁平化列表并缓存
        """
        if not self.page:
            return []
            
        import json
        from config import MODELS_CACHE_FILE
        
        models = []
        try:
            logger.info("开始扫描模型列表...")
            
            # 1. 激活菜单
            btn = self.page.locator('[data-testid="model-switcher-dropdown-button"]')
            if not await btn.is_visible():
                logger.warning("未找到模型切换按钮")
                return []
                
            await self._safe_click(btn)
            
            # 等待菜单渲染
            await self.page.wait_for_selector('[role="menuitem"]', timeout=5000)
            await asyncio.sleep(0.5) # 额外等待渲染
            
            # 2. 获取所有菜单项
            menu_items = await self.page.locator('[role="menuitem"]').all()
            logger.info(f"一级菜单找到 {len(menu_items)} 个项")
            
            processed_ids = set()
            legacy_item = None
            
            for item in menu_items:
                try:
                    text = await item.text_content() or ""
                    text = text.strip()
                    testid = await item.get_attribute("data-testid") or ""
                    
                    logger.debug(f"扫描项: Text='{text}', TestID='{testid}'")
                    
                    # 判断是否为嵌套菜单 (Universal check)
                    # 检查 1: aria-haspopup
                    has_popup = await item.get_attribute("aria-haspopup")
                    
                    # 检查 2: 文本关键词
                    is_legacy_text = "Legacy" in text or "传统模型" in text
                    
                    is_nested = (has_popup == "menu") or is_legacy_text
                    
                    if is_nested:
                        logger.info(f"发现折叠菜单项: {text}")
                        legacy_item = item # 暂存，稍后处理，先收集一级的普通模型
                    else:
                        # 普通项
                        name = await self._extract_model_name(item)
                        if name and testid:
                            models.append({"name": name, "id": testid, "parent": None})
                            processed_ids.add(testid)
                            
                except Exception as e:
                    logger.warning(f"处理菜单项异常: {e}")

            # 3. 处理折叠菜单 (如果有)
            # 如果循环中没找到，尝试显式查找 (Fallback)
            if not legacy_item:
                logger.info("尝试显式查找 '传统模型'...")
                # 尝试通过文本定位
                fallback_loc = self.page.get_by_text("传统模型")
                if await fallback_loc.count() > 0 and await fallback_loc.first.is_visible():
                   legacy_item = fallback_loc.first
                   logger.info("通过显式查找找到了 '传统模型'")
                else:
                    # 尝试 Legacy
                    fallback_loc_en = self.page.get_by_text("Legacy Model")
                    if await fallback_loc_en.count() > 0 and await fallback_loc_en.first.is_visible():
                        legacy_item = fallback_loc_en.first
                        logger.info("通过显式查找找到了 'Legacy Model'")

            if legacy_item:
                try:
                    # 获取父级 ID (如果有)
                    legacy_id = await legacy_item.get_attribute("data-testid") or "legacy-menu"
                    
                    logger.info("正在展开折叠菜单 (延迟 500ms)...")
                    await self._safe_click(legacy_item, delay=0.5)
                    await asyncio.sleep(0.5) # 等待展开
                    
                    # 重新抓取所有可见的 menuitem
                    # 策略：抓取所有，排除已处理的 IDs
                    current_items = await self.page.locator('[role="menuitem"]').all()
                    logger.info(f"展开后共可见 {len(current_items)} 个项")
                    
                    for sub in current_items:
                        sub_testid = await sub.get_attribute("data-testid") or ""
                        
                        # 排除已处理的一级菜单项 和 父级本身
                        if sub_testid and sub_testid not in processed_ids and sub_testid != legacy_id:
                            name = await self._extract_model_name(sub)
                            if name:
                                logger.info(f"  -> 发现子模型: {name}")
                                models.append({
                                    "name": name, 
                                    "id": sub_testid, 
                                    "parent": legacy_id # 记录父级ID以便切换时使用
                                })
                except Exception as e:
                    logger.error(f"处理折叠菜单内容失败: {e}")

            # 关闭菜单
            await self.page.keyboard.press("Escape")
            
            # 去重
            unique_models = []
            seen_ids = set()
            for m in models:
                if m['id'] and m['id'] not in seen_ids:
                    unique_models.append(m)
                    seen_ids.add(m['id'])
            
            logger.info(f"扫描完成，发现 {len(unique_models)} 个模型")
            
            # 缓存
            with open(MODELS_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump({
                    "updated_at": str(datetime.now()),
                    "models": unique_models
                }, f, ensure_ascii=False, indent=2)
                
            return unique_models
            
        except Exception as e:
            logger.error(f"扫描模型失败: {e}")
            return []

    async def get_current_model_name(self) -> str:
        """
        获取当前页面显示的模型名称
        根据用户需求，特别检测 .text-token-text-tertiary 元素 (如 "5.2 Instant")
        """
        if not self.page: return "Unknown"
        
        try:
            # 1. 检测特定元素 (针对 5.2 Instant 等)
            special_el = self.page.locator(".text-token-text-tertiary")
            if await special_el.count() > 0 and await special_el.first.is_visible():
                text = await special_el.first.inner_text()
                if text:
                    logger.info(f"检测到特定模型标识: {text}")
                    return text
            
            # 2. 从顶部按钮获取 (通用)
            btn = self.page.locator('[data-testid="model-switcher-dropdown-button"]')
            if await btn.is_visible():
                # 尝试获取按钮内的文本
                text = await btn.inner_text()
                # 按钮文本可能包含 "ChatGPT 4o" 和 "Plus" 等多余信息
                # 简单清洗：取第一行或主要部分
                clean_text = text.split('\n')[0].strip()
                return clean_text
                
        except Exception as e:
            logger.warning(f"获取当前模型失败: {e}")
        
        return "Unknown"

    async def _extract_model_name(self, item_locator) -> str:
        """从菜单项中提取纯净的模型名称"""
        try:
            # 策略：优先找 flex 布局中的第一个 span，或者字号最大的文本
            # 简单实现：获取 text，分割换行，丢弃 "Auto", "Plus" 等短词
            
            # 获取内部 HTML helper
            # 也可以尝试寻找特定的 class，但 class 是混淆的
            # 通常结构: div(name) + div(desc)
            # 或者 div(flex) > div(name)
            
            text = await item_locator.inner_text()
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            
            if not lines:
                return ""
            
            # 第一行通常是模型名
            candidate = lines[0]
            
            # 过滤掉显然不是模型名的（如 "升级到 Plus" 按钮可能混进去，但理应有不同的 role）
            return candidate
        except:
            return ""

    async def switch_model(self, target_model_id: str):
        """
        切换到指定模型
        """
        if not self.page:
            raise Exception("浏览器未初始化")
            
        import json
        from config import MODELS_CACHE_FILE
        
        # 读取缓存以通过 ID 查找父级关系
        parent_id = None
        try:
            if os.path.exists(MODELS_CACHE_FILE):
                with open(MODELS_CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for m in data.get("models", []):
                        if m["id"] == target_model_id:
                            parent_id = m.get("parent")
                            break
        except:
            pass
            
        try:
            # 1. 打开主菜单
            btn = self.page.locator('[data-testid="model-switcher-dropdown-button"]')
            await self._safe_click(btn)
            await self.page.wait_for_selector('[role="menuitem"]', timeout=3000)
            
            # 检查目标是否立即可见
            target_item = self.page.locator(f'[data-testid="{target_model_id}"]')
            
            # 2. 如果有父级，或者目标不可见，尝试寻找并打开父级 (传统模型)
            # 即使缓存没有 parent_id，如果目标不可见，也尝试找一下传统模型
            if parent_id or not await target_item.is_visible():
                logger.info(f"目标模型可能在二级菜单中 (Parent: {parent_id})")
                
                # 定义寻找父级的方法
                parent_locators = []
                if parent_id and parent_id != "legacy-menu":
                    parent_locators.append(self.page.locator(f'[data-testid="{parent_id}"]'))
                
                # 文本定位 (作为后备或主要手段)
                parent_locators.append(self.page.locator('[role="menuitem"]').filter(has_text="传统模型"))
                parent_locators.append(self.page.locator('[role="menuitem"]').filter(has_text="Legacy"))
                parent_locators.append(self.page.get_by_text("传统模型"))
                
                parent_found = False
                for loc in parent_locators:
                    if await loc.count() > 0 and await loc.first.is_visible():
                        logger.info(f"找到父级菜单元素: {loc}")
                        # 关键：Hover -> Wait -> Click
                        await loc.first.hover()
                        await asyncio.sleep(0.5)
                        await loc.first.click()
                        await asyncio.sleep(0.8) # 等待展开
                        parent_found = True
                        break
                
                if not parent_found:
                    logger.warning("未能找到父级菜单 '传统模型/Legacy'，尝试直接查找目标...")

            # 3. 点击目标模型
            if await target_item.count() > 0:
                 # 再次检查可见性 (可能在滚动区域或折叠菜单中)
                 if not await target_item.is_visible():
                     await target_item.scroll_into_view_if_needed()
                 
                 if await target_item.is_visible():
                    logger.info(f"点击目标模型 ID: {target_model_id}")
                    await self._safe_click(target_item)
                    await asyncio.sleep(1)
                    logger.info("模型切换操作已执行")
                 else:
                     logger.error(f"目标模型 {target_model_id} 仍然不可见")
                     await self.page.keyboard.press("Escape")
            else:
                logger.error(f"未找到目标模型元素: {target_model_id}")
                await self.page.keyboard.press("Escape")
                
        except Exception as e:
            logger.error(f"切换模型失败: {e}")
            raise
