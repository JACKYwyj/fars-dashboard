# FARS 论文 IDE — 后端 API 契约（已实现并实测通过）

服务：`http://127.0.0.1:8790/`（server.py，勿改）

## 1. 任务列表（已有）
```
GET /api/state
→ {tasks:[{code,topic,title,dir,dirExists,status,note,paper,inDoneList,
          phase:{stage,done,total},steering,spec,cls}],
   summary:{total,paper,pipeline,claimed,empty,claimedByTracker,...},
   defects:{available,stats,rows}, focus:{...}}
```
`cls` ∈ paper / pipeline / claimed / empty —— 统一口径的进度分类。
`phase.stage` ∈ 文献|数据|因子|回归|论文|待生成。

## 2. 论文状态（新增）
```
GET /api/paper/<code>/<topic>
→ {
   code, topic, title,
   abstract:"",            // 当前摘要（可编辑；为空时用 abstractAuto）
   abstractAuto:"",        // 系统按主题+标题自动生成
   abstractDirty:false,    // 用户改过 true → 后端不再自动覆盖
   direction:"",           // 当前写作方向
   directionCandidates:[{text,basedOn}],  // 由本篇内容派生，每篇不同
   parts:{ abstract|intro|lit|data|method|results|robust|conclusion
            → {status:"empty|generated|edited", text, updatedAt} },
   refs:[{key,title,source,year}],
   tables:[{id,title,kind,columns,rows,caption}],
   figures:[{id,title,kind:"chart",chartType,data,citation,caption}],
   compute:[{id,title,method,result,n,r2,updatedAt}],
   progress:{partKey:bool}
 }
```

## 3. 写操作（全部 POST，body 为 JSON）
```
POST /api/paper/<code>/<topic>/save
  body:{abstract?,direction?,partKey?,text?,refs?,tables?,figures?,compute?}
  → {ok,direction,directionCandidates,audit,paper}
  · 保存后自动跑一次 AI Integrity Audit（论文 §3.5 writing refinement）

POST /api/paper/<code>/<topic>/generate
  body:{partKey, direction?}
  → {ok,part,paper}
  · partKey="abstract" 时：仅当 abstractDirty=false 才自动生成（否则保留人工版本）
  · 其他 partKey：按 direction 生成正文，写入 parts[partKey]，progress[partKey]=true

POST /api/paper/<code>/<topic>/direction
  body:{direction}
  → {ok,direction,directionCandidates}

POST /api/paper/<code>/<topic>/reset
  body:{partKey}
  → {ok,paper}          // 把该 part 退回 empty

POST /api/paper/<code>/<topic>/audit
  body:{}
  → {ok,audit,paper}
  · AI Integrity Audit（确定性核验，不调模型）
  · audit.findings[]: {id,mode,modeLabel,severity(violation|weakness),
                        part,partLabel,source(body|abstract),
                        snippet,detail,suggestion,evidence}
  · audit.summary: {violations,weaknesses,modes[],numeric:{traced,untraced},verdict}

POST /api/paper/<code>/<topic>/refs
  body:{op:"add"|"remove"|"update", key?, title?, source?, year?}
  → {ok,refs}

POST /api/paper/<code>/<topic>/compute
  body:{method, title?}
  → {ok,method,detail,coefs,n,r2,windowDesc,splitStats,paper}
  · 真实执行一次统计运算，结果追加进 paper.compute

POST /api/paper/<code>/<topic>/table
  body:{title?}
  → {ok,kind,title,columns,rows,caption,table}
  · 从真实回归结果生成表格，追加进 paper.tables

POST /api/paper/<code>/<topic>/chart
  body:{chartType, title?}
  → {ok,chartType,categories,series|segments,figure}
  · 图表类型：line / bar / scatter / area / pie / hist
  · line/area 返回 系数 + 95%CI 上下界三条 series

POST /api/paper/<code>/<topic>/insert
  body:{partKey, element:{id,kind,chartType?}}
  → {ok,part,paper}
  · 在该 part 正文末尾插入标记 <<FIG:<id>:<kind>>，
    前端渲染时把标记替换成真实表格/图表
```

## 4. 元数据
```
GET /api/paper_parts
→ {parts:[{key,label}],
   computeMethods:[{key,label}],
   chartTypes:[{key,label}]}

part key 顺序：abstract intro lit data method results robust conclusion
computeMethods：ols fe_entity fe_time descriptive correlation winsorize split_q
chartTypes：line bar scatter area pie hist
```

## 5. 实时回归预览（已有，别删）
```
GET /api/preview?code=&topic=&horizon=&xs=a,b&wlen=&split_q=&esg=0|1
→ {ok,error,horizon,factors[],windowDesc,n,nClusters,nMonths,r2,spanMonth[],
   coefs:[{factor,beta,se,t,p,sig}],splitDesc,
   splitStats:[{name,n,r2,ok}],esgUsed,dropped[]}
```
耗时 600–800ms。参数变化后带 250ms 防抖重算。

## 6. 其他已有端点（保留）
- GET /api/spec?code=&topic= → {base,effective,steering,steeringAll}
- POST /api/steer  body:{code,topic,patch}
- GET /api/focus
- GET /api/build

## 前端要实现的交互（主人原话）

1. **左栏**：文章列表，可切换。中栏随选中文章切换正文。
2. **中栏**：论文正文，按 part 顺序渲染，每 part 可编辑，显示状态（空/已生成/已编辑）。
3. **光球（核心）**：
   - 向下拖动光球 = 继续生成下一 part。
   - 「思考」逻辑：自动判断生成到哪个 part 更合适（按 progress 找下一个空 part），
     同时允许用户手动决定 → 拖动时要有落点提示（hover 高亮目标 part），
     可以拖到任意 part 上。
   - 右键光球 = 调整后面写作方向 → 菜单选项来自 directionCandidates（每篇不同）。
   - 拖动时要有进度可视化（生成中）。
4. **右栏**：
   - 上部：abstract 作为整篇方向。按主题+标题自动生成，可手动改并保存。
   - 下部：参考文献列表（可增删）+ 数据结果运算列表（可增删）。
   - 运算列表每项可选统计计算方法（computeMethods）。
   - **从中栏拖到正文区**：把表格/图表拖入正文。图表类型可选（chartTypes）。
   - 拖拽要附带「查找进度」= 插入位置查找/定位的进度反馈（拖动时高亮插入点）。
   - 这些列表随中栏文章生成自动增加（generate 后刷新 paper 即可）。

## 视觉语言（参考 workspace/tools/spaceship/）
- 深黑背景，橙色 #ff5a1f 只用于「刚变化/正在计算」的数值
- 等宽字体，细线条，克制
- 参考实现：src/text/drag.ts（makeDraggable + pointer capture）

## 技术约束
- 保留原有任务列表、回归预览、缺陷面板、focus monitor
- 变量名不要与已有代码冲突（之前踩过 `const T` 重复声明导致整页 JS 挂起）
- 所有 <script> 块必须通过 `node --check`
