"""Select a Tanyuan interpreter and explicit configuration, independent of the task."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = ROOT / "tools/tanyuan/requirements.txt"
CREDENTIALS = ("TUSHARE_TOKEN", "TAVILY_API_KEY", "DEEPSEEK_API_KEY", "SEC_CONTACT")
OPTIONAL_SETTINGS = ("BILI_SOURCE_ORIGIN", "BILI_SOURCE_STATE")
OVERRIDES = ("JIANWEI_HOME", "TANYUAN_PYTHON", "TANYUAN_ENV_FILE", "TANYUAN_CACHE")


def reject_symlink_components(path: Path) -> None:
    """Reject every existing symlink component before a managed path is used."""
    for part in reversed((path, *path.parents)):
        try:
            mode = part.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise ValueError("运行环境路径不能包含符号链接。")


def state_home() -> Path:
    value = os.environ.get("JIANWEI_HOME")
    path = Path(value).expanduser() if value else ROOT / ".runtime"
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("JIANWEI_HOME 必须是绝对路径。")
    reject_symlink_components(path)
    return path


def dependency_id() -> str:
    return hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()[:16]


def managed_dir(path: Path) -> None:
    reject_symlink_components(path)
    try:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    except PermissionError as error:
        raise ValueError(
            "当前 Jianwei 安装副本不可写；请明确选择一个可写的绝对目录，"
            "并以 JIANWEI_HOME=/absolute/path 重新运行 ty env。"
        ) from error
    reject_symlink_components(path)
    if not path.is_dir():
        raise ValueError("运行环境位置不是目录。")


def read_pointer(path: Path) -> str | None:
    reject_symlink_components(path)
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 8192:
        raise ValueError("运行环境记录无效。")
    value = path.read_text(encoding="utf-8").strip()
    if not value or not Path(value).is_absolute() or ".." in Path(value).parts:
        raise ValueError("运行环境记录必须是非空绝对路径。")
    return value


def write_pointer(path: Path, value: str) -> None:
    reject_symlink_components(path)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".jianwei-", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(value + "\n")
    try:
        temporary.replace(path)
        reject_symlink_components(path)
    finally:
        temporary.unlink(missing_ok=True)


def interpreter(path: str) -> Path:
    candidate = Path(path).expanduser()
    if (not candidate.is_absolute() or ".." in candidate.parts
            or not candidate.is_file() or not os.access(candidate, os.X_OK)):
        raise ValueError("Python 必须是可执行文件的绝对路径。")
    # Keep the venv path: resolving its symlink would select the base interpreter.
    return candidate.absolute()


def verify_python(python: Path) -> None:
    pinned = []
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, version = line.split("==")
            pinned.extend((name, version))
    check = (
        "import sys, importlib.metadata as m; "
        "assert sys.version_info >= (3, 10), 'Python 3.10+ required'; "
        "pairs=list(zip(sys.argv[1::2],sys.argv[2::2])); "
        "assert all(m.version(n)==v for n,v in pairs), 'Dependency version mismatch'; "
        "import requests, pypdf"
    )
    # Keep the user's research folder off the interpreter's implicit import path.
    try:
        subprocess.run([str(python), "-I", "-B", "-c", check, *pinned], cwd=ROOT, capture_output=True,
                       text=True, timeout=60, check=True, shell=False)
    except subprocess.CalledProcessError:
        raise ValueError("Python 需要 3.10+，且已安装 requirements.txt 中的精确依赖版本。") from None


def _selected_config(home: Path) -> Path:
    selected = os.environ.get("TANYUAN_ENV_FILE") or read_pointer(home / "env-file")
    config = Path(selected).expanduser() if selected else home / "config.env"
    if not config.is_absolute() or ".." in config.parts:
        raise ValueError("请用绝对路径指定凭据文件。")
    reject_symlink_components(config)
    return config


def _credential_status(config: Path) -> dict[str, bool]:
    names = CREDENTIALS + OPTIONAL_SETTINGS
    file_values: dict[str, bool] = {}
    if not config.exists():
        return {name: bool(os.environ[name].strip()) if name in os.environ else False
                for name in names}
    if not config.is_file():
        raise ValueError("凭据路径不是普通文件。")
    if config.stat().st_size > 65536:
        raise ValueError("凭据文件过大；请使用不超过 64 KiB 的专用 env 文件。")
    try:
        for raw in config.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if key in names:
                file_values[key] = bool(value.strip().strip('"').strip("'").strip())
    except OSError as error:
        raise ValueError("无法读取凭据文件；请检查路径与权限。") from error
    return {
        name: bool(os.environ[name].strip()) if name in os.environ
        else file_values.get(name, False)
        for name in names
    }


def selected_interpreter(home: Path) -> str:
    # An explicit selection must never silently switch to a different runtime.
    return (os.environ.get("TANYUAN_PYTHON")
            or read_pointer(home / "runtimes" / (dependency_id() + ".python"))
            or sys.executable)


def selected_cache(home: Path) -> Path:
    value = os.environ.get("TANYUAN_CACHE")
    cache = Path(value).expanduser() if value else home / "cache"
    if not cache.is_absolute() or ".." in cache.parts:
        raise ValueError("请用绝对路径指定探源缓存目录。")
    reject_symlink_components(cache)
    if cache.exists() and not cache.is_dir():
        raise ValueError("探源缓存位置不是目录。")
    return cache


def missing_config(home: Path, config: Path) -> bool:
    return not config.is_file() and bool(os.environ.get("TANYUAN_ENV_FILE") or (home / "env-file").exists())


def status() -> dict[str, object]:
    """Return offline readiness without exposing credential values."""
    home = state_home()
    selected = selected_interpreter(home)
    try:
        verify_python(interpreter(selected))
        python_state = "ready"
    except (OSError, ValueError, subprocess.SubprocessError):
        python_state = "invalid"
    config = _selected_config(home)
    settings = _credential_status(config)
    missing = missing_config(home, config)
    try:
        selected_cache(home)
        cache = "ok"
    except (ValueError, OSError):
        cache = "invalid"
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    return {
        "jianwei": manifest["version"],
        "tanyuan": manifest["components"]["tanyuan"]["version"],
        "runtime_home": str(home),
        "runtime_exists": home.is_dir(),
        "python": python_state,
        "config_file": str(config),
        "config_exists": config.is_file(),
        "config": "missing" if missing else "selected" if config.is_file() else "optional",
        "cache": cache,
        "overrides": {name: bool(os.environ.get(name)) for name in OVERRIDES},
        "credentials": {name: settings[name] for name in CREDENTIALS},
        "optional": {name: settings[name] for name in OPTIONAL_SETTINGS},
        "environment_credentials": [name for name in CREDENTIALS if name in os.environ],
        "offline_ready": python_state == "ready" and not missing and cache == "ok",
    }


def prepare(python: str | None, env_file: str | None) -> tuple[Path, Path]:
    if env_file is not None:
        candidate = Path(env_file).expanduser()
        if not candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError("--env-file 必须是绝对路径。")
        reject_symlink_components(candidate)
        if not candidate.is_file():
            raise ValueError("--env-file 必须指向已有的凭据文件。")
        _credential_status(candidate)
    if python is not None:
        interpreter(python)
    home = state_home()
    managed_dir(home)
    runtimes = home / "runtimes"
    managed_dir(runtimes)
    lock = home / ".setup-lock"
    try:
        lock.mkdir(mode=0o700)
    except FileExistsError:
        raise ValueError("另一个初始化正在运行；若上次意外中断，请确认没有初始化进程后移除 .setup-lock 再试。") from None
    try:
        pointer = runtimes / (dependency_id() + ".python")
        selected = python or read_pointer(pointer)
        if selected:
            executable = interpreter(selected)
            verify_python(executable)
        else:
            target = runtimes / (dependency_id() + f"-py{sys.version_info.major}.{sys.version_info.minor}")
            if target.is_symlink():
                raise ValueError("虚拟环境位置不能是符号链接。")
            if target.exists() and not (target / ".jianwei-runtime").is_file():
                raise ValueError("虚拟环境位置已占用，未覆盖。请另选 JIANWEI_HOME。")
            if not target.exists():
                target.mkdir(mode=0o700)
                (target / ".jianwei-runtime").write_text(dependency_id() + "\n", encoding="utf-8")
            subprocess.run([sys.executable, "-I", "-m", "venv", str(target)], cwd=ROOT,
                           check=True, shell=False, capture_output=True, timeout=180)
            executable = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            subprocess.run([str(executable), "-I", "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                            "--index-url", "https://pypi.org/simple", "-r", str(REQUIREMENTS)],
                           cwd=ROOT, check=True, shell=False, capture_output=True, timeout=600)
            verify_python(executable)

        config_pointer = home / "env-file"
        previous = read_pointer(config_pointer)
        if env_file is not None:
            config = candidate
        elif previous:
            config = Path(previous)
            reject_symlink_components(config)
            if not config.is_file():
                raise ValueError("已选凭据文件不存在；使用 --env-file 选择现有文件。")
        else:
            config = home / "config.env"
            if config.is_symlink():
                raise ValueError("默认凭据文件不能是符号链接。")
            if not config.exists():
                fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write((ROOT / ".env.example").read_text(encoding="utf-8"))
            if not config.is_file():
                raise ValueError("默认凭据位置不是文件，未覆盖。")
        write_pointer(config_pointer, str(config))
        write_pointer(pointer, str(executable))
        return home, config
    finally:
        lock.rmdir()


def environment(args: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="ty env", allow_abbrev=False,
                                     description="默认只离线检查探源运行条件，不写配置。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--python", help="保存已装固定依赖的 Python 绝对路径")
    mode.add_argument("--install", action="store_true", help="准备专用环境，需要时从 PyPI 下载依赖")
    parser.add_argument("--env-file", help="准备环境时选用已有的私密配置文件绝对路径")
    options = parser.parse_args(args)
    if options.python is None and not options.install:
        if options.env_file is not None:
            parser.error("--env-file 仅用于 --python 或 --install")
        print(json.dumps(status(), ensure_ascii=False, indent=2))
        return
    home, config = prepare(options.python, options.env_file)
    print("探源运行环境已就绪，位于 " + str(home))
    print("凭据文件：" + str(config))
    print("请在本地编辑所需凭据。重新运行初始化不会覆盖已有凭据。")
    if config == home / "config.env":
        print("默认凭据文件随插件副本保存，升级或卸载可能移除。长期保留请用 --env-file 选择私密文件。")


def launch() -> None:
    if sys.argv[1:2] == ["env"]:
        environment(sys.argv[2:])
        return
    home = state_home()
    try:
        executable = interpreter(selected_interpreter(home))
        verify_python(executable)
    except ValueError as error:
        raise ValueError(f"{error} 用 ty env 离线检查，或用已满足依赖的 Python 运行 ty。") from None
    env = dict(os.environ)
    env["TANYUAN_PYTHON"] = str(executable)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TANYUAN_CACHE"] = str(selected_cache(home))
    # Bind the config path even when absent to disable standalone workspace discovery.
    config = _selected_config(home)
    if missing_config(home, config):
        raise ValueError("所选凭据文件不存在，请明确指定有效的 TANYUAN_ENV_FILE。")
    env["TANYUAN_ENV_FILE"] = str(config)
    upstream = ROOT / "tools/tanyuan/bin/ty-upstream"
    os.execve(str(executable), [str(executable), "-I", "-B", str(upstream), *sys.argv[1:]], env)
