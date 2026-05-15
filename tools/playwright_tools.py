"""
NEXUS — Real Playwright screenshot tools.

Takes actual screenshots of PR pages, test reports, etc.
"""

from __future__ import annotations
import asyncio
from pathlib import Path
from playwright.async_api import async_playwright
from nexus.tracing.structured_logger import get_logger

logger = get_logger("playwright_tools")


class PlaywrightTools:
    async def screenshot_url(self, url: str, output_path: str | None = None) -> str:
        """Take a real screenshot of a URL. Returns path to PNG."""
        output = output_path or f"/tmp/nexus_screenshot_{hash(url)}.png"
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page(viewport={"width": 1280, "height": 900})
            await page.goto(url, wait_until="networkidle", timeout=30000)
            await page.screenshot(path=output, full_page=False)
            await browser.close()
        logger.info("screenshot_taken", url=url, path=output)
        return output

    async def screenshot_html_file(self, file_path: str, output_path: str | None = None) -> str:
        """Screenshot a local HTML file (e.g., test report)."""
        output = output_path or f"/tmp/nexus_report_{hash(file_path)}.png"
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.goto(f"file://{file_path}", wait_until="load")
            await page.screenshot(path=output, full_page=True)
            await browser.close()
        logger.info("html_screenshot_taken", file=file_path, path=output)
        return output
