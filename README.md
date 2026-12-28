# Yori-Ai（寄り合い）

> 「寄り合い」意为聚会。四位助手围坐在一起，对照同一本工作笔记。

Yori-Ai 让多个编码助手通过 Markdown 共享工作记录，不必互相复制整个会话。当前事实和待办由人维护，流水只追加，模型只写摘要；换客户端、恢复会话或压缩上下文时，按预算注入最近的资料。不同助手可以保留各自的名字和人设。

不需要常驻数据库，也不要求使用某一种聊天工具。代码和私有资料分开放。默认中文，运行时只指定一份 TOML。

## 快速开始：先离线看结果

需要 Linux、Python 3.11+、PyYAML 6 和系统时区数据。仓库名改为 `yori-ai`，Python 包和命令仍叫 `kotatsu`。已有安装无需迁移配置、钩子或定时任务。以下示例使用一个新的私有目录：

```sh
umask 077
git clone https://github.com/core607/yori-ai.git
cd yori-ai
python3 -m venv .venv
.venv/bin/python -m pip install .
mkdir -p "$HOME/.kotatsu-demo"
cfg="$HOME/.kotatsu-demo/config.toml"
cp -n examples/multi-agent-cc-connect.toml "$cfg"
.venv/bin/kotatsu -c "$cfg" init
.venv/bin/kotatsu -c "$cfg" index
.venv/bin/kotatsu -c "$cfg" build
.venv/bin/kotatsu -c "$cfg" render
.venv/bin/kotatsu -c "$cfg" snapshot
```

系统 Python 已有 PyYAML 时，也可直接将上面的 `.venv/bin/kotatsu` 换成 `python3 memory.py`。生成的钩子用同一 Python 的隔离模式运行；不要仅把 PyYAML 装在用户 site 目录。以上步骤不调用模型、不安装钩子、不启用调度。最后应看到示例规则、概况、待办、目录和末尾校验码。真实快照含私有资料，不要输出到公共日志。

打开仓库外的 [配置副本](examples/multi-agent-cc-connect.toml)，按需删减助手、填写工作目录、模型和路径。相对路径从配置文件所在目录解析，支持 `~`。示例中的模型、项目、助手、路径和域名都是占位符。不要直接以仓库里的示例作为运行配置。

| 命令（接在 `-c 配置路径` 后） | 效果 |
|---|---|
| `init` | 只创建缺少的规则、人设、通用提示词、概况和待办，不覆盖已有文件 |
| `index` | 校验知识文件，重建目录；自定义前言用 `templates.index` |
| `build` | 生成完整 `recent.md` 和各自的 `prompt.md`，不动客户端 |
| `render` | 生成钩子、插件与调度安装片段，不执行它们 |
| `snapshot` | 现场读取资料并输出快照，不依赖上一次 build |
| `tick` / `force` | 检查全部待处理日期、补跑、重建目录和提示词；force 仅跳过空闲等待 |
| `day 2030-01-07 [--final]` | 手动处理指定日，默认增量，加选项做日终；不受空闲和调度时刻限制 |
| `week 2030-01-07` | 手动封存已结束的 ISO 周，传周一日期；资料未就绪时不写入 |
| `primer alpha` | 给切换入口输出接续提示，仅含路径和读法，不发送消息 |

## 目录和数据约定

```text
kotatsu/
  config.py  storage.py             配置、模板默认值、锁、原子写
  chat.py  knowledge.py             记录格式、知识目录
  digest.py  snapshot.py            增量、封存、预算、提示词
  adapters/                         入口、模型、聊天来源、调度
  templates/                        OpenCode 插件、systemd 与 cron 模板
  cli.py  runner.py                 CLI 与独立钩子入口
examples/                           多助手、双渠道示例
tests/                              全部使用假数据
```

按示例配置，运行数据在配置文件旁：

```text
data/knowledge/{now,todo,index}.md
data/chat/2030-01-07/{alpha-1,alpha-2,beta-1,summary}.md
data/chat/weekly/2030-W02.md
private/{rules,common}.md
private/personas/{a,b,c,d}.md
private/state/                      锁、日总结与目录备份、agy 去重状态
private/generated/                  快照、提示词、安装片段及 schedule/
```

**知识。** `now.md` 放当前概况；`todo.md` 写已确认的承诺、负责人、依赖和下一步，完成即移除。其他主题可建子目录。除根目录 `index.md` 外，每个 Markdown 都要有非空正文和 YAML 文件头：

```markdown
---
description: 示例发布流程
read_when: 准备发布示例包时
updated: 2030-01-07
---
2030-01-07：先检查测试报告。
```

修改时更新日期，再运行 `index`。目录完全由生成器管理，不在里面手写条目。坏文件会阻止更新，保留旧版。模型不会自动修改知识库。

**聊天。** 每个本地自然日、每个渠道单独编号；渠道 ID 用字母、数字或下划线。记录格式如下，正文可多行，以空行分隔：

```text
[11:30:00] alpha Assistant A：
示例任务已完成。

```

跨日首段指向上次对话；显式新段不接续。换聊天来源时调用 `chat.append(cfg, channel, speaker, body, fresh=False)`，或按相同格式写入并持有日志根目录 `.lock` 的排他锁。原文不就地遮盖。新段是接续边界，不是隐私隔离：摘要仍跨渠道、跨段共享。需要隔离时使用不同配置和不相交的数据目录。

**总结。** 默认每十分钟检查，所有渠道空闲三十分钟后总结新增内容；本地 04:00 起整理昨天，周一同一时刻起封存上周，有缺跑会补做。日文件的 HTML 注释保存各分段已读字节数、SHA-256 和日终状态，可读旧的 `cc-digest` 注释。前缀变更或分段减少时从剩余原文重建；日终合并已有增量和未处理尾部。日、周各自加锁，调用模型期间不占用聊天锁；写入前校验格式和出处，日终和周封存还会复核输入。失败不前移进度，下一轮重试。周总结只使用有记录且全部已整理、进度吻合的日子，生成后不再改写。

**预算。** 红线和历史警告优先，接着是概况、待办、目录，再取含今天的七天和之前八个完整 ISO 周，缺失文件跳过。按字符计，短条目优先保全，长条目按日、周权重 5:3 分配，保留首尾并标注截取。标题和末尾校验码计入总预算。校验码是结束标记前正文 UTF-8 的 SHA-256 前十位，用于比对是否截断，不是签名。预算不足以容纳规则和警告时拒绝生成，不静默裁掉规则。

## 接入客户端

`build` 将规则、人设、通用说明依次拼接。下表中的路径是**安装示例**，不是程序直接写入的目标。以下 `out` 指配置的 `paths.output`。先备份原文件，审核后合并对应片段，保留无关设置，不要覆盖整个 JSON。提示词可合并到既有文件；若目标专由本工具管理，可链接到相应的 `out/<助手键>/prompt.md`，以便随 build 刷新。全局提示词对其他项目也可见，敏感内容宜放在隔离的客户端配置或项目内。

| 客户端 | 静态提示示例 | 动态接入 |
|---|---|---|
| Claude Code | `~/.claude/CLAUDE.md` | 将 `out/a/hooks.json` 的 SessionStart 项合入 `~/.claude/settings.json` 的 `hooks.SessionStart` |
| Codex | `~/.codex/AGENTS.md` | 将 `out/b/hooks.json` 的 SessionStart 项合入 `~/.codex/hooks.json`，核对工作目录并完成信任审查 |
| Antigravity（agy） | `~/.gemini/GEMINI.md` | 将 `out/c/hooks.json` 的顶层命名组加入 `~/.gemini/config/hooks.json` |
| OpenCode | `~/.config/opencode/AGENTS.md` | 仅在目标项目的 `.opencode/plugins/` 下放置 `out/d/kotatsu.js` |

- **Claude Code**：单钩子长输出会截断。按快照上限动态生成多个命令，默认五段、每段正文最多 7900 字符，另加短序号；保留顺序和所有命令。覆盖 startup、resume、compact、clear。配置了 cwd 时仅精确匹配。
- **Codex**：额外覆盖 fork，设置 `additionalContextLimit`，只在配置的 cwd 注入。用 [Codex 的 /hooks](https://developers.openai.com/codex/hooks/) 检查来源、命令和定义，审阅后信任，确认状态为 trusted；也可通过匹配版本的 app-server 检查状态。信任绑定实际钩子定义哈希，路径或定义变化要重新审查，不复制别处的哈希，不自动授信。
- **agy**：静态文件太长会丢尾部。只保留基础提示、短版知识入口和 `recent.md` 回退路径。SessionStart / PreInvocation 返回分段 `injectSteps`；按会话和快照摘要去重，读取当前 transcript 的 CHECKPOINT，压缩、步数回退或内容改变后重新注入。cwd 不匹配返回空对象。
- **OpenCode**：针对 2.6.3 形式的 `setup(ctx)` + `ctx.session.hook("context", ...)`，将快照追加到最后一条 system 文本，不产生用户消息。旧式插件 API、没有 system 文本的请求不适用。

移动仓库、虚拟环境、配置文件或调整分段上限后，重新 `render` 并更新安装片段。钩子异常降级为空，不挡会话。验收时用假数据在新建、恢复、压缩后分别核对末尾校验码；勿用真实资料做公开演示。

## 接入 cc-connect

1. 按示例设置 `cc_connect.projects` 及 `routes`。例如 `project-a-secondary` 映射到 Assistant A 和 beta；可用 `ids_env` 指定本机环境变量名做额外分流。未知助手不写入。
2. 运行 `render`，将 `out/cc-connect.toml` 中两个 `[[hooks]]` 合并进自己的配置，订阅 `message.received` 和 `message.sent`。命令读取 `CC_HOOK_EVENT/CONTENT/PROJECT/USER_ID/SESSION_KEY`（均带 `CC_HOOK_` 前缀），不把正文放进命令行。
3. 收到 `/new` 时在对应渠道开新段。开启 `force` 后，新段和配置的切换命令可异步请求增量。若客户端在事件前拦截 `/use`，从外部切换成功回调异步运行 `kotatsu -c 配置路径 force`，按需取 `primer 渠道ID` 的结果给新会话。适配器不管理账号、切换服务或发送消息。不用此来源时删除整个 `cc_connect` 表及子表。

## 换模型、语言和遮盖规则

只改 `[backend]` 的 `kind`、`model` 和对应选项。单个任务只调用选定的后端，不跨供应商回退。

| kind | 所需配置和行为 |
|---|---|
| `codex` | `codex_bin`、可选 `effort`。从 stdin 交给 `codex exec`，临时工作目录、只读沙箱、临时会话，从输出文件取结果。需预先配置 CLI，临时目录不要设成注入 cwd。只读不等于无工具或无网络。 |
| `opencode` | `provider`、`service_file` 指向原生服务状态文件。仅连接显式端口的回环 HTTP，调用 `/api/experimental/generate/text`，不建聊天会话。可用 `warmup` 先运行 `opencode_bin api model.list`；启动阶段 404 会重读状态重试一次。 |
| `openai` | `base_url` 包含版本前缀（如 `/v1`），程序追加 `/chat/completions`，读取非流式首条消息。远端要求 HTTPS，回环 IP 可用 HTTP，不跟随跳转。只配置 `key_env` 的变量名，值由运行环境注入。 |

模板见 `[templates]` 和 `kotatsu/config.py` 的 `TEXT`。改 `language` 控制模型语言，改 `headings` 控制三段标题；其他文案可逐项覆盖。模板按命名占位符展开，字面花括号写双份。输出要求三个非空二级标题段、日摘要含分段名和时间、周摘要含日期路径，否则保留旧版。日志只报阶段、日期或错误类型，不打印请求体、响应体或凭据。

`redaction.patterns` 是按顺序应用的 Python 正则列表，显式设置即替换默认列表。发送总结资料前、模型输出后、拼快照与静态提示时遮盖。正则会漏报或误伤，不等同于匿名化；原文、知识库、备份、生成文件都应保持私有。模型可能在远端，即使使用本机 CLI。只向允许接收这些资料的服务开放，密钥不要写在配置、命令或仓库中。

## 调度和验证

- systemd 用户实例：检查 `out/schedule/kotatsu.{service,timer}` 中的绝对路径、时区和命令，放入用户单元目录（通常 `~/.config/systemd/user/`），在目标环境执行 `systemctl --user daemon-reload`、`systemctl --user enable --now kotatsu.timer`。检查服务的凭据环境、CLI 路径和注销后的用户实例策略。定时器支持 Persistent。
- cron 二选一：将生成的 `out/schedule/cron` 行加入用户 crontab。示意：`*/10 * * * * /path/to/kotatsu -c /path/to/config.toml tick`。cron 按主机时间唤醒，日期判断使用配置时区。两种调度都不需要聊天平台定时功能。
- 测试：在源码根目录运行 `python3 -m unittest discover -v`（使用装有 PyYAML 的解释器）。临时假数据、假 CLI、回环 HTTP、模拟钩子；安装 Node.js 后还会实际加载 JS 插件并验证 context 回调。无需任何模型账号或客户端。

### 已知限制

- 依赖本机 POSIX 文件锁和同目录原子替换；不提供跨主机一致性。多进程须共用同一日志及状态目录。快照按字符而非模型分词计费单位裁剪；Claude 各段分别取快照，恰逢更新时可能不同步。
- 增量仅将新增部分送给模型，但校验要读旧字节。超长日、周输入不会自动分批；超时或格式不合格会留待重试。已封存周不会跟随后补历史变化。整体删除原文不自动清理已有摘要、备份或客户端上下文。
- 新旧客户端的事件结构、长度上限和实验接口可能变化。测试验证适配器契约，不代替目标版本端到端验收。生成文件不会自动合并到既有配置，手工合并的静态提示也不会自行更新。
