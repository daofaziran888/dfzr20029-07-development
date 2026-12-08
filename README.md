# 网络舆情智能预警平台

采集多源舆情数据，用本地文本分类模型判断情感倾向与预警等级，低置信度转人工研判。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 信息源管理 | `source` | 信息源 | 源名称、源类型、URL |
| 采集任务 | `crawl` | 采集任务 | 任务名称、信息源、关键词 |
| 舆情收录 | `inbox` | 舆情条目 | 标题、来源、URL |
| 情感模型 | `model` | 模型版本 | 模型名称、算法类型、训练样本数 |
| 情感分析 | `predict` | 分析结果 | 舆情编号、预测情感、置信度 |
| 预警规则 | `rule` | 预警规则 | 规则名称、触发条件、预警等级 |
| 预警事件 | `alert` | 预警事件 | 事件编号、舆情编号、预警等级 |
| 专题追踪 | `topic` | 专题 | 专题名称、关键词组合、创建日期 |
| 人工研判 | `review` | 研判记录 | 舆情编号、研判人、研判意见 |
| 复核任务 | `task` | 复核单 | 任务编号、舆情编号、复核原因 |
| 标签字典 | `label` | 标签 | 标签名称、标签类别、判定说明 |
| 关键词库 | `keyword` | 关键词 | 关键词、词性、权重 |
| 舆情报告 | `report` | 舆情报告 | 报告名称、报告周期、统计范围 |
| 趋势分析 | `trend` | 趋势数据 | 分析日期、话题名称、热度值 |
| 标注反馈 | `feedback` | 标注记录 | 舆情编号、原始预测、人工标注 |
| 模型重训 | `retrain` | 训练记录 | 训练编号、训练样本、训练日期 |
| 敏感词管理 | `sensitive` | 敏感词 | 敏感词、级别、启用日期 |
| 竞品分析 | `compete` | 竞品档案 | 竞品名称、监测关键词、最新动态 |
| 信源核验 | `verify` | 核验记录 | 信息源编号、核验日期、核验方式 |
| 监控面板 | `dashboard` | 统计指标 | 统计日期、指标名称、指标值 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 工作台使用

分类器在本机用带标签的反馈样本构建 TF-IDF 向量，按余弦相似度寻找邻近样本。样本不足或类别分数接近时转人工复核，复核记录会进入后续预测。无需模型密钥。

## 跨模块导航与交接清单

信息源列表按每页 200 条逐页读取（401 条时第 1 页 1–200、第 2 页 201–400、第 3 页仅 401）。分页链路由模块会话注册表（`frontend/src/api/module-list-store.ts`）按模块 key 持有：

- 路由切换确认离开来源页时，视图卸载只停止自动续页链路，在途页响应仍写回**本模块**会话；因此离开后旧信息源不会再发起第 3 页请求，迟到的第 2 页也不会回写预警页。
- 返回来源页沿用 `sessionStorage` 中的筛选；分页条逐页标记「已取 / 读取中 / 失败 / 未取」，可显式「加载续页」或对失败页「重试」，重试只作用于当前模块。
- 预警事件列表与详情共用同一条后端记录与同一份事件编号（行内「详情」或 `/alert/:id` 地址打开弹窗，详情内可直接办理）。

来源与预警之间的交班由后端交接清单（`backend/app/services/handover.py`、`backend/app/routers/handover.py`）裁决：

- 第 2 页发起时，边界来源（401 条/200 每页即 #201）按幂等规则签出为原交接号 `HJ-201`，记录所在页、已知缺页（第 3 页）、筛选与下一位补件人。
- 两端（`source` 来源端、`alert` 预警端）各有 localStorage 办理副本；任一端调用 `POST /api/handover/recover` 即可拿到本端持有与当前可领取部分，无需等待对端。
- `POST /api/handover/{no}/claim` 按原交接号独占领取：同端重复领取幂等，异岗领取返回 409；`POST /api/handover/{no}/reconcile` 合并已领取号、已知缺页与下一位补件人；仅持有岗可 `POST /api/handover/{no}/settle` 结清。
- 领域服务在来源/预警动作前做独占校验（`app/services/source.py`、`app/services/alert.py`），保证一笔来源最终只能一岗持有。

接口一览：`GET /api/handover`、`GET /api/handover/{no}`、`POST /api/handover/checkout`、`POST /api/handover/recover`、`POST /api/handover/{no}/claim|reconcile|settle`。交接不变量测试见 `backend/tests/test_handover.py`。
