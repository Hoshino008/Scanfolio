# 离线版资源

下文三个参考插件与本安装包实际使用的模型相互独立。随附资源均保留原始内容。

- PP-DocLayoutV3 来自 PaddlePaddle，ONNX 转换由 alex-dinh 提供。许可见 licenses/Apache-2.0。https://huggingface.co/alex-dinh/PP-DocLayoutV3-ONNX
- multilingual-e5-small 来自 intfloat，ONNX 量化版和分词器由 Xenova 提供。许可见 licenses/MIT-E5.txt。https://huggingface.co/intfloat/multilingual-e5-small 和 https://huggingface.co/Xenova/multilingual-e5-small
- 模型精确版本与原始文件地址见 README.md，摘要见 setup.py。
- 离线包的 wheels 目录包含来自 PyPI 的原始发行包，许可和作者信息保留在各自的 .dist-info 目录。`wheels-lock.json` 列出通用和 CPython 3.11–3.14 各版本的文件名及 SHA-256。下表给出对应发行页，支持从源文件区域获取源码。PyMuPDF 的 AGPL 文本附在 licenses/AGPL-3.0，项目源代码 https://github.com/pymupdf/PyMuPDF/tree/1.28.2 和 https://mupdf.com/releases/ 。
 
- https://pypi.org/project/anyio/4.16.0/#files
- https://pypi.org/project/certifi/2026.11.20/#files
- https://pypi.org/project/charset-normalizer/3.5.3/#files
- https://pypi.org/project/click/8.5.1/#files
- https://pypi.org/project/colorama/0.4.6/#files
- https://pypi.org/project/colorlog/6.12.0/#files
- https://pypi.org/project/filelock/3.32.7/#files
- https://pypi.org/project/flatbuffers/26.12.11/#files
- https://pypi.org/project/fsspec/2026.9.0/#files
- https://pypi.org/project/h11/0.16.0/#files
- https://pypi.org/project/hf-xet/1.8.2/#files
- https://pypi.org/project/httpcore/1.0.9/#files
- https://pypi.org/project/httpx/0.29.0/#files
- https://pypi.org/project/huggingface-hub/1.33.0/#files
- https://pypi.org/project/idna/3.22/#files
- https://pypi.org/project/numpy/2.4.6/#files
- https://pypi.org/project/omegaconf/2.4.0/#files
- https://pypi.org/project/onnxruntime/1.32.0/#files
- https://pypi.org/project/opencv-python-headless/5.1.0.95/#files
- https://pypi.org/project/packaging/26.4/#files
- https://pypi.org/project/pillow/13.0.0/#files
- https://pypi.org/project/protobuf/7.37.1/#files
- https://pypi.org/project/pyclipper/1.4.0/#files
- https://pypi.org/project/pymupdf/1.28.2/#files
- https://pypi.org/project/pyyaml/6.0.5/#files
- https://pypi.org/project/rapidocr/3.10.1/#files
- https://pypi.org/project/requests/2.34.2/#files
- https://pypi.org/project/shapely/2.2.0/#files
- https://pypi.org/project/six/1.17.0/#files
- https://pypi.org/project/tokenizers/0.22.2/#files
- https://pypi.org/project/tqdm/4.70.2/#files
- https://pypi.org/project/typing-extensions/4.16.0/#files
- https://pypi.org/project/urllib3/2.8.1/#files
- https://pypi.org/project/usearch/2.26.6/#files

# 参考实现与许可

本项目在 Scanfolio 1.0.1 基础上独立实现。开发时参阅下列仓库的任务切分、阅读交互及混合检索思路。下附对应版本的许可文本。未捆绑这三个插件各自的可执行程序。

## [Mu-scorpio/dsh-mineru](https://github.com/Mu-scorpio/dsh-mineru/tree/1fffb1551d7f82ded95271ab72aa4707ee7c2705)

MIT License

Copyright (c) 2026 Mu-scorpio

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.


## [baigaobai/dsh-paper-harness](https://github.com/baigaobai/dsh-paper-harness/tree/373fd800a2976297e302fa9bc6524ab673fff27b)

MIT License

Copyright (c) 2026 baigaobai

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.


## [Breeze136/dsh-kb-rag](https://github.com/Breeze136/dsh-kb-rag/tree/56ff34c602ca3a99efa414a9ce8bed545cc75d7d)

MIT License

Copyright (c) 2026 kb-rag contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
