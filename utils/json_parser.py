import json
import re
from bs4 import BeautifulSoup
from typing import Dict, List, Any
from utils.logger import get_logger

logger = get_logger(__name__)


def parse_gpt_response_to_json(html_content: str, model: str = "gpt-5.2-thinking") -> Dict[str, Any]:
    """
    将 GPT 回复的 HTML 解析为 JSON 格式
    
    Args:
        html_content: GPT 回复的 HTML 内容
        model: 模型名称
        
    Returns:
        格式化的 JSON 对象: {"model": "...", "message": [...]}
    """
    try:
        soup = BeautifulSoup(html_content, 'html.parser')
        
        # 优先检测：GPT 是否返回了纯 JSON 文本（按我们要求的格式）
        full_text = soup.get_text().strip()
        
        # 0. 尝试直接解析整个文本为 JSON（GPT 已按要求返回 JSON）
        if full_text.startswith('{') and '"model"' in full_text and '"message"' in full_text:
            try:
                parsed = json.loads(full_text)
                if 'model' in parsed and 'message' in parsed and isinstance(parsed['message'], list):
                    logger.info("✓ GPT 返回了标准 JSON 格式，直接使用")
                    return parsed
            except json.JSONDecodeError as e:
                logger.warning(f"JSON 解析失败，继续尝试其他方法: {e}")
        
        message_array = []
        
        # 1. 尝试提取 JSON 代码块（如果 GPT 用代码块包裹了 JSON）
        code_blocks = soup.find_all('code')
        for code in code_blocks:
            code_text = code.get_text().strip()
            if code_text.startswith('{') and '"model"' in code_text:
                try:
                    # 尝试直接解析整个 JSON 响应
                    parsed = json.loads(code_text)
                    if 'model' in parsed and 'message' in parsed:
                        logger.info("成功从代码块中提取完整 JSON 响应")
                        return parsed
                except json.JSONDecodeError:
                    pass
        
        # 2. 提取文本段落
        for p in soup.find_all('p'):
            text = p.get_text().strip()
            if text and len(text) > 0:
                # 跳过可能是 JSON 字符串的段落
                if not (text.startswith('{') and '"model"' in text):
                    message_array.append({"type": "text", "text": text})
        
        # 3. 提取数学公式（KaTeX 渲染的）
        for math_elem in soup.find_all('span', class_='katex'):
            latex = math_elem.get('data-latex', '')
            if not latex:
                # 尝试从 annotation 标签提取
                annotation = math_elem.find('annotation', {'encoding': 'application/x-tex'})
                if annotation:
                    latex = annotation.get_text()
            
            if latex:
                message_array.append({
                    "type": "math",
                    "latex": latex,
                    "display": True
                })
        
        # 4. 提取表格
        for table in soup.find_all('table'):
            try:
                # 提取表头
                columns = []
                thead = table.find('thead')
                if thead:
                    for th in thead.find_all('th'):
                        columns.append(th.get_text().strip())
                
                # 提取行数据
                rows = []
                tbody = table.find('tbody')
                if tbody:
                    for tr in tbody.find_all('tr'):
                        row_data = []
                        for td in tr.find_all('td'):
                            row_data.append(td.get_text().strip())
                        if row_data:
                            rows.append(row_data)
                
                if columns and rows:
                    message_array.append({
                        "type": "table",
                        "columns": columns,
                        "rows": rows
                    })
            except Exception as e:
                logger.warning(f"解析表格失败: {e}")
        
        # 5. 检测 Canvas（Canvas 通常有特定的 ID 或类名）
        canvas_elements = soup.find_all('div', id=re.compile(r'textdoc-message-'))
        for canvas in canvas_elements:
            try:
                name = "Canvas 文档"
                content = canvas.get_text().strip()
                if content:
                    message_array.append({
                        "type": "canvas",
                        "name": name,
                        "content": content
                    })
            except Exception as e:
                logger.warning(f"解析 Canvas 失败: {e}")
        
        # 如果没有提取到任何内容，使用原始文本
        if not message_array:
            if full_text:
                message_array.append({"type": "text", "text": full_text})
        
        return {
            "model": model,
            "message": message_array
        }
        
    except Exception as e:
        logger.error(f"解析 HTML 失败: {e}")
        # 降级方案：返回纯文本
        return {
            "model": model,
            "message": [{"type": "text", "text": html_content}]
        }


def extract_json_from_text(text: str) -> Dict[str, Any]:
    """
    从文本中提取 JSON（处理代码块包裹的情况）
    
    Args:
        text: 包含 JSON 的文本
        
    Returns:
        解析后的 JSON 对象
        
    Raises:
        ValueError: 无法解析 JSON 时抛出
    """
    # 1. 尝试直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    
    # 2. 尝试提取 ```json...``` 代码块
    pattern = r'```(?:json)?\s*(\{.*?\})\s*```'
    match = re.search(pattern, text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
    
    # 3. 尝试提取任何 JSON 对象
    pattern = r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
    match = re.search(pattern, text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    
    raise ValueError(f"无法从文本中提取有效的 JSON: {text[:100]}...")
