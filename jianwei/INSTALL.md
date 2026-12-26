# 安装、旧调用与离线检查

版本以当前包的 `plugin.json` 为准。每次只加载同一份完整插件根，保留隐藏的宿主清单和相对目录结构。开发包可在隔离环境使用。市场命令只安装已上架版本，不能用它们获取尚未发布的改动。

## 宿主入口

- Claude Code 用包内 `.claude-plugin/plugin.json`。在隔离任务目录可用 `claude --plugin-dir "$PLUGIN"` 加载本地副本。发布后也可用 `claude plugin marketplace add Lanbasara/jianwei-marketplace` 和 `claude plugin install jianwei@jianwei --scope user`。例如 `/jianwei:trade`。
- Codex 用 `.codex-plugin/plugin.json` 发现 `skills/`。发布后可在插件页添加同一市场，或用 `codex plugin marketplace add Lanbasara/jianwei-marketplace`、`codex plugin add jianwei@jianwei`。新对话里直接提问或按客户端选择器显示的名称调用。
- DeepSeek Harness 用 `package.json` 和 `host/dsh.mjs` 注册 `jianwei-` 加技能名。发布后使用[市场索引](https://raw.githubusercontent.com/Lanbasara/jianwei-marketplace/main/dsh/index.json)，核对当前 profile、版本和启用状态。包没有安装钩子。无需从 npm 按裸包名安装。

三端均只发现 [README 中的六项](README.md)。已有会话请按宿主提示重载或另开。若仍见旧名，检查实际加载的包版本和重复安装。无需手动修改用户旧资料。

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
| setup、tanyuan | 诊断走 scripts/setup.py。原 skills/tanyuan/bin/ty 改用 tools/tanyuan/bin/ty |

## 运行环境

用 `PLUGIN` 表示宿主实际加载的插件根绝对路径。离线讨论不需要账户。组合复算只用 Python 3.10+ 标准库，见[匿名输入示例](references/rebalance.md)。探源另需 Python 3.10+ 和包内固定依赖。保持当前任务目录。

```sh
python3 "$PLUGIN/scripts/setup.py" --status
```

上面只离线检查状态。需要初始化时，选下面一种方式。只读安装或隔离测试请事先把 `JIANWEI_HOME` 设为专用、可写、无符号链接的绝对路径，后续调用保持一致。`ty` 的启动脚本也需要 PATH 中的 python3 至少为 3.10。若宿主默认版本太旧，可用 `"$PREPARED_PYTHON" "$PLUGIN/tools/tanyuan/bin/ty" --version` 这样的方式显式指定。

```sh
# 已有完全匹配 tools/tanyuan/requirements.txt 的环境，可离线复用
python3 "$PLUGIN/scripts/setup.py" --python "$PREPARED_PYTHON"

# 或显式初始化独立环境，需从 PyPI 安装依赖
python3 "$PLUGIN/scripts/setup.py"
```

默认状态在当前安装副本的 `.runtime/`，升级或卸载可能移除。重复初始化保留已有配置。可用 `--env-file` 选择自己管理的私密文件，或在本地编辑生成的空白模板。按需要配置 TUSHARE_TOKEN、TAVILY_API_KEY、DEEPSEEK_API_KEY 和 SEC_CONTACT。不要将值发给模型或提交到仓库。可按进程用 TANYUAN_PYTHON、TANYUAN_ENV_FILE 和 TANYUAN_CACHE 覆盖对应位置。

```sh
"$PLUGIN/tools/tanyuan/bin/ty" --version
"$PLUGIN/tools/tanyuan/bin/ty" tools
"$PLUGIN/tools/tanyuan/bin/ty" capabilities --offline
```

这些命令核实工具可用性。联网查证另需适用的服务权限。操作示例见[取证说明](references/sources.md)。

## 在新对话里试

先只给模拟市场材料，请见微重看持仓、寻找机会并给综合建议。检查持仓尚未提供时有没有先答有期限的方向。随后分批给持仓、旧计划与部分成交，比较同额目标、实际缺口与未成委托。最后只变一次此前的事件次序，检查旧计划是否应该结束。另开一题只核一条公告，确认答案在事实处停止。离线包验证与实际模型表现分别检查。
