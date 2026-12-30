from types import SimpleNamespace

from app.api.routes import datasets as dataset_routes
from app.models.dashboard_export import DashboardExport
from app.models.report import Report


class ScalarResult:
    def __init__(self, values):
        self.values = values

    def all(self):
        return self.values


class FakeDatabase:
    def __init__(self, exports, dataset_id):
        self.exports = exports
        self.dataset_id = dataset_id
        self.statements = []
        self.deleted = []
        self.committed = False

    def scalars(self, statement):
        self.statements.append(statement)
        if len(self.statements) == 1:
            assert statement.column_descriptions[0]["entity"] is Report
            return ScalarResult([])

        assert statement.column_descriptions[0]["entity"] is DashboardExport
        sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
        assert f"dashboard_exports.dataset_id = {self.dataset_id}" in sql
        return ScalarResult(
            [export for export in self.exports if export.dataset_id == self.dataset_id]
        )

    def delete(self, record):
        self.deleted.append(record)

    def commit(self):
        self.committed = True

    def rollback(self):
        raise AssertionError("Unexpected rollback")


def test_deleting_dataset_removes_only_its_dashboard_exports(monkeypatch):
    user_id = 7
    dataset_id = 42
    dataset = SimpleNamespace(id=dataset_id, versions=[])
    user = SimpleNamespace(id=user_id, preferences={})
    related_export = DashboardExport(
        id=11,
        user_id=user_id,
        dataset_id=dataset_id,
        file_path="related.csv",
    )
    other_export = DashboardExport(
        id=12,
        user_id=user_id,
        dataset_id=99,
        file_path="unrelated.csv",
    )
    db = FakeDatabase([related_export, other_export], dataset_id)
    removed_files = []
    monkeypatch.setattr(
        dataset_routes, "get_owned_dataset", lambda *args: dataset
    )
    monkeypatch.setattr(
        dataset_routes, "delete_dashboard_export_file", removed_files.append
    )
    monkeypatch.setattr(dataset_routes, "delete_dataset_file", removed_files.append)
    monkeypatch.setattr(dataset_routes, "delete_report_file", removed_files.append)

    response = dataset_routes.delete_dataset(dataset_id, db, user)

    assert response.status_code == 204
    assert db.committed
    assert db.deleted == [dataset, related_export]
    assert removed_files == ["related.csv"]
