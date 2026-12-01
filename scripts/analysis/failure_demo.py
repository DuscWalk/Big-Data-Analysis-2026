"""Create a real rejected upload: missing ratings, zero analysis jobs."""
import argparse
import json
from pathlib import Path
import zipfile

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--archive", type=Path, default=Path("data.zip"))
    parser.add_argument("--output", type=Path, default=Path("var/demos/iteration-02"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    broken = args.output / "missing-ratings.zip"
    with zipfile.ZipFile(args.archive) as source, zipfile.ZipFile(broken, "w", zipfile.ZIP_DEFLATED) as target:
        for name in ("users.jsonl", "movies.jsonl"):
            target.writestr(name, source.read(name))
    with httpx.Client(timeout=30) as client:
        response = client.post(args.url + "/api/v1/sessions", json={"title": "失败演示：缺少评分数据"})
        response.raise_for_status()
        session = response.json()["session_id"]
        base = args.url + "/api/v1/sessions/" + session
        response = client.post(base + "/analysis/uploads", content=broken.read_bytes(), headers={"Content-Type": "application/zip"})
        tasks = client.get(base + "/tasks").json()["items"]
        if response.status_code != 422 or response.json().get("detail", {}).get("code") != "DATA_MISSING" or tasks:
            raise RuntimeError("Failure demo did not stop at the required data boundary.")
        result = {"url": args.url + "/?session=" + session, "session_id": session,
                  "archive": str(broken.resolve()), "http_status": response.status_code,
                  "error": response.json()["detail"], "analysis_tasks": len(tasks)}
        (args.output / "failure-demo.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
