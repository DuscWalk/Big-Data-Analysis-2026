"""Temporal leakage, version integrity, publication and six real algorithms."""
import json
import io
from pathlib import Path
import tempfile
import unittest
import zipfile
from uuid import uuid4

import joblib
import numpy as np
from fastapi.testclient import TestClient

from movielens_agent.analysis.config import AnalysisConfig, AnalysisSelection
from movielens_agent.analysis.features import EventFeatures
from movielens_agent.analysis.results import AnalysisResult
from movielens_agent.analysis.sources import AnalysisSources
from movielens_agent.agent.settings import Settings
from movielens_agent.agent.service import AgentService
from movielens_agent.storage.catalog import DatasetCatalog
from agent_fixture import ScriptedModel, answer, call
from movielens_agent.api.app import create_app
from movielens_agent.contracts import ArtifactRef, ToolContext
from movielens_agent.governance.config import GovernanceConfig
from movielens_agent.jobs.worker import Worker
from movielens_agent.storage.tasks import TaskStore
from movielens_agent.storage.conversations import ConversationStore
from movielens_agent.tools.analysis import register_analysis_tools
from movielens_agent.tools.registry import ToolRegistry, ToolRejected
from movielens_agent.workflows.analysis import AnalysisWorkflow
from movielens_agent.workflows.governance import make_artifact


def fixture(directory):
    directory.mkdir()
    config = GovernanceConfig.read(Path("configs/governance/default.json"))
    source = {"dataset_ref": {"artifact_id": "test.raw", "version": "unit-fixture"}}
    users = [{"user_id": user, "gender": "F" if user % 2 else "M", "age_code": 18 if user % 3 else 35,
              "occupation_code": user % 5, "zip_code": "00000", "source_ref": source} for user in range(1, 15)]
    movies = [{"movie_id": movie, "title": f"Test {movie} (1999)", "genres": ["Drama" if movie % 2 else "Comedy", "Action"],
               "source_ref": source} for movie in range(1, 9)]
    ratings = []
    for user in range(1, 13):
        for event in range(24 + user):
            ratings.append({"user_id": user, "movie_id": 1 + (event * (1 + user % 2) + user) % 8,
                "rating": 5 if (user + event) % (2 + user % 3) else 2,
                "timestamp": config.split.train_end - 1000 + event * 10 + user, "source_ref": source})
        for stamp in (config.split.validation_end, config.split.validation_end + 1):
            ratings.append({"user_id": user, "movie_id": 1 + user % 8, "rating": 5 if user % 2 else 2,
                            "timestamp": stamp, "source_ref": source})
    paths = []
    for name, rows in (("users", users), ("movies", movies), ("ratings", ratings)):
        path = directory / (name + ".jsonl")
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        paths.append(path)
    summary = {"input_ref": source["dataset_ref"], "configuration": config.model_dump(mode="json"),
               "config_refs": config.refs(), "format": "jsonl", "encoding": "utf-8",
               "rows": {"users": len(users), "movies": len(movies), "ratings": len(ratings)},
               "splits": {"train": 366, "validation": 12, "test": 12},
               "split_materialization": "filter-by-timestamp", "usable_for_training": True}
    summary["implementation_sha256"] = "sha256-unit-fixture"
    summary["hdfs_directory"] = "/movielens/tasks/test-producer/dataset"
    manifest = make_artifact("test-producer", "cleaned", "cleaned_dataset", paths, summary)
    report = {"task_id": "test-producer", "cleaned_ref": manifest["ref"], "input_ref": summary["input_ref"],
              "configuration": summary["configuration"],
              "config_refs": summary["config_refs"], "after": {"splits": summary["splits"]}}
    for name, value in (("dataset-manifest.json", manifest), ("reference.json", manifest), ("quality.json", report)):
        (directory / name).write_text(json.dumps(value), encoding="utf-8")
    return ArtifactRef.model_validate(manifest["ref"])


class TemporalFeatureTests(unittest.TestCase):
    def test_current_same_second_and_future_labels_do_not_enter_features(self):
        users = {1: {"gender": "F", "age_code": 18, "occupation_code": 1}}
        movies = {1: {"genres": ["Drama"]}, 2: {"genres": ["Comedy"]}}
        events = np.array([[1, 1, 5, 100], [1, 2, 1, 100], [1, 1, 4, 101]])
        features = EventFeatures(users, movies, events)
        matrix = features.matrix(events, training=True)
        self.assertEqual(matrix[0, 0], 0)
        self.assertEqual(matrix[1, 0], 0)
        self.assertAlmostEqual(matrix[2, 1], 3.0)
        self.assertEqual(matrix[2, 4], 5.0)
        changed = events.copy()
        changed[2, 2] = 1
        other = EventFeatures(users, movies, changed).matrix(changed, training=True)
        np.testing.assert_array_equal(matrix, other)
        before = features.row(1, 1)
        features.matrix(np.array([[1, 1, 1, 200]]))
        self.assertEqual(before, features.row(1, 1))

    def test_dimension_and_threshold_cannot_be_ambiguous(self):
        with self.assertRaises(ValueError):
            AnalysisConfig(dimensions=2, variance_threshold=0.9)

    def test_unspecified_method_defaults_to_two_within_selected_task(self):
        ref = {"artifact_id":"fixture.cleaned", "version":"fixture-v1"}
        for task, algorithms in {"classification":["decision_tree","svm"],"clustering":["kmeans","dbscan"],"reduction":["pca","svd"]}.items():
            selected = AnalysisSelection(dataset_ref=ref, task_type=task)
            self.assertTrue(selected.automatic)
            self.assertEqual(selected.algorithms, algorithms)
        selected = AnalysisSelection(dataset_ref=ref, algorithms=["svm"])
        self.assertFalse(selected.automatic)
        self.assertEqual(selected.algorithms, ["svm"])


class AnalysisWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.ref = fixture(cls.root / "input")
        cls.db = cls.root / "catalog.sqlite3"
        cls.sources = AnalysisSources(cls.db)
        cls.sources.register(cls.root / "input/dataset-manifest.json", cls.root / "input/reference.json", cls.root / "input/quality.json")
        cls.store = TaskStore(cls.db)
        cls.registry = ToolRegistry()
        register_analysis_tools(cls.registry, cls.store)
        cls.context = ToolContext(session_id="analysis-test", call_id="test", request_id="run")
        cls.args = {"dataset_ref": cls.ref.model_dump(), "configuration": {"k": 3, "min_history": 2, "dimensions": 2,
            "algorithms": ["decision_tree", "svm", "kmeans", "dbscan", "pca", "svd"]}}
        receipt = cls.registry.call("analysis.run", cls.args, cls.context)
        if receipt.status != "accepted":
            raise AssertionError(receipt)
        cls.task = receipt.task_ref["task_id"]
        Worker(cls.store, {"analysis.v2": AnalysisWorkflow(cls.store, cls.root / "runs")}).run(once=True)
        task = cls.store.get(cls.task, cls.context.session_id)
        if task["status"] != "succeeded":
            raise AssertionError(task["error"])
        cls.chats = ConversationStore(cls.db)
        cls.chats.initialize()
        cls.chats.create_session("analysis test", cls.context.session_id)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def call(self, operation, **arguments):
        return self.registry.call(operation, {"task_id": self.task} | arguments, self.context)

    def test_real_fit_publishes_complete_report_models_and_six_query_tools(self):
        result = AnalysisResult(self.store, self.task, self.context.session_id)
        self.assertEqual(result.report["splits"], {"train": 366, "validation": 12, "test": 12})
        self.assertEqual(result.report["classification"]["decision_tree"]["parameters"]["criterion"], "entropy")
        self.assertEqual(result.report["profiles"]["eligible_users"], 12)
        self.assertEqual(result.report["profiles"]["excluded_users"], 2)
        for name in ("decision_tree", "svm"):
            value = self.call("classification." + name, user_id=1, movie_id=1)
            self.assertEqual(value.status, "completed")
            self.assertEqual(value.data["value"]["evaluation"]["test"]["rows"], 12)
            self.assertEqual(value.data["value"]["parameters"], result.report["classification"][name]["parameters"])
            self.assertGreater(value.data["value"]["resource_usage"]["model_file_bytes"], 0)
        self.assertEqual(self.call("classification.svm", user_id=1, movie_id=1).data["value"]["score_kind"], "decision_score")
        for operation in ("clustering.kmeans", "clustering.dbscan", "reduction.pca", "reduction.svd"):
            value = self.call(operation, user_ids=[1, 13, 999])
            self.assertEqual(value.status, "completed")
            self.assertEqual(len(value.data["value"]["items"]), 1)
            self.assertIn("model_ref", value.data["value"])
            self.assertIn("parameters", value.data["value"])
            self.assertIn("resource_usage", value.data["value"])
            self.assertEqual([v["status"] for v in value.data["value"]["unavailable"]], ["history_insufficient", "unknown_user"])
            if operation.startswith("reduction."):
                self.assertEqual(set(value.data["value"]["evaluation"]["clustering"]), {"kmeans"})
                self.assertIn("kmeans", value.data["value"]["original_clustering"])
                self.assertIn("coordinates", value.data["value"]["items"][0])
        for name in ("pca", "svd"):
            model = joblib.load(result.path(name + ".joblib"))
            profiles = np.load(result.path("profiles.npz"))
            np.testing.assert_allclose(model.transform(profiles[name + "_input"]), profiles[name], atol=1e-5)
            self.assertIn(name + ".svg", result.files)

    def test_request_idempotency_parameter_conflict_and_session_isolation(self):
        duplicate = self.registry.call("analysis.run", self.args, self.context)
        self.assertEqual(duplicate.task_ref["task_id"], self.task)
        conflict = self.registry.call("analysis.run", self.args | {"configuration": {"k": 4}}, self.context)
        self.assertEqual(conflict.error.code, "REQUEST_CONFLICT")
        other = ToolContext(session_id="another", call_id="other")
        result = self.registry.call("classification.svm", {"task_id": self.task, "user_id": 1, "movie_id": 1}, other)
        self.assertEqual(result.error.code, "ARTIFACT_NOT_FOUND")

    def test_unknown_ids_invalid_users_and_unfinished_tasks_never_return_predictions(self):
        self.assertEqual(self.call("classification.svm", user_id=999, movie_id=1).error.code, "UNKNOWN_ID")
        self.assertEqual(self.call("clustering.kmeans", user_ids=[1, 1]).error.code, "INVALID_USERS")
        task, _ = self.store.submit(self.context.session_id, "pending", "analysis.v2", {})
        value = self.registry.call("reduction.pca", {"task_id": task}, self.context)
        self.assertEqual(value.error.code, "ANALYSIS_NOT_READY")
        with self.store.connect() as conn:
            conn.execute("DELETE FROM tasks WHERE task_id=?", (task,))

    def test_model_tampering_and_changed_quality_report_are_rejected(self):
        result = AnalysisResult(self.store, self.task, self.context.session_id)
        path = result.path("svm.joblib")
        original = path.read_bytes()
        try:
            path.write_bytes(original + b"tampered")
            self.assertEqual(self.call("classification.svm", user_id=1, movie_id=1).error.code, "ARTIFACT_INVALID")
        finally:
            path.write_bytes(original)
        quality = self.root / "input/quality.json"
        original = quality.read_bytes()
        try:
            quality.write_bytes(original + b" ")
            with self.assertRaisesRegex(ValueError, "评估报告"):
                self.sources.get(self.ref)
        finally:
            quality.write_bytes(original)

    def test_api_report_queries_and_downloads_require_matching_session(self):
        conversations = ConversationStore(self.db)
        conversations.initialize()
        try:
            conversations.session(self.context.session_id)
        except KeyError:
            conversations.create_session("analysis test", self.context.session_id)
        settings = Settings(catalog=self.db)
        with TestClient(create_app(settings)) as client:
            base = "/api/v1/sessions/" + self.context.session_id
            self.assertEqual(client.get("/analysis").status_code, 200)
            response = client.get(base + "/tasks/" + self.task + "/analysis")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(str(self.root), response.text)
            prediction = client.post(base + "/analysis/query", json={"operation": "classification.svm",
                "arguments": {"task_id": self.task, "user_id": 1, "movie_id": 1}})
            self.assertEqual(prediction.status_code, 200)
            artifact = response.json()["artifact_ref"]
            download = base + "/artifacts/" + artifact["artifact_id"] + "/versions/" + artifact["version"] + "/download?file_name=pca.svg"
            self.assertEqual(client.get(download).status_code, 200)
            named = base + "/artifacts/" + artifact["artifact_id"] + "/versions/" + artifact["version"] + "/files/pca.svg"
            image = client.get(named + "?view=true")
            self.assertEqual(image.status_code, 200)
            self.assertEqual(image.headers["content-type"], "image/svg+xml")
            self.assertIn('inline; filename="pca.svg"', image.headers["content-disposition"])
            html_route = base + "/tasks/" + self.task + "/analysis/report.html"
            document = client.get(html_route)
            self.assertEqual(document.status_code, 200)
            self.assertIn("text/html", document.headers["content-type"])
            self.assertIn('inline; filename="movielens-report-', document.headers["content-disposition"])
            self.assertIn("data:image/svg+xml;base64,", document.text)
            self.assertIn("决策树", document.text)
            self.assertIn("代表性电影", document.text)
            self.assertIn("未验证内容", document.text)
            self.assertNotIn(str(self.root), document.text)
            self.assertIn('.html"', client.get(html_route + "?download=true").headers["content-disposition"])
            self.assertEqual(client.get("/api/v1/sessions/other-session/tasks/" + self.task + "/analysis/report.html").status_code, 404)
            visual = client.get(base + "/tasks/" + self.task + "/analysis/visualization?algorithm=pca&limit=1")
            self.assertEqual(visual.status_code, 200)
            self.assertEqual(visual.json()["total"], 12)
            self.assertTrue(visual.json()["has_more"])
            self.assertEqual(visual.json()["model_ref"], artifact)
            rows = AnalysisResult(self.store, self.task, self.context.session_id).rows()
            self.assertEqual(visual.json()["items"][0]["coordinates"], rows[0]["coordinates"]["pca"])
            self.assertEqual(client.get(base + "/tasks/" + self.task + "/analysis/visualization?algorithm=decision_tree").status_code, 422)
            self.assertEqual(client.get("/api/v1/sessions/other-session/tasks/" + self.task + "/analysis/visualization?algorithm=pca").status_code, 404)
            self.assertEqual(client.get(base + "/tasks").json()["items"][0]["workflow"], "analysis.v2")

    def agent(self, responses):
        settings = Settings(catalog=self.db, model_url="https://test.invalid/v1", model_name="fixture", model_api_key="unit-test")
        model = ScriptedModel(settings, responses)
        return AgentService(settings, self.chats, self.store, DatasetCatalog(self.db),
                            GovernanceConfig.read(Path("configs/governance/default.json")), model)

    def test_agent_selects_both_classifiers_but_cannot_invent_final_numbers(self):
        args = {"task_id": self.task, "user_id": 1, "movie_id": 1}
        agent = self.agent([call("classification_decision_tree", args), call("classification_svm", args),
                            answer("伪造准确率 100%，确定会喜欢")])
        value = agent.respond(self.context.session_id, uuid4().hex, "用两种分类器预测用户1电影1", self.task,
                              tool_evidence_required=True)
        self.assertEqual(value["response_origin"], "evidence_rendered")
        self.assertIn("决策树", value["content"])
        self.assertIn("SVM", value["content"])
        self.assertNotIn("100%", value["content"])
        self.assertNotIn("确定会喜欢", value["content"])
        self.assertEqual(value["validation"]["policy"], "registered-tool-facts-v1")
        self.assertEqual({item["value"]["algorithm"] for item in value["analysis_results"]}, {"decision_tree", "svm"})
        self.assertTrue(all("parameters" in item["value"] and "evaluation" in item["value"] and "model_ref" in item["value"] for item in value["analysis_results"]))

    def test_algorithm_selection_is_enforced_in_agent_and_tools(self):
        selection = {"dataset_ref": self.ref.model_dump(), "algorithms": ["decision_tree"]}
        agent = self.agent([call("classification_svm", {"task_id": self.task, "user_id": 1, "movie_id": 1}), answer("伪造预测")])
        result = agent.respond(self.context.session_id, uuid4().hex, "预测用户1对电影1", self.task,
                               analysis_selection=selection, tool_evidence_required=True)
        self.assertNotEqual(result["response_origin"], "evidence_rendered")
        self.assertNotIn("伪造预测", result["content"])
        names = {tool["function"]["name"] for tool in agent.model.requests[0]["tools"]}
        self.assertIn("classification_decision_tree", names)
        self.assertNotIn("classification_svm", names)
        context = self.context.model_copy(update={"selected_algorithms": ["decision_tree"], "selected_dataset": self.ref})
        value = self.registry.call("analysis.run", self.args, context)
        self.assertEqual(value.error.code, "ALGORITHM_NOT_SELECTED")
        value = self.registry.call("classification.svm", {"task_id": self.task,"user_id":1,"movie_id":1}, context)
        self.assertEqual(value.error.code, "ALGORITHM_NOT_SELECTED")

    def test_default_comparison_cannot_finish_after_only_one_algorithm(self):
        args = {"task_id":self.task,"user_id":1,"movie_id":1}
        selected = AnalysisSelection(dataset_ref=self.ref).model_dump(mode="json")
        agent = self.agent([call("classification_decision_tree",args),answer("结束"),call("classification_svm",args),answer("结束")])
        value = agent.respond(self.context.session_id, uuid4().hex, "预测用户1对电影1", self.task, analysis_selection=selected, tool_evidence_required=True)
        self.assertEqual(value["response_origin"], "evidence_rendered")
        self.assertIn("决策树",value["content"])
        self.assertIn("SVM",value["content"])
        self.assertEqual(len(agent.model.requests),4)

    def test_each_algorithm_can_train_without_running_the_other_algorithms(self):
        for algorithm in ("decision_tree", "svm", "kmeans", "dbscan", "pca", "svd"):
            with self.subTest(algorithm=algorithm):
                context = self.context.model_copy(update={"request_id": uuid4().hex})
                receipt = self.registry.call("analysis.run", {"dataset_ref":self.ref.model_dump(),
                    "configuration":{"algorithms":[algorithm],"k":3,"min_history":2}}, context)
                task = receipt.task_ref["task_id"]
                Worker(self.store,{"analysis.v2":AnalysisWorkflow(self.store,self.root/"runs")},only_registered=True).run_once()
                result = AnalysisResult(self.store,task,context.session_id)
                wanted = "classification" if algorithm in ("decision_tree","svm") else "clustering" if algorithm in ("kmeans","dbscan") else "reduction"
                self.assertEqual(set(result.report[wanted]),{algorithm})
                if wanted == "classification":
                    blocked = self.registry.call("analysis.report", {"task_id": task}, context.model_copy(update={"selected_algorithms": ["pca"]}))
                    self.assertEqual(blocked.status, "rejected")
                if wanted=="classification":
                    self.assertFalse(result.report["clustering"])
                    self.assertFalse(result.report["reduction"])
                    with self.assertRaises(ToolRejected):
                        result.visualization("pca")
                if wanted=="clustering":
                    self.assertFalse(result.report["classification"])
                    self.assertFalse(result.report["reduction"])

    def test_analysis_fact_question_without_tools_returns_incomplete_status(self):
        agent = self.agent([answer("模型准确率100%")])
        value = agent.respond(self.context.session_id, uuid4().hex, "准确率多少", self.task, tool_evidence_required=True)
        self.assertIn("未完成", value["content"])
        self.assertNotIn("100%", value["content"])

    def test_followup_limitations_only_describe_selected_method(self):
        context = self.context.model_copy(update={"selected_algorithms": ["pca"], "selected_dataset": self.ref})
        result = self.registry.call("analysis.report", {"task_id": self.task, "section": "limitations"}, context)
        self.assertEqual(result.status, "completed")
        rendered = self.registry.render("analysis.report", result.data)
        self.assertIn("解释方差", rendered)
        self.assertNotIn("SVM", rendered)
        self.assertNotIn("DBSCAN", rendered)

    def test_analysis_worker_leaves_governance_queue_untouched(self):
        task, _ = self.store.submit(self.context.session_id, uuid4().hex, "governance.v1", {})
        worker = Worker(self.store, {"analysis.v2": AnalysisWorkflow(self.store, self.root / "runs")}, only_registered=True)
        self.assertFalse(worker.run_once())
        self.assertEqual(self.store.get(task, self.context.session_id)["status"], "queued")
        with self.store.connect() as conn:
            conn.execute("DELETE FROM tasks WHERE task_id=?", (task,))

    def test_information_threshold_is_met_by_persisted_models(self):
        context = self.context.model_copy(update={"request_id": uuid4().hex})
        receipt = self.registry.call("analysis.run", {"dataset_ref": self.ref.model_dump(),
            "configuration": {"k": 3, "min_history": 2, "variance_threshold": 0.9, "algorithms": ["pca", "svd"]}}, context)
        task = receipt.task_ref["task_id"]
        Worker(self.store, {"analysis.v2": AnalysisWorkflow(self.store, self.root / "runs")}, only_registered=True).run_once()
        result = AnalysisResult(self.store, task, context.session_id)
        for name in ("pca", "svd"):
            model = joblib.load(result.path(name + ".joblib"))
            self.assertGreaterEqual(float(np.sum(model.explained_variance_ratio_)), 0.9)
            self.assertEqual(model.n_components, result.report["reduction"][name]["dimensions"])

    def test_missing_source_and_inconsistent_report_are_not_imported(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(AnalysisSources(Path(tmp) / "empty.sqlite3").list(), [])
            with self.assertRaisesRegex(ValueError, "数据不可用"):
                AnalysisSources(Path(tmp) / "empty.sqlite3").get(self.ref)
        quality = self.root / "input/quality.json"
        original = quality.read_bytes()
        try:
            value = json.loads(original)
            value["after"]["splits"]["train"] -= 1
            quality.write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "不一致"):
                self.sources.register(self.root / "input/dataset-manifest.json", self.root / "input/reference.json", quality)
        finally:
            quality.write_bytes(original)

    def test_archived_verification_summary_is_explicit_and_validated(self):
        manifest = json.loads((self.root / "input/dataset-manifest.json").read_text(encoding="utf-8"))
        summary = manifest["summary"]
        evidence = {"task_id": "test-producer", "cleaned_ref": self.ref.model_dump(), "input_ref": summary["input_ref"],
            "status": "succeeded", "producer_implementation_sha256": summary["implementation_sha256"],
            "config_refs": summary["config_refs"], "splits": {"configuration": summary["configuration"]["split"], "counts": summary["splits"]},
            "data_counts": {name: {"output": count} for name, count in summary["rows"].items()},
            "metrics": {name: {"before": 90, "after": 100} for name in ("Accurate", "Complete", "Consistent", "Unique", "Up-to-date")}}
        path = self.root / "archived-verification.json"
        path.write_text(json.dumps(evidence), encoding="utf-8")
        sources = AnalysisSources(self.root / "archive-catalog.sqlite3")
        result = sources.register(self.root / "input/dataset-manifest.json", self.root / "input/reference.json", path)
        self.assertEqual(result["quality_evidence_kind"], "archived_verification_summary")
        evidence["data_counts"]["ratings"]["output"] -= 1
        path.write_text(json.dumps(evidence), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不一致"):
            sources.register(self.root / "input/dataset-manifest.json", self.root / "input/reference.json", path)

    def test_data_only_zip_restores_only_the_exact_pinned_manifest_identity(self):
        from scripts.analysis.import_handoff_zip import prepare
        manifest = json.loads((self.root / "input/dataset-manifest.json").read_text(encoding="utf-8"))
        summary = manifest["summary"]
        reference = {"ref": manifest["ref"], "producer_task_id": "test-producer", "input_ref": summary["input_ref"],
            "config_refs": summary["config_refs"], "time_boundaries": summary["configuration"]["split"],
            "files": manifest["files"], "rows": summary["rows"], "splits": summary["splits"]}
        ref_path = self.root / "zip-reference.json"
        ref_path.write_text(json.dumps(reference), encoding="utf-8")
        evidence_path = self.root / "zip-evidence.json"
        evidence_path.write_text(json.dumps({"task_id": "test-producer", "cleaned_ref": self.ref.model_dump(),
            "producer_implementation_sha256": summary["implementation_sha256"]}), encoding="utf-8")
        archive = self.root / "data.zip"
        with zipfile.ZipFile(archive, "w") as stream:
            for file in manifest["files"]:
                stream.write(file["path"], file["name"])
        target = prepare(archive, self.root / "portable", ref_path, evidence_path, "configs/governance/default.json")
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["ref"], self.ref.model_dump())
        with zipfile.ZipFile(archive, "w") as stream:
            for file in manifest["files"]:
                raw = Path(file["path"]).read_bytes()
                stream.writestr(file["name"], b"x" + raw[1:] if file["name"] == "ratings.jsonl" else raw)
        with self.assertRaisesRegex(ValueError, "固定交接版本不同"):
            prepare(archive, self.root / "tampered", ref_path, evidence_path, "configs/governance/default.json")

    def test_agent_attachment_upload_verifies_content_and_rejects_zip_paths(self):
        def archive(names, tamper=False):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
                for name in names:
                    raw = (self.root / "input" / name).read_bytes()
                    package.writestr(name, b"x" + raw[1:] if tamper and name == "ratings.jsonl" else raw)
            return buffer.getvalue()
        tables = ["users.jsonl", "movies.jsonl", "ratings.jsonl"]
        with TestClient(create_app(Settings(catalog=self.db))) as client:
            base = "/api/v1/sessions/" + self.context.session_id + "/analysis"
            demo = self.db.parent / "demos" / "iteration-02" / "missing-ratings.zip"
            demo.parent.mkdir(parents=True, exist_ok=True)
            demo.write_bytes(archive(tables[:2]))
            self.assertEqual(client.get("/api/v1/analysis/failure-demos").json()["items"][0]["demo_id"], "missing-ratings")
            self.assertEqual(client.get("/api/v1/analysis/failure-demos/missing-ratings/download").content, demo.read_bytes())
            self.assertEqual(client.get("/api/v1/analysis/failure-demos/other/download").status_code, 404)
            attached = client.post(base + "/attachments", json={"dataset_ref": self.ref.model_dump()})
            self.assertEqual(attached.status_code, 200)
            self.assertEqual(attached.json()["dataset_ref"], self.ref.model_dump())
            uploaded = client.post(base + "/uploads", content=archive(tables), headers={"Content-Type": "application/zip"})
            self.assertEqual(uploaded.status_code, 200)
            self.assertEqual(uploaded.json()["dataset_ref"], self.ref.model_dump())
            changed = client.post(base + "/uploads", content=archive(tables, tamper=True))
            self.assertEqual(changed.status_code, 422)
            self.assertEqual(changed.json()["detail"]["code"], "DATA_VERSION_MISMATCH")
            before = len(client.get("/api/v1/sessions/" + self.context.session_id + "/tasks").json()["items"])
            missing = client.post(base + "/uploads", content=archive(tables[:2]))
            self.assertEqual(missing.json()["detail"]["code"], "DATA_MISSING")
            self.assertIn("ratings.jsonl", missing.json()["detail"]["message"])
            self.assertEqual(client.get(base + "/attachment").json()["attachment"]["status"], "rejected")
            blocked = client.post(base, json={"request_id": uuid4().hex, "dataset_ref": self.ref.model_dump()})
            self.assertEqual(blocked.status_code, 409)
            blocked_chat = client.post("/api/v1/sessions/" + self.context.session_id + "/messages", json={"request_id":uuid4().hex,"content":"运行分类"})
            self.assertEqual(blocked_chat.status_code, 409)
            self.assertEqual(len(client.get("/api/v1/sessions/" + self.context.session_id + "/tasks").json()["items"]), before)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as package:
                package.writestr("../users.jsonl", b"{}")
            self.assertEqual(client.post(base + "/uploads", content=buffer.getvalue()).status_code, 422)
            self.assertEqual(client.post("/api/v1/sessions/missing/analysis/uploads", content=archive(tables)).status_code, 404)
            fixed = client.post(base + "/attachments", json={"dataset_ref": self.ref.model_dump()})
            self.assertEqual(fixed.status_code, 200)
            self.assertEqual(client.get(base + "/attachment").json()["attachment"]["status"], "ready")
        # A complete handoff is portable even when this server has no prior source.
        empty_db = self.root / "upload-catalog.sqlite3"
        chats = ConversationStore(empty_db); chats.initialize(); chats.create_session("upload", "upload-session")
        with TestClient(create_app(Settings(catalog=empty_db))) as client:
            response = client.post("/api/v1/sessions/upload-session/analysis/uploads",
                content=archive(tables + ["dataset-manifest.json", "quality.json"]))
            self.assertEqual(response.status_code, 200)
            source = AnalysisSources(empty_db).get(self.ref)
            self.assertIn("uploads", source["manifest_path"])
            self.assertEqual(len(list(Path(source["manifest_path"]).parent.glob("*.jsonl"))), 3)


if __name__ == "__main__":
    unittest.main()
