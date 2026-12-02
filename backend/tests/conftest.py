import os

# Tests that enter `with TestClient(app)` run startup hooks; keep the
# resource-usage sampler from polling a real cluster during the suite.
os.environ.setdefault("RESOURCE_USAGE_AUTOSTART", "0")
