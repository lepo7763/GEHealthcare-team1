"""Create temporary Kubernetes Jobs for CMS snapshot collection."""

from kubernetes import client
from kubernetes.client.exceptions import ApiException

from app.cms.service import DEFAULT_CMS_URL


DIAGNOSTICS_NAMESPACE = "iomt-integration"
CMS_WORKER_IMAGE = "iomt-cms-worker:dev"


def build_cms_job(
    start_datetime: str,
    end_datetime: str,
) -> client.V1Job:
    """Build a CMS collection Job without submitting it."""

    if not start_datetime or not end_datetime:
        raise ValueError("CMS start and end times are required")

    labels = {"app": "cms-diagnostics"}

    container = client.V1Container(
        name="cms-worker",
        image=CMS_WORKER_IMAGE,
        image_pull_policy="IfNotPresent",
        env=[
            client.V1EnvVar(
                name="CMS_START_DATETIME",
                value=start_datetime,
            ),
            client.V1EnvVar(
                name="CMS_END_DATETIME",
                value=end_datetime,
            ),
            client.V1EnvVar(
                name="CMS_API_URL",
                value=DEFAULT_CMS_URL,
            ),
            client.V1EnvVar(
                name="CMS_ARTIFACT_DIR",
                value="/artifacts",
            ),
            client.V1EnvVar(
                name="CMS_COLLECT_GRACE_SECONDS",
                value="360",
            ),
        ],
        resources=client.V1ResourceRequirements(
            requests={
                "cpu": "100m",
                "memory": "256Mi",
            },
            limits={
                "cpu": "500m",
                "memory": "1Gi",
            },
        ),
        volume_mounts=[
            client.V1VolumeMount(
                name="artifacts",
                mount_path="/artifacts",
            ),
        ],
    )

    pod_spec = client.V1PodSpec(
        restart_policy="Never",
        automount_service_account_token=False,
        security_context=client.V1PodSecurityContext(
            run_as_non_root=True,
            run_as_user=10001,
            run_as_group=10001,
            fs_group=10001,
        ),
        containers=[container],
        volumes=[
            client.V1Volume(
                name="artifacts",
                empty_dir=client.V1EmptyDirVolumeSource(),
            ),
        ],
        termination_grace_period_seconds = 120,
    )

    return client.V1Job(
        api_version="batch/v1",
        kind="Job",
        metadata=client.V1ObjectMeta(
            generate_name="cms-diagnostics-",
            namespace=DIAGNOSTICS_NAMESPACE,
            labels=labels,
        ),
        spec=client.V1JobSpec(
            backoff_limit=0,
            active_deadline_seconds=1200,
            ttl_seconds_after_finished=600,
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(labels=labels),
                spec=pod_spec,
            ),
        ),
    )

def submit_cms_job(
    batch_api: client.BatchV1Api,
    start_datetime: str,
    end_datetime: str,
) -> str:
    """Submit a CMS collection Job and return its name."""

    job = build_cms_job(
        start_datetime=start_datetime,
        end_datetime=end_datetime,
    )

    created_job = batch_api.create_namespaced_job(
        namespace=DIAGNOSTICS_NAMESPACE,
        body=job,
        _request_timeout=10,
    )

    return created_job.metadata.name

def delete_cms_job(
    batch_api: client.BatchV1Api,
    job_name: str,
) -> None:
    """Request deletion of a CMS Job and its associated Pods."""

    if not job_name:
        raise ValueError("CMS Job name is required")

    try:
        batch_api.delete_namespaced_job(
            name=job_name,
            namespace=DIAGNOSTICS_NAMESPACE,
            propagation_policy="Foreground",
            _request_timeout=10,
        )

    except ApiException as exc:
        if exc.status != 404:
            raise

def build_cms_cleanup_job(filename: str) -> client.V1Job:
    """Build a Kubernetes Job that deletes one CMS snapshot."""

    from app.cms.pending_cleanup import validate_snapshot_name

    validate_snapshot_name(filename)

    labels = {"app": "cms-snapshot-cleanup"}

    container = client.V1Container(
        name="cms-cleanup",
        image=CMS_WORKER_IMAGE,
        image_pull_policy="IfNotPresent",

        # Override the normal collection worker entry point.
        command=[
            "python3",
            "-m",
            "app.cms.cleanup_worker",
        ],

        env=[
            client.V1EnvVar(
                name="CMS_SNAPSHOT_FILENAME",
                value=filename,
            ),
            client.V1EnvVar(
                name="CMS_API_URL",
                value=DEFAULT_CMS_URL,
            ),
        ],

        resources=client.V1ResourceRequirements(
            requests={
                "cpu": "50m",
                "memory": "64Mi",
            },
            limits={
                "cpu": "200m",
                "memory": "128Mi",
            },
        ),
    )

    pod_spec = client.V1PodSpec(
        restart_policy="Never",
        automount_service_account_token=False,
        termination_grace_period_seconds=30,
        security_context=client.V1PodSecurityContext(
            run_as_non_root=True,
            run_as_user=10001,
            run_as_group=10001,
        ),
        containers=[container],
    )

    return client.V1Job(
        api_version="batch/v1",
        kind="Job",
        metadata=client.V1ObjectMeta(
            generate_name="cms-snapshot-cleanup-",
            namespace=DIAGNOSTICS_NAMESPACE,
            labels=labels,
        ),
        spec=client.V1JobSpec(
            backoff_limit=0,
            active_deadline_seconds=120,
            ttl_seconds_after_finished=600,
            template=client.V1PodTemplateSpec(
                metadata=client.V1ObjectMeta(labels=labels),
                spec=pod_spec,
            ),
        ),
    )

def submit_cms_cleanup_job(
    batch_api: client.BatchV1Api,
    filename: str,
) -> str:
    """Submit a snapshot deletion Job and return its name."""

    job = build_cms_cleanup_job(filename)

    created = batch_api.create_namespaced_job(
        namespace=DIAGNOSTICS_NAMESPACE,
        body=job,
        _request_timeout=10,
    )

    return created.metadata.name