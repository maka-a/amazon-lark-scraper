from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests


BASE_TOKEN = "FT4IbdcV7a4BBlsms0zcvvg2njR"
TABLE_ID = "tbllznFavFBe0cVK"
URL_FIELD = "竞品链接"

TEXT_FIELDS = {
    "title": "fldclWAxsG",
    "bullets": "fldfTIBDaf",
    "parameters": "fldXVCrVPi",
    "details": "fldfzxlihG",
    "alexa1": "fldLxfznug",
    "alexa2": "fldGX3qzaD",
    "alexa3": "fld6uriddB",
    "alexa4": "fldp1MIWko",
    "alexa5": "fldkb2x2AJ",
}

ATTACHMENT_FIELDS = {
    "主图1": "fldUuWTgq7",
    "主图2": "fldLVJNE2Y",
    "主图3": "fld470bucR",
    "主图4": "fld3BiS1XT",
    "主图5": "fldFl35wxr",
    "主图6": "fldD2IVlt9",
    "主图7": "fldsKF8lW6",
}

ALEXA_PROMPTS = [
    "Analyze this product comprehensively, list all core features, selling points and key functions. "
    "全面分析这款产品，列出所有核心配置、产品卖点及主要功能。",
    "Summarize customer pain points, common complaints and actual user demands for this product. "
    "总结这款产品的用户痛点、常见差评抱怨以及真实用户需求。",
    "Research top competitors of this product, compare their advantages and disadvantages. "
    "调研该产品的头部竞品，对比各自的优势与短板。",
    "Extract high-conversion selling points from customer reviews and Q&A. "
    "从商品评论和问答区，提炼高转化的爆款卖点。",
    "Help me sort out product usage scenarios, target audience and market positioning. "
    "帮我梳理产品使用场景、精准目标人群以及市场定位。",
]

ALEXA_INPUT_SELECTORS = [
    "textarea[placeholder*='shopping question' i]",
    "input[placeholder*='shopping question' i]",
    "textarea[aria-label*='shopping question' i]",
    "input[aria-label*='shopping question' i]",
    "textarea[placeholder*='Ask a shopping question' i]",
    "input[placeholder*='Ask a shopping question' i]",
]


@dataclass
class ProductData:
    url: str
    title: str = ""
    bullets: list[str] | None = None
    parameters: dict[str, str] | None = None
    details: dict[str, str] | None = None
    image_urls: list[str] | None = None
    alexa_answers: list[str] | None = None

    def as_context(self) -> str:
        bullets = "\n".join(f"- {item}" for item in self.bullets or [])
        parameters = "\n".join(f"{key}: {value}" for key, value in (self.parameters or {}).items())
        details = "\n".join(f"{key}: {value}" for key, value in (self.details or {}).items())
        return (
            f"URL: {self.url}\n"
            f"Title: {self.title}\n\n"
            f"Bullets:\n{bullets}\n\n"
            f"Parameters:\n{parameters}\n\n"
            f"Details:\n{details}"
        ).strip()


class LarkCliError(RuntimeError):
    def __init__(self, command: list[str], returncode: int, stderr: str):
        self.command = command
        self.returncode = returncode
        self.stderr = stderr
        super().__init__(f"Command failed ({returncode}): {' '.join(command)}\n{stderr}")


def target_attachment_fields() -> dict[str, str]:
    return dict(ATTACHMENT_FIELDS)


def extract_url_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        markdown_match = re.search(r"\((https?://[^)]+)\)", value)
        if markdown_match:
            return markdown_match.group(1).strip()
        plain_match = re.search(r"https?://\S+", value)
        return plain_match.group(0).strip() if plain_match else value.strip()
    if isinstance(value, list):
        for item in value:
            found = extract_url_cell(item)
            if found:
                return found
        return ""
    if isinstance(value, dict):
        for key in ("link", "url", "href", "text"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.startswith("http"):
                return candidate.strip()
    return ""


def normalize_record(raw: dict[str, Any]) -> tuple[str, str]:
    record_id = raw.get("record_id") or raw.get("id") or ""
    fields = raw.get("fields") or {}
    return record_id, extract_url_cell(fields.get(URL_FIELD))


def lark_text_update_command(record_id: str, payload_file: str) -> list[str]:
    return [
        "lark-cli.cmd",
        "base",
        "+record-upsert",
        "--as",
        "user",
        "--base-token",
        BASE_TOKEN,
        "--table-id",
        TABLE_ID,
        "--record-id",
        record_id,
        "--json",
        f"@{payload_file}",
    ]


def lark_attachment_upload_command(record_id: str, field_id: str, image_path: str) -> list[str]:
    return [
        "lark-cli.cmd",
        "base",
        "+record-upload-attachment",
        "--as",
        "user",
        "--base-token",
        BASE_TOKEN,
        "--table-id",
        TABLE_ID,
        "--record-id",
        record_id,
        "--field-id",
        field_id,
        "--file",
        image_path,
    ]


def run_command(cmd: list[str], dry_run: bool = False) -> dict[str, Any]:
    if dry_run:
        print("[dry-run]", " ".join(cmd))
        return {"ok": True, "dry_run": True}
    command: list[str] | str = cmd
    if os.name == "nt" and cmd and cmd[0].lower().endswith(".cmd"):
        command = ["powershell.exe", "-NoProfile", "-Command", _powershell_command(cmd)]
    completed = subprocess.run(command, check=False, text=True, capture_output=True, shell=False, encoding="utf-8")
    if completed.returncode != 0:
        raise LarkCliError(cmd, completed.returncode, completed.stderr)
    if not completed.stdout.strip():
        return {"ok": True}
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError:
        return {"ok": True, "stdout": completed.stdout}


def iter_lark_records(limit: int = 100, record_id: str | None = None) -> list[tuple[str, str]]:
    if record_id:
        cmd = [
            "lark-cli.cmd",
            "base",
            "+record-get",
            "--as",
            "user",
            "--base-token",
            BASE_TOKEN,
            "--table-id",
            TABLE_ID,
            "--record-id",
            record_id,
            "--format",
            "json",
        ]
    else:
        cmd = [
            "lark-cli.cmd",
            "base",
            "+record-list",
            "--as",
            "user",
            "--base-token",
            BASE_TOKEN,
            "--table-id",
            TABLE_ID,
            "--limit",
            str(limit),
            "--format",
            "json",
        ]
    data = run_command(cmd)
    records = _extract_records(data)
    normalized = [normalize_record(record) for record in records]
    return [(rid, url) for rid, url in normalized if rid and url]


def _extract_records(data: dict[str, Any]) -> list[dict[str, Any]]:
    payload = data.get("data", data)
    if isinstance(payload.get("records"), list):
        return payload["records"]
    if isinstance(payload.get("items"), list):
        return payload["items"]
    if isinstance(payload.get("record"), dict):
        return [payload["record"]]
    if (
        isinstance(payload.get("data"), list)
        and isinstance(payload.get("fields"), list)
        and isinstance(payload.get("record_id_list"), list)
    ):
        records = []
        for record_id, row in zip(payload["record_id_list"], payload["data"]):
            fields = {field: row[index] for index, field in enumerate(payload["fields"]) if index < len(row)}
            records.append({"record_id": record_id, "fields": fields})
        return records
    if isinstance(payload, dict) and (payload.get("record_id") or payload.get("id")):
        return [payload]
    return []


def _powershell_command(cmd: list[str]) -> str:
    escaped = []
    for part in cmd:
        escaped.append("'" + part.replace("'", "''") + "'")
    return "& " + " ".join(escaped)


def friendly_lark_error(error: LarkCliError) -> str:
    scope = _missing_scope(error.stderr)
    if scope:
        return (
            f"飞书授权缺少 scope：{scope}\n"
            f"请先运行：lark-cli.cmd auth login --scope \"{scope}\"\n"
            "授权完成后再重新运行本脚本。"
        )
    return str(error)


def _missing_scope(stderr: str) -> str:
    match = re.search(r"scope\(s\):\s*([A-Za-z0-9:_., -]+)", stderr)
    return match.group(1).strip() if match else ""


def scrape_amazon_product(url: str, headless: bool = False) -> ProductData:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed. Run: python -m pip install -r requirements.txt") from exc

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=headless,
            slow_mo=120,
            args=["--start-maximized"],
        )
        page = browser.new_page(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
            ),
            no_viewport=True,
            locale="en-US",
        )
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
        bullets = _texts(page, "#feature-bullets li span.a-list-item")

        # 从 prodDetails 的折叠面板提取规格和详情
        parameters = {}
        details = {}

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
        parameters.update(_detail_bullets(page))
        parameters.update(_table_pairs_any(page, [
            "#productDetails_techSpec_section_1 tr",
            "#productDetails_techSpec_section_2 tr",
        ]))
        details.update(_table_pairs_any(page, [
            "#productDetails_detailBullets_sections1 tr",
            "#detailBulletsWrapper_feature_div table tr",
        ]))
        image_urls = _image_urls(page)
        alexa_answers = ask_amazon_alexa(page, ALEXA_PROMPTS)
        browser.close()

    return ProductData(
        url=url,
        title=title,
        bullets=bullets,
        parameters=parameters,
        details=details,
        image_urls=image_urls[:7],
        alexa_answers=alexa_answers,
    )


def _human_pause() -> None:
    time.sleep(random.uniform(0.8, 1.8))


def _text(page: Any, selector: str) -> str:
    locator = page.locator(selector)
    if locator.count() == 0:
        return ""
    return locator.first.inner_text(timeout=5_000).strip()


def _texts(page: Any, selector: str) -> list[str]:
    values = []
    for item in page.locator(selector).all():
        text = item.inner_text(timeout=5_000).strip()
        if text and text.lower() not in {"", "make sure this fits"}:
            values.append(re.sub(r"\s+", " ", text))
    return values


def _table_pairs_from_el(table_el: Any) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for row in table_el.locator("tr").all():
        cells = row.locator("th,td").all()
        if len(cells) >= 2:
            key = re.sub(r"\s+", " ", cells[0].inner_text(timeout=3_000)).strip(" :")
            value = re.sub(r"\s+", " ", cells[1].inner_text(timeout=3_000)).strip()
            if key and value:
                pairs[key] = value
    return pairs


def _table_pairs(page: Any, selector: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for row in page.locator(selector).all():
        cells = row.locator("th,td").all()
        if len(cells) >= 2:
            key = re.sub(r"\s+", " ", cells[0].inner_text(timeout=5_000)).strip(" :")
            value = re.sub(r"\s+", " ", cells[1].inner_text(timeout=5_000)).strip()
            if key and value:
                pairs[key] = value
    return pairs


def _table_pairs_any(page: Any, selectors: list[str]) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for selector in selectors:
        result = _table_pairs(page, selector)
        pairs.update(result)
    return pairs


def _detail_bullets(page: Any) -> dict[str, str]:
    pairs: dict[str, str] = {}
    selectors = [
        "#detailBullets_feature_div li",
        "#detailBullets_feature_div .a-list-item",
        "#detailBullets .a-list-item",
        "#prodDetails .a-section .a-size-base",
        "table#productDetails_detailBullets_sections1 tr",
    ]
    for selector in selectors:
        for item in page.locator(selector).all():
            text = re.sub(r"\s+", " ", item.inner_text(timeout=5_000)).strip()
            if ":" in text and len(text) < 500:
                key, value = text.split(":", 1)
                key = key.strip()
                value = value.strip()
                if key and value and key not in pairs:
                    pairs[key] = value
    return pairs


def _image_urls(page: Any) -> list[str]:
    page.wait_for_timeout(1_000)
    urls: list[str] = []
    for image in page.locator("#altImages img, #imgTagWrapperId img").all():
        for attr in ("src", "data-old-hires"):
            value = image.get_attribute(attr)
            if value and "images" in value:
                normalized = _high_res_amazon_image(value)
                if normalized not in urls:
                    urls.append(normalized)
    try:
        dynamic = page.locator("#imgTagWrapperId img").first.get_attribute("data-a-dynamic-image")
        if dynamic:
            for value in json.loads(dynamic).keys():
                normalized = _high_res_amazon_image(value)
                if normalized not in urls:
                    urls.append(normalized)
    except Exception:
        pass
    return urls


def _high_res_amazon_image(url: str) -> str:
    return re.sub(r"\._[^.]+_\.", ".", url)


def ask_amazon_alexa(page: Any, prompts: list[str]) -> list[str]:
    if not _open_alexa_panel(page):
        print("警告：未找到 Ask Alexa 入口，请确认已登录 Amazon 账号且页面已加载完成。跳过 Alexa 五问。")
        return ["" for _ in prompts]

    answers = []
    for prompt in prompts:
        try:
            answers.append(_ask_one_alexa_question(page, prompt))
        except Exception as exc:
            answers.append(f"Amazon Alexa 页面问答失败：{exc}\n问题：{prompt}")
    return answers


def _open_alexa_panel(page: Any) -> bool:
    candidates = [
        "text=Ask something else",
        "text=Ask Alexa",
        "[aria-label*='Ask Alexa']",
        "button:has-text('Ask something else')",
        "button:has-text('Ask Alexa')",
    ]
    for selector in candidates:
        locator = page.locator(selector)
        if locator.count() == 0:
            continue
        try:
            locator.first.scroll_into_view_if_needed(timeout=5_000)
            locator.first.click(timeout=5_000)
            page.wait_for_timeout(1_500)
            if _alexa_input(page)[1] is not None:
                return True
        except Exception:
            continue
    return _alexa_input(page)[1] is not None


def _ask_one_alexa_question(page: Any, prompt: str) -> str:
    alexa_page, input_box = _alexa_input(page)
    if input_box is None:
        raise RuntimeError("未找到 Alexa 输入框")
    before = _alexa_panel_text(alexa_page, input_box)
    input_box.fill(prompt, timeout=10_000)
    send = _alexa_send_button(alexa_page)
    if send is not None:
        send.click(timeout=10_000)
    else:
        input_box.press("Enter", timeout=10_000)

    # 等待回答开始出现
    alexa_page.wait_for_timeout(3_000)
    _wait_for_alexa_answer_stable(alexa_page, input_box)

    after = _alexa_panel_text(alexa_page, input_box)
    return _extract_new_alexa_answer(before, after, prompt)


def _wait_for_alexa_answer_stable(alexa_page: Any, input_box: Any = None) -> None:
    """等待 Alexa 回答文本稳定（连续 3 次检查内容不变则认为完成），最多等 90 秒。"""
    last_text = ""
    stable_count = 0
    max_wait = 90  # 秒
    check_interval = 3  # 秒
    elapsed = 0

    while elapsed < max_wait:
        alexa_page.wait_for_timeout(check_interval * 1_000)
        elapsed += check_interval
        current_text = _alexa_panel_text(alexa_page, input_box)
        if current_text == last_text and len(current_text) > 20:
            stable_count += 1
            if stable_count >= 3:
                return  # 连续 3 次不变，回答已稳定
        else:
            stable_count = 0
        last_text = current_text


def _alexa_input(page: Any) -> tuple[Any, Any | None]:
    for frame_or_page in [page, *page.frames]:
        for selector in ALEXA_INPUT_SELECTORS:
            locator = frame_or_page.locator(selector)
            for index in range(locator.count()):
                candidate = locator.nth(index)
                try:
                    if candidate.is_visible(timeout=1_000) and candidate.is_enabled(timeout=1_000):
                        return frame_or_page, candidate
                except Exception:
                    continue
    return page, None


def _alexa_send_button(alexa_page: Any) -> Any | None:
    # 只在 Alexa 面板内搜索，避免误点页面其他按钮
    selectors = [
        "[aria-label='Send']",
        "[aria-label*='send']",
    ]
    for selector in selectors:
        locator = alexa_page.locator(selector)
        for index in range(locator.count()):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible(timeout=1_000):
                    return candidate
            except Exception:
                continue
    return None


_DOM_TO_STRUCTURED_JS = r"""
    el => {
        if (!el) return '';
        const parts = [];
        const getText = (node) => (node.textContent || '').replace(/\s+/g, ' ').trim();

        function walk(node) {
            if (!node) return;
            if (node.nodeType === 3) {
                const t = node.textContent.replace(/\s+/g, ' ').trim();
                if (t) parts.push(t);
                return;
            }
            if (node.nodeType !== 1) return;

            const tag = node.tagName.toLowerCase();
            try {
                const s = window.getComputedStyle(node);
                if (s.display === 'none' || s.visibility === 'hidden') return;
            } catch(e) {}

            // <a> → [text](url)
            if (tag === 'a') {
                const href = node.getAttribute('href') || '';
                const text = getText(node);
                if (text && href && !href.startsWith('javascript:')) {
                    let u = href;
                    if (u.startsWith('/')) u = 'https://www.amazon.com' + u;
                    parts.push('[' + text + '](' + u + ')');
                } else if (text) {
                    parts.push(text);
                }
                return;
            }

            // <table> → markdown table
            if (tag === 'table') {
                const rows = node.querySelectorAll('tr');
                if (rows.length === 0) return;
                const data = []; let maxCols = 0;
                rows.forEach(row => {
                    const cells = row.querySelectorAll('th, td');
                    const rd = [];
                    cells.forEach(cell => {
                        let t = getText(cell);
                        cell.querySelectorAll('a').forEach(a => {
                            const href = a.getAttribute('href') || '';
                            const at = getText(a);
                            if (at && href && !href.startsWith('javascript:')) {
                                let u = href;
                                if (u.startsWith('/')) u = 'https://www.amazon.com' + u;
                                t = t.replace(at, '[' + at + '](' + u + ')');
                            }
                        });
                        rd.push(t);
                    });
                    if (rd.length > maxCols) maxCols = rd.length;
                    data.push(rd);
                });
                if (data.length > 0) {
                    parts.push('');
                    const hdr = data[0];
                    parts.push('| ' + hdr.map(c => c || ' ').join(' | ') + ' |');
                    parts.push('|' + hdr.map(() => '---').join('|') + '|');
                    for (let i = 1; i < data.length; i++) {
                        while (data[i].length < maxCols) data[i].push('');
                        parts.push('| ' + data[i].map(c => c || ' ').join(' | ') + ' |');
                    }
                    parts.push('');
                }
                return;
            }

            // <li> → bullet
            if (tag === 'li') { parts.push('- ' + getText(node)); return; }

            const block = new Set(['p','div','section','article','header','footer','br','hr']);
            const isBlock = block.has(tag) || /^h[1-6]$/.test(tag);
            if (isBlock && parts.length > 0 && parts[parts.length-1] !== '') parts.push('');

            for (const child of node.childNodes) walk(child);

            if (isBlock && parts.length > 0 && parts[parts.length-1] !== '') parts.push('');
        }

        walk(el);
        return parts.join('\n').replace(/\n{3,}/g, '\n\n').trim();
    }
"""


def _dom_container_text(element: Any) -> str:
    """Use the structured DOM→text converter on a Playwright element."""
    try:
        text = element.evaluate(_DOM_TO_STRUCTURED_JS)
        return text.strip() if text else ""
    except Exception:
        return ""


def _alexa_panel_text(alexa_page: Any, near_element: Any = None) -> str:
    # 1) 优先用已知的输入框向上查找对话容器
    if near_element is not None:
        try:
            container_js = r"""
                el => {
                    let current = el;
                    for (let i = 0; i < 12; i++) {
                        current = current.parentElement;
                        if (!current) break;
                        const role = current.getAttribute('role') || '';
                        const cls = (current.className || '').toString();
                        const aria = (current.getAttribute('aria-label') || '').toLowerCase();
                        if (role === 'dialog' || role === 'region'
                            || /panel|chat|conversation|dialog|sidebar|drawer|overlay/i.test(cls)
                            || /alexa/i.test(aria) || /alexa/i.test(cls)) {
                            return current;
                        }
                    }
                    return null;
                }
            """
            container = near_element.evaluate_handle(container_js)
            if container:
                text = _dom_container_text(container)
                if text:
                    return text
        except Exception:
            pass

    # 2) 尝试常见选择器（用结构化提取）
    panel_candidates = [
        "[aria-label*='alexa' i]",
        "[aria-label*='Alexa' i]",
        "div:has-text('alexa for shopping')",
        "[class*='alexa-chat']",
        "[class*='alexa-panel']",
        "[id*='alexa']",
        "div[role='dialog']",
    ]
    for selector in panel_candidates:
        locator = alexa_page.locator(selector)
        if locator.count() == 0:
            continue
        try:
            text = _dom_container_text(locator.last)
            if text:
                return text
        except Exception:
            continue

    # 3) 兜底：取 body 结构化文本
    try:
        body = alexa_page.locator("body")
        if body.count() > 0:
            text = _dom_container_text(body.first)
            if len(text) > 5000:
                text = text[-3000:]
            return text
    except Exception:
        pass

    return ""


def _extract_new_alexa_answer(before: str, after: str, prompt: str) -> str:
    if after.startswith(before):
        new_text = after[len(before) :].strip()
    else:
        new_text = after.strip()
    if not new_text:
        return ""  # 没有新内容，让上层决定回退策略
    lines = [line.strip() for line in new_text.splitlines() if line.strip()]
    cleaned = [line for line in lines if line != prompt and line not in {"+", "Ask a shopping question"}]
    result = "\n".join(cleaned).strip()
    return result or new_text or ""


def download_images(image_urls: list[str], output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    headers = {"User-Agent": "Mozilla/5.0"}
    for index, url in enumerate(image_urls[:7], start=1):
        response = requests.get(url, headers=headers, timeout=45)
        response.raise_for_status()
        suffix = _suffix_from_response(url, response.headers.get("content-type", ""))
        path = output_dir / f"main_image_{index}{suffix}"
        path.write_bytes(response.content)
        paths.append(path)
    return paths


def _suffix_from_response(url: str, content_type: str) -> str:
    if "png" in content_type:
        return ".png"
    if "webp" in content_type:
        return ".webp"
    parsed_suffix = Path(urlparse(url).path).suffix
    return parsed_suffix if parsed_suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} else ".jpg"


def build_text_payload(product: ProductData) -> dict[str, str]:
    answers = list(product.alexa_answers or [])
    if len(answers) < 5:
        answers += [""] * (5 - len(answers))
    for i in range(5):
        if not answers[i].strip():
            answers[i] = f"Amazon Alexa 页面未返回答案：{ALEXA_PROMPTS[i]}"
    payload = {
        TEXT_FIELDS["title"]: product.title,
        TEXT_FIELDS["bullets"]: "\n".join(product.bullets or []),
        TEXT_FIELDS["parameters"]: _dict_lines(product.parameters or {}),
        TEXT_FIELDS["details"]: _dict_lines(product.details or {}),
    }
    for index, answer in enumerate(answers, start=1):
        payload[TEXT_FIELDS[f"alexa{index}"]] = answer
    return payload


def _dict_lines(value: dict[str, str]) -> str:
    return "\n".join(f"{key}: {item}" for key, item in value.items())


def write_payload_file(payload: dict[str, str], record_id: str) -> Path:
    payload_dir = Path(".lark_payloads")
    payload_dir.mkdir(exist_ok=True)
    safe_record_id = re.sub(r"[^A-Za-z0-9_-]+", "_", record_id)
    payload_file = payload_dir / f"{safe_record_id}-{int(time.time() * 1000)}.json"
    payload_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload_file


def update_text_fields(record_id: str, payload: dict[str, str], dry_run: bool = False) -> None:
    payload_file = write_payload_file(payload, record_id)
    try:
        run_command(lark_text_update_command(record_id, str(payload_file)), dry_run=dry_run)
    finally:
        if not getattr(update_text_fields, "keep_payload", False):
            Path(payload_file).unlink(missing_ok=True)
        else:
            print(f"Payload kept at: {payload_file}")


def upload_main_images(record_id: str, image_paths: list[Path], dry_run: bool = False) -> None:
    fields = list(ATTACHMENT_FIELDS.values())
    for field_id, path in zip(fields, image_paths):
        run_command(lark_attachment_upload_command(record_id, field_id, str(path)), dry_run=dry_run)
        time.sleep(0.6)


def process_record(record_id: str, url: str, args: argparse.Namespace) -> None:
    print(f"Processing {record_id}: {url}")
    product = scrape_amazon_product(url, headless=args.headless)
    payload = build_text_payload(product)
    update_text_fields.keep_payload = args.keep_payload
    update_text_fields(record_id, payload, dry_run=args.dry_run)
    if args.skip_images:
        return
    output_dir = Path(args.output_dir) / record_id
    image_paths = download_images(product.image_urls or [], output_dir)
    upload_main_images(record_id, image_paths, dry_run=args.dry_run)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read Amazon URLs from Feishu Base and fill product research fields.")
    parser.add_argument("--limit", type=int, default=20, help="Maximum records to read when --record-id is omitted.")
    parser.add_argument("--record-id", help="Process one Feishu Base record ID.")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode.")
    parser.add_argument("--skip-images", action="store_true", help="Skip image download and attachment upload.")
    parser.add_argument("--dry-run", action="store_true", help="Print write commands without updating Feishu.")
    parser.add_argument("--keep-payload", action="store_true", help="Keep generated JSON payload files for inspection.")
    parser.add_argument("--output-dir", default="output", help="Directory for downloaded product images.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        records = iter_lark_records(limit=args.limit, record_id=args.record_id)
    except LarkCliError as exc:
        raise SystemExit(friendly_lark_error(exc)) from exc
    if not records:
        print("No records with Amazon URLs found.")
        return
    for record_id, url in records:
        process_record(record_id, url, args)


if __name__ == "__main__":
    main()
