# Agent Notes

## Testing

Run Studio Lighter and Home Assistant integration tests inside the `ha-dev` container, not with the host Python. The container has the Home Assistant runtime and vendored integration dependencies installed.

Use:

```shell
docker exec -i ha-dev python3 -m pytest /config/custom_components/studio_lighter
```

For targeted import or packet checks with inline Python, keep `-i` so stdin is passed into the container:

```shell
docker exec -i ha-dev python3 - <<'PY'
import sys
sys.path.insert(0, "/config/custom_components/studio_lighter/vendor")
from studio_lighter.amaran_replay import build_cct_access

print(build_cct_access(5600, brightness=100).hex())
PY
```
