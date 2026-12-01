"""Browser protocol fixture: real registered models, scripted planner, no LLM.

This is explicitly a test substitute. Never use it to claim a live model passed.
It copies the local catalog and never changes production model settings.
"""
import json
from pathlib import Path
import re
import sqlite3

import uvicorn
from movielens_agent.agent.model import CompatibleModel
from movielens_agent.agent.settings import Settings
from movielens_agent.api.app import create_app


class ProtocolPlanner(CompatibleModel):
    def complete(self, payload):
        context = json.loads(payload["messages"][0]["content"].split("可信项目上下文：\n", 1)[1])
        messages = payload["messages"]
        start = max(i for i, message in enumerate(messages) if message["role"] == "user")
        question = messages[start]["content"]
        called = {call["function"]["name"] for message in messages[start:] for call in message.get("tool_calls", [])}
        algorithms = context["analysis_selection"]["algorithms"]
        selected = context["analysis_selection"]["dataset_ref"]
        models = [model for model in context["available_analysis_models"] if model["dataset_ref"] == selected]
        task = next(model["task_id"] for model in models if all(a in model["algorithms"] for a in algorithms))
        user = re.search(r"用户\s*(\d+)", question)
        movie = re.search(r"电影\s*(\d+)", question)
        if "局限" in question and not user:
            desired = [("analysis_report", {"task_id": task, "section": "limitations"})]
        else:
            desired = []
            for algorithm in algorithms:
                group = "classification" if algorithm in ("decision_tree", "svm") else "clustering" if algorithm in ("kmeans", "dbscan") else "reduction"
                args = {"task_id": task}
                if group == "classification":
                    args.update(user_id=int(user[1]) if user else 670, movie_id=int(movie[1]) if movie else 11)
                else:
                    args.update(user_ids=[int(user[1])] if user else None, limit=30)
                desired.append((group + "_" + algorithm, args))
        for name, args in desired:
            if name not in called:
                return {"message": {"role": "assistant", "content": "", "tool_calls": [{"id": "fixture-" + name,
                    "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}, "usage": {}}
        return {"message": {"role": "assistant", "content": "协议替身结束语，数值必须由工具结果生成。"}, "usage": {}}


if __name__ == "__main__":
    target = Path("var/verification/iteration-02/agent-protocol.sqlite3")
    if target.exists():
        raise SystemExit("Fixture catalog already exists; preserve evidence and choose a fresh test path.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect("var/catalog.sqlite3") as source, sqlite3.connect(target) as copied:
        source.backup(copied)
    settings = Settings(catalog=target, model_url="https://protocol-fixture.invalid/v1",
                        model_name="protocol-test-substitute", model_api_key="test-only-not-a-real-key")
    uvicorn.run(create_app(settings, ProtocolPlanner(settings)), host="127.0.0.1", port=8766, access_log=False)
