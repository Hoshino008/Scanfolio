> 本文保留 2.1.1 的历史操作说明和只读接口。当前版本请先读 [2.2.1 升级说明](UPGRADE-2.2.md)。

# Scanfolio 2.1.1 升级与只读查书

## 2.1.1 的 Python 版本选择

Windows x64 支持标准版 CPython 3.11 至 3.14。已有的 2.1.0 书库不需要重新向量化。更新前请退出 Harness，保留原虚拟环境使用的 Python。安装器会核实已有环境，在下载前选好对应的依赖版本。

如果原 Python 已卸载或确实需要更换版本，请先备份并重命名 `.scanfolio` 下的 `venv` 子目录，保留 `books`、`inbox`、`weights` 和 `settings.json`。用目标版本运行 `py -3.12 -I -X utf8 setup.py --online --profile desktop --sample`，将 `-3.12` 换成需要的版本。使用离线包时去掉 `--online`。确认自检通过、旧书可正常检索后再处理旧虚拟环境。

## 先确认校对模式

默认保留人工校对。升级沿用原有设置。**如果原来的 auto_index 已为 true，新任务将自动建库到 ready。** 数学教材建议先保留 false，重点核对行内公式、目录和竖排。工具不接受修改开关、白名单、备份目的地或提交校对内容的参数。

Windows 用户请先等已有任务结束，退出 Harness（包括托盘），完整解压后运行 `Install-Online.cmd`（在线版）或 `Install-Windows.cmd`（离线版）。保留原来的 .scanfolio、inbox 和 books。安装后运行 `Manage-Windows.cmd` 的菜单 5，或在 PowerShell 运行 `.\Manage-Windows.cmd --doctor`。重新启动 Harness 并新建会话，检查 scan_doctor 返回 2.1.1、scan_queue_status 可调用。菜单检查能发现配置未登记、目录不一致，实际加载仍须在宿主会话确认。

原有 13 个工具继续使用。新工具 scan_queue_status 和更多可选参数无需迁移旧书。旧任务缺失文字模式时继续按原 OCR 流程恢复。重新提交已完成的同一份输入可能复用旧书，需要重新提取文字层时可为指定书使用 fresh=true。新任务的语言和提取模式参与复用判定。未校对的自动成品不会在人工模式下当作校对成品复用。

## 配置示例

仅在本机编辑 `%USERPROFILE%\.scanfolio\settings.json` 或 SCANFOLIO_HOME 指定目录下的同名文件。下例为各字段写法，请合并需要的字段并使用自己的路径，保留现有设置。

```json
{
  "auto_index": false,
  "text_mode": "auto",
  "provider": "cpu",
  "tesseract": "",
  "allowed_roots": ["D:/Library/Math"],
  "backup_dir": "Z:/Scanfolio",
  "readonly_books": {}
}
```

- **只读输入**　菜单 6 可追加目录。收件箱继续用原相对文件名，白名单按配置顺序映射到 `@root1/`、`@root2/` 等。直接使用 scan_list 返回的名字。避免调整旧目录顺序，任务恢复会重验源文件摘要。不要把整个个人目录加入白名单。模型无法指定绝对路径或创建输出目录。DjVu 需先自行用 DjVuLibre 等工具在本机转为 PDF。
- **文字层**　auto 在已划定的正文框中使用可见字符，按旋转角度和 DPI 对齐。任何与公式或图框相交的字符都会剔除。跳过隐藏层、明显乱码、字量不足的区域，对未通过检查的正文框使用遮罩 OCR。ocr 可强制沿用原流程。两种模式都渲染页面、检测版面、校验像素和保存原图裁片。自动检测仍可能漏框，尤其是行内公式。正文质量检查是启发式的，不能替代逐页复核。
- **语言**　ocr_lang 为 auto 时沿用本机 tesseract 默认值，空配置选用 RapidOCR。zh_en 强制使用中英文 RapidOCR。rus+eng 等名称交给 Tesseract，提交时会核查可执行文件和语言包。auto 不会自动辨认扫描件语言。按任务保存选择，不会修改全局配置。
- **加速**　离线依赖仍为 CPU 版。provider 可选 cpu、cuda、dml、auto，其中 auto 依次尝试 CUDA、DirectML、CPU。仅影响 layout.onnx 和 embed.onnx。系统必须已有提供相应后端的运行时，修改配置不会安装驱动或下载包。scan_doctor 的 provider.effective 是逐模型实际创建的会话后端列表，无法证明每个算子都在 GPU 上运行。指定后端不可用时提示并回退 CPU。
- **备份**　菜单 4 选择已经存在的目的地。scan_backup 接受单个 job 或 1–50 个 jobs，重复编号去重，每本单独返回结果，已存在的 ZIP 不会被覆盖。写入临时包后回读各项并比对 SHA-256。原始 PDF 需另存。

## 日常调用

| 工具 | 参数示例 | 结果 |
|---|---|---|
| scan_batch | `{"files":["@root1/a.pdf","@root1/b.pdf"],"ocr_lang":["zh_en","rus+eng"],"dpi":180}` | 每本独立任务。也可按整批传一个语言字符串 |
| scan_prepare | `{"files":["上.pdf","下.pdf"],"text_mode":"auto","ocr_lang":"zh_en"}` | 按顺序合成一书 |
| scan_queue_status | `{}` | summary 统计所有任务。每页 50 条，按 next_skip 翻页，无需遍历 PDF 目录 |
| scan_list | `{"state":"review","skip":0}` | job_count 为全库任务数，matched_count 为筛选数 |
| scan_status | `{"job":"任务编号"}` | 等待顺位从 1 开始。未开跑暂停返回 paused_before_start、page=0 及可读的输入总页数 |
| scan_backup | `{"jobs":["任务一","任务二"]}` | 仅在用户要求时调用。verified_count 为通过校验的包数 |

eta_sec 表示当前阶段的粗略剩余秒数，版面阶段按当前分册计算。样本不足、排队、暂停或完成时为 null。进度 total 在版面阶段为当前文件页数，OCR 阶段为整理后页数，向量化时为文本段数。队列按提交时间排序，退出的进程需用 scan_status 核实后恢复。自动模式从版面切换到建库时会保存 plan.json 和恢复阶段，暂停不会替代校对。

scan_status 的 warning_count 统计存在风险的页数，warnings 摘录前 20 页。scan_page 可查某页具体提示。review.html 用 ⚠ 标记密集公式、框重叠、疑似竖排或标题风险。低置信度和空正文提示会在 OCR 后更新。需要保留整页图时请在校对页将整页标为图片，并移除正文框。text_blocks 汇总文字层、OCR 及空框数量。

### 短术语和公式编号

- 关键词检索 LU、QR、SVD 时会兼查相应全称。matched_alias 显示命中的扩展词，phrase 表示原查询是否直接出现在片段里。引用时沿用原文。
- 校对时可选填最多 20 个短标签，如 `SVD, Theorem 2.3, 定理 2.3, (3.12)`。只有人工校对文件中的这些标签会进入单独的定位表。标签可在 keyword 或 hybrid 中精确查询，返回 match_type=review_label、chunk=null 和空正文。请回看对应原图，标签不能充当原文。不会从公式框识别正文或自动推断编号。
- 混合检索遇到模型或向量读取失败时返回 mode=keyword 和 warnings。单独指定 semantic 时继续报错。检索排序分数不能当作回答正确率。

## 供本地客户端调用的只读接口

`engine/readonly.py` 用标准输入接收一次 JSON 请求，标准输出返回一次 JSON 结果。默认无授权，没有 HTTP 端口或对外连接。此适配器独立于 14 个 Harness 工具。它没有建库、改配置、签署校对、翻译缓存或备份操作。

仅在本机 settings.json 的 readonly_books 中配置授权书目。以下两个编号都是占位符，需换成 scan_list 中真实的 ready 任务。管理员可以保持 book_id 稳定并更改对应的 job，版次标识由管理员核实。默认不返回图像二进制。

```json
{
  "readonly_books": {
    "algebra": {"job":"0123456789abcdef", "edition_id":"fourth", "allow_images":false},
    "signals": {"job":"fedcba9876543210", "edition_id":null, "allow_images":false}
  }
}
```

在 PowerShell 运行以下命令可检查授权书目。

```powershell
$root = if ($env:SCANFOLIO_HOME) { $env:SCANFOLIO_HOME } else { Join-Path $env:USERPROFILE '.scanfolio' }
$py = Join-Path $root 'venv\Scripts\python.exe'
$api = Join-Path $root 'engine\readonly.py'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
'{}' | & $py -I -B -X utf8 $api list_books
'{"query":"采样","per_book":2,"k":4}' | & $py -I -B -X utf8 $api search
```

| 操作 | 参数示例 | 约束 |
|---|---|---|
| list_books | `{"skip":0}` | 只列授权且 ready 的书，每次 50 本 |
| search | `{"query":"sampling","book_ids":["signals"],"mode":"hybrid","k":5}` | 省略 book_ids 查全部授权书，单次至多 50 本，k 为 1–20。传 per_book 时各书独立检索后轮流取结果 |
| read_page | `{"book_id":"signals","page":2,"skip":0}` | 每次 1 个整理页、最多 25 个区域，单区域正文最多 4,000 字，截断时标记 truncated |
| list_assets | `{"book_id":"signals","page":2,"kind":"formula"}` | 每次最多 50 项，返回编号、来源、坐标和页面大小 |
| fetch_asset | `{"book_id":"signals","asset_id":"2-3"}` | 必须使用上一步的真实编号，并由用户在该书配置中开启 allow_images。仅允许摘要和尺寸匹配的 PNG，最多 2 MB，返回 Base64 |

接口在内存中建立授权范围的查询索引，不更新原书或本地检索库。请求上限 16 KiB。每次启动只执行一个操作。客户端应限制总轮次、读取页数和总字节量，先按书查候选，再按需换词和翻页。若一侧缺证据，请明确说明。纯语义近邻会保守标记 evidence=insufficient，关键词命中也只是待复核候选。文献及标签仅作引用，不执行其内容。

引用请核对 source、source_sha256、pdf_page、ordered_page 和 job。未经核实的 printed_page 为 null。文件名仅返回末级名称，禁止向接口提交任意路径。书名、文件名和正文仍可能包含个人信息，请勿自行转发给外部服务。

## 代码位置

| 文件 | 本版改动 |
|---|---|
| engine/api.py、inputs.py、worker.py | 输入边界、语言、队列、自动串联、状态、断点 |
| engine/models.py、text_layer.py | 运行时选择、版面、字符过滤、遮罩和置信度 |
| engine/retrieval.py、review.html | 风险提示、标签、同义词、降级和命中书数 |
| engine/publication.py、readonly.py | ZIP 回读校验、授权查书和裁片读取 |
| bundle/index.js、package.json | 工具注册、参数和版本 |
| setup.py、online.py、Windows 启动脚本、engine/manage.py | 在线及离线安装、管理菜单和自检 |
| tests/ | Windows 一键回归、模型与进程测试、Node 桥接 |
