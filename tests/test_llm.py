"""Regression test for BUG-09: a model that drops the connection mid-answer must not turn into HTTP 500."""
import socket
import threading
from datetime import date

import pytest

from assistant import llm
from assistant.service import Session, process_request


@pytest.fixture
def dropping_model(monkeypatch):
    """A fake Ollama that reads the request, then closes the connection without answering."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    stop = threading.Event()

    def serve():
        sock.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except (TimeoutError, socket.timeout):
                continue
            except OSError:  # the fixture closed the socket while accept() waited
                return
            conn.recv(65536)
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setenv("OLLAMA_HOST", f"http://127.0.0.1:{sock.getsockname()[1]}")
    yield llm.OllamaProvider()
    stop.set()
    sock.close()


def test_dropped_connection_is_a_model_error(dropping_model):
    with pytest.raises(llm.LLMError):
        dropping_model.complete_json("system", "user", timeout=5)


def test_dropped_connection_falls_back_to_rules(dropping_model):
    message = "hôm nay phải hoàn thành bài tập mà thầy giao từ buổi trước liên quan tới đồ thị và cây nhị phân"
    reply = process_request(message, Session(), today=date(2026, 10, 26), provider=dropping_model)
    assert reply["intent"]
    assert all(t["source"] != "llm" for t in reply["tasks"])
