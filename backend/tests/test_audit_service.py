from unittest.mock import Mock

import pytest

from app.services.audit_service import record_audit_event


def test_audit_event_scrubs_sensitive_detail_keys():
    db = Mock()

    event = record_audit_event(
        db,
        action="dataset.upload",
        resource_type="dataset",
        actor_user_id=7,
        resource_id=12,
        ip="127.0.0.1",
        details={"file_type": "csv", "identity_number": "private", "nested": {"email": "private"}},
    )

    assert event.actor_user_id == 7
    assert event.resource_id == "12"
    assert event.ip == "127.0.0.1"
    assert event.details == {"file_type": "csv", "nested": {}}
    db.add.assert_called_once_with(event)


def test_audit_event_rejects_non_json_values():
    with pytest.raises(ValueError, match="JSON-safe"):
        record_audit_event(
            Mock(),
            action="dataset.upload",
            resource_type="dataset",
            details={"value": object()},
        )
