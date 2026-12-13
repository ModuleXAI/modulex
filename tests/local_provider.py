"""Offline OpenAI-compatible fixture. Used only inside a disposable installation."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from threading import Thread
import time


@contextmanager
def local_provider(port=18093, *, tool_calls=None):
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
            messages = body["messages"]
            if messages[0]["content"] == "Check the first prompt.":
                assert messages[-1] == {"role": "user", "content": "Read the sample."}
                calls.append("llm-prompt")
            elif messages[0]["content"] == "Check the second prompt.":
                assert messages[-1] == {"role": "user", "content": "Review Local response OK"}
                calls.append("agent-prompt")
            calls.append("completion")
            finish = "stop"
            msg = {"role": "assistant", "content": "Local response OK"}
            if tool_calls:
                name_to_call, arguments = tool_calls.pop(0)
                bound = {item["function"]["name"] for item in body.get("tools", []) if "function" in item}
                assert name_to_call in bound
                if name_to_call == "enter_build_mode":
                    assert "apply_workflow_edit" not in bound
                calls.append(name_to_call)
                action = {"id": "call_local_" + str(len(calls)), "type": "function",
                          "function": {"name": name_to_call, "arguments": json.dumps(arguments)}}
                if body.get("stream"):
                    action["index"] = 0
                msg = {"role": "assistant", "content": None, "tool_calls": [action]}
                finish = "tool_calls"
            common = {"model": name, "created": int(time.time()), "id": "chatcmpl-local"}
            if body.get("stream"):
                events = [
                    {**common, "object": "chat.completion.chunk", "choices": [
                        {"index": 0, "delta": delta, "finish_reason": reason}
                    ]} for delta, reason in ((msg, None), ({}, finish))
                ]
                data = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
                self.send_payload((data + "data: [DONE]\n\n").encode(), "text/event-stream")
            else:
                self.send_payload({**common, "object": "chat.completion", "choices": [
                    {"index": 0, "message": msg, "finish_reason": finish},
                ], "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}})

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield name, token, calls
        finally:
            server.shutdown()
            thread.join(timeout=5)


def verify_model_nodes(call, model, calls, token):
    """Validate authored prompts after a database round trip and a worker deployment."""
    graph = {
        "metadata": {"name": "Offline prompts " + secrets.token_hex(4), "version": "1.0.0"},
        "state_schema": {"fields": {}},
        "nodes": [
            {"id": "chat", "type": "llm", "x": 230, "y": 100,
             "llm_config": {"llm": model, "system_prompt": "Check the first prompt.",
                            "user_prompt": "Read the sample."}},
            {"id": "review", "type": "agent", "x": 500, "y": 100,
             "agent_config": {"llm": model, "system_prompt": "Check the second prompt.",
                              "user_prompt": "Review {{chat}}", "tools": []}},
            {"id": "answer", "type": "response", "x": 780, "y": 100,
             "response_config": {"body": {"result": "{{review}}"}}},
        ],
        "edges": [{"source": "__start__", "target": "chat"},
                  {"source": "chat", "target": "review"}, {"source": "review", "target": "answer"}],
    }
    flow = call("POST", "/workflows", 201, json={"workflow_schema": graph})
    call("POST", "/workflows/" + flow["id"] + "/deploy", json={})
    job = call("POST", "/workflows/run", json={
        "workflow_id": flow["id"], "input": {}, "config": {}, "ephemeral": True,
    })
    for _ in range(60):
        rows = call("GET", "/workflow-runs", params={"workflow_id": flow["id"]})["runs"]
        run = next((item for item in rows if item["run_id"] == job["run_id"]), None)
        if run and run["status"] == "succeeded":
            result = call("GET", "/workflow-runs/" + run["id"])
            assert token not in json.dumps(result)
            assert result["output_summary"]["output"]["answer"]["body"]["result"] == "Local response OK"
            assert [c for c in calls if c.endswith("-prompt")] == ["llm-prompt", "agent-prompt"]
            print("Deployed LLM and Agent prompts, reference and response OK", flush=True)
            return flow["id"]
        assert not run or run["status"] != "failed"
        time.sleep(0.5)
    raise AssertionError("Model workflow did not finish")


def verify_provider(call):
    tool_calls = []
    with local_provider(tool_calls=tool_calls) as (name, token, calls):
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
        workflow_id = verify_model_nodes(call, model, calls, token)
        for mode in ("assistant", "composer"):
            before = calls.count("completion")
            base = "/" + mode + "/chat"
            body = {"message": "Please reply briefly.", "llm": model}
            if mode == "composer":
                body.update(workflow_id=workflow_id, message="Edit both prompts only.")
                tool_calls.extend([
                    ("enter_build_mode", {"reason": "Edit the two prompts."}),
                    ("apply_workflow_edit", {"operations": [
                        {"op": "update_node", "id": "chat", "config": {"user_prompt": "New wording."}},
                        {"op": "update_node", "id": "review", "config": {"prompt_template": "Read {{chat}}"}},
                    ]}),
                ])
            row = call("POST", base, json=body)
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
        assert not tool_calls and "apply_workflow_edit" in calls
        saved = call("GET", "/workflows/" + workflow_id)["workflow_schema"]
        assert token not in json.dumps(saved)
        chat = next(node for node in saved["nodes"] if node["id"] == "chat")
        config = chat["config"]["llm_config"]
        assert config["user_prompt"] == "New wording."
        assert config["llm"]["credential_id"] == model["credential_id"]
        assert config["system_prompt"] == "Check the first prompt."
        agent = next(node for node in saved["nodes"] if node["id"] == "review")["config"]["agent_config"]
        assert agent["user_prompt"] == agent["prompt_template"] == "Read {{chat}}"
        print("Composer edited current and legacy prompts and preserved the credential reference", flush=True)
