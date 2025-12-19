import asyncio
from playwright.async_api import async_playwright

url = "https://www.vdab.be/vindeenjob/vacatures"

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        # Log network requests with payload for the target API
        def log_request(request):
            if "vacatureLight/zoek" in request.url:
                print(f">> FOUND API: {request.url}")
                print(f"   Payload: {request.post_data}")
        
        page.on("request", log_request)
        
        print(f"Navigating to {url}...")
        try:
            await page.goto(url, timeout=30000)
            await page.wait_for_timeout(5000)
                
            # Content dump
            content = await page.content()
            with open("vdab_page_dump.html", "w", encoding="utf-8") as f:
                f.write(content)
            print("Page content saved to vdab_page_dump.html")
            
        except Exception as e:
            print(f"Error: {e}")
        
        await browser.close()

if __name__ == "__main__":
    asyncio.run(run())
