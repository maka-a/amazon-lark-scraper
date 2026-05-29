# Amazon Lark Scraper Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python script that reads Amazon product URLs from the Feishu Base field `竞品链接`, scrapes product information and seven main images, then writes results back to the same records.

**Architecture:** The script is a small CLI with pure helpers for field mapping, prompts, URL extraction, and lark-cli command construction, plus browser/network functions for Amazon scraping. Feishu text fields are updated with `base +record-upsert`; image attachment fields are uploaded with `base +record-upload-attachment`.

**Tech Stack:** Python 3.12, Playwright for human-like browser scraping, requests for image downloads, lark-cli.cmd for Feishu Base access, pytest for unit tests.

---

### Task 1: Pure Helpers

**Files:**
- Create: `amazon_lark_scraper.py`
- Create: `tests/test_amazon_lark_scraper.py`

- [ ] **Step 1: Write failing tests for configuration and helper behavior**

```python
from amazon_lark_scraper import (
    ALEXA_PROMPTS,
    BASE_TOKEN,
    TABLE_ID,
    extract_url_cell,
    lark_text_update_command,
    target_attachment_fields,
)


def test_base_constants_match_user_table():
    assert BASE_TOKEN == "FT4IbdcV7a4BBlsms0zcvvg2njR"
    assert TABLE_ID == "tbllznFavFBe0cVK"


def test_extract_url_cell_accepts_plain_string_and_url_objects():
    assert extract_url_cell("https://www.amazon.com/gp/product/B0CRH8YMKS?th=1") == "https://www.amazon.com/gp/product/B0CRH8YMKS?th=1"
    assert extract_url_cell({"link": "https://www.amazon.com/dp/B0CRH8YMKS", "text": "item"}) == "https://www.amazon.com/dp/B0CRH8YMKS"


def test_target_attachment_fields_are_main_images_1_to_7():
    fields = target_attachment_fields()
    assert fields == {
        "主图1": "fldUuWTgq7",
        "主图2": "fldLVJNE2Y",
        "主图3": "fld470bucR",
        "主图4": "fld3BiS1XT",
        "主图5": "fldFl35wxr",
        "主图6": "fldD2IVlt9",
        "主图7": "fldsKF8lW6",
    }


def test_alexa_prompts_keep_the_five_user_questions():
    assert len(ALEXA_PROMPTS) == 5
    assert "Analyze this product comprehensively" in ALEXA_PROMPTS[0]
    assert "Summarize customer pain points" in ALEXA_PROMPTS[1]
    assert "Research top competitors" in ALEXA_PROMPTS[2]
    assert "Extract high-conversion selling points" in ALEXA_PROMPTS[3]
    assert "product usage scenarios" in ALEXA_PROMPTS[4]


def test_lark_text_update_command_uses_record_upsert():
    cmd = lark_text_update_command("rec123", {"竞品标题": "Title"})
    assert cmd[:4] == ["lark-cli.cmd", "base", "+record-upsert", "--as"]
    assert "--record-id" in cmd
    assert "rec123" in cmd
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest -q`
Expected: FAIL because `amazon_lark_scraper` does not exist.

- [ ] **Step 3: Implement minimal helpers**

Create constants for the supplied Base/table IDs, the URL field, target text fields, attachment field IDs, Alexa prompts, `extract_url_cell`, `target_attachment_fields`, and lark-cli command builders.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest -q`
Expected: PASS for helper tests.

### Task 2: Scraping and Feishu Orchestration

**Files:**
- Modify: `amazon_lark_scraper.py`

- [ ] **Step 1: Add browser scraper**

Implement `scrape_amazon_product(url, headless=False)` with Playwright. It should navigate with slow, human-like waits, extract title, bullets, product details, technical details, and up to seven high-resolution main image URLs.

- [ ] **Step 2: Add image downloader**

Implement `download_images(image_urls, output_dir)` using `requests`, with safe file names and content-type extension handling.

- [ ] **Step 3: Add Feishu read/update flow**

Implement `iter_lark_records(limit)`, `update_text_fields(record_id, fields)`, and `upload_main_images(record_id, image_paths)` using `lark-cli.cmd` subprocess calls. Read records with projection on `竞品链接`.

- [ ] **Step 4: Add optional AI answer generation**

Implement `build_ai_context(product)` and `answer_alexa_prompts(product)`. If `OPENAI_API_KEY` and compatible endpoint variables are not configured, return prompt/context placeholders instead of failing.

- [ ] **Step 5: Add CLI entrypoint**

Support `--limit`, `--record-id`, `--headless`, `--skip-images`, `--dry-run`, and `--output-dir`. Default behavior processes records that contain `竞品链接`.

### Task 3: Verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add usage docs**

Document setup commands, Playwright install command, environment variables, and example runs.

- [ ] **Step 2: Run unit tests**

Run: `pytest -q`
Expected: all tests pass.

- [ ] **Step 3: Run a dry run**

Run: `python amazon_lark_scraper.py --limit 1 --dry-run --skip-images --headless`
Expected: reads one record or reports no records without writing to Feishu.

