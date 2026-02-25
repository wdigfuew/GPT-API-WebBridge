import asyncio
import uvicorn
import api_server
from browser_handler import BrowserHandler
from config import API_HOST, API_PORT
from utils.logger import get_logger

logger = get_logger(__name__)

async def start_service_headless():
    try:
        print("Starting Headless Service...")
        
        # 1. Start Browser
        print("Launching browser...")
        browser = await BrowserHandler.create()
        
        # 2. Init Character
        print("Initializing character...")
        # Use a simple default to skip input
        await browser.initialize_with_character("You are a helpful API assistant.")
        
        # 3. Setup API
        api_server.set_browser_handler(browser)
        print(f"API Server starting at http://{API_HOST}:{API_PORT}")
        
        # 4. Run Server
        config = uvicorn.Config(
            api_server.app,
            host=API_HOST,
            port=API_PORT,
            log_level="info"
        )
        server = uvicorn.Server(config)
        await server.serve()
        
    except Exception as e:
        logger.error(f"Headless service failed: {e}")
        try:
            print(f"Error: {e}")
        except:
            print(f"Error (repr): {repr(e)}")
        if 'browser' in locals():
            await browser.close()

if __name__ == "__main__":
    asyncio.run(start_service_headless())
