"""Core and crash dump collection.

Collected: all of the node's ``/var/crash``, the node's cores under
``/var/log/files``, and ``/var/corefiles`` from every running application
container that has it (kept under its namespace/pod/container in the package).

The Axone OS kernel pipes cores to ``/axone/bin/coredump_handler.sh``, which
writes them flat into ``/var/log/files`` on the host. The per-app
``*-coredump-pvc`` volumes (also under ``/var/log/files/pvc-*``) are collected
too, but on the lab cluster they are all empty.
"""
