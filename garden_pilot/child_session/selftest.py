"""Windows 子会话（GardenPilot）· 离线自检套件。"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import config, host, protocol, win_api


def _check_protocol(tmp: Path) -> None:
    path = str(tmp / "state.json")
    protocol.write_json(path, {"ok": True, "n": 3})
    assert protocol.read_json(path) == {"ok": True, "n": 3}
    assert protocol.read_json(str(tmp / "missing.json")) is None
    left, right = socket.socketpair()
    try:
        protocol.send_message(left, {"id": 1, "ok": True})
        protocol.send_message(left, {"event": "frame", "w": 2}, b"abcd")
        reader = right.makefile("rb")
        first, first_payload = protocol.read_message(reader)
        second, second_payload = protocol.read_message(reader)
        assert first == {"id": 1, "ok": True} and first_payload == b""
        assert second["event"] == "frame" and second_payload == b"abcd"
    finally:
        left.close()
        right.close()
    if protocol._winapi is not None:  # noqa: SLF001 - Windows 专属通道
        import threading

        name = protocol.pipe_name(str(tmp / "pipe-project"))
        stop = threading.Event()
        release = threading.Event()
        seen: dict = {}
        handle = protocol.create_pipe_instance(name, first=True)

        def serve() -> None:
            if not protocol.accept_pipe(handle, stop):
                return
            channel = protocol.PipeChannel(handle, name)
            try:
                channel_reader = channel.makefile("rb")
                message, payload = protocol.read_message(channel_reader)
                seen["message"] = message
                seen["payload_len"] = len(payload)
                protocol.send_message(channel, {"id": 1, "ok": True})
                protocol.send_message(channel, {"event": "frame"}, b"\x00\x01\x02")
                release.wait(5.0)
            finally:
                channel.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        channel = protocol.connect_pipe(name, timeout=3.0)
        try:
            channel.settimeout(3.0)
            channel_reader = channel.makefile("rb")
            protocol.send_message(channel, {"cmd": "hello", "id": 7}, b"x" * 4096)
            reply, _ = protocol.read_message(channel_reader)
            assert reply == {"id": 1, "ok": True}
            event, payload = protocol.read_message(channel_reader)
            assert event["event"] == "frame" and payload == b"\x00\x01\x02"
            # 空闲超时：取消挂起的读取并抛 TimeoutError
            try:
                protocol.read_message(channel_reader)
                raise AssertionError("命名管道读取应当超时")
            except TimeoutError:
                pass
        finally:
            release.set()
            channel.close()
        thread.join(5)
        assert not thread.is_alive()
        assert seen.get("message", {}).get("cmd") == "hello"
        assert seen.get("payload_len") == 4096


def _check_config(tmp: Path) -> None:
    path = tmp / "child_session.json"
    original_path = config.settings_path
    config.settings_path = lambda: path  # type: ignore[assignment]
    try:
        config.reset_cache()
        defaults = config.load_settings()
        assert set(defaults["games"]) == set(config.CLIENT_GAMES)
        assert not any(defaults["games"].values())
        assert defaults["elevate"] is True and defaults["close_on_exit"] is True
        assert defaults["mute_audio"] is True
        assert config.enabled_for("wuthering") is False
        assert config.enabled_for("dna") is False
        values = dict(defaults)
        values["games"] = dict(defaults["games"], wuthering=True, sp=True)
        values["elevate"] = False
        values["close_on_exit"] = False
        saved = config.save_settings(values)
        assert saved["games"]["wuthering"] and saved["games"]["sp"]
        assert not saved["games"]["nte"] and saved["elevate"] is False
        reloaded = config.load_settings()
        assert reloaded["games"]["wuthering"] is True
        assert reloaded["elevate"] is False
        assert config.enabled_games() == ["wuthering", "sp"]
        assert config.enabled_for("wuthering") is True
        assert config.enabled_for("nte") is False
        assert path.is_file()
        # 任务 key → 游戏 key 的子会话路由判断
        from garden_pilot import child_session

        assert child_session.route_game_for_keys(["ww_daily"]) == "wuthering"
        assert child_session.enabled_for_keys(["ww_daily"]) is True
        assert child_session.enabled_for_keys(["nte_daily"]) is False
        dna_values = dict(defaults)
        dna_values["games"] = dict(defaults["games"], dna=True)
        config.save_settings(dna_values)
        assert config.enabled_for("dna") is True
        assert child_session.enabled_for_keys(["dna_daily"]) is True
        assert child_session.enabled_for_keys(["dna_mijin"]) is True
        # 在子会话中关闭：默认名单与设置页输入的解析
        assert "Magpie.exe" in config.DEFAULT_CLOSE_APPS
        assert "memreduct.exe" in config.DEFAULT_CLOSE_APPS
        apps = config.parse_close_apps("Magpie, memreduct.exe，QQ.exe、magpie.EXE")
        assert apps == ["Magpie.exe", "memreduct.exe", "QQ.exe"]
        assert config.format_close_apps(apps) == "Magpie.exe, memreduct.exe, QQ.exe"
        assert config.save_settings({"close_apps": apps})["close_apps"] == apps
        assert config.load_settings()["close_apps"] == apps
        assert config.save_settings({"close_apps": []})["close_apps"] == []
        # 子会话默认静音开关
        assert config.save_settings({"mute_audio": False})["mute_audio"] is False
        assert config.load_settings()["mute_audio"] is False
    finally:
        config.settings_path = original_path  # type: ignore[assignment]
        config.reset_cache()


def _check_win_api() -> None:
    assert isinstance(win_api.is_enabled(), bool)
    assert win_api.current_session_id() >= 0
    assert win_api.process_session_id(os.getpid()) == win_api.current_session_id()
    name = win_api.sign_in_name()
    assert isinstance(name, str) and "\\" in name
    is_child, reason = win_api.in_child_session()
    assert isinstance(is_child, bool) and isinstance(reason, str)
    session = win_api.child_session_id()
    assert session is None or session > 0
    state = win_api.session_state(win_api.current_session_id())
    assert state is None or isinstance(state, str)


def _check_runner(tmp: Path) -> None:
    from .client import RunnerClient

    state_dir = tmp / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    old_state = os.environ.get("GARDENPILOT_CHILD_STATE_DIR")
    old_runner = os.environ.get("GARDENPILOT_CHILD_RUNNER")
    os.environ["GARDENPILOT_CHILD_STATE_DIR"] = str(state_dir)
    project = tmp / "project"
    project.mkdir(parents=True, exist_ok=True)
    repo_root = str(Path(__file__).resolve().parents[2])
    proc = None
    try:
        host.sync_runner_config(
            dict(config.load_settings(), elevate=False, close_apps=[])
        )
        env = dict(os.environ)
        env.pop("GARDENPILOT_CHILD_RUNNER", None)
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "garden_pilot.child_session.runner",
                "--any-session",
                "--elevated",
                "--project",
                str(project),
            ],
            cwd=repo_root,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 30
        state = None
        while time.time() < deadline:
            state = protocol.read_json(protocol.runner_file())
            if state and state.get("port"):
                break
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        assert state and state.get("port"), "子会话运行器没有写出状态文件"
        assert state.get("pipe") == protocol.pipe_name(str(project)), state
        client = RunnerClient()
        try:
            info = client.connect()
            assert info.get("pid") and int(info["port"]) == int(state["port"])
            assert info.get("session") == win_api.current_session_id()
            if protocol._winapi is not None:  # noqa: SLF001 - Windows 命名管道为主通道
                assert info.get("transport") == "pipe", info
                raw_pipe = protocol.connect_pipe(state["pipe"], timeout=3.0)
                try:
                    raw_pipe.settimeout(5.0)
                    raw_reader = raw_pipe.makefile("rb")
                    protocol.send_message(raw_pipe, {"cmd": "hello", "token": "bad", "version": 1})
                    reply, _ = protocol.read_message(raw_reader)
                    assert reply.get("ok") is False and "unauthorized" in str(reply.get("error"))
                finally:
                    raw_pipe.close()
            ping = client.ping(timeout=3.0)
            assert ping and ping.get("ok") is True
            windows = client.call("windows", timeout=5.0)
            assert windows.get("ok") is True
            assert len(windows.get("windows") or []) == len(config.CLIENT_GAMES)
            assert {item.get("game") for item in windows.get("windows") or []} == set(
                config.CLIENT_GAMES
            )
            # 未认证的连接必须被拒绝。
            sock = socket.create_connection((protocol.HOST, int(state["port"])), timeout=3)
            try:
                reader = sock.makefile("rb")
                protocol.send_message(sock, {"cmd": "hello", "token": "bad", "version": 1})
                reply, _ = protocol.read_message(reader)
                assert reply.get("ok") is False and "unauthorized" in str(reply.get("error"))
            finally:
                sock.close()
            # 未知命令返回错误。
            refused = client.call("no_such_command", timeout=5.0)
            assert refused.get("ok") is False and refused.get("error")
            # 长步骤事件流：无效任务 key 触发 Worker 抛错，经 failed + finished 回传。
            failed: list[str] = []
            logs: list[str] = []
            payload = client.run_command(
                "run_worker",
                {
                    "keys": ["__missing_child_session_task__"],
                    "use_ocr": False,
                    "foreground": False,
                    "scheduled": False,
                    "following_client": False,
                    "week": "",
                },
                on_log=logs.append,
                on_failed=failed.append,
            )
            assert payload.get("ok") is False and payload.get("error"), payload
            assert failed and "__missing_child_session_task__" in failed[0], (failed, logs)
            rows = payload.get("results") or []
            assert len(rows) == 1 and rows[0].get("outcome") == "unstarted", rows
            assert rows[0].get("key") == "__missing_child_session_task__"
            assert client.fire("quit") is True
        finally:
            client.close()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise AssertionError("子会话运行器未在退出命令后结束")
        assert protocol.read_json(protocol.runner_file()) is None
        assert not Path(protocol.runner_file()).exists()
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
        if old_state is None:
            os.environ.pop("GARDENPILOT_CHILD_STATE_DIR", None)
        else:
            os.environ["GARDENPILOT_CHILD_STATE_DIR"] = old_state
        if old_runner is None:
            os.environ.pop("GARDENPILOT_CHILD_RUNNER", None)
        else:
            os.environ["GARDENPILOT_CHILD_RUNNER"] = old_runner


def _check_routing(tmp: Path) -> None:
    from garden_pilot import child_session

    path = tmp / "routing_child_session.json"
    original_path = config.settings_path
    config.settings_path = lambda: path  # type: ignore[assignment]
    try:
        config.reset_cache()
        assert child_session.in_runner() is False
        assert child_session.route_close("wuthering", lambda _m: None) is None
        assert child_session.route_game_for_keys(["not_a_task"]) is None
        assert child_session.enabled_for("dna") is False
    finally:
        config.settings_path = original_path  # type: ignore[assignment]
        config.reset_cache()


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="gp_child_session_") as folder:
        tmp = Path(folder)
        _check_protocol(tmp)
        _check_config(tmp)
        _check_win_api()
        _check_routing(tmp)
        _check_runner(tmp)
    print("Windows 子会话离线自检通过")
