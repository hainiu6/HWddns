"""Shared configuration and panel checks for the desktop launchers."""

import os
import queue
import secrets
import socket
import threading
import time
import traceback
import urllib.error
import urllib.request

from cryptography.fernet import Fernet


def configure(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    defaults = {
        "ADMIN_PASSWORD": "Qwer1234",
        "APP_SECRET": secrets.token_urlsafe(48),
        "DATA_KEY": Fernet.generate_key().decode(),
        "TZ": "Asia/Shanghai",
        "PORT": "6006",
        "HOST": "0.0.0.0",
    }
    try:
        with path.open("x", encoding="utf-8") as out:
            for key, value in defaults.items():
                out.write(f"{key}={value}\n")
    except FileExistsError:
        pass
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key in defaults:
            values[key] = value.strip()
    for key in ("ADMIN_PASSWORD", "APP_SECRET", "DATA_KEY"):
        if not values.get(key):
            raise ValueError(f"配置文件缺少 {key}: {path}")
    for key, value in values.items():
        os.environ[key] = value
    data = path.parent / "data"
    data.mkdir(exist_ok=True)
    os.environ["DATA_DIR"] = str(data)
    port = int(values.get("PORT", "6006"))
    if not 1 <= port <= 65535:
        raise ValueError("PORT 必须在 1 到 65535 之间")
    host = values.get("HOST", "0.0.0.0")
    if host not in ("0.0.0.0", "127.0.0.1"):
        raise ValueError("HOST 只能设置为 0.0.0.0 或 127.0.0.1")
    return path, port, host


def is_running(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=0.3) as response:
            return response.read(64) == b"HWddns ok"
    except (OSError, urllib.error.URLError):
        return False


def verify_panel(host):
    import app
    client = app.app.test_client()
    assert client.get("/health").data == b"HWddns ok"
    assert client.post("/login", data={"password": os.environ["ADMIN_PASSWORD"]}).status_code == 302
    with client.session_transaction() as user_session:
        user_session["authenticated"] = True
        user_session["csrf"] = "test"
    assert client.get("/").status_code == 200
    assert client.get("/tasks/probe/new").status_code == 200
    assert client.get("/ip-check").status_code == 200
    with client.session_transaction() as user_session:
        assert user_session.permanent
    with socket.socket() as target:
        target.bind(("127.0.0.1", 0))
        target.listen(1)
        target.settimeout(3)
        result = client.post("/ip-check", data={"csrf": "test", "ip": "127.0.0.1",
                                               "port": str(target.getsockname()[1])})
        assert 'class="result-status up"' in result.get_data(as_text=True)
        # Drain the first connection before checking the same listening port again.
        connection, _ = target.accept()
        connection.close()
        port_range = str(target.getsockname()[1])
        result = client.post("/ip-check", data={"csrf": "test", "mode": "range",
                                               "ip": "127.0.0.1", "ports": f"{port_range}-{port_range}"})
        assert "1 / 1" in result.get_data(as_text=True)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    errors = queue.Queue()

    def run_backend():
        try:
            app.start_server(host=host, port=port)
        except Exception:
            errors.put(traceback.format_exc())

    threading.Thread(target=run_backend, daemon=True).start()
    for _ in range(50):
        if not errors.empty():
            raise RuntimeError(errors.get_nowait())
        if is_running(port):
            return
        time.sleep(0.2)
    raise RuntimeError("服务未在 10 秒内启动")
