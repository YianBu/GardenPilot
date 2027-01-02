"""Read and store local engine files."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile


def read_json_file(file_path):
    try:
        return json.loads(Path(file_path).read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, UnicodeError, json.JSONDecodeError):
        return None


def write_json_file(file_path, data):
    path = Path(file_path)
    payload = json.dumps(data, ensure_ascii=False, indent=4)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return True


def get_relative_path(*files):
    if None not in files:
        return os.path.abspath(os.path.join(os.getcwd(), *files))


def get_path_relative_to_exe(*files):
    if None in files:
        return None
    launch_file = sys.executable if getattr(sys, "frozen", False) else sys.argv[0]
    location = Path(launch_file).absolute().parent.joinpath(*files)
    return os.path.normpath(location) if location.exists() else get_relative_path(*files)


def install_path_isascii():
    location = get_path_relative_to_exe()
    return location.isascii(), location


def ensure_dir_for_file(file_path):
    Path(file_path).parent.mkdir(parents=True, exist_ok=True)


def clear_folder(folder_path):
    folder = Path(folder_path)
    if not folder.exists():
        folder.mkdir(parents=True, exist_ok=True)
        return
    if folder.is_symlink() or folder.is_junction():
        raise ValueError("不可清空链接目录")
    for item in folder.iterdir():
        if item.is_junction():
            item.rmdir()
        elif item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink()
