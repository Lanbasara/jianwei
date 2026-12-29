"""Offline diagnostics for the loaded plugin. Only explicit options save state."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

if sys.version_info < (3, 10):
    raise SystemExit("见微需要 Python 3.10+。")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime import prepare, selected_interpreter, state_home, status


class Options(argparse.ArgumentParser):
    def error(self, message):
        # Even invalid arguments can contain credentials.
        self.exit(2, "setup: 参数无效。请用 --help 查看选项，不要传入密钥值。\n")


def main() -> None:
    parser = Options(allow_abbrev=False, description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="只做离线检查（默认）")
    mode.add_argument("--python", help="保存已有依赖的 Python 绝对路径")
    mode.add_argument("--install", action="store_true", help="准备独立环境，可能联网下载依赖")
    parser.add_argument("--env-file", help="选择已有私密文件的绝对路径，保留文件内容")
    args = parser.parse_args()
    if args.status and args.env_file is not None:
        parser.error("conflicting options")
    if args.install or args.python is not None or args.env_file is not None:
        python = args.python
        if not args.install and python is None:
            python = selected_interpreter(state_home())
        prepare(python, args.env_file)
    info = status()
    # Show the effective settings, including overrides, without their values.
    for key in ("runtime_home", "config_file"):
        del info[key]
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        if isinstance(error, UnicodeError):
            raise SystemExit("setup: 无法解码运行环境记录。") from None
        raise SystemExit("setup: " + str(error)) from None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        raise SystemExit("setup: 准备或检查失败，请核实运行目录、权限和依赖。") from None
