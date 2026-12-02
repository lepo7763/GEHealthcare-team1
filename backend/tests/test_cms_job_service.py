from unittest.mock import Mock

import pytest

from kubernetes.client.exceptions import ApiException
from app.cms.job_service import delete_cms_job

from app.cms.job_service import (
    build_cms_job,
    submit_cms_job,
)


def test_build_cms_job():
    job = build_cms_job(
        "2026-12-01T14:00:00.000",
        "2026-12-01T14:15:00.000",
    )

    assert job.metadata.namespace == "iomt-integration"
    assert job.metadata.generate_name == "cms-diagnostics-"

    container = job.spec.template.spec.containers[0]

    assert container.image == "iomt-cms-worker:dev"
    assert container.security_context is None

    pod_spec = job.spec.template.spec

    assert pod_spec.automount_service_account_token is False
    assert pod_spec.host_pid is None


def test_submit_cms_job():
    batch_api = Mock()

    batch_api.create_namespaced_job.return_value.metadata.name = (
        "cms-diagnostics-test123"
    )

    job_name = submit_cms_job(
        batch_api=batch_api,
        start_datetime="2026-12-01T14:00:00.000",
        end_datetime="2026-12-01T14:15:00.000",
    )

    assert job_name == "cms-diagnostics-test123"

    batch_api.create_namespaced_job.assert_called_once()

    kwargs = batch_api.create_namespaced_job.call_args.kwargs

    assert kwargs["namespace"] == "iomt-integration"
    assert kwargs["body"].kind == "Job"

def test_delete_cms_job():
    batch_api = Mock()

    delete_cms_job(
        batch_api,
        "cms-diagnostics-test123",
    )

    batch_api.delete_namespaced_job.assert_called_once_with(
        name="cms-diagnostics-test123",
        namespace="iomt-integration",
        propagation_policy="Foreground",
        _request_timeout=10,
    )


def test_delete_cms_job_already_deleted():
    batch_api = Mock()

    batch_api.delete_namespaced_job.side_effect = ApiException(
        status=404
    )

    # An already-deleted Job should not cause an error.
    delete_cms_job(
        batch_api,
        "cms-diagnostics-test123",
    )


def test_delete_cms_job_permission_error():
    batch_api = Mock()

    batch_api.delete_namespaced_job.side_effect = ApiException(
        status=403
    )

    # Unexpected Kubernetes failures must be reported.
    with pytest.raises(ApiException):
        delete_cms_job(
            batch_api,
            "cms-diagnostics-test123",
        )

def test_build_cms_cleanup_job():
    from app.cms.job_service import build_cms_cleanup_job

    job = build_cms_cleanup_job(
        "SerialUnknown_test.zip"
    )

    container = job.spec.template.spec.containers[0]

    assert job.metadata.generate_name == "cms-snapshot-cleanup-"

    assert job.metadata.labels["app"] == "cms-snapshot-cleanup"

    assert container.name == "cms-cleanup"

    assert container.command == [
        "python3",
        "-m",
        "app.cms.cleanup_worker",
    ]

    assert container.resources.limits["memory"] == "128Mi"

    assert (
        job.spec.template.spec.automount_service_account_token
        is False
    )

    assert job.spec.backoff_limit == 0

def test_submit_cms_cleanup_job():
    from unittest.mock import Mock
    from app.cms.job_service import submit_cms_cleanup_job

    batch_api = Mock()

    batch_api.create_namespaced_job.return_value.metadata.name = (
        "cms-snapshot-cleanup-test123"
    )

    result = submit_cms_cleanup_job(
        batch_api,
        "SerialUnknown_test.zip",
    )

    assert result == "cms-snapshot-cleanup-test123"

    batch_api.create_namespaced_job.assert_called_once()

    kwargs = batch_api.create_namespaced_job.call_args.kwargs

    assert kwargs["namespace"] == "iomt-integration"
    assert kwargs["body"].metadata.labels["app"] == (
        "cms-snapshot-cleanup"
    )