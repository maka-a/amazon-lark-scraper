from __future__ import annotations

import queue
import re
import threading
import time
import traceback
from pathlib import Path

from flask import Flask, Response, render_template, request, jsonify

app = Flask(__name__)

_status = "idle"
_log_clients: list[queue.Queue] = []
_pw_queue: queue.Queue = queue.Queue()
_pw_thread: threading.Thread | None = None

USER_DATA_DIR = str(Path(__file__).parent / ".browser_data")


def _log(msg: str) -> None:
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    for q in _log_clients:
        try:
            q.put_nowait(line)
        except Exception:
            pass


def _set_status(s: str) -> None:
    global _status
    _status = s


# ---------- Playwright 专用线程，所有浏览器操作都在这里执行 ----------

def _playwright_thread() -> None:
    """常驻线程，通过队列接收任务，所有 Playwright 操作在同一线程完成。"""
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    context = None

    while True:
        task = _pw_queue.get()
        if task is None:
            break

        action = task.get("action")
        reply_q: queue.Queue = task.get("reply_q", queue.Queue())

        try:
            if action == "open":
                if context:
                    try:
                        context.close()
                    except Exception:
                        pass
                _log("正在启动浏览器...")
                context = pw.chromium.launch_persistent_context(
                    USER_DATA_DIR,
                    headless=False,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--start-maximized",
                    ],
                    no_viewport=True,
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                    ),
                    locale="en-US",
                )
                page = context.pages[0] if context.pages else context.new_page()
                _log("浏览器已打开，正在跳转 Amazon 登录页...")
                page.goto("https://www.amazon.com/gp/sign-in", wait_until="domcontentloaded", timeout=30_000)
                _log("请在弹出的浏览器窗口中登录 Amazon")
                _log("登录完成后，回到本页面点击「我已登录」按钮")
                _set_status("logging_in")
                reply_q.put({"ok": True})

                # 后台轮询检测登录状态
                for _ in range(100):
                    page.wait_for_timeout(3_000)
                    try:
                        el = page.locator("#nav-link-accountList-nav-line-1")
                        if el.count() > 0:
                            text = el.first.inner_text(timeout=2_000).strip()
                            if text and "sign in" not in text.lower():
                                _log(f"检测到已登录：{text}")
                                _set_status("logged_in")
                                break
                    except Exception:
                        pass
                else:
                    _log("等待登录超时，请重新尝试")
                    _set_status("idle")

            elif action == "confirm_login":
                _set_status("logged_in")
                _log("用户确认已登录")
                reply_q.put({"ok": True})

            elif action == "scrape":
                _set_status("scraping")
                reply_q.put({"ok": True})
                _do_scrape_in_thread(context, task)
                _set_status("logged_in")

            elif action == "close":
                if context:
                    try:
                        context.close()
                    except Exception:
                        pass
                context = None
                _set_status("idle")
                reply_q.put({"ok": True})

        except Exception as exc:
            _log(f"操作出错: {exc}")
            traceback.print_exc()
            _set_status("idle")
            reply_q.put({"ok": False, "error": str(exc)})

    if context:
        try:
            context.close()
        except Exception:
            pass
    pw.stop()


def _ensure_pw_thread() -> None:
    global _pw_thread
    if _pw_thread is None or not _pw_thread.is_alive():
        _pw_thread = threading.Thread(target=_playwright_thread, daemon=True)
        _pw_thread.start()


def _table_pairs_from_el(table_el) -> dict[str, str]:
    """从 Playwright table 元素提取 th/td 键值对。"""
    pairs: dict[str, str] = {}
    for row in table_el.locator("tr").all():
        cells = row.locator("th,td").all()
        if len(cells) >= 2:
            key = re.sub(r"\s+", " ", cells[0].inner_text(timeout=3_000)).strip(" :")
            value = re.sub(r"\s+", " ", cells[1].inner_text(timeout=3_000)).strip()
            if key and value:
                pairs[key] = value
    return pairs


def _send_task(action: str, extra: dict | None = None) -> dict:
    _ensure_pw_thread()
    reply_q = queue.Queue()
    task = {"action": action, "reply_q": reply_q}
    if extra:
        task.update(extra)
    _pw_queue.put(task)
    return reply_q.get(timeout=120)


# ---------- 爬取逻辑（在 Playwright 线程内执行） ----------

def _do_scrape_in_thread(context, task: dict) -> None:
    import random
    from amazon_lark_scraper import (
        ALEXA_PROMPTS,
        LarkCliError,
        ProductData,
        _detail_bullets,
        _human_pause,
        _image_urls,
        _table_pairs_any,
        _text,
        _texts,
        ask_amazon_alexa,
        build_text_payload,
        download_images,
        friendly_lark_error,
        iter_lark_records,
        update_text_fields,
        upload_main_images,
    )

    limit = task.get("limit", 1)
    record_id = task.get("record_id", "")
    skip_images = task.get("skip_images", True)

    _log("正在从飞书读取记录...")
    try:
        records = iter_lark_records(limit=limit, record_id=record_id or None)
    except LarkCliError as exc:
        _log(f"飞书读取失败: {friendly_lark_error(exc)}")
        return

    if not records:
        _log("没有找到包含 Amazon 链接的记录")
        return

    _log(f"找到 {len(records)} 条记录，开始爬取...")

    for rec_id, url in records:
        _log(f"正在处理: {rec_id}")
        _log(f"  URL: {url}")
        try:
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=90_000)
            _human_pause()
            page.mouse.wheel(0, 1200)
            _human_pause()
            page.mouse.wheel(0, 800)
            _human_pause()
            page.mouse.wheel(0, 800)
            _human_pause()
            page.mouse.wheel(0, 800)
            _human_pause()

            # 展开所有折叠面板（Product information 区域）
            for expander in page.locator("#prodDetails .a-expander-header").all():
                try:
                    if expander.is_visible(timeout=2_000):
                        expanded = expander.get_attribute("aria-expanded")
                        if expanded == "false":
                            expander.click(timeout=3_000)
                            page.wait_for_timeout(500)
                except Exception:
                    pass
            page.wait_for_timeout(1_000)

            title = _text(page, "#productTitle")
            _log(f"  标题: {title[:60]}...")

            bullets = _texts(page, "#feature-bullets li span.a-list-item")
            _log(f"  五点描述: {len(bullets)} 条")

            # 从 prodDetails 的折叠面板提取规格和详情
            parameters = {}
            details = {}
            tables = page.locator("#prodDetails table.a-keyvalue").all()

            # 找到每个表格对应的 section 标题
            for i in range(page.locator("#prodDetails .a-expander-section-container").count()):
                section = page.locator("#prodDetails .a-expander-section-container").nth(i)
                try:
                    section_title = section.locator(".a-expander-prompt").inner_text(timeout=2_000).strip().lower()
                except Exception:
                    section_title = ""
                try:
                    table = section.locator("table.a-keyvalue")
                    if table.count() == 0:
                        continue
                    pairs = _table_pairs_from_el(table.first)
                    if "item detail" in section_title:
                        details.update(pairs)
                    else:
                        parameters.update(pairs)
                except Exception:
                    pass

            # 补充旧版选择器
            parameters.update(_table_pairs_any(page, [
                "#productDetails_techSpec_section_1 tr",
                "#productDetails_techSpec_section_2 tr",
            ]))
            details.update(_table_pairs_any(page, [
                "#productDetails_detailBullets_sections1 tr",
            ]))

            _log(f"  规格: {len(parameters)} 项, 详情: {len(details)} 项")

            image_urls = _image_urls(page)
            _log(f"  图片: {len(image_urls[:7])} 张")

            _log("  正在获取 Alexa 问答...")
            alexa_answers = ask_amazon_alexa(page, ALEXA_PROMPTS)

            product = ProductData(
                url=url,
                title=title,
                bullets=bullets,
                parameters=parameters,
                details=details,
                image_urls=image_urls[:7],
                alexa_answers=alexa_answers,
            )

            payload = build_text_payload(product)
            update_text_fields(rec_id, payload)
            _log("  文本字段已写入飞书")

            if not skip_images and image_urls:
                output_dir = Path("output") / rec_id
                img_paths = download_images(image_urls[:7], output_dir)
                upload_main_images(rec_id, img_paths)
                _log(f"  图片已上传 ({len(img_paths)} 张)")

            _log(f"记录 {rec_id} 完成")
            page.close()

        except Exception as exc:
            _log(f"处理 {rec_id} 出错: {exc}")
            traceback.print_exc()

    _log("全部爬取完成！")


# ---------- Flask 路由 ----------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/login", methods=["POST"])
def login():
    if _status in ("logging_in", "scraping"):
        return jsonify({"ok": False, "error": "正在执行其他操作"})
    result = _send_task("open")
    if not result.get("ok"):
        return jsonify(result)
    return jsonify({"ok": True})


@app.route("/api/confirm-login", methods=["POST"])
def confirm_login():
    _send_task("confirm_login")
    return jsonify({"ok": True})


@app.route("/api/status")
def get_status():
    return jsonify({"status": _status})


@app.route("/api/scrape", methods=["POST"])
def scrape():
    if _status == "scraping":
        return jsonify({"ok": False, "error": "正在爬取中"})
    if _status != "logged_in":
        return jsonify({"ok": False, "error": "请先登录"})

    data = request.json or {}
    extra = {
        "limit": data.get("limit", 1),
        "record_id": data.get("record_id", ""),
        "skip_images": data.get("skip_images", True),
    }
    result = _send_task("scrape", extra)
    if not result.get("ok"):
        return jsonify(result)
    return jsonify({"ok": True})


@app.route("/api/stream")
def stream():
    q = queue.Queue()
    _log_clients.append(q)

    def generate():
        try:
            while True:
                try:
                    msg = q.get(timeout=30)
                    yield f"data: {msg}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        except GeneratorExit:
            pass
        finally:
            if q in _log_clients:
                _log_clients.remove(q)

    return Response(generate(), mimetype="text/event-stream")


@app.route("/api/close", methods=["POST"])
def close():
    _send_task("close")
    return jsonify({"ok": True})


if __name__ == "__main__":
    print("启动 Amazon 竞品爬取工具: http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, debug=False)
