"""Delete an identified CMS snapshot from inside Kubernetes."""

import os

from app.cms.service import delete_snapshot_with_retry


def main() -> int:
    """Delete one CMS snapshot and report success."""

    filename = os.environ["CMS_SNAPSHOT_FILENAME"]

    # The existing service validates the filename
    # and sends the DELETE request to CMS.
    delete_snapshot_with_retry(filename)

    print(
        f"CMS_SNAPSHOT_DELETED:{filename}",
        flush=True,
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())