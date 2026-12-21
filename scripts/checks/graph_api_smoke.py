"""Read the published iteration-three bundle through registered API endpoints."""
from pathlib import Path

from movielens_agent.agent.settings import Settings
from movielens_agent.api.app import GraphQuery, create_app


def endpoint(app, path):
    return next(route.endpoint for route in app.routes if getattr(route, "path", None) == path)


def main():
    app = create_app(Settings(catalog=Path("var/catalog.sqlite3")))
    base = "/api/v1/sessions/{session_id}"
    task_id = "b7966be2981c438081000799752e82e9"
    report = endpoint(app, base + "/tasks/{task_id}/graph")("iteration-03-prep", task_id)
    print("report", report["report"]["fact_graph"]["nodes"])
    query = endpoint(app, base + "/graph/query")("iteration-03-prep", GraphQuery(
        operation="recommendation.uucf",
        arguments={"task_id": task_id, "user_id": 670, "limit": 3},
    ))
    query_value = query["data"]["value"]
    assert query_value["user_profile"]["training_ratings"] > 0
    assert query_value["items"] and query_value["items"][0]["contributors"]
    print("query", [item["movie_id"] for item in query_value["items"]])
    subgraph = endpoint(app, base + "/graph/query")("iteration-03-prep", GraphQuery(
        operation="graph.subgraph",
        arguments={"task_id": task_id, "algorithm": "modularity", "user_id": 670, "limit": 8},
    ))
    value = subgraph["data"]["value"]
    print("subgraph", value["community"], len(value["nodes"]), len(value["edges"]))
    overview = endpoint(app, base + "/graph/query")("iteration-03-prep", GraphQuery(
        operation="graph.community_overview",
        arguments={"task_id": task_id, "algorithm": "modularity",
                   "community_limit": 8, "nodes_per_community": 5},
    ))
    value = overview["data"]["value"]
    assert value["summaries"] and value["nodes"] and value["edges"]
    print("overview", value["total_communities"], len(value["nodes"]), len(value["edges"]))
    static = Path("src/movielens_agent/web/graph-workbench.js")
    print("static", static.is_file(), static.stat().st_size)


if __name__ == "__main__":
    main()
