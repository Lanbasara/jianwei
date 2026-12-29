# 安装、旧调用与离线检查

版本以当前包的 `plugin.json` 为准。每次只加载同一份完整插件根，保留隐藏的宿主清单和相对目录结构。开发包可在隔离环境使用。市场命令只安装已上架版本，不能用它们获取尚未发布的改动。

## 宿主入口

- Claude Code 用包内 `.claude-plugin/plugin.json`。在隔离任务目录可用 `claude --plugin-dir "$PLUGIN"` 加载本地副本。发布后也可用 `claude plugin marketplace add Lanbasara/jianwei-marketplace` 和 `claude plugin install jianwei@jianwei --scope user`。例如 `/jianwei:trade`。
- Codex 用 `.codex-plugin/plugin.json` 发现 `skills/`。发布后可在插件页添加同一市场，或用 `codex plugin marketplace add Lanbasara/jianwei-marketplace`、`codex plugin add jianwei@jianwei`。新对话里直接提问或按客户端选择器显示的名称调用。
- DeepSeek Harness 用 `package.json` 和 `host/dsh.mjs` 注册 `jianwei-` 加技能名。发布后使用[市场索引](https://raw.githubusercontent.com/Lanbasara/jianwei-marketplace/main/dsh/index.json)，核对当前 profile、版本和启用状态。包没有安装钩子。无需从 npm 按裸包名安装。

三端均提供[六项投资判断](README.md)和[设置 setup](skills/setup/SKILL.md)。已有会话请按宿主提示重载或另开。若仍见旧名，检查实际加载的包版本和重复安装。

## 每次安装、升级或换副本之后

在实际运行工具的宿主里说“检查见微设置”。也可用 Claude 的 `/jianwei:setup`、DSH 的 `jianwei-setup` 或 Codex 选择器。插件没有后台安装钩子。检查不用打开投资工区。

用 `PLUGIN` 表示当前加载的插件根绝对路径。使用可信的 Python 3.10+。

```sh
python3 -I -B "$PLUGIN/scripts/setup.py" --status
```

检查会显示当前见微与探源版本、Python 和固定依赖、配置文件与缓存状态、运行环境覆盖项和四项凭据是否已填。省略参数同样只读。检查 `offline_ready` 以及各服务配置，离线可用不代表密钥有效、账户有权限或有余额。进程变量优先，空值也会盖住文件值。BILI_SOURCE_ORIGIN 与 BILI_SOURCE_STATE 只报告是否设置，不读取配对内容。

升级后看到 `config: missing` 表示已选文件丢失，`optional` 表示未选择文件且默认文件不存在。插件副本内的配置可能随升级移除。跨副本保留时由宿主持续指定同一个私有 `JIANWEI_HOME`，或通过 `TANYUAN_ENV_FILE` 指定插件外的私密文件。只在需要时选用下列操作，完成后再次检查并运行下方探源版本与工具清单命令。

```sh
# 保存已有环境与外置配置的选择。已有合适的解释器时也可以只用 --env-file
python3 -I -B "$PLUGIN/scripts/setup.py" --python "$PREPARED_PYTHON" --env-file "$PRIVATE_ENV"

# 需要新建环境时显式选择，可能联网下载依赖
python3 -I -B "$PLUGIN/scripts/setup.py" --install
```

上面两种操作和 `ty env` 共用配置，不覆盖现有密钥。不要在聊天中传入密钥值。遇到只读安装时选用私有可写目录。服务联网诊断须另行同意。

## 直接提问

加载后即可用当前材料提问。没有投资工区初始化、常驻说明、案卷目录或迁移步骤。若曾在宿主里设置自动读取历史的指令、记忆或任务，插件升级不会修改它们。独立重判需要宿主关闭这些输入或使用可见范围受限的上下文。

说“更新我的持仓”即可按[快照约定](references/portfolio-snapshot.md)记账。首次写入才创建 `holdings/YYYY-MM-DD/portfolio.md`。只查持仓时不建文件。旧位置的快照只按明确指定的文件核对，升级不搜索或搬移旧账。不要在临时研究目录另起一份账。快照工具只用 Python 标准库，需要支持目录描述符和文件锁的 POSIX 文件系统。

## 旧调用需要改哪里

检查技能快捷方式、固定提示、自动任务和脚本中的显式名称。Claude 的 `/jianwei:名称`、DSH 的 `jianwei-名称` 和 Codex 选择器中的旧项一同退出，无兼容别名。

| 原入口 | 现在如何使用 |
| --- | --- |
| discover | 主线用 tape，事件用 expectations，找候选用 selection |
| research | 按问题调用 expectations、tape、selection、valuation 或 timing。综合取舍用 trade |
| portfolio、advise | trade 直接处理归因、重建、买卖和后续修订 |
| reflect | 问当初那项判断。整笔交易复盘用 trade |
| explain、research-then-explain、advise-then-explain、reflect-then-explain | 直接追问具体理由或原判断 |
| report、research-then-report | 不再提供成稿和 HTML 工作流。旧文件仍可按需读取 |
| setup | 继续用 `scripts/setup.py --status`。原来用无参数调用安装依赖的脚本改用显式 `--install` |
| tanyuan | 原 `skills/tanyuan/bin/ty` 改用 `tools/tanyuan/bin/ty` |

## 只有取数需要探源

组合复算只用 Python 3.10+ 标准库，见[匿名输入示例](references/rebalance.md)。探源用 Python 3.10+ 和 `tools/tanyuan/requirements.txt` 固定的依赖。已有匹配的环境时直接运行，无须登记或创建配置文件。

```sh
TY="$PLUGIN/tools/tanyuan/bin/ty"
"$TY" env
"$TY" --version
"$TY" tools
"$TY" capabilities --offline
```

上述命令只离线核查。`ty env` 单独执行只显示状态与凭据是否可用。解释器按 `TANYUAN_PYTHON`、之前显式选择的环境、启动器自身的 Python 依次选定。已指定但不可用时报错，不自动更换或下载。宿主默认 python3 太旧时，可直接用 `"$PREPARED_PYTHON" "$TY" --version`。隔离模式下依赖须安装在解释器环境内。

仅在需要持久指定解释器或安装探源依赖时选下列一项。默认使用插件副本的 `.runtime/`，升级或卸载可能移除。只读安装或隔离测试可设置 `JIANWEI_HOME` 为专用、可写、无符号链接的绝对路径。不要把私密配置放在研究目录里。

```sh
# 保存已有环境的选择，可离线执行
"$TY" env --python "$PREPARED_PYTHON"

# 或显式准备独立环境，需要时从 PyPI 安装依赖
"$TY" env --install
```

以上两种方式均可追加 `--env-file` 选择已有私密配置的绝对路径。重复准备保留已有配置。可在本地编辑生成的 `config.env`，按需配置 TUSHARE_TOKEN、TAVILY_API_KEY、DEEPSEEK_API_KEY 和 SEC_CONTACT。不要将值发给模型或提交到仓库。

探源通过本包的启动器运行。进程中的凭据优先。随后取 `TANYUAN_ENV_FILE` 明确指定的文件、初始化时选定的文件或运行目录的 `config.env`，三者只取首个选定来源，不扫描当前工区的 `.env`。仅指定 `TANYUAN_PYTHON` 时也一样。缓存默认位于运行目录的 `cache/`。覆盖配置和缓存位置时，`TANYUAN_ENV_FILE`、`TANYUAN_CACHE` 使用无符号链接、无上级跳转的绝对路径。不要在任务目录运行独立版探源安装器。

联网查证另需适用的服务权限。操作示例见[取证说明](references/sources.md)。

## 在新对话里试

先只给模拟市场材料，请见微重看持仓、寻找机会并给综合建议。检查持仓尚未提供时有没有先答有期限的方向。随后分批给持仓、旧计划与部分成交，比较同额目标、实际缺口与未成委托。最后只变一次此前的事件次序，检查旧计划是否应该结束。另开一题只核一条公告，确认答案在事实处停止。离线包验证与实际模型表现分别检查。
