# 青桥社区剧场排练叫号服务

舞监定义并冻结提示键表，助理试叫后录入脚踏键和段末。后台人员按确认的提示执行，侧台查换表边界，舞监在关场时领取实际执行场册。

## 运行

需要 Python 3.11 标准库。从项目根目录运行，服务仅监听环回地址。数据库路径由使用者指定，父目录须已存在。初始化在空库建立结构，重复运行保留已提交的表版、轮次、原事件、回执和场册。演示自行建立并清理独立临时目录。

```sh
python3 -B check_project.py
python3 -B demo.py
python3 -B -m runs.http --db rehearsal.sqlite3 --init-only
python3 -B -m runs.http --db rehearsal.sqlite3 --port 8765
```

## HTTP 接口

POST 接收 UTF-8 JSON 对象，GET 使用查询参数。成功返回 HTTP 200 和 JSON 对象。所有字段名与下表一致。标识、键值和提示是非空字符串，精确比较。表号和册号是正整数，调用者按响应中的实际值引用。轮次由调用者命名。事件号、换表申请号和封场申请号各自在所属轮次内识别。字符串查询参数须按 URL 规则编码。

| 方法与路径 | 输入 | 成功结果 |
| --- | --- | --- |
| `POST /preview` | `definitions`、`events` | `entries`，按试叫判定顺序排列 |
| `POST /freeze` | `definitions` | `edition_id`，新建固定版 |
| `POST /open` | `run_id`、`edition_id` | `run_id`、`current_edition_id` |
| `POST /keys` | `run_id`、`events` | `run_id`、`receipts`，按提交项排列 |
| `POST /change` | `run_id`、`request_id`、`target_edition_id` | 换表请求状态 |
| `GET /status` | `run_id`、`request_id` | 同一换表请求状态 |
| `POST /seal` | `run_id`、`request_id` | `run_id`、`request_id`、`book_id` |
| `GET /book` | `book_id` | `book_id`、`run_id`、`request_id`、`entries` |

`definitions` 是逐项定义的数组，例如：

```json
[{"keys":["A"],"prompt":"预备"},{"keys":["A","B","C"],"prompt":"推景"}]
```

同一完整键串只能定义一次，可以有前缀重叠。空定义数组可用来逐键查验未识别。试叫的 `events` 是格式为 `{"event_id":"p1","key":"A"}` 的数组，原号在该次试叫内唯一。有限序列结束时结清所有试键，空数组返回空 `entries`。试叫条目为 `{"kind":"call","prompt":"预备","event_ids":["p1"]}` 或 `{"kind":"unrecognized","event_id":"p1","key":"A"}`。试叫不创建固定版，也不修改现场状态。冻结再次核验送入的定义，生成独立快照。

现场 `events` 是有序数组。键写成 `{"event_id":"kA","kind":"key","key":"A"}`，段末写成 `{"event_id":"end1","kind":"end"}`。受理回执包含 `event_id`、`position`、`calls` 和 `unrecognized`。每笔实叫含 `call_no`、`prompt`、`edition_id` 和有序 `event_ids`。未识别记录含 `event_id`、`key`、`edition_id`。一次投键可推进零笔或多笔。回执记录当时由该事件推进的结果，实叫的键出处列出正式消费的事件，因此两者可以包含不同的原号。空批返回空回执。分批与合批对同一有序输入轨迹保留相同的正式出处。键和段末的同号同参重投原样复领，新旧事件混投仍按首次受理顺序入账。批内冲突或非法输入回滚整批。

每次在最早未处理键处辨认。有可延长的候选就等键，段末排除继续延长的可能。确定时消费能够成立的最长键串。若没有完整匹配，只消费首键并记未识别。段末不进入键串、实叫出处或换表键边界。

换表状态包含 `run_id`、`request_id`、`source_edition_id`、`target_edition_id`、`state`、`boundary_event_id`。`pending` 的边界为 `null`。`applied` 的边界是生效前已确认的最后原键号，轮首尚无消费时为 `null`。空闲时立即换表。有待判前缀时，正式表保持旧版，直到旧指令消费了实际键，再以该指令的末键结清换表。未识别的单键也可结清。已试读的余键保留原序，由新表续办。同轮只允许一笔待定申请。换表按原号同参查询或重投可取回当前裁决，办结边界固定，同号换目标冲突。

封场要求输入已处理完毕且无待定换表。场册按确认的叫号序号保存实叫记录和原键出处。相同封场申请可复领原册号，后续可以按册号原样读取。已封轮次允许原事件复领并拒绝新事件。

| HTTP 状态 | `error` | 语义 |
| --- | --- | --- |
| 400 | `invalid_request`、`invalid_table` | 请求形状或键表非法 |
| 404 | `unknown_edition`、`unknown_run`、`unknown_change`、`unknown_book`、`unknown_route` | 未找到指定资源或入口 |
| 409 | `run_exists`、`run_sealed`、`event_conflict`、`change_conflict`、`change_pending`、`not_ready` | 状态或原号冲突，或尚未核齐 |

错误体同时包含 `message`。服务在同一 SQLite 事务内保存写请求涉及的业务事实，重开从最终提交的位置继续处理。

## 样例与回归

演示先用 A、B、C 试叫，再以旧表开练。收到 A、B 后请求切到含 BZ 和 Z 的新表，再送 Z。后台实际收到旧表的「预备」和新表的「收幕」，换表边界为 A。助理送段末后封场，舞监核对册内两个条目。回归另覆盖改送 C、段末结清、未识别边界、异参冲突、重复初始化与磁盘重开。
