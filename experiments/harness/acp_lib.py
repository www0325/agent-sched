import json
import os
import queue
import subprocess
import threading
import time

DSH_NODE = os.environ.get("DSH_NODE", "node")
DSH_BIN = os.environ.get("DSH_BIN", "node_modules/@deepseek-ai/dsh/lib/bin.js")


class AcpProcess:
    def __init__(self, dsh_home, cwd, trace_path, stderr_path, extra_env=None, profile="acp"):
        self.dsh_home = dsh_home
        self.cwd = cwd
        self.trace_path = trace_path
        self.stderr_path = stderr_path
        self.extra_env = extra_env or {}
        self.profile = profile
        self.seq = 0
        self.next_id = 1
        self.queue = queue.Queue()
        self.stderr_tail = []
        self.closed = False
        self.trace_fp = open(trace_path, "w", encoding="utf-8")
        self.stderr_fp = open(stderr_path, "w", encoding="utf-8", errors="replace")
        env = dict(os.environ)
        env.update({
            "DSH_HOME": dsh_home,
            "DSH_TELEMETRY_DISABLED": "1",
        })
        env.update(self.extra_env)
        self.proc = subprocess.Popen(
            [DSH_NODE, DSH_BIN, "--profile", profile],
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._stdout_thread = threading.Thread(target=self._read_stdout, daemon=True)
        self._stderr_thread = threading.Thread(target=self._read_stderr, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _record(self, direction, obj):
        self.seq += 1
        entry = {"seq": self.seq, "ts": time.time(), "direction": direction, "msg": obj}
        self.trace_fp.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.trace_fp.flush()

    def _read_stdout(self):
        try:
            for line in self.proc.stdout:
                line = line.rstrip("\r\n")
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    self.trace_fp.write(json.dumps({"seq": -1, "ts": time.time(), "direction": "recv-unparsed", "raw": line}, ensure_ascii=False) + "\n")
                    self.trace_fp.flush()
                    continue
                self._record("recv", msg)
                self.queue.put(msg)
        finally:
            self.closed = True
            self.queue.put(None)

    def _read_stderr(self):
        for line in self.proc.stderr:
            self.stderr_fp.write(line)
            self.stderr_fp.flush()
            self.stderr_tail.append(line.rstrip("\r\n"))
            if len(self.stderr_tail) > 200:
                self.stderr_tail = self.stderr_tail[-200:]

    def send(self, obj):
        msg = {"jsonrpc": "2.0", **obj}
        self._record("send", msg)
        try:
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
        except OSError as exc:
            raise RuntimeError(f"failed to write to DSH stdin: {exc}")

    def request(self, method, params, timeout=120.0, incoming_handler=None):
        rid = self.next_id
        self.next_id += 1
        self.send({"id": rid, "method": method, "params": params})
        deadline = time.time() + timeout
        while True:
            if time.time() > deadline:
                raise TimeoutError(f"timeout waiting for response to {method} (id={rid})")
            try:
                msg = self.queue.get(timeout=1.0)
            except queue.Empty:
                if self.proc.poll() is not None and self.closed:
                    raise RuntimeError(f"DSH exited before answering {method}: exit={self.proc.returncode} stderr={self.stderr_tail[-5:]}")
                continue
            if msg is None:
                raise RuntimeError(f"DSH closed stdout before answering {method}: exit={self.proc.poll()} stderr={self.stderr_tail[-5:]}")
            if isinstance(msg, dict) and msg.get("id") == rid and "method" not in msg:
                if "error" in msg:
                    return {"__error__": msg["error"]}
                return msg.get("result", {})
            if incoming_handler is not None:
                incoming_handler(msg)
            else:
                self._default_incoming(msg)

    def _default_incoming(self, msg):
        if isinstance(msg, dict) and msg.get("method") and "id" in msg:
            self.send({"id": msg["id"], "error": {"code": -32601, "message": "not supported by test client"}})

    def notify(self, method, params):
        self.send({"method": method, "params": params})

    def respond(self, rid, result=None, error=None):
        payload = {"id": rid}
        if error is not None:
            payload["error"] = error
        else:
            payload["result"] = result if result is not None else {}
        self.send(payload)

    def close_stdin(self):
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except OSError:
            pass

    def terminate(self, timeout=10.0):
        self.close_stdin()
        try:
            self.proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            try:
                self.proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                pass
        try:
            self.trace_fp.close()
            self.stderr_fp.close()
        except OSError:
            pass
        return self.proc.returncode


def summarize_options(params):
    out = []
    for opt in params.get("options") or []:
        out.append({
            "optionId": opt.get("optionId"),
            "name": opt.get("name"),
            "kind": opt.get("kind"),
        })
    return out


def pick_option(params, decision):
    opts = params.get("options") or []
    if decision == "allow-once":
        want = "allow_once"
    elif decision == "reject-once":
        want = "reject_once"
    else:
        return None
    for opt in opts:
        if opt.get("kind") == want:
            return opt.get("optionId")
    return None


def observation_from_request(params, context_cache, context_mode):
    tc = params.get("toolCall") or {}
    call_id = tc.get("toolCallId")
    session_id = params.get("sessionId")
    obs = {
        "sessionId": session_id,
        "toolCall": tc,
        "toolCallId": call_id,
        "options": summarize_options(params),
        "has_meta": bool(params.get("_meta")),
        "meta": params.get("_meta"),
        "context_mode": context_mode,
    }
    if context_mode == "c1":
        cached = context_cache.get((session_id, call_id))
        obs["cached_tool_call"] = cached
        obs["c1_tool_name"] = cached.get("title") if cached else None
        obs["c1_raw_input"] = cached.get("rawInput") if cached else None
        obs["c1_association_ok"] = cached is not None
    else:
        obs["cached_tool_call"] = None
        obs["c1_tool_name"] = None
        obs["c1_raw_input"] = None
        obs["c1_association_ok"] = False
    meta = params.get("_meta") or {}
    dsh_meta = meta.get("dsh/approval") if isinstance(meta, dict) else None
    obs["request_title"] = tc.get("title")
    obs["request_tool_mode_meta"] = dsh_meta
    return obs


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
