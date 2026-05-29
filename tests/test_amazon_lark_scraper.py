import json
from unittest.mock import patch
from amazon_lark_scraper import (
    ALEXA_PROMPTS,
    BASE_TOKEN,
    TABLE_ID,
    LarkCliError,
    build_text_payload,
    friendly_lark_error,
    extract_url_cell,
    lark_attachment_upload_command,
    lark_text_update_command,
    normalize_record,
    run_command,
    parse_args,
    write_payload_file,
    ProductData,
    ALEXA_INPUT_SELECTORS,
    target_attachment_fields,
)


def test_base_constants_match_user_table():
    assert BASE_TOKEN == "FT4IbdcV7a4BBlsms0zcvvg2njR"
    assert TABLE_ID == "tbllznFavFBe0cVK"


def test_extract_url_cell_accepts_plain_string_and_url_objects():
    assert (
        extract_url_cell("https://www.amazon.com/gp/product/B0CRH8YMKS?th=1")
        == "https://www.amazon.com/gp/product/B0CRH8YMKS?th=1"
    )
    assert (
        extract_url_cell({"link": "https://www.amazon.com/dp/B0CRH8YMKS", "text": "item"})
        == "https://www.amazon.com/dp/B0CRH8YMKS"
    )
    assert extract_url_cell([{"link": "https://www.amazon.com/dp/B0CRH8YMKS"}]) == "https://www.amazon.com/dp/B0CRH8YMKS"


def test_target_attachment_fields_are_main_images_1_to_7():
    assert target_attachment_fields() == {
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


def test_lark_text_update_command_uses_record_upsert_and_json_file():
    cmd = lark_text_update_command("rec123", "payload.json")
    assert cmd[:5] == ["lark-cli.cmd", "base", "+record-upsert", "--as", "user"]
    assert "--record-id" in cmd
    assert "rec123" in cmd
    assert "@payload.json" in cmd


def test_lark_attachment_upload_command_targets_attachment_field_id():
    cmd = lark_attachment_upload_command("rec123", "fldUuWTgq7", "image.jpg")
    assert cmd[:5] == ["lark-cli.cmd", "base", "+record-upload-attachment", "--as", "user"]
    assert "--field-id" in cmd
    assert "fldUuWTgq7" in cmd
    assert "image.jpg" in cmd


def test_normalize_record_handles_lark_record_shapes():
    raw = {"record_id": "rec123", "fields": {"竞品链接": "https://www.amazon.com/dp/B0CRH8YMKS"}}
    assert normalize_record(raw) == ("rec123", "https://www.amazon.com/dp/B0CRH8YMKS")

    raw_json = json.loads('{"id":"rec456","fields":{"竞品链接":[{"link":"https://www.amazon.com/dp/B000"}]}}')
    assert normalize_record(raw_json) == ("rec456", "https://www.amazon.com/dp/B000")


def test_extract_records_handles_lark_table_shaped_record_list():
    from amazon_lark_scraper import _extract_records

    response = {
        "data": {
            "data": [["[http://www.amazon.com/gp/product/B0CRH8YMKS](http://www.amazon.com/gp/product/B0CRH8YMKS)"]],
            "fields": ["竞品链接"],
            "record_id_list": ["recvkUhh2fgVWk"],
        }
    }

    records = _extract_records(response)

    assert records == [
        {
            "record_id": "recvkUhh2fgVWk",
            "fields": {"竞品链接": "[http://www.amazon.com/gp/product/B0CRH8YMKS](http://www.amazon.com/gp/product/B0CRH8YMKS)"},
        }
    ]
    assert normalize_record(records[0]) == ("recvkUhh2fgVWk", "http://www.amazon.com/gp/product/B0CRH8YMKS")


def test_friendly_lark_error_includes_missing_scope_login_command():
    error = LarkCliError(
        command=["lark-cli.cmd", "base", "+record-list"],
        returncode=1,
        stderr='{"error":{"message":"need_user_authorization","hint":"current command requires scope(s): base:record:read"}}',
    )

    message = friendly_lark_error(error)

    assert "base:record:read" in message
    assert "lark-cli.cmd auth login --scope \"base:record:read\"" in message


def test_run_command_uses_powershell_for_lark_cmd_on_windows():
    with patch("amazon_lark_scraper.os.name", "nt"), patch("amazon_lark_scraper.subprocess.run") as mocked:
        mocked.return_value.returncode = 0
        mocked.return_value.stdout = '{"ok": true}'
        mocked.return_value.stderr = ""

        assert run_command(["lark-cli.cmd", "base", "+record-list"]) == {"ok": True}

    assert mocked.call_args.args[0][:3] == ["powershell.exe", "-NoProfile", "-Command"]
    assert mocked.call_args.kwargs["shell"] is False
    assert mocked.call_args.kwargs["encoding"] == "utf-8"


def test_build_text_payload_uses_amazon_alexa_answers_without_external_api():
    product = ProductData(
        url="https://www.amazon.com/dp/B0CRH8YMKS",
        title="Demo",
        alexa_answers=["page answer 1", "page answer 2", "page answer 3", "page answer 4", "page answer 5"],
    )

    with patch("amazon_lark_scraper.requests.post") as post:
        payload = build_text_payload(product)

    post.assert_not_called()
    assert payload["fldLxfznug"] == "page answer 1"
    assert payload["fldkb2x2AJ"] == "page answer 5"
    assert "亚马逊读取alexa1" not in payload


def test_parse_args_supports_keep_payload():
    with patch("amazon_lark_scraper.os.sys.argv", ["amazon_lark_scraper.py", "--keep-payload"]):
        assert parse_args().keep_payload is True


def test_alexa_input_selectors_do_not_fall_back_to_generic_hidden_text_inputs():
    assert "input[type='text']" not in ALEXA_INPUT_SELECTORS
    assert "textarea" not in ALEXA_INPUT_SELECTORS
    assert any("shopping question" in selector for selector in ALEXA_INPUT_SELECTORS)


def test_write_payload_file_returns_relative_path_inside_workspace():
    path = write_payload_file({"竞品标题": "Demo"}, "rec123")

    try:
        assert not path.is_absolute()
        assert str(path).startswith(".lark_payloads")
        assert path.exists()
    finally:
        path.unlink(missing_ok=True)
