import tkinter as tk
from tkinter import ttk, scrolledtext, messagebox, filedialog
import shutil
import base64
import asyncio
import threading
import queue
from datetime import datetime
from browser_handler import BrowserHandler
import api_server
from config import API_HOST, API_PORT, load_settings, save_settings, MODELS_CACHE_FILE
import json
import os
import uvicorn
from utils.logger import get_logger

logger = get_logger(__name__)


class GPTBridgeGUI:
    """GPT-Web-Bridge GUI 主窗口"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("GPT-Web-Bridge 控制台V1.2")
        self.root.geometry("1000x700")  # 加大窗口以适应侧边栏
        self.root.resizable(True, True)
        
        # 状态变量
        self.browser_handler = None
        self.server_thread = None
        self.service_loop = None # 保存服务线程的事件循环
        self.is_running = False
        self.log_queue = queue.Queue()
        self.chat_data = []  # 存储聊天列表数据
        self.models_data = [] # 存储模型列表数据
        
        self.models_data = [] # 存储模型列表数据
        
        # 创建 UI
        self.create_ui()
        
        # 启动日志更新循环
        self.update_logs()
        
        # 加载本地模型缓存
        self.load_models_from_cache()

        # 初始加载文件列表
        self.refresh_file_list()
        
    def create_ui(self):
        """创建用户界面 - 左右分栏布局"""
        # 主容器：水平分割
        main_paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_paned.pack(fill=tk.BOTH, expand=True)
        
        # ===== 左侧侧边栏 =====
        sidebar_frame = ttk.Frame(main_paned, width=250)
        main_paned.add(sidebar_frame, weight=1)
        
        # 1. 新建对话按钮 (顶部)
        new_chat_btn = ttk.Button(sidebar_frame, text="✚ 新建对话", command=self.create_new_chat)
        new_chat_btn.pack(fill=tk.X, padx=5, pady=5)
        
        # 2. 刷新按钮
        refresh_btn = ttk.Button(sidebar_frame, text="🔄 刷新列表", command=self.refresh_chat_list)
        refresh_btn.pack(fill=tk.X, padx=5, pady=(0, 5))
        
        # 3. 历史记录列表 (中间)
        list_frame = ttk.LabelFrame(sidebar_frame, text="历史记录", padding="2")
        list_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=2)
        
        # 使用 Listbox + Scrollbar
        self.chat_listbox = tk.Listbox(list_frame, height=20, selectmode=tk.SINGLE, font=('Arial', 10))
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.chat_listbox.yview)
        self.chat_listbox.configure(yscrollcommand=scrollbar.set)
        
        self.chat_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # 绑定点击事件
        self.chat_listbox.bind('<<ListboxSelect>>', self.on_chat_selected)
        
        
        # ===== 右侧主区域 =====
        main_content = ttk.Frame(main_paned)
        main_paned.add(main_content, weight=3)
        
        # 配置区域
        config_frame = ttk.LabelFrame(main_content, text="服务配置", padding="10")
        config_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # Model Selection Area
        model_frame = ttk.Frame(config_frame)
        model_frame.pack(fill=tk.X, pady=5)
        
        # Row 1: Current Model Display
        row_current = ttk.Frame(model_frame)
        row_current.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(row_current, text="当前模型: ").pack(side=tk.LEFT)
        self.current_model_label = ttk.Label(row_current, text="未知", font=('Arial', 9, 'bold'), foreground="blue")
        self.current_model_label.pack(side=tk.LEFT)
        
        # Row 2: Model Selection
        row_select = ttk.Frame(model_frame)
        row_select.pack(fill=tk.X)
        ttk.Label(row_select, text="选择模型: ").pack(side=tk.LEFT)
        
        self.model_var = tk.StringVar()
        self.model_combo = ttk.Combobox(row_select, textvariable=self.model_var, state="readonly", width=30)
        self.model_combo.pack(side=tk.LEFT, padx=5)
        self.model_combo.bind("<<ComboboxSelected>>", self.on_model_selected)
        
        ttk.Button(row_select, text="🔍 扫描模型", command=self.refresh_models).pack(side=tk.LEFT, padx=5)
        
        # 第一行：状态和端口
        row1 = ttk.Frame(config_frame)
        row1.pack(fill=tk.X, pady=2)
        
        ttk.Label(row1, text="状态: ").pack(side=tk.LEFT)
        self.status_text = ttk.Label(row1, text="未启动", foreground="red")
        self.status_text.pack(side=tk.LEFT)
        
        ttk.Label(row1, text=" | 端口: ").pack(side=tk.LEFT, padx=(10, 0))
        self.port_entry = ttk.Entry(row1, width=10)
        self.port_entry.insert(0, str(API_PORT))
        self.port_entry.pack(side=tk.LEFT)
        
        # 第二行：性格设定 & 恢复选项
        row2 = ttk.Frame(config_frame)
        row2.pack(fill=tk.X, pady=5)
        
        # 恢复会话复选框 (新增)
        self.resume_var = tk.BooleanVar(value=True) # 默认选中
        ttk.Checkbutton(row2, text="恢复上次会话", variable=self.resume_var).pack(side=tk.LEFT, padx=(0, 10))
        
        ttk.Label(row2, text="人设: ").pack(side=tk.LEFT)
        self.character_entry = ttk.Entry(row2)
        self.character_entry.insert(0, "你是一个专业、友好的 AI 助手")
        self.character_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        # 控制按钮
        btn_frame = ttk.Frame(main_content)
        btn_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # ===== 新增：文件管理器区域 =====
        files_frame = ttk.LabelFrame(main_content, text="文件管理器 (temp_data)", padding="5")
        files_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # 文件列表布局 (Listbox + Scrollbar)
        file_list_container = ttk.Frame(files_frame)
        file_list_container.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
        
        self.file_listbox = tk.Listbox(file_list_container, height=6, selectmode=tk.MULTIPLE, font=('Consolas', 9))
        file_scrollbar = ttk.Scrollbar(file_list_container, orient=tk.VERTICAL, command=self.file_listbox.yview)
        self.file_listbox.configure(yscrollcommand=file_scrollbar.set)
        
        self.file_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        file_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # 文件操作工具栏
        file_toolbar = ttk.Frame(files_frame)
        file_toolbar.pack(fill=tk.X, pady=(5, 0))
        
        ttk.Button(file_toolbar, text="📂 导入文件", command=self.import_files).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(file_toolbar, text="🔄 刷新列表", command=self.refresh_file_list).pack(side=tk.LEFT, padx=(0, 5))
        self.btn_upload_selected = ttk.Button(file_toolbar, text="⬆️ 上传选中", command=self.upload_selected_files, state=tk.DISABLED)
        self.btn_upload_selected.pack(side=tk.LEFT, padx=(0, 5))
        
        # ===== 原有控制按钮区域 (移动到下方或合并) =====
        
        self.start_button = ttk.Button(btn_frame, text="🚀 启动服务", command=self.start_service)
        self.start_button.pack(side=tk.LEFT, padx=(0, 5))
        
        self.stop_button = ttk.Button(btn_frame, text="⏹️ 停止服务", command=self.stop_service, state=tk.DISABLED)
        self.stop_button.pack(side=tk.LEFT, padx=(0, 5))
        
        self.reinit_button = ttk.Button(btn_frame, text="🔄 重发设定", command=self.reinitialize_session, state=tk.DISABLED)
        self.reinit_button.pack(side=tk.LEFT, padx=(0, 5))
        
        self.upload_test_button = ttk.Button(btn_frame, text="📤 测试上传", command=self.run_upload_test, state=tk.DISABLED)
        self.upload_test_button.pack(side=tk.LEFT, padx=(0, 5))
        
        self.test_button = ttk.Button(btn_frame, text="🧪 打开测试页面", command=self.open_test_page)
        self.test_button.pack(side=tk.RIGHT)
        
        ttk.Button(btn_frame, text="🗑️ 清空日志", command=self.clear_logs).pack(side=tk.RIGHT, padx=5)

        # 日志区域
        log_frame = ttk.LabelFrame(main_content, text="运行日志", padding="5")
        log_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.log_text = scrolledtext.ScrolledText(log_frame, state='normal', height=10, font=('Consolas', 9))
        self.log_text.pack(fill=tk.BOTH, expand=True)
        
        # 配置日志颜色标签
        self.log_text.tag_config("INFO", foreground="black")
        self.log_text.tag_config("SUCCESS", foreground="green", font=('Consolas', 9, 'bold'))
        self.log_text.tag_config("WARNING", foreground="orange")
        self.log_text.tag_config("ERROR", foreground="red", font=('Consolas', 9, 'bold'))

    def load_models_from_cache(self):
        """从本地缓存加载模型列表"""
        if os.path.exists(MODELS_CACHE_FILE):
            try:
                with open(MODELS_CACHE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    models = data.get("models", [])
                    self.update_model_ui(models)
                    self.log(f"已加载 {len(models)} 个缓存模型", "INFO")
            except Exception as e:
                self.log(f"加载模型缓存失败: {e}", "WARNING")

    def update_model_ui(self, models):
        """更新模型下拉框"""
        self.models_data = models
        # 提取显示名称
        names = [m["name"] for m in models]
        self.model_combo["values"] = names
        if names:
            self.model_combo.set(names[0]) # 默认选中第一个

    def update_model_selection(self, model_name):
        """更新当前选中的模型显示 (用于启动时/切换后)"""
        # 1. 更新当前模型 Label (只读)
        self.current_model_label.config(text=model_name)
        
        # 2. 如果下拉框的值不匹配，尝试同步（可选）
        current_combo = self.model_var.get()
        if current_combo != model_name:
             # 如果模型在下拉菜单中，则选中它
             if model_name in self.model_combo["values"]:
                 self.model_var.set(model_name)
             else:
                 # 否则保持下拉框不变，或者设为空
                 pass
            
    def refresh_models(self):
        """刷新模型列表"""
        if not self.is_running:
            messagebox.showwarning("提示", "请先启动服务")
            return
            
        self.log("正在扫描可用模型...", "INFO")
        
        def on_success(models):
            self.log(f"✓ 扫描完成，发现 {len(models)} 个模型", "SUCCESS")
            self.update_model_ui(models)
            
        self.run_safe_browser_task(
            lambda: self.browser_handler.scan_available_models(),
            on_success,
            "扫描模型失败"
        )

    def on_model_selected(self, event):
        """处理模型选择"""
        if not self.is_running:
            return
            
        selected_name = self.model_var.get()
        # 查找对应 ID
        target_id = None
        for m in self.models_data:
            if m["name"] == selected_name:
                target_id = m["id"]
                break
        
        if target_id:
            self.log(f"正在切换模型: {selected_name}...", "INFO")
            
            async def switch_and_verify():
                # 1. 执行切换
                await self.browser_handler.switch_model(target_id)
                # 2. 等待 UI 刷新 (switch_model 内部已有部分等待，这里再确认一下)
                await asyncio.sleep(1.0)
                # 3. 获取页面上的实际模型名称
                return await self.browser_handler.get_current_model_name()

            def on_success(real_model_name):
                self.log(f"✓ 切换完成，当前页面显示: {real_model_name}", "SUCCESS")
                self.update_model_selection(real_model_name)
                
            self.run_safe_browser_task(
                switch_and_verify,
                on_success,
                "切换模型失败"
            )

    # ... (Rest of existing methods)
    
    def log(self, message, level="INFO"):
        """添加日志消息"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_entry = f"[{timestamp}] {message}\n"
        self.log_queue.put((log_entry, level))
        
    def update_logs(self):
        """定期更新日志显示"""
        try:
            while True:
                log_entry, level = self.log_queue.get_nowait()
                self.log_text.insert(tk.END, log_entry, level)
                self.log_text.see(tk.END)
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self.update_logs)
    
    def clear_logs(self):
        """清空日志"""
        self.log_text.delete(1.0, tk.END)
        self.log("日志已清空", "INFO")
    
    def start_service(self):
        """启动服务"""
        if self.is_running:
            return
        
        character = self.character_entry.get().strip()
        try:
            port = int(self.port_entry.get())
        except ValueError:
            messagebox.showerror("错误", "端口必须是数字")
            return
        
        # 禁用输入
        self.start_button.config(state=tk.DISABLED)
        self.character_entry.config(state=tk.DISABLED)
        self.port_entry.config(state=tk.DISABLED)
        self.status_text.config(text="启动中...", foreground="orange")
        
        # 启动服务线程
        self.server_thread = threading.Thread(target=self._run_service, args=(port, character), daemon=True)
        self.server_thread.start()
        
    def _run_service(self, port, character):
        """在后台线程运行服务"""
        import api_server
        try:
            self.log("="*50, "INFO")
            self.log("正在启动 GPT-Web-Bridge 服务...", "INFO")
            
            # 1. 创建并设置新的事件循环
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self.service_loop = loop 
            
            # --- 准备启动参数 ---
            should_try_resume = self.resume_var.get()
            settings = load_settings()
            last_chat_url = settings.get("last_chat_url")
            
            start_url = None
            run_init = True
            
            if should_try_resume and last_chat_url:
                # 构造完整 URL
                if last_chat_url.startswith("/c/"):
                     start_url = f"https://chatgpt.com{last_chat_url}"
                else:
                     start_url = last_chat_url # 假设是完整 URL 或其他情况
                
                self.log(f"将直接启动到会话: {last_chat_url}", "INFO")
                run_init = False # 假设恢复成功，先标记为不需要初始化
            
            # 2. 启动浏览器
            self.log("正在启动浏览器...", "INFO")
            # 传入启动 URL
            self.browser_handler = loop.run_until_complete(BrowserHandler.create(start_url)) 
            self.log("✓ 浏览器启动成功", "SUCCESS")
            
            # 再次确认是否在目标页面 (防止跳转被重定向或失效)
            if start_url:
                 # 可以简单检查一下 URL
                 current_path = loop.run_until_complete(self.browser_handler.get_current_chat_id())
                 if current_path == last_chat_url:
                     self.log("✓ 成功恢复上次会话", "SUCCESS")
                 else:
                     self.log(f"恢复会话可能未成功/重定向 (当前: {current_path})，尝试重新初始化...", "WARNING")
                     # 如果 URL 不对，可能需要初始化或者是新会话
                     # 这里策略：如果不匹配，视作新会话，执行初始化
                     run_init = True
            else:
                 if not should_try_resume:
                    self.log("用户选择不恢复会话，启动新会话", "INFO")
                 else:
                    self.log("未找到上次会话记录，启动新会话", "INFO")
            
            if run_init:
                # 3. 初始化角色 (标准流程)
                self.log(f"正在设置角色...", "INFO")
                loop.run_until_complete(self.browser_handler.initialize_with_character(character))
                self.log("✓ 角色初始化完成", "SUCCESS")
                
                # 保存新会话 ID
                new_id = loop.run_until_complete(self.browser_handler.get_current_chat_id())
                if new_id:
                    save_settings("last_chat_url", new_id)
                    self.log(f"已保存新会话记录: {new_id}", "INFO")
            
            # 4. 绑定 Handler 到 API
            api_server.set_browser_handler(self.browser_handler)
            
            # 5. 更新 UI 状态
            self.root.after(0, lambda: self._on_service_started(port))
            
            # 检查模型列表
            # 如果本地没有模型缓存，尝试自动更新一次（可选，但可能会打断用户）
            # 这里我们选择被动：用户需要点击“扫描模型”
            # 或者我们在 GUI 初始化时已经加载了缓存，现在如果缓存是空的，可以在后台悄悄扫描吗？
            # 扫描需要操作浏览器，会干扰用户。还是让用户手动点比较好。
            
            # 6. 启动 API 服务器
            self.log(f"✓ API 监听端口: {port}", "SUCCESS")
            
            # 自动刷新一次列表
            self.root.after(2000, self.refresh_chat_list)
            
            # --- 新增：自动检测当前模型 ---
            self.log("正在检测当前模型...", "INFO")
            current_model = loop.run_until_complete(self.browser_handler.get_current_model_name())
            self.log(f"检测到当前模型: {current_model}", "INFO")
            
            # 更新下拉框显示
            if current_model and current_model != "Unknown":
                self.root.after(0, lambda: self.update_model_selection(current_model))
                # 如果当前模型不在列表中，也许可以尝试刷新一下？
                # 这里暂时简单设置显示值
            
            config = uvicorn.Config(api_server.app, host=API_HOST, port=port, log_level="warning")
            server = uvicorn.Server(config)
            loop.run_until_complete(server.serve())
            
        except Exception as e:
            self.log(f"❌ 启动失败: {e}", "ERROR")
            self.root.after(0, self._on_service_stopped)
            
    def reinitialize_session(self):
        """手动重发设定和规则"""
        if not self.is_running: return
        
        character = self.character_entry.get()
        self.log(f"正在重新发送设定...", "INFO")
        
        def on_success(_):
            self.log("✓ 设定已重新发送", "SUCCESS")
            
        self.run_safe_browser_task(
            lambda: self.browser_handler.initialize_with_character(character),
            on_success,
            "发送设定失败"
        )

    def run_upload_test(self):
        """运行上传测试"""
        if not self.is_running: return
        
        self.log("正在运行上传测试...", "INFO")
        
        def test_worker():
            try:
                # 动态导入以免循环依赖或启动时错误
                import verify_upload
                import io
                import sys
                
                # 捕获 stdout
                captured_output = io.StringIO()
                original_stdout = sys.stdout
                sys.stdout = captured_output
                
                try:
                    verify_upload.verify_upload()
                finally:
                    sys.stdout = original_stdout
                    
                output = captured_output.getvalue()
                
                # 在主线程显示结果
                self.root.after(0, lambda: self.log(f"测试输出:\n{output}", "INFO"))
                self.root.after(0, lambda: self.log("✓ 上传测试完成", "SUCCESS"))
                
            except Exception as e:
                self.root.after(0, lambda: self.log(f"❌ 测试失败: {e}", "ERROR"))

        # 在新线程运行，防止卡死 UI
        threading.Thread(target=test_worker, daemon=True).start()

    def _on_service_started(self, port):
        self.is_running = True
        self.status_text.config(text=f"运行中 ({port})", foreground="green")
        self.stop_button.config(state=tk.NORMAL)
        self.reinit_button.config(state=tk.NORMAL)
        self.upload_test_button.config(state=tk.NORMAL)
        self.btn_upload_selected.config(state=tk.NORMAL)
        
    def _on_service_stopped(self):
        self.is_running = False
        self.status_text.config(text="未启动", foreground="red")
        self.start_button.config(state=tk.NORMAL)
        self.character_entry.config(state=tk.NORMAL)
        self.port_entry.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
        self.reinit_button.config(state=tk.DISABLED)
        self.upload_test_button.config(state=tk.DISABLED)
        self.btn_upload_selected.config(state=tk.DISABLED)
        self.service_loop = None # 清理 Loop 引用

    # ================= 文件管理功能 =================
    
    def refresh_file_list(self):
        """刷新文件列表"""
        temp_root = "temp_data"
        if not os.path.exists(temp_root):
             os.makedirs(temp_root, exist_ok=True)
             
        self.file_listbox.delete(0, tk.END)
        self.files_map = [] # 存储完整路径
        
        extensions = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.txt', '.pdf', '.py', '.js', '.html', '.json', '.md'}
        
        try:
            # 递归或仅扫描顶层？由于 temp_data 结构是 req_xxx/file，建议扫描所有层级
            for root, dirs, files in os.walk(temp_root):
                for file in files:
                    ext = os.path.splitext(file)[1].lower()
                    if ext in extensions:
                        full_path = os.path.join(root, file)
                        # 显示相对路径
                        rel_path = os.path.relpath(full_path, temp_root)
                        self.file_listbox.insert(tk.END, f"📄 {rel_path}")
                        self.files_map.append(full_path)
            
            self.log(f"已刷新文件列表: 找到 {len(self.files_map)} 个文件", "INFO")
        except Exception as e:
            self.log(f"刷新文件列表失败: {e}", "WARNING")

    def import_files(self):
        """导入文件到 temp_data"""
        files = filedialog.askopenfilenames(title="选择要导入的文件")
        if not files: return
        
        # 创建新的导入目录
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        import_dir = os.path.join("temp_data", f"manual_{timestamp}")
        os.makedirs(import_dir, exist_ok=True)
        
        count = 0
        for src in files:
            try:
                fname = os.path.basename(src)
                dst = os.path.join(import_dir, fname)
                shutil.copy2(src, dst)
                count += 1
            except Exception as e:
                self.log(f"导入 {src} 失败: {e}", "ERROR")
                
        self.log(f"成功导入 {count} 个文件", "SUCCESS")
        self.refresh_file_list()

    def upload_selected_files(self):
        """上传选中的文件"""
        if not self.is_running:
            messagebox.showwarning("提示", "请先启动服务")
            return
            
        indices = self.file_listbox.curselection()
        if not indices:
            messagebox.showinfo("提示", "请先选择要上传的文件")
            return
            
        selected_paths = [self.files_map[i] for i in indices]
        
        # 准备上传数据
        upload_payload = []
        for path in selected_paths:
            try:
                with open(path, "rb") as f:
                    content = f.read()
                    b64_str = base64.b64encode(content).decode('utf-8')
                    upload_payload.append({
                        "filename": os.path.basename(path),
                        "base64_content": b64_str
                    })
            except Exception as e:
                self.log(f"读取文件失败: {path} ({e})", "ERROR")
                return

        if not upload_payload: return
        
        self.log(f"正在上传 {len(upload_payload)} 个文件...", "INFO")
        
        def on_success(temp_dir):
            self.log("✓ 文件上传成功，已准备好发送", "SUCCESS")
            # 不自动清理 temp_dir，因为文件可能还在用，或者是手动导入的
            
        self.run_safe_browser_task(
            lambda: self.browser_handler.upload_files(upload_payload),
            on_success,
            "文件上传失败"
        )
    
    def stop_service(self):
        """停止服务"""
        if not self.is_running: return
        
        self.log("正在停止服务...", "WARNING")
        
        # 尝试关闭浏览器
        if self.browser_handler and self.service_loop:
            try:
                future = asyncio.run_coroutine_threadsafe(self.browser_handler.close(), self.service_loop)
                future.result(timeout=5)
            except Exception as e:
                self.log(f"关闭浏览器异常: {e}", "WARNING")
        
        # 简单处理：提示重启（彻底停止 Uvicorn 线程比较复杂）
        self.is_running = False
        self._on_service_stopped()
        messagebox.showinfo("提示", "服务已停止\n建议重启程序以彻底清理后台线程。")
    
    def open_test_page(self):
        import webbrowser, os
        test_page = os.path.join(os.path.dirname(__file__), "test_client.html")
        if os.path.exists(test_page):
            webbrowser.open(f"file:///{test_page}")
        else:
            self.log("找不到 test_client.html", "ERROR")
    
    # ================= 核心修复：线程安全的浏览器操作 =================
    
    def run_safe_browser_task(self, coro_func, success_callback=None, error_msg="操作失败"):
        """
        [辅助方法] 在服务线程中安全运行 Playwright 任务
        """
        if not self.is_running or not self.service_loop:
            messagebox.showwarning("提示", "请先启动服务")
            return

        def _worker():
            try:
                # 跨线程提交任务
                future = asyncio.run_coroutine_threadsafe(coro_func(), self.service_loop)
                result = future.result(timeout=60) # 扫描可能比较慢，增加超时
                
                # 回到主线程更新 UI
                if success_callback:
                    self.root.after(0, lambda: success_callback(result))
                    
            except Exception as e:
                self.log(f"❌ {error_msg}: {e}", "ERROR")
        
        # 启动临时线程等待结果，避免阻塞 GUI
        threading.Thread(target=_worker, daemon=True).start()

    def refresh_chat_list(self):
        """刷新聊天列表 (Thread-Safe)"""
        self.log("正在刷新聊天列表...", "INFO")
        
        def on_success(chats):
            self.log(f"✓ 刷新成功，获取到 {len(chats)} 个会话", "SUCCESS")
            # 更新 Listbox
            self.chat_listbox.delete(0, tk.END)
            self.chat_data = chats
            
            if not chats:
                self.chat_listbox.insert(tk.END, "(无历史记录)")
                return
                
            for chat in chats:
                self.chat_listbox.insert(tk.END, f"📄 {chat['title']}")

        self.run_safe_browser_task(
            lambda: self.browser_handler.get_chat_list(),
            on_success,
            "获取列表失败"
        )
            
    def create_new_chat(self):
        """创建新会话 (Thread-Safe)"""
        self.log("正在创建新会话...", "INFO")
        
        def on_success(_):
            self.log("✓ 新会话创建成功", "SUCCESS")
            self.refresh_chat_list() # 自动刷新
            
        self.run_safe_browser_task(
            lambda: self.browser_handler.create_new_chat(),
            on_success,
            "创建会话失败"
        )

    def on_chat_selected(self, event):
        """切换会话 (Thread-Safe)"""
        selection = self.chat_listbox.curselection()
        if not selection or not self.chat_data:
            return
            
        index = selection[0]
        if index >= len(self.chat_data): return
        
        chat = self.chat_data[index]
        self.log(f"正在切换到: {chat['title']}", "INFO")
        
        def on_success(_):
            self.log(f"✓ 已切换到会话: {chat['title']}", "SUCCESS")
            
        self.run_safe_browser_task(
            lambda: self.browser_handler.switch_chat(chat['id']),
            on_success,
            "切换会话失败"
        )


def main():
    """主函数"""
    root = tk.Tk()
    app = GPTBridgeGUI(root)
    
    # 设置关闭窗口事件
    def on_closing():
        if app.is_running:
            if messagebox.askokcancel("退出", "服务正在运行，确定要退出吗？"):
                app.stop_service()
                root.destroy()
        else:
            root.destroy()
    
    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()


if __name__ == "__main__":
    main()
