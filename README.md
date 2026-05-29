# Amazon 商品信息写入飞书 Base 脚本

这个脚本会从飞书多维表格读取 `竞品链接` 字段，打开 Amazon 商品页，提取商品标题、五点描述、参数、详情、主图 1-7，并回写到同一条记录。

## 安装

```powershell
python -m pip install -r requirements.txt
python -m playwright install chromium
```

如果 `playwright install` 被网络或权限拦截，需要允许它下载浏览器运行时。

## 使用

```powershell
python amazon_lark_scraper.py --limit 1 --dry-run --skip-images
```

真实写入一条记录：

```powershell
python amazon_lark_scraper.py --limit 1
```

指定某一条飞书记录：

```powershell
python amazon_lark_scraper.py --record-id recxxxx
```

## Alexa 五问

脚本内置了 5 条指令。优先使用 Amazon 商品页的 Ask Alexa 面板获取回答；如果页面没有 Alexa 入口，则回退到 OpenAI 兼容 API。如果没有配置 `OPENAI_API_KEY`，会把问题和商品上下文写入字段，方便后续处理。

可选环境变量：

```powershell
$env:OPENAI_API_KEY="你的 key"
$env:OPENAI_BASE_URL="https://api.openai.com/v1"
$env:OPENAI_MODEL="gpt-4.1-mini"
```

## 字段绑定

- URL 来源字段：`竞品链接`
- 图片附件字段：`主图1` 到 `主图7`
- 文本字段（field ID）：`fldclWAxsG`（竞品标题）、`fldfTIBDaf`（竞品五点描述）、`fldXVCrVPi`（竞品的功能与规格）、`fldfzxlihG`（竞品详情）
- Alexa 字段（field ID）：`fldLxfznug` 到 `fldkb2x2AJ`（亚马逊问答alexa1~5）
