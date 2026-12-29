# 本地工具实采

`captures.json` 保存 24 对独立执行的工具输出。两侧都来自真实进程。测试文件、仓库、构建入口、数据库和 HTTP 请求由采集脚本在隔离目录创建。这批数据反映受控负载下的工具行为，不能推算生产事故率。

| 来源 | 对数 | 采集通道 | 事实来源 |
| --- | ---: | --- | --- |
| pytest 8.3.4 | 4 | 失败报告 stdout | 测试运行时注入的观测值 |
| npm 11.19.0 / Vite 8.4.6 | 4 | 多入口生产构建 stdout | 文件系统中实际创建的 HTML 入口 |
| Git 2.55.0.windows.3 | 4 | 暂存区 diff、提交主题 stdout | 暂存路径、增行数、文件模式、提交动作 |
| SQLite 3.45.3 | 4 | 数据库引擎 `.log stdout` | 触发主键、检查、唯一和外键约束的语句 |
| FastAPI 0.136.0 / Uvicorn 0.44.0 | 4 | Uvicorn HTTP 访问日志 | 回环请求及响应状态 |
| Nginx 1.30.9 | 4 | Nginx HTTP 访问日志 | 静态文件的存在性及实测状态码 |

每一对先指定问题和干预变量，再分别采集 A、B。比对前将换行统一为 LF，屏蔽客户端地址、端口和易变的构建与测试耗时。交付数据不含服务端诊断流、宿主目录或外部请求。采集器要求每对恰好一行发生变化，检查这一行是否包含预期观测值。`line` 从 1 开始，`facts` 按 A、B 排列，`positive` 对应 YES。标注不依赖压缩输出。YES 在两侧各占 12 次。

`sha256` 对每侧脱敏后的 UTF-8 文本计算，包含末尾换行。`exit_code` 指采集命令的预期退出码，HTTP 日志记为 null。原始命令的退出码与被测过滤器退出码分开处理。

## 重新采集

库存样本无需安装来源工具。重采时使用上表版本，把 pytest、npm、node、git 和 sqlite3 放入 PATH，在当前 Python 环境安装 FastAPI 和 Uvicorn。准备 Vite 和 Nginx 的本地路径。从仓库根目录执行以下命令。

```sh
python scripts/capture_real.py --vite .local/capture/vite/node_modules/vite/bin/vite.js --nginx .local/capture/nginx/nginx-1.30.9/nginx.exe
```

新文件默认写入 `.local/capture/fresh.json`，不会覆盖已冻结数据。HTTP 服务仅绑定回环地址，采集结束后退出。工具版本、平台和日志布局会影响逐字节复现。当前样本在 Windows、Python 3.11.9、Node 24.20.0 下采集。

Nginx 来自 [Windows 发行包](https://nginx.org/download/nginx-1.30.9.zip)，ZIP 的 SHA256 为 `db2abd0f1a9fcee92a07ecaeb929a721fe40efe1171ea8cecb3317297791559a`。采集前用[官方发布密钥](https://nginx.org/keys/arut.key)核验了[分离签名](https://nginx.org/download/nginx-1.30.9.zip.asc)。
