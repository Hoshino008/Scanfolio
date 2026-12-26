# 在 Windows 上验证 Scanfolio 2.2.1

选择本机已安装的标准版 CPython。下方以 3.14 为例，验证其他版本时相应改为 `-3.11`、`-3.12` 或 `-3.13`。Windows 启动脚本会优先复用已有虚拟环境。若要验证首次安装，请使用临时的 `SCANFOLIO_HOME`。

## 在线安装器

在在线版或包含 `online.py` 的源码目录运行以下命令。第一条使用临时文件和模拟响应，覆盖全部四套依赖选择、平台和版本限制、清单校验、缓存复用、损坏检测、区间下载、中断切换和校验失败。第二条只读检查本机环境。两者都不会访问外部服务器。

```powershell
py -3.14 -I -B -X utf8 tests\online_installer.py -v
.\Install-Online.cmd --check
```

维护者可用 `tools/index_release.py` 和已发布的原版离线 ZIP 复现 `online.json`。该清单依赖原始 ZIP 的字节布局。更新离线包时应使用新的版本路径，重新核对资源哈希及区间映射，并同步更新下载器常量。

## 完整引擎回归

使用 Windows x64、标准版 CPython 3.11–3.14 和完整解压的离线安装包。要同时验证 Harness 的工具注册和进程通信，请安装 Node.js 并确保命令行能找到 `node`。

在含有 `setup.py`、`weights` 和 `wheels` 的离线目录运行以下命令。第一条只检查当前版本所需的包和模型，第二条建立临时环境执行完整回归。

```powershell
.\Install-Windows.cmd --check
py -3.14 -I -X utf8 tests\windows.py
```

脚本创建临时目录，使用独立的 `SCANFOLIO_HOME`。它会安装依赖、校验模型、运行管理器诊断和回归测试，退出时清理临时书库。无需注册到正在使用的 Harness 配置。

| 测试 | 检查项目 |
| --- | --- |
| `tests/check.py` | 模型初始化、遮罩、向量维数、路径边界 |
| `tests/bundle.mjs` | 模拟宿主注册 18 个工具，使用真实 Python 子进程核对版本、队列、过滤和异常返回 |
| `tests/demo.py` | 用自制的三页扫描样本验证重复页去除、校对、图式裁片、书页重排、标签与搜索 |
| `tests/recovery.py` | 中断恢复、缓存复用、批处理和备份校验 |
| `tests/v21.py` | 文字层、OCR 回退、目录限制、自动流程、告警和只读接口 |
| `tests/test_v22.py` | 混合格式、直通 PDF、图片 OCR、代码检索、标签、局部重跑和便携包 |
| `tests/regressions.py` | 旧表迁移、短题隔离、校对保留、故障回滚、源文件校验、覆盖率与无 PDF 导出 |

最后一行应为 `PASS Windows isolated regression`。如果看到 `SKIP Node bridge test`，说明没有运行 Node.js 桥接测试。

测试使用合成页面和随附的 `examples/demo.pdf`。样本构造代码见 `tests/fixture.py`。这些测试无法覆盖所有扫描质量、复杂排版和硬件环境。实际安装后，请在新的 Harness 会话中调用 `scan_doctor` 和 `scan_queue_status`，再开始处理自己的文件。
