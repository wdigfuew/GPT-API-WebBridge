import asyncio
import uvicorn
from browser_handler import BrowserHandler
import api_server
from config import API_HOST, API_PORT
from utils.logger import get_logger

logger = get_logger(__name__)


def show_menu():
    """
    显示控制台菜单
    
    Returns:
        用户选择的选项
    """
    print("\n" + "="*50)
    print(" " * 10 + "GPT-Web-Bridge API 中间程序")
    print("="*50)
    print("1. 切换模型 [占位符]")
    print("2. 启动 API 服务")
    print("3. 退出程序")
    print("="*50)
    choice = input("请选择操作: ").strip()
    return choice


async def start_service():
    """
    启动服务流程：
    1. 获取用户输入的人物性格设定
    2. 启动浏览器
    3. 发送系统指令并初始化
    4. 启动 FastAPI 服务
    """
    try:
        # 第一步：获取人物性格设定
        print("\n" + "-"*50)
        print("【初始化阶段】")
        print("-"*50)
        character_setting = input("请输入人物性格设定（例如：你是一个傲娇的猫娘）: ").strip()
        
        if not character_setting:
            character_setting = "你是一个专业、友好的 AI 助手"
            logger.info(f"使用默认性格设定: {character_setting}")
        
        # 第二步：启动浏览器
        print("\n正在启动浏览器...")
        browser = await BrowserHandler.create()
        
        # 第三步：发送系统指令并初始化
        print(f"\n正在设置角色: {character_setting}")
        await browser.initialize_with_character(character_setting)
        
        print("\n✓ 初始化完成！")
        print("-"*50)
        
        # 第四步：设置 browser_handler 并启动 API 服务
        print("\n【启动 API 服务】")
        print("-"*50)
        api_server.set_browser_handler(browser)
        
        print(f"\n✓ API 服务已启动")
        print(f"✓ 监听地址: http://{API_HOST}:{API_PORT}")
        print(f"✓ 接口文档: http://localhost:{API_PORT}/docs")
        print("\n按 Ctrl+C 停止服务")
        print("-"*50 + "\n")
        
        # 启动 uvicorn 服务器
        config = uvicorn.Config(
            api_server.app,
            host=API_HOST,
            port=API_PORT,
            log_level="info"
        )
        server = uvicorn.Server(config)
        await server.serve()
        
    except KeyboardInterrupt:
        print("\n\n收到停止信号，正在关闭...")
        if 'browser' in locals():
            await browser.close()
    except Exception as e:
        logger.error(f"启动服务失败: {e}")
        print(f"\n❌ 启动失败: {e}")
        if 'browser' in locals():
            await browser.close()
        raise


def main():
    """
    主函数：显示菜单并处理用户选择
    """
    while True:
        choice = show_menu()
        
        if choice == "1":
            print("\n⚠️  切换模型功能暂未实现，敬请期待\n")
            input("按回车键继续...")
        
        elif choice == "2":
            # 启动 API 服务
            try:
                asyncio.run(start_service())
            except KeyboardInterrupt:
                print("\n服务已停止")
            except Exception as e:
                logger.error(f"服务异常退出: {e}")
                input("\n按回车键返回主菜单...")
            # 服务停止后返回菜单
            continue
        
        elif choice == "3":
            print("\n👋 再见！")
            break
        
        else:
            print("\n❌ 无效的选择，请重新输入\n")
            input("按回车键继续...")


if __name__ == "__main__":
    # 直接启动 GUI 界面
    try:
        import tkinter as tk
        from gpt_bridge_gui import GPTBridgeGUI
        
        root = tk.Tk()
        app = GPTBridgeGUI(root)
        
        # 设置关闭窗口事件
        def on_closing():
            if app.is_running:
                from tkinter import messagebox
                if messagebox.askokcancel("退出", "服务正在运行，确定要退出吗？"):
                    app.stop_service()
                    root.destroy()
            else:
                root.destroy()
        
        root.protocol("WM_DELETE_WINDOW", on_closing)
        root.mainloop()
        
    except ImportError as e:
        logger.error(f"无法启动 GUI: {e}")
        print("\n❌ 无法启动 GUI 界面")
        print("请确保已安装 tkinter")
        print("\n您也可以使用命令行版本：")
        print("  python gpt_bridge_gui.py")
    except Exception as e:
        logger.error(f"程序异常: {e}")
        print(f"\n❌ 程序异常: {e}")
