# hermes-agent fork — 基线与 patch set 记录

本 fork 在 [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) 之上维护一组
patch set，并在构建镜像时装好 AfterShip 插件（[AfterShip/hermes-plugins](https://github.com/AfterShip/hermes-plugins)
镜像）的依赖；插件代码由 Agent Platform 在部署时拷进 `$HERMES_HOME/plugins`。`gke_sandbox` 终端后端自 v0.0.6 起由插件层提供，不在本仓库。

本文件是重放 patch set 时的裁决依据，必须与代码同分支。只写现状和最近一次重放；更早的重放记录、
合并记录和验证日志在 master 的 [docs/fork/history.md](https://github.com/AfterShip/hermes-agent/blob/master/docs/fork/history.md)。

## 当前基线

| | |
|---|---|
| 社区 release | `v1.0.6` = `bfc3c81caa2837c53baa6930c3c9a458b1c0acc0`（hermes-agent 1.0.6，2026-12-16） |
| 发布分支 | `release/v1.0.6`（从 `v1.0.6` 建，重放分支 `rebase/v1.0.6`；这个基线上的 `v1.0.6-N` 都打在它上面） |
| 发布 tag | `v1.0.6-1` 起，见「发布 tag 规则」 |
| 插件层 | hermes-plugins `v0.5.3`（`frontline_review_card` 新设置 `answer_guide`，补齐 Chat Link、按话题路由、回复标签、已解决提示和 Langfuse 评分；`v0.5.2` 起没人点的卡跟到最新回答下面，建单 comment 只带卡片评的那段回答；`v0.5.1` 起两个卡片插件支持 Atlassian MCP v2，新设置 `mcp_version`；`v0.5.0` 起有这两个插件，profile 启用后才加载；`gke_sandbox` 把本轮 `HERMES_SESSION_*` 带进沙盒命令；`v0.4.0` 起有 `ally-plugin`，`v0.3.0` 起有 `skills_git_sync`）。0.22 起 Langfuse 不在核心，镜像里的 Langfuse 插件和 SDK 来自 hermes-plugins 的 `langfuse` 插件（hermes-plugins#24，`v0.2.12` 起） |
| 上一基线 | `v1.0.1` = `1432f26bd6df5474ce36fb3c77acf4555de283c7`（`release/v1.0.1-1`～`-4`）；再往前是 `v1.0.0`（只发过预发布 `v1.0.0-1-rc.1`）和 `v0.23.5`（`release/v0.23.5-1`～`-10`） |

```bash
git merge-base --is-ancestor bfc3c81caa2837c53baa6930c3c9a458b1c0acc0 HEAD && echo "基线正确"
git diff --stat bfc3c81caa2837c53baa6930c3c9a458b1c0acc0 HEAD     # 本分支的 patch set
```

## 分支与 tag

| remote | 指向 | 说明 |
|---|---|---|
| `upstream` | `NousResearch/hermes-agent` | 官方，发布基线从它的 tag 取 |
| `aftership` | `AfterShip/hermes-agent` | 我们的 fork，release 分支和 PR 都在这 |

| 分支 | 含义 |
|---|---|
| `main` | 官方 `main` 快照，只 fast-forward，永不直接改 |
| `master` | 维护文档的家，不跟踪 upstream |
| `release/vX.Y.Z` | 一个社区版本一个分支，`X.Y.Z` 与社区 tag 相同（1.0.6 起）。从社区 tag 建，先合入 patch set 重放，打 `vX.Y.Z-1`；之后的修复 PR 都合进同一个分支，再依次打 `vX.Y.Z-2`、`-3`……。`release/v1.0.1-1`～`-4`、`release/v0.23.5-1`～`-10` 是之前「一个 fork tag 一个分支」的叫法；`release/v0.0.N` 是更早的旧规则 |
| `rebase/plugins-<YYYY.MM.DD>` | 面向 release 分支的 PR 分支，把 patch set 重放到新基线上 |
| `sync/*-<date>` | 面向 release 分支的 PR 分支 |

patch set 合进 release 分支时通常是 squash，`git log` 里看不出 hunk 属于哪条意图，追溯以下面的意图为准。

### 发布 tag 规则

发布 tag 是 `v<社区版本>-<迭代号>`，例如 `v0.23.0-1`。`-N` 是这个基线上的第 N 次发布，从 1 开始，换基线后重新从 1 数。预发布再加后缀，例如 `v0.23.0-2-rc.1`。

- 只有 `vX.Y.Z-N` 会触发 `release.yml`（`on.push.tags` 只认 `v[0-9]+.[0-9]+.[0-9]+-[0-9]+*`）。社区 tag（`v0.23.0`、`v0.23.0+canary.<ts>`）没有 `-数字` 后缀，误推到本仓库也不会构建。
- `latest` 只打在严格匹配 `vX.Y.Z-N` 的 tag 上，预发布只发自己的 tag。semver 会把 `-1` 读成预发布，所以不生成 `0.23` 这类浮动 tag。
- 旧的 `v0.0.N` tag 和 `release/v0.0.N` 分支保持不变。
- `release.yml` 目前发不出镜像，见「已知缺口」第 6 条。

## 怎么重放

把上一个 release 分支相对它的社区 tag 的差异，三方合并到新的社区 tag 上（`git diff <旧社区 tag> <旧 release 分支> | git apply --3way`），冲突按意图裁决：

- 上游已等价覆盖 → 删，注明 `upstream now covers`
- 上游更优 → 采用，注明 `adopt upstream`
- 否则按意图重放。**绝不为省事丢 hunk**

上游搬过模块时，先把 diff 里的旧路径改写成新路径再 apply：`git apply` 是原子的，有一个文件在新 tag 上不存在就整体失败。搬迁表在 `hermes_agent/compat/moves.py`，旧位置只剩 shim，补丁打在 shim 上没有意义。fork 新增的 import 也一律写新路径。

rebase 后 hash 会变，按意图定位，不按 hash。重放时逐条过下面的检查，它们是上游新代码最容易绕开 fork 改动的地方：

- [ ] #5：搜一遍不带 `check_safe_root` 的 `get_write_denied_error` 调用
- [ ] #12：搜一遍不带 `env_overlay` 的 `bind_state(scope_for_profile(...))` 和 `build_profile_terminal_scope(...)` 调用
- [ ] #18：`sandbox_per_trigger` 还在 `hermes_cli/terminal_env.py::TERMINAL_CONFIG_ENV_MAP` 里（`tests/tools/test_terminal_config_env_sync.py` 守着）
- [ ] #20：`grep -rn -- '-32-core\|32-arm-core' .github/workflows`，新出现的大规格 runner 任务加同样的 `if`
- [ ] #28：上游有没有新增要在仓库设置里停用的 workflow
- [ ] `uv.lock` 有冲突时用 `uv lock` 重新生成，不手工解
- [ ] 每个 fork 改动的文件都能在下面的意图里找到（`git diff --name-only <新社区 tag> HEAD`）
- [ ] 更新「当前基线」，把「最近一次重放记录」整段挪到 master 的 `docs/fork/history.md`，再写这一次的

## 意图索引

上游状态于 2026-12-17 核对（v1.0.6）。#21 编号空缺，不复用。

| # | 意图 | 上游状态 | 删除条件 |
|---|---|---|---|
| [1](#1-tag-推送时构建多架构镜像发-ghcr) | tag 推送时构建多架构镜像发 GHCR | fork 独有 | — |
| [2](#2-dockerfile-copy---chmod-用八进制-0755) | Dockerfile `COPY --chmod` 用八进制 | fork 独有 | — |
| [3](#3-镜像内置-langfuse-sdk) | 镜像内置 Langfuse SDK | 已无改动，保留编号 | — |
| [4](#4-stdin-heredoc-定界符用双引号) | stdin heredoc 定界符用双引号 | 未修，可回馈 | 真实环境确认不再需要 |
| [5](#5-远程和容器后端跳过-hermes_write_safe_root) | 远程/容器后端跳过 `HERMES_WRITE_SAFE_ROOT` | 不会被吸收 | — |
| [6](#6-gcp-结构化-stderr-日志) | GCP 结构化 stderr 日志 | fork 独有 | — |
| [7](#7-worker-线程里的连接类异常要重抛) | worker 线程里的连接类异常要重抛 | 未修 | — |
| [8](#8-构建时叠加-aftership-插件层) | 构建时叠加 AfterShip 插件层 | fork 独有 | — |
| [9](#9-社区-attribution-门禁要求的作者邮箱映射) | 作者邮箱映射 | fork 独有 | — |
| [10](#10-slack从-attachments-里恢复-mention) | Slack：从 `attachments` 恢复 @mention | 未修 | — |
| [11](#11-后端分类白名单显式补-gke_sandbox) | 后端白名单显式补 `gke_sandbox` | provider ABI 已覆盖，防御性保留 | — |
| [12](#12-绑-terminal-scope-时保留-launch-process-的-env-only-terminal_) | 绑 terminal scope 时保留 launch 的 `TERMINAL_*`（cron 401） | 未修，可回馈 | 上游所有进程 home 的绑定都带 overlay |
| [13](#13-slack-任务卡片失败时tool_progress-没开就不退回文本) | 任务卡片失败时不退回文本 | PR #97028 open | #97028 或等价修复合并 |
| [14](#14-bot--workflow-触发的-turn-也能开任务卡片) | bot / workflow 触发也开任务卡片 | 无上游 PR，可回馈 | — |
| [15](#15-任务卡片步骤用可读标题) | 任务卡片步骤用可读标题 | 参照的 #123459 已关闭未合并 | 上游出现等价改动 |
| [16](#16-agentssessionssetstatus-发生命周期枚举) | `setStatus` 发生命周期枚举 | issue #110374；PR #118616 / #113698 / #132668 open | 任一合并 |
| [17](#17-slack-原生停止按钮走-stop) | Slack 原生停止按钮走 `/stop` | issue #90978 | 上游处理该事件 |
| [18](#18-terminalsandbox_per_trigger共享会话里按触发者分沙箱) | 共享会话里按触发者分沙箱 | 尚无定论（#21574 等） | 上游提供多人隔离 |
| [19](#19-排队插话的那一轮重新绑定会话身份) | 排队插话那一轮重新绑定身份 | PR #121986 open | #121986 合并 |
| [20](#20-只在上游跑大规格-runner-的-ci-任务) | 只在上游跑大规格 runner 的 CI | fork 独有 | — |
| [22](#22-skill-使用统计移出-skills-目录) | skill 使用统计移出 skills 目录 | fork 独有 | 上游提供可配置位置 |
| [23](#23-skill_view-按名字查找走进程内索引) | skill_view 按名字查找走索引 | 可回馈 | — |
| [24](#24-bundled-backend-插件的依赖进每个-pm-generation) | backend 插件依赖进 PM generation | fork 独有 | 上游把 backend 纳入成员发现 |
| [25](#25-执行期的-environmentconnectionerror-要逐出缓存的-env) | 执行期连接错误逐出缓存的 env | 未修，可回馈 | — |
| [26](#26-bot-loop-guard-放过没有-sender-id-的-bot-消息) | bot loop guard 放过无 sender id 的消息；hold 不拦 bot | 无上游 PR，可回馈 | — |
| [27](#27-被-drain-打断的会话重启后自动续跑) | 被 drain 打断的会话重启后续跑 | PR #154878 open | #154878 合并 |
| [28](#28-fork-自己的-cifork-ciyml) | fork 自己的 CI `fork-ci.yml` | fork 独有 | — |
| [29](#29-termux-运行库清单里的-brotli-换成能下载的版本) | Termux 清单的 brotli 换成能下载的版本 | 上游链接已 404 | 上游换掉这一项 |
| [30](#30-任务卡片按-todo-清单显示执行计划) | 任务卡片按 todo 清单显示执行计划 | 无上游 PR，可回馈 | 上游出现等价改动 |
| [31](#31-external_dirs-的软链每次调用重新解析) | external_dirs 的软链每次调用重新解析 | 无上游 PR，可回馈 | 上游出现等价改动 |
| [32](#32-turn-前各阶段打时间戳) | turn 前各阶段打时间戳 | 无上游 PR | 上游提供等价的 turn 前分段计时 |
| [33](#33-tool_search-常驻名单-eager) | tool_search 常驻名单 `eager` | 无上游 PR，可回馈 | 上游提供让 MCP 工具常驻的配置 |
| [34](#34-重启续跑的合成消息不加发送人标签) | 重启续跑的合成消息不加发送人标签 | 无上游 PR，可回馈 | 上游出现等价修复 |
| [35](#35-关机打-resume_pending-只写单行路由) | 关机打 resume_pending 只写单行路由 | clear 已被上游覆盖，mark 无上游 PR | 上游把 `mark_resume_pending` 改走单行保存 |
| [36](#36-cron-显式-slackchat-目标不接回-origin-线程) | cron 显式 `slack:<chat>` 不接回 origin 线程 | 无上游 PR，可回馈 | 上游出现等价改动 |
| [37](#37-slack-长回复-blocks-超限时回退纯文本或拆成多条) | Slack 长回复 blocks 超限时回退纯文本或拆成多条 | 无上游 PR，可回馈 | 上游出现等价修复 |
| [38](#38-pre_verify-可在只读轮次触发被拦回的回复不发出) | `pre_verify` 可在只读轮次触发；被拦回的回复不发出 | 无上游 PR，可回馈 | 上游出现等价改动 |
| [39](#39-按-profile-放行解析到内网的-https-域名) | 按 Profile 放行解析到内网的 HTTPS 域名 | fork 独有 | 上游提供按域名放行私有地址的配置 |

上游 PR / issue 都在 `NousResearch/hermes-agent`。

## 意图详情

### #1 tag 推送时构建多架构镜像发 GHCR

- **代码**：`.github/workflows/release.yml`、`apps/docs/content/en/developer-guide/release-ghcr.md`（PR #9，纯新增）
- **为什么**：社区的 `docker.yml` 只在上游仓库跑，fork 需要自己的发布路径。只认 `vX.Y.Z-N` tag，`latest` 只打在没有预发布后缀的 tag 上：原来任何 tag 都构建并覆盖 `latest`，2026-10-19 三个 `archive/*` 备份 tag 把 9 月的旧代码推成了 `latest`
- **重放要点**：改 workflow 会触发社区的 `Review label gate`。插件层从 GHCR 拉，见 #8。**目前发不出镜像**，见「已知缺口」第 6 条

### #2 Dockerfile `COPY --chmod` 用八进制 `0755`

- **代码**：`Dockerfile`
- **测试**：`tests/tools/test_dockerfile_immutable_install.py`
- **为什么**：部分 BuildKit 拒绝符号模式（PR #9）

### #3 镜像内置 Langfuse SDK

- **现状**：已无代码改动。0.22 起 Langfuse 移出核心，SDK 由 hermes-plugins 的 `langfuse` 插件装进镜像；`pyproject.toml`、`uv.lock` 与上游一致（PR #9）

### #4 stdin heredoc 定界符用双引号

- **代码**：`terminal_backends/environment.py::_embed_stdin_heredoc`（PR #10；1.0 前在 `tools/environments/base.py`）
- **为什么**：单引号被 `_wrap_command` 的 `eval '...'` 转义打烂，write_file 落 0 字节文件
- **上游**：仍是单引号，可回馈
- **重放要点**：把定界符换回单引号，`test_quoted_delimiter_keeps_the_body_literal` 照样通过，单测分辨不出当初的 0 字节问题。要在 gke_sandbox 真实环境确认不再需要后，才能标 `upstream now covers` 删除

### #5 远程和容器后端跳过 `HERMES_WRITE_SAFE_ROOT`

- **代码**：`agent/file_safety.py`（`check_safe_root` kwarg）、`tools/builtin/files/operations.py`（`ShellFileOperations._uses_host_fs()` 加在 `write_file`、`patch_replace`、`entry_write_denied` 和 V4A 的 Add/Update 前置检查；1.0 起 Delete、Move 和 V4A 的条目校验都走 `entry_write_denied`）、`tools/builtin/files/guards.py::_check_approval_required_write`（`_writes_host_filesystem(task_id)`）（PR #10）。1.0.6 起 `_uses_host_fs()` 用上游的 `Shell.host_fs`（`uses_host_filesystem is True`，只有本地后端声明），没有 env 时仍然 fail closed
- **测试**：`tests/tools/test_write_guard_sandbox_safe_root.py`
- **为什么**：镜像设了 `HERMES_WRITE_SAFE_ROOT=/opt/data`，漏一处调用，沙箱里写 `/opt/data` 以外就被拒
- **上游**：safe-root 没有后端感知，不会被吸收
- **重放要点**：0.23.4 新增的 write/patch 前置检查就是漏掉的一处。重放时搜一遍不带 `check_safe_root` 的 `get_write_denied_error` 调用。1.0 剩下不带的都在宿主侧（`agent/acp_client.py`、`hermes_cli/web_fs_rename.py`、`hermes_cli/web_routers/files.py`、`tools/tts_tool.py`），不用加

### #6 GCP 结构化 stderr 日志

- **代码**：`logging.format: gcp_json` / `logging.file_enabled`。`hermes_logging.py`、`gateway/run_bootstrap.py::_start_gateway_configure_logging`（`-q`/`-v` 保留已配置的 stderr handler）、`hermes_cli/config_defaults.py`、docs（PR #10）
- **测试**：`tests/test_hermes_logging.py`（`TestGCPStructuredStream`）、`tests/gateway/test_stderr_formatting.py`
- **重放要点**：`hermes_logging.py` 被上游重构过，按意图重放；`_read_logging_config()` 保留为 dict 读取器上的 tuple 包装。0.21.7 起上游删掉了 PLUGIN-COMPAT 段（含 `rotating_file_handlers`）和 `scripts/check_compat_pointers.py`，不要带回

### #7 worker 线程里的连接类异常要重抛

- **代码**：`terminal_backends/environment_output.py::_ThreadedProcessHandle.error`、`terminal_backends/environment.py::_wait_for_process`（PR #10）
- **测试**：`tests/terminal_backends/test_threaded_process_handle.py`
- **为什么**：不重抛的话，router 不可达看起来像 `returncode=1`
- **重放要点**：类已从 `base.py` 搬到 `base_output.py`；上游拆分后的 worker 把异常丢了，需要重新 park

### #8 构建时装 AfterShip 插件的依赖

- **代码**：`Dockerfile`（`ARG HERMES_PLUGINS_IMAGE`、`COPY --from`、撞名护栏、逐插件装依赖，装完删掉插件代码）。插件代码由 Agent Platform 部署时拷进 `$HERMES_HOME/plugins`，镜像里不留一份，否则 bundled 的 `hindsight` 会盖住部署的那份（见 agent-platform RFC `2026-12-07-hermes-plugins-copied-at-deploy`）。只改插件代码不用 bump `HERMES_PLUGINS_IMAGE`
- **为什么**：取代旧的 bundled `gke_sandbox` 插件（旧 PR #11 不再重放）。插件依赖写在插件自己的 `pyproject.toml`；`gke_sandbox` 的 provider / environment 代码和测试在 `AfterShip/hermes-plugins`
- **重放要点**：Dockerfile 默认从 Artifact Registry 取（App Center 构建用这个）；release workflow 从 Dockerfile 读出同一个 tag 改从 GHCR 拉（多架构；`GITHUB_TOKEN` 读不到这个包，用 `RESTRICTED_REPO_TOKEN` 经 skopeo 拉成本地 OCI layout，再用 build-contexts 喂给构建）。插件镜像必须覆盖构建的每个架构，见「已知缺口」第 5 条

### #9 社区 attribution 门禁要求的作者邮箱映射

- **代码**：`contributors/emails/*`（PR #9、#10）
- **重放要点**：新增作者时跑 `python scripts/add_contributor.py <email> <login>`

### #10 Slack：从 `attachments` 里恢复 @mention

- **代码**：`plugins/platforms/slack/adapter.py`（`_collect_slack_attachment_mentions`、`_slack_mention_detection_text`）
- **为什么**：Webhook app（Grafana、Alertmanager、CI bot）把内容放在 `attachments`，顶层 `text` 为空，mention 到不了 gates，`allow_bots: mentions` / strict-mention 下消息被静默丢弃
- **重放要点**：跳过 `is_msg_unfurl`（转发消息不该唤醒 bot）；`<@UID|display>` 归一成裸 `<@UID>`

### #11 后端分类白名单显式补 `gke_sandbox`

- **代码**：`approval/gate.py::_should_skip_container_guards`、`agent/environment_probe.py::_REMOTE_BACKENDS`、`tools/skills_tool_setup.py::_REMOTE_ENV_BACKENDS`、`agent/prompt_builder.py::_REMOTE_TERMINAL_BACKENDS`（含 fallback 描述）
- **测试**：`tests/tools/test_modal_sandbox_fixes.py`
- **为什么**：provider ABI（`is_remote` / `is_container` / `skip_container_guards`）功能上已能覆盖，显式列出是防御性的：注册表还没 populate 时（approval 早于 plugin discovery）仍要跳过审批、按远程/容器后端处理
- **重放要点**：**三处绝对不能加**
  - `tools/terminal_tool_config._CONTAINER_BACKENDS`：它会进 `_BUILTIN_BACKENDS`，`_plugin_registry_lookup` 对 builtin 直接返回 default，`_get_plugin_env_provider("gke_sandbox")` 变成 `None`，插件的 `create_environment` 整个失效（实测验证过）
  - `agent/terminal_env_registry.BUILTIN_BACKEND_NAMES`：保留名，插件注册会抛
  - `tools/credential_files._HOME_RELATIVE_BACKENDS`：插件已用 `cache_path_base=/data/.hermes` 声明，强加 `~/.hermes` 反而错

### #12 绑 terminal scope 时保留 launch process 的 env-only `TERMINAL_*`

- **代码**：`cron/scheduler.py`、`terminal_backends/terminal_scope.py::install_and_reset_profile_terminal_scope`、`tui_gateway/launch_profile_policy.py::launch_terminal_env`、`launch_terminal_env_for`、`gateway/run.py::_profile_runtime_scope`、`gateway/session_policy.py::build_policy`、`gateway/session_policy_refresh.py::_prepare`、`gateway/session_policy_credentials.py::recover_config_secrets`
- **测试**：`tests/tools/test_terminal_scope_multiplex.py`
- **为什么**：绑定 scope 后 `terminal_env()` 只读 policy，不回退 `os.environ`。`TERMINAL_GKE_SANDBOX_ROUTER_AUTH_TOKEN` 只来自 K8s Secret，既不在 `.env` 也不在 `config.yaml`，所以进程 home 的 scope 必须带 launch overlay，否则 sandbox 命令全部 401；routed profile 绝不继承。0.23.4 起 cron 会话轮次（`gateway/session_cron.py`）在单 profile gateway 上也经 `_profile_runtime_scope` → `bind_state` 绑定，不经过 `_run_one_job_body`，`v0.23.4-2` 上 cron 和自动续跑的 sandbox 命令全部 401（2026-12-01 Zest），`v0.23.4-3` 起该函数带 `launch_terminal_env_for(profile_home)`。dashboard 会话在 `build_policy` 冻结 terminal policy，每轮再由 `recover_config_secrets` 按指纹从 profile 重建，这两处和刷新用的 `_prepare` 也都没带，`v0.23.5-5` 上 dashboard 的 sandbox 命令全部 401（2026-12-04 hh-agent），补上后 token 只以指纹进会话存储。overlay 排在 `.env` 之上，所以 `launch_terminal_env` 剔除快照里 dotenv 发布的值（secret source 和 managed `.env` 的保留），否则改了或删了的 `.env` 行要到重启才生效
- **上游**：0.21.1 起 cron 就有这个洞（`1cd736ff63ae` / PR #99225）；0.21.3 加的 `env_overlay` 只接进 tui_gateway 和后来的 kanban，cron 一直没接。未修，可回馈
- **重放要点**：搜一遍不带 `env_overlay` 的 `bind_state(scope_for_profile(...))` 和 `build_profile_terminal_scope(...)` 调用（只读 `TERMINAL_CWD` 的 `tui_gateway/session_workdir.py`、`hermes_cli/web_routers/files.py` 不用带）。`bind_profile_scope` / `legacy_switch` 走 `_bind_whole_profile`，对进程 home 自己带 `launch_terminal_env()`，不用另加。1.0 起 `bind_state` 只要收到 `env_overlay` 就不用 loop 外预备的记录（`agent/prepared_scopes.py`，上游 #153063），所以 `_profile_runtime_scope` 先取 `prepared_for(profile_home)` 的 policy 再绑；记录都是经这个函数建的，本来就带 overlay

### #13 Slack 任务卡片失败时，`tool_progress` 没开就不退回文本

- **代码**：`gateway/run_turn_progress.py::_task_card_publish`
- **测试**：`tests/gateway/test_run_progress_topics.py`、`tests/gateway/test_decline_fallback_suppression.py`、`tests/gateway/test_task_card_destination_preflight.py`
- **为什么**：原来卡片一失败（并发 turn 下被限流），tier default 下也会退回 "Hermes is working" 文本；edit 失败时每个工具事件新发一条 `rich_blocks` 富文本，刷屏。现在只有显式开了 `tool_progress` 才退回文本，否则整个 turn 静音，和 uncardable destination 同一条规则
- **上游**：移植 [#97028](https://github.com/NousResearch/hermes-agent/pull/97028)（open，基于重构前的 `gateway/run.py`，原文打不上）。合并 #97028 或等价修复后标 `upstream now covers` 删除

### #14 bot / workflow 触发的 turn 也能开任务卡片

- **代码**：`plugins/platforms/slack/adapter.py::_start_native_task_card_stream`、`_task_card_fallback_recipient`
- **为什么**：频道里 `chat.startStream` 必须带 `recipient_user_id`；告警 bot、Slack workflow 发的消息没有人类 user id，卡片全部 `missing_recipient_user_id`。没有人类接收人时用本 app 在该 workspace 的 bot user（2026-10-13 实测 Slack 接受）
- **上游**：未修，可回馈

### #15 任务卡片步骤用可读标题

- **代码**：`gateway/run_turn_progress.py::_task_card_title`、`native_tool_start_callback`、`_TaskCardState.apply_event`
- **测试**：`tests/gateway/test_task_card_title.py`
- **为什么**：内置工具套 `agent/display.py` 的动词表；MCP 工具显示 `server · tool`，不带 JSON 参数；terminal / execute_code 只取脚本第一行
- **上游**：方向同 [#123459](https://github.com/NousResearch/hermes-agent/pull/123459)，已关闭未合并，上游暂无对应改动

### #16 `agents.sessions.setStatus` 发生命周期枚举

- **代码**：`plugins/platforms/slack/adapter.py::_session_status_call`、`_set_thread_status`、`send_typing`、`disconnect`
- **测试**：`tests/gateway/test_slack_agent_sessions_api.py`
- **为什么**：slack-sdk ≥ 3.44 走新接口，只收 `active` / `processing` / `suspended` / `closed`；原来发自由文本和空串，全部 `invalid_arguments` 且只打 DEBUG，`processing` 又不会随回复自动清除，"is working" 卡到一小时超时。改为文案→`processing`、清除→`active`；新接口下 2s 刷新只每 10 分钟重发；disconnect 时把仍在 `processing` 的会话设回 `active`；每种错误码首次失败打 WARNING
- **上游**：issue [#110374](https://github.com/NousResearch/hermes-agent/issues/110374)；open PR #118616 / #113698 / #132668（#123457 已关闭）。合并后按 `upstream now covers` 或 `adopt upstream` 裁决

### #17 Slack 原生停止按钮走 `/stop`

- **代码**：`plugins/platforms/slack/adapter.py::_handle_agent_session_stopped` 及事件注册
- **为什么**：Slack App 订阅 `agent_session_stopped` 事件才显示原生停止按钮；点击后 Slack 停在 "Stopping…" 直到 app 处理。转成点击人在该 thread 的合成 `/stop` 消息（同 reaction 合成事件，`_hermes_force_process` 只跳过 mention 门槛），中断、授权、清状态都复用 `/stop`
- **上游**：issue [#90978](https://github.com/NousResearch/hermes-agent/issues/90978)

### #18 `terminal.sandbox_per_trigger`：共享会话里按触发者分沙箱

- **代码**（默认关）：`tools/terminal_tool.py::_per_trigger_key`（`_resolve_container_task_id` 的 `session:<key>` 分支，套在 `_qualify_task_key` 里面）、`hermes_cli/config_defaults.py`、`hermes_cli/terminal_env.py::TERMINAL_CONFIG_ENV_MAP`（1.0.1 起上游 #151791 把 `config.py`、`cli_config_load.py`、`gateway/run.py` 三处映射收成这一处）
- **测试**：`tests/tools/test_sandbox_per_trigger.py`
- **为什么**：Agent Platform 的 OBO 方案按沙箱认触发者（一个沙箱 = 一个人），而 `thread_sessions_per_user: false` 时线程里所有人共用一个会话和沙箱。开关打开后容器键为 `session:<会话键>:<用户>`，对话照样共享。触发者只读本轮 ContextVar，不回退 `os.environ`；cron、无用户的轮次、会话键已以该用户结尾时保持原键；持久 Docker 的 profile 作用域不受影响
- **上游**：多人隔离尚无定论（#21574 等 `needs-decision`），暂只在 fork
- **重放要点**：`sandbox_per_trigger` 要在 `TERMINAL_CONFIG_ENV_MAP` 里（`tests/tools/test_terminal_config_env_sync.py` 守着）

### #19 排队插话的那一轮重新绑定会话身份

- **代码**：`gateway/run_turn.py::_run_agent_queued_followup`
- **测试**：`tests/gateway/test_queued_followup_session_env.py`、`tests/gateway/test_queued_final_ledger.py`
- **为什么**：`busy_input_mode: queue` 下排队的那一轮沿用前一个人的 `HERMES_SESSION_*`，沙箱和身份都用错（Agent Platform 本地端到端复现过）。和 #18 无关，总是生效
- **上游**：PR [#121986](https://github.com/NousResearch/hermes-agent/pull/121986)（修 #121977），open。`_session_env_scope` 上游 0.21.5 起就有（`5943347a2a`），不需要 backport；PR 原文打不上（`_run_agent` 调用多了 `reply_expected`），按意图在调用外包一层 `_session_env_scope`。**#121986 合并后整条删除**
- **重放要点**：0.23.5 起 `_session_env_scope` 在外层，上游的 `_follow_up_turn_scope` 在内层，actor 和 turn event 由上游最后绑定

### #20 只在上游跑大规格 runner 的 CI 任务

- **代码**：`scripts/ci/required_results.py`（`FORK_GATED_LANES`）、`scripts/ci/fork_tests.txt`、`tests.yml` 的 `fork-tests` 任务（checkout 带 `ref: ${{ inputs.commit }}`）；`.github/workflows/` 下 `tests.yml`（test、e2e、e2e-upgrade）、`tests-os.yml`（os-tests、e2e-windows）、`windows-install-update-e2e.yml`、`js-tests.yml`、`rust-tests.yml`、`e2e-desktop-core.yml`、`e2e-desktop-update.yml`、`nix.yml`、`pm-bundle.yml`、`windows-bundle-sdk.yml` 的 `if` 守卫
- **测试**：`tests/ci/test_required_results.py`
- **为什么**：这些任务要 `ubuntu-latest-32-core` / `windows-latest-32-core` / `windows-latest-32-arm-core`，只有 NousResearch 有，在 fork 里会一直排队。按上游 `docker.yml`、`sandbox-image.yml` 的写法加 `if: github.repository == 'NousResearch/hermes-agent'`，fork 里直接跳过。子流程全跳过时调用方结果是 `skipped`，而 `required_results.py` 要求改了 Python 时 `tests`、`tests-os` 必须执行，所以加 `FORK_GATED_LANES`：不在上游仓库（`GITHUB_REPOSITORY`）时这三条 lane 不算必跑（发布模式仍严格）。`tests-os.yml` 的 macOS 和 Windows 在同一个矩阵里，任务级条件看不到矩阵，所以 macOS 测试也一起跳过。上游全量 Python 测试在 fork CI 里不跑，改由 `fork-tests`（普通 `ubuntu-latest`）跑 `fork_tests.txt`，再靠「验证」一节的本地回归补
- **重放要点**：新出现的大规格 runner 任务加同样的条件：`grep -rn -- '-32-core\|32-arm-core' .github/workflows`。新增 fork 测试加进 `fork_tests.txt`

### #22 skill 使用统计移出 skills 目录

- **代码**：`tools/skill_usage.py`（`_usage_file`、`bump_view_and_use`）、`tools/skills_tool.py::_skill_view_with_bump`、`agent/curator_backup.py`（`_EXCLUDE_TOP_LEVEL`、`_link_escapes_tree`、`rollback` 的成员过滤）、`agent/learning_graph.py::_load_usage`、`tools/skill_lock.py`（`_code_refusal` 认新记录文件名）、`tools/skill_manager_tool.py`（注释里的锁文件名）
- **文档**：`apps/docs/content/en/user-guide/features/curator.md` 及 zh-Hans、`apps/docs/content/en/developer-guide/relay-shared-metrics.md`、`skills/AGENTS.md`、`skills/autonomous-ai-agents/hermes-agent/references/background-systems.md`
- **测试**：`tests/tools/test_skill_usage_location.py`、`tests/agent/test_curator_backup_links.py`、`tests/tools/test_skill_lock.py`（锁记录路径改成 `HERMES_HOME/.skill-usage.json`）、`tests/tools/test_skill_usage.py`、`tests/tools/test_skills_tool.py`
- **为什么**：Agent Platform 把 `skills/` 挂在与 sandbox 共享的 NFS 上（agent-platform#232），每次 skill_view 都要对 `skills/.usage.json` 加 flock 并读改写两次，同一进程所有会话排队，并发时 60–420s。改为 `HERMES_HOME/.skill-usage.json`（锁 `.skill-usage.json.lock`），两次 bump 合成一次写。旧的 `skills/.usage.json` 不再读取，代码不做迁移，升级时由运维脚本搬运（Agent Platform 过渡期已软链到新文件）。curator 快照排除 usage 的三个旧文件名和绝对/越界链接，回滚时同样过滤，否则 `extractall(filter="data")` 遇到这类链接整次回滚失败（`AbsoluteLinkError`）；回滚不再倒回使用统计
- **上游**：只在 fork。默认位置改变对所有用户生效，自建环境升级前要手动搬运旧文件。上游若提供可配置位置，按 `adopt upstream` 裁决

### #23 skill_view 按名字查找走进程内索引

- **代码**：`tools/skills_tool_index.py`、`tools/skills_tool.py::_collect_skill_candidates`、`clear_skills_cache`、`agent/prompt_builder.py::clear_skills_system_prompt_cache`
- **测试**：`tests/tools/test_skills_tool_index.py`
- **为什么**：原实现每次查找都对每个根目录读一遍全部 frontmatter，外加一次不剪枝的 `rglob`（会进 `.archive`、`.git`），NFS 上 232 个 skill 每次 3–5s。索引按根目录建（16 个根 LRU），只在签名（顶层条目名 + 各级分类目录 mtime，不含根目录 mtime）变化时重建；命中直接返回；命中文件 stat 变化时重新遍历该根；名字在所有根里都没有时才逐根重新遍历（等于旧实现每次调用的那次遍历，覆盖签名看不到的嵌套 skill 和原地改名）。只在某个根里没有不触发遍历，否则每次都要遍历其余所有根（Zest 8 个根全在 NFS，v0.23.0-2 上每次 2–5s）；同一时刻排队的调用共用一次遍历；TTL 30s 到期只检查签名；进程内写 skill 走 `clear_skills_system_prompt_cache` 立即失效
- **行为变化**：平铺 `<name>.md` 不再匹配 `EXCLUDED_SKILL_DIRS` 里的目录；其他进程新加的同名 skill 最多 30s 后才参与冲突判定；名字已在某个根命中时，另一个根里嵌套在 skill 目录内的同名新 skill 签名看不到，要等进程内写 skill 或重启
- **上游**：对上游同样有用，可单独提 PR

### #24 bundled backend 插件的依赖进每个 PM generation

- **代码**：`pm/plugin_declarations.py::bundled_backend_requirements`、`pm/packages.py::Venv.expected_stamp` / `Venv.apply`
- **测试**：`tests/pm/test_bundled_backend_requirements.py`
- **为什么**：`kind: backend` 插件自动加载、不进 `plugins.enabled`，成员发现永远不点名它，它的依赖只在封死的 `/opt/hermes/.venv`（Dockerfile 的插件段装进去）。generation 一旦被选中，`activate_dependencies` 会把封死 venv 的 site-packages 从 `sys.path` 摘掉，后端 import 直接 `ModuleNotFoundError`（生产复现：缺 `k8s-agent-sandbox`，所有 agent 的 `execute_code`/terminal 失败；`venv_is_current()` 只比 hermes 的 lock/extras，镜像升级后旧 generation 一直不重建）。修法：`Venv.apply` 在 `lock_and_sync` 之后把 backend 声明的依赖 `install_requirements` 进 generation，并把清单 hash 进 `expected_stamp`（插件镜像升级会触发重建）
- **上游**：仍不把 `kind: backend` 纳入成员发现。纳入后按 `upstream now covers` 删除
- **现状存疑**：只扫 `<project>/plugins` 的直接子目录。上游的 `kind: backend` 插件都嵌在分类目录下（`plugins/browser/*` 等），AfterShip 插件 #8 起不在镜像里，所以当前镜像上它收集不到任何依赖，v0.23.5-10 也一样。`gke_sandbox` 的 `k8s-agent-sandbox` 在 generation 里从哪来、PM generation 在我们的部署里会不会被选中，要在 testing 上确认后再决定删留
- **重放要点**：**不能**把它们做成 workspace member，`python_error` 说得清楚：uv 对成员的 requires-python 求交集，`gke_sandbox` 的 `>=3.11,<3.14` 会让整个 lock 在 3.14 上无解

### #25 执行期的 `EnvironmentConnectionError` 要逐出缓存的 env

- **代码**：`tools/terminal_tool.py::_run_foreground`（重试循环先放行该异常）、`_degraded_result`（fail 模式也逐出）、`tools/builtin/files/tool.py::_file_tool_error`（read/write/patch/search 的通用 except 出口）、`_get_file_ops` 快路径（按 env 身份而非 key 判断缓存有效）、`terminal_backends/lifecycle.py::_evict_environment_for_task` 的 `failed_env`、`EnvironmentConnectionError.env`（`tools/builtin/files/operations.py::Shell.run` 填入）
- **测试**：`tests/tools/test_terminal_degraded_mode.py::TestConnectionErrorDuringExecute`
- **为什么**：上游只在建 env 时走 `_degraded_result` 逐出；env 缓存后 `execute()` 再抛这个异常，会被 `_run_foreground` 的 `except Exception` 在同一个 env 上重试 3 次后变成普通错误，文件工具也只返回 `str(e)`，都不逐出。`gke_sandbox` 收到 router 502 后在 env 上置 `_unreachable`，整个进程的 `default` 任务一直失败（2026-10-30 生产 t800：gVisor OOM 重建 pod 一次，cron 失败 2 天多，只能重启 hermes）。逐出只摘掉仍指向失败 env 的 key，否则并发的旧请求会把别的调用刚重建的 env 连同上面在跑的命令一起清掉；file_ops 缓存同理按 env 身份失效。SSH、Docker 后端同样受益
- **上游**：未修，可回馈
- **已知缺口**：0.23.5 起 `search_files` 成功后多一次隐藏文件探测（`_note_search_complete`），它 `except (OSError, RuntimeError)` 吞掉连接错误，不经 `_file_tool_error`，这一次不逐出。下一次调用会正常逐出，所以没补

### #26 bot loop guard 放过没有 sender id 的 bot 消息

- **代码**：`gateway/bot_loop_guard.py::BotLoopGuard.chain_admit`（sender 为空返回 `anonymous`；不看 `held`）、`note_reply`（空 recipient 不改 chain，否则回复 Workflow 会清掉同频道 peer 的 `replied_to`）
- **测试**：`tests/gateway/test_bot_chain_slack_workflow.py`、`tests/gateway/test_bot_to_bot_chain.py`（上游两条 hold 测试改成断言不拦）
- **为什么**：上游 0.23.0 的 chain 规则（`4e93f80e47`、`0754ec0e28`）没考虑 Slack Workflow Builder 的 `user=None`：空 sender 恒等于新 chain 的空 `replied_to`，每条都按 `reply_to_reply` 丢掉；chain 按频道算，同频道下一条告警的同样文本还会是 `duplicate`、累计到 `max_hops`。2026-11-09 生产 Abas 升到 `v0.23.0-1` 后 97 条 Workflow 消息全丢，回滚 `v0.0.25` 恢复。空 sender 的消息不进 chain，只受 `admit` 频道预算约束；这类发送者不会回复我们，成不了环。带 user id 的 bot 的 chain 规则与上游一致。1.0 新增的 billing/auth hold（`00790cd104`、`352ca0ed62`）在 fork 里不拦任何 bot 消息：chain 按频道算，一轮计费或认证失败后，整个频道里 Workflow 和告警 bot 的 @Ally 都会被静默丢掉，直到有人在频道里说话；平台允许 Workflow 和 bot 艾特 Ally 处理问题。hold 防的是两个 bot 互相回 402，这种循环 `max_hops` 和 `admit` 预算已经能截住。代价是认证坏掉期间每条 bot 消息都跑一轮、报一次错。`hold`/`release` 的记账保留，只是 `chain_admit` 不再看
- **上游**：未修，可回馈。没采用 open 的 #151080（`chain_scope: thread`）：它只解决带 id 的 bot 跨线程互相牵连，线程级 chain 的空 `replied_to` 照样挡空 sender

### #27 被 drain 打断的会话重启后自动续跑

- **代码**：`gateway/session_authorities.py::holds_admission`
- **测试**：`tests/gateway/test_startup_resume_admissions.py`
- **为什么**：drain 超时打断的那一轮，admission 结算成 `terminal/interrupted`；启动时 admission 队列只恢复 `queued`/`unknown`，旧版自动恢复看到任何 admission 记录就跳过，两边都不接手，会话要等用户下一条消息才续上（2026-11-26 Zest `v0.23.0-4`）。现在 `holds_admission` 只认 `queued`/`started`/`unknown`
- **上游**：原样 cherry-pick PR [#154878](https://github.com/NousResearch/hermes-agent/pull/154878)（修 #159325，`-x` 记了上游 commit），open。**#154878 合并后整条删除**

### #28 fork 自己的 CI：`fork-ci.yml`

- **代码**：`.github/workflows/fork-ci.yml`（fork 独有的新文件，重放不会冲突）
- **为什么**：上游 0.23 起把 CI 换成 Blacksmith runner，组织没有：`ci.yaml` 的入口 job `detect` 排队 24 小时被取消，下游全部跳过，`v0.23.0-1` 到 `v0.23.4-1` 的 PR 没真正跑过 CI，#20 的 `fork-tests` 也没跑过。新 workflow 只在 `release/**` 的 PR 和 push 上跑：`fork_tests.txt`、`ruff check .`、相对 PR base（push 时是上一个 commit）的 code health
- **重放要点**：上游那些 PR workflow 仍会排队到被取消，在仓库设置里停用（`gh workflow disable`）；升级后检查上游有没有新增要停用的 workflow

### #29 Termux 运行库清单里的 brotli 换成能下载的版本

- **代码**：`pm/termux_runtime_libs.json`（aarch64 `brotli` 1.2.0 → 1.2.1，含 sha256）
- **为什么**：随 `v0.23.0-1` 的 squash 进来，当时没登记。上游清单里的 `brotli_1.2.0_aarch64.deb` 在 packages.termux.dev 上已 404（2026-12-02 查，1.2.1 返回 200）。只影响 Termux（Android）安装，和我们的镜像无关
- **上游**：换掉这一项后按 `upstream now covers` 删除

### #30 任务卡片按 todo 清单显示执行计划

- **代码**：计划逻辑都在 fork 独有的 `gateway/task_card_plan.py`（`PlanCardState` 继承上游的 `_TaskCardState`，外加 `todo_plan_event`、`card_hides_tool`、`_PLAN_MAX_ROWS`），重放时不会冲突。上游文件 `gateway/run_turn_progress.py` 里只有这些调用点：`_send_native_task_card_progress` 建 `PlanCardState`；`_task_card_publish` 按 `st.visible_tasks()` 判断发不发、标题用 `st.title()`、原生发送成功后调 `st.mark_published()`；`_task_card_send_or_edit_fallback` 文本发送或编辑成功后调 `st.mark_published()`；`native_tool_complete_callback` 用 `todo_plan_event` 排计划事件。`_TaskCardState` 本身保持上游原样（只有 #15 的标题改动）。另外：`plugins/platforms/slack/adapter.py::_task_update_chunk` 放行 `pending`；`tests/gateway/test_decline_fallback_suppression.py` 的卡片桩补 `mark_published`；全部 locale 的 `task_status_pending`、`task_status_cancelled`、`plan_card_title`、`plan_item_cancelled`
- **测试**：`tests/gateway/test_task_card_plan.py`
- **为什么**：卡片原来一行一个工具调用，看不出整体进度。这一轮写过 todo 后，卡片改为显示 todo 项，标题「执行计划 (完成/总数)」；没写 todo 的轮次不变
- **重放要点**：Slack 按 id 更新行、删不掉已显示的行，所以已上卡片的行要一直发到终态。「发到了」只看 `mark_published()` 记下的快照（原生发送成功、或文本兜底发送/编辑成功才记，文本是整条替换），不按事件推断，取消时攒批排空也成立：
  - 上游改 `_TaskCardState` 时，对一下 `PlanCardState` 覆盖的 `visible_tasks`（工具行窗口取自父类）、`fallback_text`（复制了父类的状态文案表，多了 `pending` 和已取消）、`apply_event`（工具事件交给父类）、`title`（父类没有，上游用的是固定标题）还对得上
  - 只有带 `todos` 参数的写入才切换计划。只读调用返回的是会话 store 里的列表，可能是上一轮的
  - `tool_search`、`tool_describe` 和 todo 工具本身任何时候都不上卡片（有没有计划都一样）：`todo_list` 默认延迟加载，不藏的话每张计划卡片都以搜索行开头。只有这几种调用的轮次不发卡片
  - 已显示的项被取消、或没做完就被替换掉，以「（已取消）」结束（状态 `complete`，不计入总数；先截断项名再加标记，长标题也保留标记；文本兜底里状态写「已取消」）；已完成的项被替换掉仍保持完成；没显示过就取消的项不出现
  - 每次发布最多带 `_PLAN_MAX_ROWS`（12）行计划，标题仍按整张清单计数。空位先给进行中的项，再给待处理、已完成的项，行按清单顺序加。满了以后，进行中或待处理的项可以顶替一行「Slack 已显示为终态、这次没变」的行，被顶替的行在 Slack 上保持原样；没有可顶替的行时，进行中的项照样加上（暂时超出 12 行，这些行以终态发出后的下一次写入收回）；已完成的项不顶替别人，否则已完成项会来回互换、同一份清单反复重发。一行刚变成终态后的下一次写入，可能补上一个待处理项（只此一次，之后同一份清单不再重发）
  - 切换时还在跑、或状态变了还没发出的工具行继续带上，终态发出去之后不再带；清空的计划，行在清空后的那次发布里发最后一次，还在跑的带入工具行即使滚出最近 8 行也继续发。第一次写 todo 之前已完成的工具行留在卡片上
  - 计划模式下的事件、以及任何 todo 写入，卡片没变就不发布；没有计划时的工具事件保持上游原样
  - 文本兜底是整条替换，不像原生卡片会保留按 id 发过的行，所以它按原生卡片实际显示的内容渲染：离开发送范围的行（让位或清空的计划行、结束的带入工具行）记在 `retired`，按首次发出的顺序（`shown_order`）保留终态。这些历史行最多占 `_TEXT_HISTORY_CHARS`（20000）字符，从新往旧加，最早的折成一行「…」：Slack 编辑超过 39000 字符会截断且照样返回成功，不设预算的话排在最后的当前行会被截掉。上游的工具行窗口滚出的行仍按上游行为不显示
  - Slack 约 5 分钟封流后，适配器重开的新卡片只有当前这一帧的行，已顶替、已不再发送的行不在新卡片上
  - 一轮结束时没勾完的项停在原状态（`stopStream` 不补发）。要不要处理，等在 testing 上看过 Slack 收尾后怎么显示再定
- **上游**：无，可回馈

### #31 external_dirs 的软链每次调用重新解析

- **代码**：`agent/skill_utils.py::get_external_skills_dirs`（`_EXTERNAL_DIRS_CACHE` 只缓存展开后、未解析的路径）
- **测试**：`tests/agent/test_external_skills_dirs_cache.py::test_symlink_switch_followed_without_config_change`
- **为什么**：hermes-plugins 的 `skills_git_sync` 把 skills repo 发布成 `releases/<sha>`，用原子 rename 切换 `current` 软链，`external_dirs` 配的是 `current`。上游把 `.resolve()` 之后的结果按 config.yaml 的签名缓存，config 不变时长期运行的 gateway 一直停在启动后第一次解析到的 release，切换后的新 skill 找不到（2026-12-04 Ally 找不到 `qa-knowledge-index`）；旧 release 被 prune 之后，所有 external skill 都会消失。现在只缓存 config 解析结果，`resolve()`、去重和 `is_dir()` 每次调用都做，返回值仍是解析后的真实路径，下游的路径比较不受影响
- **上游**：无，可回馈

### #32 turn 前各阶段打时间戳

- **代码**：`agent/turn_phases.py`（新增），打点在 `gateway/run_turn.py::_handle_message_with_agent`、`gateway/run_inbound.py::_hm_admit_to_fifo`（admission 提交）、`gateway/run_turn_runner.py::_run_sync_scoped`、`agent/turn_context.py::build_turn_context` 和 `_memory_turn_start_and_prefetch`
- **测试**：`tests/agent/test_turn_phases.py`
- **为什么**：Langfuse 的 turn root 在第 1 次 LLM 调用时才打开，gateway 放行到第 1 次调用之间（Ally 的 Slack turn p50 6s、p90 15s）只有一个 `admission_to_turn_s` 总数。现在按阶段记 `(名字, 时间)`，名字是刚结束的阶段：`admission_committed`、`handler_start`、`preagent_setup`、`executor_start`、`runtime_resolved`、`agent_ready`、`history_loaded`、`conversation_start`、`mcp_refresh`、`system_prompt`、`session_row`、`pre_llm_hooks`、`compaction`、`skills_note`、`memory_prefetch`。列表挂在 ContextVar 上，executor 线程继承同一个列表。消费方是 hermes-plugins 的 `langfuse` 插件，开 root 时调 `take_turn_phase_marks()`，把每段耗时写进 trace metadata `pre_turn_<阶段>_s`（hermes-plugins 补丁 `0003`）
- **第二版（2026-12-10）**：
  - admission 提交时间：执行时读的是已提交的行，不是原来的 event，所以提交时间按 session key 暂存在进程内（最多 1024 条），`begin_turn_phases` 取走作为第一个标记。插件的 `pre_turn_queue_s` 因此变成「放行到提交」，新的 `pre_turn_handler_start_s` 是「提交到 handler」（FIFO 派发，session 忙时也包括等上一轮）。
  - 原来的 `prompt_and_compaction`（Ally p50 2.7s）拆成 `mcp_refresh`、`system_prompt`、`session_row`、`pre_llm_hooks`、`compaction`、`skills_note`。
  - handler 入口采一次 loop 默认 executor 的负载（`take_turn_gauges()`：`default_executor_threads` / `busy` / `queued` / `max`）。admission 写库、hygiene、adapter 查 session 都走 `asyncio.to_thread`，上限 `min(32, cpu+4)`，排队时这里能看到。读的是 `ThreadPoolExecutor` 私有字段，取不到就返回空
- **重放要点**：打点位置跟着这几个函数走；上游重构 turn 前流程时，按「阶段结束处打点」重新放
- **上游**：无

### #33 tool_search 常驻名单 eager

- **代码**：`tools/deferral.py`（1.0 前是 `tools/tool_search.py`；`ToolSearchConfig.eager_tools`，`is_deferrable_tool_name` / `classify_tools` 的 `eager_tools` 参数，`_deferrable_under_config`）；`hermes_cli/config_defaults.py` 的 `tools.tool_search.eager`（默认 `[]`）；`apps/docs/content/en/user-guide/features/tool-search.md`
- **测试**：`tests/tools/test_tool_search.py::test_eager_mcp_tool_stays_visible_and_off_the_bridge`、`test_eager_must_be_a_list`
- **为什么**：tool_search 开启后，MCP 工具一律延迟加载，`defer` 只管内置工具。模型每次要用一个延迟工具，都要先花一轮调 `tool_describe`。Ally 2026-12-09 08:00-14:00 UTC 有 198 个 Slack turn，其中 106 轮 LLM 只调了 `tool_describe`（占 Slack LLM 调用 4.6%），被 describe 最多的是 infra 和 grafana 的十几个工具。`eager` 里列的名字不延迟，也不能走 `tool_call` 桥（模型直接调用）。默认 `[]`，行为和上游一致
- **上游**：无，可回馈

### #34 重启续跑的合成消息不加发送人标签

- **代码**：`gateway/run_inbound.py::_prefix_inbound_sender_context`（内部事件且正文为空时原样返回）
- **测试**：`tests/gateway/test_resume_event_sender_label.py`
- **为什么**：启动时 `_schedule_resume_pending_sessions` 给被打断的会话合成 `MessageEvent(text="", internal=True)`，`_prepare_resume_pending_message` 靠正文为空选「继续被打断的任务，不要反问」那段提示。Slack 频道里的 thread 是多人共享会话，`label_shared_sender` 把空正文变成 `[名字 | Slack user <@U…>] `，于是走了「用户的新消息优先」那支，模型回「收到空消息，要继续吗？」，任务不续。2026-12-11 testing lance-test（`v1.0.0-1-rc.1`）复现，Pod 内热改后续跑完整跑完。人发的空正文消息（只有附件）和带正文的内部事件照旧加标签；DM 不加标签，本来就不受影响
- **上游**：v1.0.0、v1.0.1 都有这个问题，无 issue / PR，可回馈。和 #27 是同一条续跑路径：#27 让 drain 打断的会话能被续跑，本条让续跑那一轮拿到对的提示

### #35 关机打 resume_pending 只写单行路由

- **代码**：`gateway/session_lifecycle.py::mark_resume_pending` 改用 `_update_entry_metadata`（单行 UPSERT），不再走 `_update_entry` 的整份路由重写。`clear_resume_pending` 在 1.0.6 由上游改走 `_persist_entry_candidate`（单行，先落盘再发布），adopt upstream
- **测试**：`tests/gateway/test_resume_pending_row_save.py`
- **为什么**：关机时 `_mark_running_sessions_resume_pending` 在 drain 前、打断前各跑一遍，逐个会话串行。整份重写在 Ally（`gateway_routing` 约 6k 行、12 MB，state.db 7 GB）上每次 1.4～2.4 秒。2026-12-11 06:31 Ally 重启时 15 个会话第一遍就用了 21 秒，第二遍打到一半撞上 60 秒看门狗，一个会话都没被打断，全部变成 unknown。这三个字段只是元数据，不改 key → session_id，正是 `_save_entry` 快速路径的适用范围；上游 #161759 已按同样理由把工作目录保存改走这条路。代价是 `sessions.json` 镜像里这三个字段会落后，启动从 state.db 读路由，不受影响
- **上游**：clear 在 v1.0.6 已单行；mark 仍走 `_update_entry` 整份保存，无 issue / PR，可回馈

### #36 cron 显式 `slack:<chat>` 目标不接回 origin 线程

- **代码**：`cron/scheduler_delivery.py::_resolve_single_delivery_target`（「显式目标与 origin 同频道时接回 origin 线程」只对 `telegram` 生效，去掉 `slack`）
- **测试**：`tests/cron/test_cron_explicit_target_inherits_origin_thread.py`（`test_explicit_slack_chat_target_posts_at_root_not_origin_thread`、`test_explicit_slack_thread_target_keeps_its_thread`、`test_slack_origin_delivery_still_follows_creation_thread`）；`tests/cron/test_cron_relay_delivery_guards.py`、`tests/cron/test_scheduler.py` 各有一条上游断言改成不接回
- **为什么**：Telegram topic 是持久位置，Slack 线程只是某条消息下面的回复，不是长期位置。上游把 Slack 也算进去后，在线程里创建、`deliver` 写成 `slack:<同一频道>` 的任务，每次都发进创建时的线程；`_origin_thread_is_stale` 只兜住 Slack home 频道，业务频道兜不住。回读配置看不出（`deliver` 里没有线程），agent 自己也会确认「发主频道」。2026-12-08 Ally 实测（任务 `901e25a3d081`）：改成 `slack:<chat>` 后临时排程再跑，日报仍进旧线程（[issue #83](https://github.com/AfterShip/hermes-agent/issues/83)）。现在 `slack:<chat>` 发频道顶层（与 `send_message` 语义一致），要进线程写 `slack:<chat>:<thread_ts>`，`deliver=origin` 仍按 origin（含线程）投递。qa-hermes-agent 2026-09-17 修过同一问题（`349715fc54`）
- **上游**：v1.0.1 仍把 `slack` 算进接回规则，无 issue / PR，可回馈

### #37 Slack 长回复 blocks 超限时回退纯文本或拆成多条

- **代码**：`plugins/platforms/slack/adapter.py`：`_is_block_payload_rejection` 的可恢复错误码加 `msg_blocks_too_long`；新增模块级 `split_markdown_for_blocks`；`_post_chunks` 在开了 `markdown_blocks` 且正文超过 `_MARKDOWN_BLOCK_MAX`（11,500）时按段拆成多条消息，每条一个 `markdown` block，同一 `thread_ts`，反馈按钮只挂最后一条，`reply_broadcast` 只挂第一条
- **测试**：`tests/gateway/test_slack_block_kit_adapter.py::TestSendMessageBlocks::test_block_rejection_retries_send_without_blocks`、`test_unrelated_slack_error_is_not_retried_without_blocks`，以及 `TestMarkdownBlockSplitting`、`TestSplitMarkdownForBlocks`、`TestMarkdownBlockSplittingReviewFixes` 三个类
- **为什么**（issue #92）：2026-12-10 Ally 定时任务 `e05ace0c6f77`（Connectors 首次同步巡检）09:10:55 生成日报，投递时 `chat.postMessage` 返回 `msg_blocks_too_long`，任务记成 `last_status=delivery_failed`，频道里什么都没有。正文没超过 `MAX_MESSAGE_LENGTH`（39,000），只是 Block Kit 超了 Slack 上限；这个错误码不在可恢复集合里，`_call_with_block_fallback` 不去掉 blocks 重发，异常直接抛出。定时任务又不能调 `send_message` 自己拆，只能靠提示词压短。另一半是版式：Slack 对一条消息里所有 `markdown` block 的文本合计限 12k，`_markdown_block_payload` 超过 11,500 就放弃 markdown block，表格、标题退化成原始的 `|`、`#`；在一条消息里拆成多个 block 也不行，只能拆成多条。拆分只切在空行和标题前，不切开代码块和表格；单个代码块或表格本身超长时按行切，代码块每段重新补围栏，表格每段重复表头（不以 `|` 开头的表格也识别）。每段的 mrkdwn `text` 转义后可能超过 39k，这时再细拆，仍放不下就整段发纯文本，不截断
- **未覆盖**：`edit_message(finalize=True)` 不拆（`chat.update` 不能新增消息），超长时仍按原逻辑回退纯文本；定时任务投递走普通发送，不受影响
- **上游**：v1.0.1 两处都还在，无 issue / PR，可回馈

### #38 `pre_verify` 可在只读轮次触发；被拦回的回复不发出

- **代码**：`agent/verify_hooks.py::pre_verify_on_readonly_turns`（读 `agent.pre_verify_on_readonly_turns`，默认 false）；`agent/turn_stop_gates.py::_pre_verify_nudge`（开启后不再要求本轮改过文件，`changed_paths` 为空列表）、`_append_interim_answer` 加 `surface`，`pre_verify` 分支传 `surface=False`，并把被拦回的那行标 `display_kind="hidden"` 加 `_pre_verify_withheld`；`agent/turn_finalizer.py::_store_rewrite_on_tail`（预算耗尽复用这行作最终回复时去掉 hidden）；`hermes_cli/config_defaults.py`、`cli-config.yaml.example`、`apps/docs/content/en/user-guide/configuration.mdx`、`apps/docs/content/en/user-guide/features/hooks.md`
- **测试**：`tests/agent/test_pre_verify_readonly_turns.py`（开启后只读轮次触发、默认不触发、钩子拦回的回复不走中间消息、不进 `run.completed` 转录、预算耗尽时作为最终回复可见）；`tests/agent/test_verify_hooks.py::TestPreVerifyOnReadonlyTurns`
- **为什么**：Ally 投查经常「没读就收手」，回复里写「未核实 / 尚未取得」，背后没有试过的读法（12-15 用 QA-bot 原话重放，B1 23 个缺口里 15 个没试过）。skill 层的 `closure_check.py` 靠模型自己交材料，拦不住。平台已有 `pre_verify` 能在收尾前让 agent 继续，但只在本轮改过文件时触发，投查只读，永远不触发。另一半：上游文档写明被钩子拦回的回复「不展示给用户」，代码却经 `_append_interim_answer` 作为中间消息发出，Slack 默认开中间消息，频道会先看到一版已被判定没做完的结论。现在拦回的回复只留在模型历史里：不发中间消息，会话转录（API server 的 `run.completed`、会话历史）里也是 hidden；到上限或预算耗尽才作为最终回复发出并恢复可见。消费方是 hermes-plugins 的 `investigation-closure` 插件
- **未覆盖**：开了流式输出的平台，回复在钩子运行前已经上屏；要一起压住需插件注册 `hold_stream=True` 的 `transform_llm_output`。Slack 默认不开流式
- **上游**：v1.0.1 两处都在，无 issue / PR，可回馈

### #39 按 Profile 放行解析到内网的 HTTPS 域名

- **为什么**：Ally 需要访问内网站点。全局打开 `allow_private_urls` 会同时放行其他内网目标。
- **代码**：`hermes_cli/config_defaults.py` 的 `security.trusted_private_ip_hosts` 默认是空列表。`utils/url_safety.py::_resolved_ip_block_reason` 在预检和 HTTP 建连时对每个 DNS 结果做检查。新增例外只认精确 HTTPS 域名和 RFC 1918 / IPv6 ULA 地址，托管策略可禁用。
- **测试**：`tests/utils/test_url_safety.py`、`tests/utils/test_url_safety_managed.py`

## 最近一次重放记录：v1.0.6

`release/v1.0.1-4`（`6cd9707109`，含 #91 之后的 #94～#97）相对 `v1.0.1` 的差异三方合并到 `v1.0.6`。上游这一段 4001 个 commit、4910 个文件。这次换基线主要为了上游的路由保存修复：#162669（整份保存只写变化的行，在 v1.0.1-4 里已有）、#166426 / #167606 / `0345795fe1c`（所有路由修改移出 `SessionStore._lock`；后两个 v1.0.1-4 里没有，`reset_session`、`switch_session`、`adopt_compression_child` 原来在锁里做整份保存）。

上游 #167492 把文件工具搬进 `tools/builtin/files/`，先按下表改写 diff 里的路径再 `git apply --3way`。#167525 把 `tests/tools/test_file_write_safety.py` 收成真实 I/O 的套件，fork 加在文件末尾的 `TestUsesHostFsFallback` 不随 diff 走，挪进 `tests/tools/test_write_guard_sandbox_safe_root.py`。fork 改过的 147 个文件里 135 个自动合并，12 个冲突按意图裁决。

| 1.0.1 | 1.0.6 |
|---|---|
| `tools/file_operations.py` | `tools/builtin/files/operations.py` |
| `tools/file_tools.py` | `tools/builtin/files/tool.py` |
| `tools/file_tools_write_guards.py` | `tools/builtin/files/guards.py` |

| 意图 | 文件 | 上游变化 | 裁决 |
|---|---|---|---|
| #5 safe root | `tools/builtin/files/operations.py` | `ShellFileOperations` 拆出 `Shell`，新增 `Shell.host_fs`（`uses_host_filesystem is True`） | `_uses_host_fs()` 留在 `ShellFileOperations`，改用 `self.shell.host_fs`，没有 env 时仍 fail closed |
| #5 safe root | `tools/builtin/files/guards.py` | 拒绝检查挪到循环后、只在要审批或宿主后端时跑 | 采用上游结构，那次 `get_write_denied_error` 补 `check_safe_root=_writes_host_filesystem(task_id)` |
| #25 逐出 env | `tools/builtin/files/operations.py` | `_exec` 变成 `Shell.run`，import 换路径 | 在 `Shell.run` 里重放 `e.env = self.env` |
| #23 skill 索引 | `tools/skills_tool.py` | 新增 `_declared_skill_name`（按内容摘要缓存的 frontmatter 解析）和 `_PARSE_MEMO` | `clear_skills_cache` 两边都保留；`_read_name` 改用 `_declared_skill_name` |
| #23 skill 索引 | `agent/prompt_builder.py` | 清缓存时多清 `_MANIFEST_DIGESTS` | 两边都保留 |
| #19 插话重绑身份 | `gateway/run_turn.py` | `_hook_adapter` / `_turn_event` 改由 `_follow_up_turn_event` 给出，`_follow_up_turn_scope` 加 `private`，进入后 `seal_streamed_reply` | 采用上游，外面套 `_session_env_scope(followup_env_context)` |
| #32 turn 前分段计时 | `agent/turn_context.py`、`gateway/run_turn_runner.py`、`gateway/run_inbound.py` | 新增 `stage_turn_reply_surface`、`turn_trace_span` / `turn_trace_mark`；busy ack 改成和 admission 并发的 task | 两边都保留，`note_admission_committed` 放在两条 admission 路径汇合之后 |
| #35 resume_pending 单行 | `gateway/session_lifecycle.py` | `clear_resume_pending` 改走 `_persist_entry_candidate`（单行，先落盘再发布） | clear adopt upstream；mark 上游仍整份保存，保留 #35 |
| #38 pre_verify | `agent/turn_stop_gates.py` | 模块 docstring 加了 finite completions | 两边都保留 |
| #39 可信私有 HTTPS | `utils/url_safety.py` | 文件传输加 `public_only` 下限检查 | 两边都保留 |
| #20 大规格 runner | `.github/workflows/tests.yml` | e2e 拆成 5 片，加 `name` | 两边都保留 |

另外：

- 检查表：#5 上游新增 V4A Add/Update 前置检查（`apply_v4a`）不带 `check_safe_root`，已补；`tools/tts_tool.py` 是宿主侧，不用加。#12 没有新的漏网调用。#20 新出现的大规格 runner 在 `desktop-deps-warm.yml`，上游自己限定了 `github.repository == 'NousResearch/hermes-agent'`。#28 新增 3 个 workflow：`deploy-docs-vercel.yml`、`desktop-deps-warm.yml` 有仓库守卫；`docker-preview.yml` 由 `issue_comment` 触发、没有仓库守卫，要在仓库设置里停用。
- fork 测试里 import 旧路径的改成新路径（`test_write_guard_sandbox_safe_root.py`、`test_terminal_degraded_mode.py`）。
- 代码健康：`gateway/run_inbound.py` 到 2007 行，文件头加 `FILE_LINES` allow（#32、#34）。
- 上游 PR 状态复查：#97028、#118616、#113698、#132668、#121986、#154878 仍 open。
- 本地回归：fork 改过的 45 个测试文件 1321 例全过；`scripts/ci/fork_tests.txt` 逐文件跑（与 `run_tests.sh` 一样一个文件一个进程）全过。全部塞进一个 pytest 进程时 `tests/gateway/test_slack.py` 有 9 例因测试间状态污染失败，单独跑 217 例全过。`ruff check .` 通过；`scripts/check --only health --base v1.0.6` 0 blocking。
- 没做的：引用冲突模块的 372 个上游测试文件只跑到一半就停了（单进程跑超过 45 分钟，期间出现失败，没定位是上游本身还是重放引入）；上游全量测试、docker build、testing 集群验证。

## 上一次重放记录：v1.0.1

`release/v1.0.0-1`（`d0a4166402`）相对 `v1.0.0` 的差异三方合并到 `v1.0.1`。上游这一段 1545 个 commit、3044 个文件，是 v1.0.0 之后 311 个 PR 的合集。没有代码模块搬迁；文档站从 `website/` 换成 `apps/docs/`，先按下表改写 diff 里的路径（FORK.md 正文里的路径一起改了），再 `git apply --3way`：fork 改过的 128 个文件里 122 个自动合并，6 个冲突按意图裁决。

| 1.0.0 | 1.0.1 |
|---|---|
| `website/docs/` | `apps/docs/content/en/` |
| `website/docs/user-guide/configuration.md` | `apps/docs/content/en/user-guide/configuration.mdx` |
| `website/i18n/zh-Hans/docusaurus-plugin-content-docs/current/` | `apps/docs/content/zh-Hans/` |

| 意图 | 文件 | 上游变化 | 裁决 |
|---|---|---|---|
| #18 sandbox_per_trigger | `gateway/run.py`、`hermes_cli/config.py`、`hermes_cli/cli_config_load.py` | #151791 把 `terminal.*` → `TERMINAL_*` 的三处映射收进 `hermes_cli/terminal_env.py` | adopt upstream，`sandbox_per_trigger` 只加进 `TERMINAL_CONFIG_ENV_MAP` |
| #32 turn 前分段计时 | `gateway/run_turn_runner.py` | fallback 提示加了被替换 agent 的去重 | 两边都保留，`mark_turn_phase("agent_ready")` 放在上游那段之前 |
| #22 / #23 skill | `tools/skills_tool.py` | 新增 `load_env_file` import | 两边的 import 都保留 |
| #5 safe root | `tests/tools/test_file_write_safety.py` | 文件末尾新增测试 | 两边都保留 |

另外：

- 代码健康：上游的 `tools/terminal_tool.py` 已经 1988 行，加上 #18、#25 到 2019 行，超过 2000 行上限，按惯例在文件头加 `FILE_LINES` allow。`gateway/run.py` 的 allow 原来写的是 #18，现在 #18 不在这个文件了，改成 #12。
- 检查表：#5 没有新的漏网调用；#12 上游新增 3 处 `bind_state(scope_for_profile(...))`（`gateway/session_context_refs.py`、`terminal_backends/vercel_sandbox.py`、`tools/connectors/mcp_ops.py`），都是 `terminal=False`，不用 overlay；#20 新出现的大规格 runner 任务都在 `workflow_call` / `workflow_dispatch` 的 workflow 里，fork 不会自动跑，不加守卫；#28 新增的 5 个 workflow（`desktop-release-*`、`install-e2e-*-bundled`）都只有 `workflow_call`，不用在仓库设置里停用。
- 新增 #34、#35。
- 上游 PR 状态复查：#97028、#118616、#113698、#132668、#121986、#154878 仍 open，#27 继续保留。
- 本地回归：fork 清单 38 个文件、1011 例全过；冲突相关的上游测试（`test_terminal_env_bridge.py`、`test_terminal_config_env_sync.py`、`test_file_write_safety.py`、4 个 `test_skills_tool*.py`、`test_inbound_sender_prefix_brackets.py`）全过；`ruff check .` 通过；`scripts/check --only health --base v1.0.1` 0 blocking。
- docker build：本地 `--platform linux/amd64` 构建通过（插件镜像只有 amd64）；App Center 构建 `v1.0.1-1-rc.1` 通过。
- testing 验证（lance-test，`v1.0.1-1-rc.1` + Pod 内热改 #35，sharded 沙箱，hindsight）：按 Ally 负载灌 6004 条路由、关机时 15 个新会话 + 4 个 cron。`cron_drain_timeout=30` 时第 44.9 秒打断、55.5 秒退出；`=5` 时第 18.9 秒打断、51.5 秒退出（结算多用了 29 秒）。两轮新会话都全部记成 interrupted，重启后全部续跑（走 #34 的「继续被打断的任务」那支），没碰看门狗。不打 #35 时同样路由数下两遍打标记 8～12 秒。
- `v1.0.1-1-rc.2`（#35 打进镜像）在 lance-test 的回归：基本对话和 thread 追问、沙箱终端（`/work`、`HERMES_SESSION_ID`）、文件工具（`cd` 后相对路径、编辑）、`/stop` 打断沙箱命令都通过；自己上传的文本文件照旧内联，转发的文件只给缓存路径、正文里的 `@file:` 不展开（v1.0.1 的新行为）。重启验证：6068 条路由、15 个会话，两遍打标记合计约 0.2 秒，第 4.8 秒打断，8.6 秒退出，15 个全部记成 interrupted 并续跑。
- 没做的：上游全量测试、Tier 2 真实集群 E2E。

## 被上游吸收、已删除的旧 hunk（重放时不要带回来）

| 旧 fork 改动 | 上游等价物 |
|---|---|
| `_terminal_container_key` ContextVar + `set_terminal_container_key` + `_root_session_id`（session 级沙箱） | `HERMES_SESSION_KEY`：非 docker 后端按 `session:<key>` 分沙箱，subagent 继承 |
| `cli.py` / `gateway/run.py` / `hermes_cli/config.py` 三处嵌套配置桥接 | provider 自己读 env + config（社区扁平桥接不覆盖嵌套段） |
| `tools/lazy_deps.py` 的 `terminal.gke_sandbox` | pyproject extra 烤进镜像 + `plugin.yaml` `pip_dependencies` |
| `file_sync.iter_sync_files(include_skills=False)` | 插件内 `_sync_files_without_skills()` 用 `iter_skills_files()` 做差 |
| `web_server.py` 的 picker 选项与 `_probe_gke_sandbox_backend` | provider `display_name` / `description` / `probe()` |
| `tools/file_tools_paths.py` 的 `_CONTAINER_PATH_BACKENDS_FALLBACK`（#11 的第五处白名单） | 0.23.4 起上游删掉兜底，模块顶部直接 import `_is_container_backend` |
| `pyproject.toml` 的 brotli 安全升级（旧 PR #44） | 上游已是 `brotlicffi==1.2.1.0`（0.22.7） |

#11 的其余白名单**不在**此表：provider ABI 功能上已覆盖，但仍显式列出 `gke_sandbox` 作为防御。

## 验证

```bash
uv sync --group dev --python 3.14
scripts/run_tests.sh --files-from scripts/ci/fork_tests.txt   # fork 的验证清单；fork-ci 跑同一份
uv run ruff check .
uv run python scripts/check --only health --base <本次需求 tag>   # CI 的代码健康棘轮，提 PR 前本地先跑
```

插件层不在这里验证：`gke_sandbox` 的代码和测试在 `AfterShip/hermes-plugins`，本仓库只需保证 `docker build`
能把插件层叠进镜像、插件依赖装进 `.venv`、容器内 `plugins/gke_sandbox` 可加载。

**Tier 2 真实集群 E2E 尚未执行**（claim/warmpool 认领、`/execute` payload stdin、cancel、TTL 刷新、5xx 驱逐、
subagent 共享）。按 master 的 `docs/fork/maintenance.md` §4.3，e2e 通过前不得打发布 tag。

## 已知缺口与坑

1. **tag 命名撞车**：社区 tag 是 `vX.Y.Z` 和 `vX.Y.Z+canary.<ts>`（更早是 `v<YYYY.M.D>`），fetch upstream 后会进入本地仓库。我们的 tag 用 `vX.Y.Z-N`，不重名；仍然不要把社区 tag 推到本仓库。
2. **CI 两个环境性红叉**（与代码无关）：`OSV scan` 需要仓库开启 Code Security（SARIF 上传失败；npm 漏洞在上游 `website/package-lock.json`）；`Review label gate` 需要 `ci-reviewed` 标签，fork 里**这个标签还没建**。`check-attribution` 靠 #9 解决。
3. **`router_auth_token` 不归本仓库管**：`gke_sandbox` 的 token 由 hermes-plugins 的 provider 读取，只经 env / K8s Secret 注入。读取时要靠 #12 的 overlay。
4. **上游全量测试不在 fork CI 里跑**：上游的 Python 全量、Windows/macOS、Rust、JS & TS、nix 等任务要 `*-32-core` / `*-32-arm-core` 或 Blacksmith runner，组织没有。见 #20、#28，靠「验证」一节的本地回归补。
5. **插件镜像的多架构与凭据**：`Dockerfile` 的 `HERMES_PLUGINS_IMAGE` 默认指向 `us-docker.pkg.dev/aftership-admin/services/hermes-plugins:v0.5.3`，有两个前提：
   - **多架构**：AR 上的插件镜像**只有 amd64**（v0.2.4 于 2026-10-21 查看，`/plugins` 与 GHCR 那份逐文件一致；v0.3.0 于 2026-12-02 查看，仍只有 amd64），本镜像要出 amd64+arm64，`COPY --from` 跨架构会失败。Release workflow 已改从 GHCR 拉同一个 tag（见 #8）；本地 arm64 构建用 `--build-arg HERMES_PLUGINS_IMAGE=ghcr.io/aftership/hermes-plugins:<同一 tag>`。AR 补齐多架构后就不需要这个覆盖。
   - **凭据**：Release 用组织 secret `RESTRICTED_REPO_TOKEN`（账号 `sre-github-restricted`，2026-10-27 由 SRE 加了 hermes-plugins 的 pull）拉插件层。这个账号丢了 hermes-plugins 的读权限，Release 会重新卡在拉插件层。之前的两种做法（`GCP_SA_KEY` 登录 AR、`GITHUB_TOKEN` 拉 GHCR）都失败过，经过见 history。
6. **Release 发不出镜像**：上游删了 `docker-lint.yml`，`release.yml` 仍引用它（`uses: ./.github/workflows/docker-lint.yml`），workflow 文件无效，打 tag 后的运行一个 job 都不起（v0.23.4-2、-3、-4 都是这样）。更早的 0.23.0 卡在组织没有的 Blacksmith runner 上。最后一次成功是 `v0.0.25`，GHCR 停在那里。2026-11-19 决定先不修：生产用 App Center 构建推到 AR 的镜像，不依赖 GHCR。打 `vX.Y.Z-N` tag 时 Release 变红是预期的。要修的话，上游把 docker lint 并进了 `repo-guards.yml` 的步骤（跑在 Blacksmith 上），可以把 `release.yml` 的 `lint` job 改成在 `ubuntu-24.04` 上直接跑 `scripts/ci/lint_docker.sh`。
