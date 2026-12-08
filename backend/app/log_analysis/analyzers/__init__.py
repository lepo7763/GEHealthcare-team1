"""
One module per tool in the diagnostic package. Each exposes:
  claims(path) -> bool                  which package files belong to this tool
  analyze(files, skipped) -> report     None if none of its files could be analyzed
To add a tool (CMS, Prometheus, ...), write a module and register it in TOOLS below.
"""

from . import axone, kubernetes, netshoot, umf_rti

# (tool id, module). The id is also the field name on AnalysisReport. Order = display order.
TOOLS = [
    ("axone", axone),
    ("kubernetes", kubernetes),
    ("netshoot", netshoot),
    ("umf_rti", umf_rti),
]
