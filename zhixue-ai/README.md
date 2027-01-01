# zhixue-ai 工程骨架说明

智学领航 AI 服务 · FastAPI 单应用三路由（规划书 2.1 节阶段 A，3 个部署单元中的 Python 侧）。

## 结构

```
zhixue-ai/
├── requirements.txt   核心依赖（RAG/LLM；不含 OCR）
├── requirements-ocr.txt  OCR 依赖（RapidOCR，单独安装）
├── .env.example       环境变量样例（复制为 .env 后填真实密钥，勿提交仓库）
└── app/
    ├── main.py        入口：三路由挂载 + /health 心跳
    ├── config.py      pydantic-settings 环境变量配置
    ├── schemas.py     Pydantic 模型（与接口契约文档一一对应）
    └── routers/
        ├── ocr.py     /api/ocr   RapidOCR 识别（PaddleOCR 模型的 ONNX 版；契约 2.2 节）
        ├── rag.py     /api/rag   检索/Embedding（契约 2.4 节来源追溯）
        └── llm.py     /api/llm   多模型网关 + 合规拦截器（任务 58A）
```

## 运行

```bash
cd zhixue-ai
pip install -r requirements.txt        # 核心依赖；OCR 另装 requirements-ocr.txt
pip install -r requirements-ocr.txt    # 需要 OCR 时
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
# 验证：GET http://localhost:8000/health
# 说明：默认只绑定本机回环（与下方"不对浏览器/外网暴露"口径一致）；
#       如需同组联调，临时改 0.0.0.0 后务必在防火墙限制来源
```

## 手写题 OCR

在 `zhixue-ai` 目录执行 `python -m tools.prepare_ocr`，从 [RapidAI 模型库](https://www.modelscope.cn/models/RapidAI/RapidOCR) 获取配套的 PP-OCRv6 小型检测与识别权重。已有这两个文件时用 `python -m tools.prepare_ocr --from-dir <本地目录>` 离线安装。文件名和 SHA-256 见 [ocr_models.py](app/services/ocr_models.py)。准备工具不会覆盖校验失败的文件。

默认模型目录为 `data/ocr`，可用 `OCR_MODEL_DIR` 指定独立目录。准备好后重启服务，首次识别时查日志确认加载了本地模型。推理期间无需联网。缺少权重、校验失败或初始化失败会用 RapidOCR 内置模型。要恢复内置模型，可把目录指向一个不存在的路径后重启。权重不随 Git 分发。

手写题按检测框的高度与倾斜度调整行序。对可疑数字、比较符和字段名，局部复读有分歧就保留首读。对 SQL 字段和括号，只处理有语法位置或同页拼写支持的片段。低分行保留供复核。复核时仍要对照原图检查阈值位数、运算符、字段大小写、引号和划改处，原文中的错误写法也要按纸面记录。

横拍中文页面至少需要两条高分竖向长行，方向分类一致后才旋转图像和检测框，不重新检测整页。检测到明显的水平文字、分类分歧或分类器不可用时保留原方向。中文题干只在 SQL 和字段复核后使用剩余预算。两个视图都支持完整候选行时，才允许替换一个可疑汉字。已识别的答案标记和后续行、选项、引号及 SQL 语句不参与中文替换。保留原始行分和人工核对要求。识别端不依赖云端密钥，也不上传照片。

同一进程内首次并发请求共用一次模型初始化。`OCR_INTRA_OP_THREADS` 控制单个推理任务的线程数，和同时接收的任务数分开。默认在系统报告至少 16 个逻辑处理器时使用 4 个线程，其余使用 2 个。容器限额小于宿主机或部署多个进程时，按实际可用 CPU 显式配置该值。设为 `2` 并重启可恢复原线程数。切换前后用同一组照片比较整页耗时、原文和复核标志。

## RAG 索引（新环境必做）

`data/vector_index/` 是本地生成产物，按 `.gitignore` 规则不随代码分发。**新环境克隆代码、重建演示库或更新知识点 `concept_text` 后，必须重建索引**；否则 `/api/rag/retrieve` 会为空或继续使用旧切片，表现为“检索增强失效”。先配置 MySQL DSN 并启动本服务，再执行：

```bash
python tools/build_demo_index.py --base-url http://127.0.0.1:8000 --index-dir data/vector_index
```

索引由 AI 进程在首次检索或嵌入时懒加载并常驻内存，不会监听文件热更新。替换磁盘索引文件、由另一进程重建或合并更新后必须重启本服务；答辩现场统一执行“**重建索引后必须重启 AI 服务**”，再抽查 `KP0810` 的检索与页码来源，避免使用旧进程或旧内存。

## 与 Java 侧的关系（规划书硬约束）

Java 不直接调用大模型。diagnosis 模块经 HTTP 网关（`zhixue.ai.base-url` = localhost:8000）调用本服务三路由；本服务不对外网暴露端口（部署方案 1 节拓扑）。

## 知识点映射语义排序（内部接口）

Java 通过带 `X-Internal-Token` 的内部接口 `POST /api/rag/map-rank` 提交检索文本和课程知识点画像。画像最多 128 个，合计不超过 200000 字符。

启用 `mapping.semantic.expand-query` 后，Java 可在完整题面前补入关系代数或 SQL 操作术语。有选项时保留选项。Java 对同一检索文本计算 TF-IDF，并与 BGE 余弦等权融合。排序后按 Platt 校准分判断是否自动预选。AI 调用失败或返回无效分数时，Java 使用原文计算 TF-IDF 并返回 `degraded=true`。

默认使用本地 Hugging Face 缓存中固定 revision `7999e1d3359715c523056ef9478215996d62a620`。可通过 `RAG_EMBED_MODEL` 指向预先准备的本地模型目录，但显式目录路径不经过 Hub revision 校验；使用前须记录该目录对应 revision 或模型文件 SHA-256 清单，并完成编码冒烟验证。不能联网或固定 revision 不存在时，服务不下载模型，知识点映射按上述降级规则运行。部署后应查看映射结果的 `degraded` 字段确认模型是否实际可用。

关闭补词、关闭融合和恢复默认配置的步骤见[部署手册第 3.2 节](../docs/runbook-部署回滚备份.md)。两个开关都在 Java 后端生效。

## 检索自检与功能状态

- OCR：RapidOCR 已接；真图识别率待 P0-4 验收
- 教材检索按已加载索引的模式选择查询编码。已有 `hash-bigram` 索引继续使用词法向量，即使机器后来装有 BGE。已有 `bge` 索引需要能加载建库时固定的模型。查询编码回退为词法模式或向量维度异常时记录警告并返回空结果，避免混用。
- 切换编码方式或更新教材时，在独立目录按新语料完整建库。核对模型版本、`meta.json`、`chunks.json` 与向量文件，设置 `VECTOR_INDEX_DIR` 后重启 AI 服务。`/health` 的加载状态不验证查询质量，须另做已知原文回查和不同措辞的真实检索。保留原索引以便回退。
- 知识点映射：BGE + TF-IDF 融合已接入；BGE 不可用时回退 TF-IDF。离线开发集点估计不可替代独立验收
- LLM：DeepSeek/GLM 双通道 + L1—L4 降级已完成
- 合规拦截：4 条词表已接；Prompt 注入/灰区二分类待做
