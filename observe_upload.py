import asyncio
import base64
import os
import time
from browser_handler import BrowserHandler
from playwright.async_api import Page

def create_dummy_image():
    # 1x1 red pixel PNG
    img_data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    return img_data

async def observer(page: Page, stop_event: asyncio.Event):
    """
    持续观察 DOM 状态
    """
    print("--- 开始 DOM 观察 ---")
    start_time = time.time()
    
    while not stop_event.is_set():
        try:
            timestamp = f"{time.time() - start_time:.2f}s"
            
            # 1. 检查发送按钮状态
            send_circles = page.locator('button[data-testid="send-button"]')
            send_btn_count = await send_circles.count()
            
            send_status = "未找到"
            if send_btn_count > 0:
                is_disabled = await send_circles.first.is_disabled()
                is_visible = await send_circles.first.is_visible()
                # 获取 aria-label 和 disabled 属性
                disabled_attr = await send_circles.first.get_attribute("disabled")
                send_status = f"可见: {is_visible}, 禁用: {is_disabled}, Disabled属性: {disabled_attr}"
            
            # 2. 检查附件元素
            # 使用更广泛的选择器来捕捉任何可能的附件形态
            attachments = page.locator('[data-testid^="attachment-"], .group.relative:has(div[class*="text-token-text-primary"])')
            att_count = await attachments.count()
            
            # [NEW] 检查上传状态指示器 (Circle/SVG)
            # 用户反馈上传中会出现 circle/svg
            upload_spinners = page.locator('.composer-parent').locator('svg circle, svg.animate-spin')
            spinner_count = await upload_spinners.count()

            print(f"[{timestamp}] Send按钮: [{send_status}] | 附件数: {att_count} | Spinner(svg/circle): {spinner_count}")
            
            # 如果有 Spinner，打印其父级 HTML 以确认结构
            if spinner_count > 0:
                 parent = upload_spinners.first.locator('..')
                 try:
                    html = await parent.evaluate("el => el.outerHTML")
                    print(f"    -> Spinner Parent HTML: {html[:200]}...")
                 except: pass

            # 如果有附件，打印第一个附件的 HTML 片段 (前 100 字符)
            if att_count > 0:
                first_html = await attachments.first.evaluate("el => el.outerHTML")
                # 简化 HTML 输出，去除过长内容
                print(f"    -> 附件HTML片段: {first_html[:150]}...")

            await asyncio.sleep(0.5) 
            
        except Exception as e:
            print(f"观察出错: {e}")
            await asyncio.sleep(0.5)

async def main():
    handler = BrowserHandler() 
    # 注意: headless=False 以便如果用户也在看屏幕能看到，
    # 但 BrowserHandler 默认配置可能已经写死在类里了（看之前的代码是在 _start_browser 写死的 headless=False）
    
    try:
        print("1. 启动浏览器...")
        await handler._start_browser()
        
        # 确保在聊天页面
        if "/c/" not in handler.page.url:
             print("导航到首页...")
             await handler.page.goto("https://chatgpt.com/")
             await asyncio.sleep(3)

        # 2. 准备文件
        img_data = create_dummy_image()
        b64_str = base64.b64encode(img_data).decode('utf-8')
        # 创建一个文件
        files = [
            {"filename": "test_obs_1.png", "base64_content": b64_str}
        ]
        
        print("2. 启动观察者任务...")
        stop_event = asyncio.Event()
        obs_task = asyncio.create_task(observer(handler.page, stop_event))
        
        print("3. 执行上传 (upload_files)...")
        # 这里的 upload_files 内部已经包含了 "等待附件出现" 和 "等待按钮可用" 的逻辑
        # 我们通过日志看看它在这些等待期间 DOM 是什么样子的
        temp_dir = await handler.upload_files(files)
        print(">>> upload_files 函数返回 <<<")
        
        # 再多观察几秒返回后的状态
        print("4. 上传后持续观察 5秒...")
        await asyncio.sleep(5)
        
        # 停止观察
        stop_event.set()
        await obs_task
        
        print("测试完成，未发送消息。")

    except Exception as e:
        print(f"主程序错误: {e}")
    finally:
        await handler.close()
        if 'temp_dir' in locals() and temp_dir and os.path.exists(temp_dir):
            import shutil
            shutil.rmtree(temp_dir)

if __name__ == "__main__":
    current_loop = asyncio.get_event_loop()
    if current_loop.is_running():
        # 如果已有 loop (如在 Jupyter 或某些环境中)，则创建 task
        # 但在命令行运行通常没有 separate loop running
        asyncio.create_task(main())
    else:
        asyncio.run(main())
