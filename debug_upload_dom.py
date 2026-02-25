import asyncio
import base64
import os
import time
from browser_handler import BrowserHandler

def create_dummy_image():
    # 1x1 red pixel PNG
    img_data = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    return img_data

async def main():
    handler = BrowserHandler(headless=False) # Use headed to see it if needed, but agent is headless usually.
    try:
        await handler.start_browser()
        
        # Create dummy file
        img_data = create_dummy_image()
        b64_str = base64.b64encode(img_data).decode('utf-8')
        files = [{"filename": "debug_test.png", "base64_content": b64_str}]
        
        # Manually trigger upload part
        print("Starting upload...")
        temp_dir = await handler.upload_files(files)
        
        print("Upload function returned (meaning send button is enabled).")
        print("Now inspecting DOM for file attachments...")
        
        # Inspect the composer area
        # Usually looking for something in the input area
        page = handler.page
        
        # Dump specific areas
        # The prompt textarea wrapper usually contains the attachments
        # Or look for specific testids
        
        # Try to find elements that look like attachments
        attachments = page.locator('[data-testid^="attachment-"], .group.relative')
        count = await attachments.count()
        print(f"Found {count} potential attachment elements.")
        
        if count > 0:
            for i in range(count):
                html = await attachments.nth(i).evaluate("el => el.outerHTML")
                print(f"Attachment {i} HTML: {html[:500]}...")
                
        # Also check if there is a 'file-tile' or similar
        file_tiles = page.locator('button[aria-label="Remove file"], div[aria-label*="Attachment"]')
        count_tiles = await file_tiles.count()
        print(f"Found {count_tiles} file tiles/buttons.")
        
        if count_tiles > 0:
             for i in range(count_tiles):
                html = await file_tiles.nth(i).evaluate("el => el.outerHTML")
                print(f"File Tile {i} HTML: {html[:500]}...")

        # Snapshot of the footer
        footer = page.locator('form')
        if await footer.count() > 0:
            print("\nFooter Form HTML snippet:")
            print(await footer.first().inner_html())
            
    except Exception as e:
        print(f"Error: {e}")
    finally:
        await handler.close()
        if 'temp_dir' in locals() and temp_dir and os.path.exists(temp_dir):
            import shutil
            shutil.rmtree(temp_dir)

if __name__ == "__main__":
    asyncio.run(main())
