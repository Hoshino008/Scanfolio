# Scanfolio 2.2.1 升级说明

Windows x64 支持标准 CPython 3.11 至 3.14。等待正在处理的任务结束，退出 Harness 后解压安装包，运行 Install-Online.cmd 或 Install-Windows.cmd。升级保留原有任务和设置。重启 Harness 并新建会话，用 scan_doctor 确认版本。

## 旧书和新增输入

2.1 的书可以继续使用。第一次搜索时会更新本机 SQLite 全文索引，沿用已有向量。旧书没有原生字符基数时，覆盖率显示为空。安装不会自动重跑旧书。要重新切分旧题库或恢复旧版漏掉的文字，请保留原文件并按需要显式发起新任务。

除 PDF 外，可按顺序合并 PNG、JPEG、WebP、BMP、TIFF、Markdown、TXT、HTML 和 JSONL。只读输入目录也会识别这些格式，升级后请检查允许访问的目录范围。纯文字输入使用预览卡，原始排版和完整内容请另存源文件。无文字图片靠文件名和标签检索。

- 原生数字 PDF 可用 `text_mode="native"`，保留可读文字和嵌入图。该模式不会按视觉区域遮挡公式。扫描页建议使用默认 auto 或指定 ocr。
- `review_mode="review"` 要求人工校对。默认 auto 对纯文本和全部走原生直通的任务自动建库，可在本机设置 `auto_index_native=false`。若要始终人工确认，同时设 `auto_index=false`。仅在明确允许时使用单任务 skip，已有的校对 JSON 优先。跳过校对的任务不会标为已校对。
- `sync=true` 等待本阶段执行完毕，适用于宿主会回收后台进程的场景。长任务请留意宿主超时。用 `lightweight=true` 跳过整理版 PDF。

## 题库和题解

建议每道题占 JSONL 一行，使用唯一 id。题解单独建书，设置 `{"tags":["solutions"],"default_searchable":false}`。同内容复用遇到显式书目属性冲突会提示使用 scan_tag 或 fresh。已有题解书更改角色时应使用 scan_tag，另建副本不会隐藏原书。

默认搜索会跳过关闭默认检索的书。显式 jobs 或 tags 可以选中它们。多个筛选条件同时生效，exclude_tags 优先排除。按题定位可传 `dedupe="chunk"`。标签仅用于检索分组，授权只读接口需另设 readonly_books，详见 [只读接口说明](UPGRADE-2.1.md)。

## 复核与导出

- ready_with_gaps 仍可检索。在管理菜单或 scan_coverage 中检查缺口。原生文字覆盖率按各页可比较字符计算，单页最多计入该页原生字符数。纯 OCR 页另计，覆盖率不能衡量识别准确率。
- scan_reindex 每次可选 1 至 50 页，校验原始内容后才替换索引。手动确认的版面保留，已校对的直通文字沿用确认内容。重新分析这些页面的版面请用 fresh 新建。局部重跑不改写整理版 PDF。若写入中断，下一次常规读取会尝试恢复。
- scan_export 在已配置且可用的备份目录或本机 exports 目录生成单书 ZIP。include_pdf=false 会排除整理版 PDF 并隐藏阅读入口。状态记录使用相对路径。导出仍含书名、来源文件名、版面、预览、正文、向量和图像，分享前需检查内容。排除索引中的答案不等于涂黑原文。
