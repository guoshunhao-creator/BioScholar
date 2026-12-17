# BioScholar

生物医药文献检索与整理工具。核心是检索，大模型只在你主动点击时才会调用。

## 功能

- 同时检索 PubMed 与 bioRxiv，支持 `AND` / `OR` / `NOT`、词组、通配符和字段标记
- 选择检索范围（标题、摘要、主题词等），按时间、期刊、作者、机构、文献类型等筛选
- 按贴题程度、发表时间、期刊影响力决定优先获取哪些文献
- 列出来自指定学校或机构的作者及其论文
- 下载开放获取的全文
- 可选：用大模型优化检索词、生成综述、针对文献问答（需自备 API Key）

## 安装

支持 macOS 和 Linux，Windows 请在 [WSL](https://learn.microsoft.com/zh-cn/windows/wsl/install) 中使用。请先装好：

- [Python](https://www.python.org/downloads/) 3.10 以上
- [Node.js](https://nodejs.org/) 20.19+ 或 22.12+（选 LTS 版本即可）

然后执行：

```bash
git clone https://github.com/guoshunhao-creator/BioScholar.git
cd BioScholar
./install.sh
./start.sh
```

浏览器访问 http://localhost:25274 ，用 `Ctrl+C` 停止。

`install.sh` 会在项目目录内创建独立的 Python 环境、安装依赖、构建网页并生成配置文件，过程中可粘贴 API Key，也可以跳过。重复运行不会覆盖已有配置。

在国内下载很慢时，可改用镜像安装：

```bash
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
npm_config_registry=https://registry.npmmirror.com \
./install.sh
```

## 配置大模型（可选）

普通检索**不需要**大模型。只有“AI 检索”“生成综述”和“文献问答”会用到。

### 免费获取 Groq API Key

1. 打开 [console.groq.com](https://console.groq.com)，注册并登录。
2. 进入 [API Keys 页面](https://console.groq.com/keys)，点击创建，名称随意填写。
3. 立即复制生成的 Key（以 `gsk_` 开头），妥善保存。
4. 打开项目目录下的 `.env`，填入后保存：

   ```
   OPENAI_API_KEY=gsk_你的Key
   ```

   Groq 兼容 OpenAI 接口，所以变量名就是 `OPENAI_API_KEY`。

5. 重启服务。可用下面的命令测试能否连通：

   ```bash
   .venv/bin/bioscholars check-llm
   ```

默认模型是 `openai/gpt-oss-120b`，其余参数已按免费额度设好，不用修改。免费额度有限（2026 年 12 月为每分钟 8,000 token、每天 100 次请求，以 [官方说明](https://console.groq.com/docs/rate-limits) 为准），文献较多时生成综述会比较慢。

### 使用其他模型

修改 `config/default.yaml` 中的 `llm` 部分：

| 服务 | `provider` | `base_url` | Key 填在 `.env` 的 |
|---|---|---|---|
| OpenAI | `openai` | 留空 | `OPENAI_API_KEY` |
| Claude | `anthropic` | 留空 | `ANTHROPIC_API_KEY` |
| DeepSeek | `openai` | `https://api.deepseek.com/v1` | `OPENAI_API_KEY` |
| 通义千问 | `openai` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `OPENAI_API_KEY` |
| 本机 Ollama | `local` | `http://localhost:11434/v1` | 不需要 |

同时把 `model` 改为该服务提供的模型名称，并删除 `extra_body` 及其下一行（那是给 gpt-oss 用的）。

## 其他配置

**`.env`**：各类密钥，均可留空。

| 变量 | 作用 |
|---|---|
| `NCBI_API_KEY` | 提高 PubMed 的访问频率上限。登录 [NCBI 账户设置](https://www.ncbi.nlm.nih.gov/account/settings/)，在 API Key Management 中创建 |
| `PATENTSVIEW_API_KEY`、`USPTO_API_KEY` | 启用美国专利数据源时需要 |
| `JWT_SECRET_KEY` | 开启登录时使用，生成方法见文件内说明 |

**`config/default.yaml`**：常用项如下，文件内有详细注释。修改后需重启。

| 配置项 | 作用 | 默认值 |
|---|---|---|
| `search.max_results` | 每个数据源每次获取的篇数 | `200` |
| `search.scope` | 检索范围：`title` / `title_abstract` / `mesh` / `all` | `title_abstract` |
| `search.sort` | 优先获取：`balanced` / `date` / `impact` / `relevance` | `balanced` |
| `search.sources` | 启用的数据源 | `pubmed`、`biorxiv` |
| `storage.data_dir` | 会话、缓存和 PDF 的存放位置 | `data` |
| `auth.enabled` | 是否需要登录 | `false` |

换端口启动：`PORT=25280 ./start.sh`。后台运行：`./start.sh bg`，停止：`./stop.sh`。更多说明见 [QUICKSTART.txt](QUICKSTART.txt)。

## 使用须知

- **密钥**：API Key 填在 `config/default.yaml` 或 `.env` 中，这两个文件不会提交到 git。
- **隐私**：检索词会发送给 PubMed、Europe PMC、OpenAlex 等服务；使用大模型功能时，文献内容会发送给你配置的服务商。
- **多人部署**：默认不需要登录，且只允许本机访问。多人使用时须将 `auth.enabled` 设为 `true`，在 `.env` 中设置 `JWT_SECRET_KEY`，并通过 HTTPS 反向代理访问。第一个注册的用户会成为管理员，注册默认对所有能访问的人开放。不建议直接暴露到公网。
- **数据**：文献版权归原作者和出版方所有，请遵守各数据源的使用条款。期刊影响力来自 OpenAlex 的公开指标，不是 JCR 影响因子。
- **准确性**：检索结果和大模型生成的内容可能有遗漏或错误，不能作为医疗建议。

## 许可证

本项目采用 [GNU Affero 通用公共许可证第 3 版（AGPL-3.0）](LICENSE)。修改后以网络服务形式提供给他人使用时，也必须向使用者公开相应源代码。软件按“原样”提供，不附带任何担保。
