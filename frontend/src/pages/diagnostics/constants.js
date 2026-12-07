// Shared constants and helpers for the Diagnostics workflow.

export const STEPS = ['Connect & discover', 'Configure', 'Review & deploy', 'Collect'];

export const SERVICES = [
  {
    id: 'container-logs',
    name: 'Container Log Collection',
    description: 'Logs from every container across all namespaces.',
  },
  {
    id: 'umf-rti',
    name: 'UMF RTI',
    description:
      'Captures UMF RTI discovery and QoS data from the live platform. No sample values are read.',
  },
  {
    id: 'netshoot',
    name: 'Netshoot Network Capture',
    description:
      'Captures network traffic from Kubernetes pods and collects PCAP files for offline analytics',
  },
  {
    id: 'axone-logs',
    name: 'Axone Logs',
    description: 'Exports stored Axone device and system events as CSV.',
  },
  {
    id: 'cms',
    name: 'CMS Snapshot',
    description: 'Generates and downloads CMS diagnostic logs for a selected UTC time range.',
  },
  {
    id: 'core-dumps',
    name: 'Core Dumps',
    description:
      'All of the node’s /var/crash, node core files, and each container’s /var/corefiles, verified by checksum. Dumps can contain process memory.',
  },
  {
    id: 'firewall',
    name: 'Firewall Settings',
    description:
      'Read-only snapshot of firewalld zones and policies, iptables, nftables and ipsets on the node, with a printable report.',
  },
  {
    id: 'prometheus',
    name: 'Prometheus Database',
    description:
      'Raw Prometheus TSDB blocks for a chosen time window. Can be several GB.',
  },
];

export const ANALYSIS_BUTTON_SERVICE_IDS = [
  'container-logs',
  'axone-logs',
  'netshoot',
  'umf-rti',
];

export const STEP_INFO = {
  1: {
    title: 'Connect & discover',
    subtitle: 'Verify Kubernetes reachability and cluster access from this workstation.',
  },
  2: {
    title: 'Configure collection',
    subtitle: 'Choose which services to include in this diagnostic session.',
  },
  3: {
    title: 'Review & deploy',
    subtitle: 'Confirm the collection plan before running it.',
  },
  4: {
    title: 'Collect',
    subtitle: 'Run the configured collection and monitor progress.',
  },
};

// UMF RTI domains offered until the backend's list loads (mirrors its defaults).
export const FALLBACK_UMF_DOMAINS = [
  { domain: 13, label: 'Viewer — live vitals (viewpod)' },
  { domain: 12, label: 'Source — from Hub (sourcepod)' },
  { domain: 7, label: 'Logger' },
];

// Must match the backend's UmfRtiParams.umf_duration_seconds bounds.
export const UMF_MIN_DURATION = 10;
export const UMF_MAX_DURATION = 600;

// Progress statuses that mean the backend is actively collecting.
export const RUNNING_STATUSES = ['listing', 'collecting', 'packaging'];

export const STATUS_LABEL = {
  idle: 'Starting collection…',
  listing: 'Preparing collection…',
  collecting: 'Collecting…',
  packaging: 'Packaging diagnostic package…',
  done: 'Collection complete.',
  error: 'Collection failed.',
};

export const SERVICE_STATUS_LABEL = {
  pending: 'Waiting',
  collecting: 'Collecting',
  done: 'Complete',
  error: 'Failed',
};
