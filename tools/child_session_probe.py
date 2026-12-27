"""Offline child-session experiment. Never starts a runner service, a game or a desktop."""

from __future__ import annotations

import argparse
import json
import math
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from statistics import median

from garden_pilot.child_session.client import RunnerClient
from garden_pilot.child_session.runner import RunnerServer


class OfflineRunner(RunnerServer):
    """Keep the production connection, command admission, events and cancellation paths."""

    def __init__(self, work):
        super().__init__("offline-probe", lambda _: None)
        self.work = work

    def serve(self):
        raise RuntimeError("Offline probe cannot listen for connections")

    def _run_worker(self, req, stop_event, conn):
        key, = req["keys"]
        log, status = self._event_sender(conn, req["job_id"])
        self._send_to(conn, {"event": "task", "job_id": req["job_id"], "key": key})
        log(key)
        status(key)
        self.work(key, stop_event)
        # Intentionally report success even on cancellation to test the outer result guard.
        return {"ok": True, "results": [{"key": key}]}

    def _unsupported(self, *args):
        raise RuntimeError("Offline probe only supports simulated worker tasks")

    _windows = _run_test = _run_launch = _run_engine = _run_close = _unsupported


class _LoopbackClient(RunnerClient):
    """Use only private socket pairs, including for any reconnect attempts."""

    def __init__(self, runner):
        super().__init__()
        self.runner = runner
        self.threads = []

    def state_info(self):
        return {"port": 1, "pid": os.getpid(), "token": self.runner.token}

    def _open_channel(self, info, timeout):
        host, peer = socket.socketpair()
        host.settimeout(timeout)
        thread = threading.Thread(target=self.runner._serve_conn, args=(peer,), daemon=True)
        thread.start()
        self.threads.append(thread)
        return host, []


@contextmanager
def channel(runner):
    client = _LoopbackClient(runner)
    try:
        client.connect()
        yield client
    finally:
        client.close()
        for thread in client.threads + [client._reader_thread]:
            if thread is not None:
                thread.join(3)
                if thread.is_alive():
                    raise RuntimeError("Probe connection did not close")


def run_job(client, key, **options):
    return client.run_command("run_worker", {"keys": [key]}, queue_timeout=4, ack_timeout=3,
                              execution_timeout=4, stop_timeout=1, **options)


def _overlap(times):
    start = max(t[0] for t in times.values())
    end = min(t[1] for t in times.values())
    return round(max(0, end - start) * 1000, 3)


def measure(*, paired, cancel=None):
    """Two possible runner topologies on one simulated desktop with a single input owner."""
    names = ("client", "cloud")
    if cancel is not None and (not paired or cancel not in names):
        raise ValueError("Cancellation probes require a paired endpoint")
    ready = {name: threading.Event() for name in names}
    release = threading.Event()
    barrier = threading.Barrier(2, timeout=3) if paired else None
    focus = threading.Lock()
    intervals, inputs, requested = {}, {}, {}
    seen = {name: [] for name in names}

    def work(name, stop):
        start = time.perf_counter()
        try:
            ready[name].set()
            if barrier:
                barrier.wait()
            if cancel:
                if name == cancel:
                    if not stop.wait(3):
                        raise TimeoutError("Missing scoped stop")
                    return
                if not release.wait(3):
                    raise TimeoutError("Other job did not finish")
            if stop.wait(0.04):
                return
            # Only the simulated foreground segment needs the shared desktop.
            requested[name] = time.perf_counter()
            with focus:
                if stop.is_set():
                    return
                acquired = time.perf_counter()
                stop.wait(0.02)
                inputs[name] = (acquired, time.perf_counter())
        finally:
            intervals[name] = (start, time.perf_counter())

    def execute(client, name):
        record = seen[name].append
        return run_job(client, name, on_task=record, on_status=record, on_log=record)

    with ExitStack() as stack:
        first = stack.enter_context(channel(OfflineRunner(work)))
        second = stack.enter_context(channel(OfflineRunner(work))) if paired else first
        clients = dict(zip(names, (first, second)))
        pool = stack.enter_context(ThreadPoolExecutor(2))
        started = time.perf_counter()
        jobs = {}
        try:
            for name in names:
                jobs[name] = pool.submit(execute, clients[name], name)
                if not ready[name].wait(3):
                    raise TimeoutError(f"{name} did not start")
            if cancel:
                clients[cancel].stop_active()
                jobs[cancel].result(timeout=4)
                release.set()
            results = {name: job.result(timeout=5) for name, job in jobs.items()}
            total = time.perf_counter() - started
        finally:
            release.set()

    for name, result in results.items():
        if (seen[name] != [name] * 3 or result["results"] != [{"key": name}]
                or result["ok"] != (name != cancel) or result["stopped"] != (name == cancel)):
            raise RuntimeError(f"{name} event, result or cancellation mismatch")
    if set(inputs) != set(names) - {cancel}:
        raise RuntimeError("Unexpected simulated input owner")
    return dict(total_ms=round(total * 1000, 3), overlap_ms=_overlap(intervals),
                focus_overlap_ms=_overlap(inputs) if len(inputs) == 2 else 0,
                max_focus_wait_ms=round(max(inputs[k][0] - requested[k] for k in inputs) * 1000, 3),
                input_order=list(inputs), cancelled=cancel)


def probe():
    return dict(simulated=True, production_mode="serial", real_focus_verified=False,
                serial=measure(paired=False), two_endpoints=measure(paired=True),
                cancel_cloud=measure(paired=True, cancel="cloud"),
                cancel_client=measure(paired=True, cancel="client"))


def repeat(rounds):
    if rounds < 1:
        raise ValueError("At least one round is required")
    trials = [probe() for _ in range(rounds)]
    summary = {"rounds": rounds, "simulated": True, "real_focus_verified": False}
    for case in ("serial", "two_endpoints", "cancel_client", "cancel_cloud"):
        summary[case] = {}
        for key in ("total_ms", "overlap_ms", "focus_overlap_ms", "max_focus_wait_ms"):
            values = sorted(row[case][key] for row in trials)
            summary[case][key] = dict(median=round(median(values), 3),
                                      p95=values[math.ceil(rounds * 0.95) - 1], maximum=values[-1])
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="子会话离线双端点实验，不启动游戏")
    parser.add_argument("--rounds", type=int, default=1, help="重复次数，默认输出单轮明细")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("重复次数必须大于零")
    print(json.dumps(probe() if args.rounds == 1 else repeat(args.rounds), indent=2))
