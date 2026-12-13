"""Offline OpenAI-compatible fixture. Used only inside a disposable installation."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from threading import Thread
import time


@contextmanager
def local_provider(port=18093):
    token = secrets.token_urlsafe(48)
    calls = []
    name = "offline-test"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_payload(self, content, mime="application/json"):
            body = content if isinstance(content, bytes) else json.dumps(content).encode()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            if not secrets.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                self.send_error(401)
                return False
            return True

        def do_GET(self):
            if self.allowed():
                assert self.path == "/v1/models"
                calls.append("test")
                self.send_payload({"object": "list", "data": [{"id": name, "object": "model"}]})

        def do_POST(self):
            if not self.allowed():
                return
            assert self.path == "/v1/chat/completions"
            content = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.loads(content)
            assert token.encode() not in content
            assert "user" not in body and "trace" not in body and "metadata" not in body
            assert body["model"] == name
            calls.append("completion")
            msg = {"role": "assistant", "content": "Local response OK"}
            common = {"model": name, "created": int(time.time()), "id": "chatcmpl-local"}
            if body.get("stream"):
                events = [
                    {**common, "object": "chat.completion.chunk", "choices": [
                        {"index": 0, "delta": delta, "finish_reason": reason}
                    ]} for delta, reason in ((msg, None), ({}, "stop"))
                ]
                data = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
                self.send_payload((data + "data: [DONE]\n\n").encode(), "text/event-stream")
            else:
                self.send_payload({**common, "object": "chat.completion", "choices": [
                    {"index": 0, "message": msg, "finish_reason": "stop"},
                ], "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}})

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield name, token, calls
        finally:
            server.shutdown()
            thread.join(timeout=5)


def verify_provider(call):
    with local_provider() as (name, token, calls):
        auth = {"integration_name": "local_model", "auth_type": "api_key",
                "auth_data": {"api_key": token}}
        validation = call("POST", "/credentials/test-temporary", json=auth)
        assert validation["is_valid"] and calls == ["test"]
        credential = call("POST", "/credentials", 201, json={
            **auth, "display_name": "Offline " + secrets.token_hex(4), "make_default": True,
        })
        for result in (credential, call("GET", "/credentials"),
                       call("GET", "/credentials/" + credential["credential_id"])):
            assert token not in json.dumps(result)
        path = "/credentials/" + credential["credential_id"]
        assert call("POST", path + "/test")["is_valid"]
        stats = call("GET", path + "/usage", params={"start_date": "2020-01-01"})
        assert stats["successful_calls"] >= 1 and stats["action_breakdown"]["test_credential"] == 1
        print("Scoped credential verification and usage statistics OK", flush=True)
        model = {"integration_name": "local_model", "provider_id": "openai",
                 "model_id": name, "credential_id": credential["credential_id"]}
        for mode in ("assistant", "composer"):
            before = calls.count("completion")
            base = "/" + mode + "/chat"
            row = call("POST", base, json={"message": "Please reply briefly.", "llm": model})
            path = base + "/" + (row.get("chat_id") or row["composer_chat_id"])
            for _ in range(60):
                status = call("GET", path + "/status")
                if not status["is_running"]:
                    break
                time.sleep(0.5)
            result = call("GET", path)
            assert token not in json.dumps(result)
            assert "Local response OK" in json.dumps(result), mode + " result missing"
            assert calls.count("completion") > before
            print(mode + " local model and encrypted key round trip OK", flush=True)
