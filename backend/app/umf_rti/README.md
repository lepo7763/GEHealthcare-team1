# UMF RTI capture

Records DDS traffic from the Axone router for a chosen duration and adds the
result to the diagnostics bundle under `umf_rti/`.

## What the bundle contains

| File | What it is |
| --- | --- |
| `umf_rti/discovery.xml` | Discovery snapshot in RTI Admin Console's XML layout: participants, each with its publications and subscriptions (topic, type name, QoS, partition, locators). Built from `recording/discovery.db` by [discovery_xml.py](discovery_xml.py). |
| `umf_rti/recording/*.db` | Raw `rtirecordingservice` SQLite files (`capture.db`, `discovery.db`, `metadata.db`). |
| `umf_rti/json/<topic>.json` | Recorded samples per topic, readable without SQLite. |
| `umf_rti/recorder.log`, `summary.json` | Recorder output and a summary (sample counts, warnings). |

If `discovery.xml` cannot be built, the reason is added to `summary.json` under `warnings`.

## How it works

1. A one-shot Kubernetes Job runs `rtirecordingservice` from the `axone-umf-rtitools` image
   (see [service.py](service.py), settings in [config.py](config.py)).
2. The QoS override file sets the **initial peers** (the router pod's UDP address plus
   the router's three WAN ports) and `accept_unknown_peers=true`
   (`build_override_xml`). The peers come from `UmfRtiConfig.initial_peers()`.
3. The recording is pulled out of the pod and bundled; `discovery.db` is converted to XML.

The capture domain is the backend default (13). The UI no longer offers a domain choice.

## What is NOT captured (known gaps vs. an Admin Console export)

- **`<type_code>`** is left empty. `discovery.db` stores an XTypes type object, not the
  TypeCode that Admin Console embeds.
- **Sizing fields** such as `max_sample_serialized_size`, `send_queue_size`,
  `receive_queue_size` and `representation` are not in `discovery.db` and are omitted.
- **No `.ser` file.** That file is written by Admin Console / Monitor from their own Java
  models. A headless prototype lives in [collector/](collector/) (see below).
- **No RTI statistics** (throughput, latency, counters). RTI monitoring is not turned on for
  domains 7/12/13 and does not need to be, so there are no statistics topics to read.

## Analyze page

The **UMF RTI** tab on the Analyze page is served by two endpoints in `log_collection/router.py`:

- `GET /api/logs/packages/{id}/umf-rti-summary` returns the capture summary (domain, duration, samples, warnings) and the discovered topics with their QoS ([analysis.py](analysis.py)). Only metadata is read; recorded sample values are never returned.
- `GET /api/logs/packages/{id}/umf-rti/discovery.xml` downloads the discovery XML.

The report component is `frontend/src/pages/logAnalysis/UmfRtiReport.jsx`. It works for a freshly collected package; uploading a local package does not show UMF RTI results yet.

## Experimental: headless Java collector

[collector/UmfMonitorCollector.java](collector/UmfMonitorCollector.java) uses RTI Monitor's
library (shipped in the image, with a bundled Java 11 runtime) to join a domain and write a
`.ser` in the same format as the GUI's "Save Data". It is **not wired into the capture**: in
testing it joined the domain but collected no entities. Compile with `--release 8`; the image
has a runtime only, no `javac`.

## Reference

The image is the Admin Console VNC image: Admin Console configured for domain 12,
`AxoneNetQoSLibrary::umfgeneral_qos`, QoS file `MDH-tools-RTIAdminConsole.xml`. With the
Real-Time WAN profiles Admin Console only supports discovery workflows (QoS and types), which
is why the expected files contain discovery data.
