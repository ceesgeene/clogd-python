# clogd-python

[CLOGD (Compact Log Directives)](https://github.com/clogd/clogd-spec) for Python: decide through
`LOG_*` environment variables which records reach which sink.

| Module | What |
| --- | --- |
| `clogd` | The configuration: reads the variables, compiles a filter per sink. Implements the Core profile. Standard library only. |
| `clogd.stdlib` | The `logging` integration: a handler per active sink on the root logger, or filters for `dictConfig` and Django. |

```python
import clogd

config = clogd.load({"LOG": "stderr: warning, app=debug, !app.health"}, separator=".")
stderr = config.filter("stderr")
stderr.may_allow(5, "app.orders")  # True
stderr.may_allow(21, "app.health.probe")  # False
```

`load()` raises `clogd.ConfigError`, with every diagnostic, for a configuration with an error.

With `logging`, the channel is the logger name:

```python
import logging

from clogd.stdlib import STDERR_SINK, configure

config, errors = configure([STDERR_SINK], context="web", defaults={"LEVEL": "warning"})
for d in config.diagnostics():
    logging.getLogger("clogd").warning(str(d))

logging.getLogger("orders").info("Order %s paid", 1042, extra={"http": {"status": 200}})
```

Python 3.11 or later.

## Development

```bash
git clone https://github.com/clogd/clogd-spec ../clogd-spec
pip install ../clogd-spec
pip install -e . --group dev
python -m pytest
ruff format --check . && ruff check . && mypy
```

The conformance tests take the vectors from the `clogd-spec` package. Until it is published, install
it from a checkout of the spec, as above and in CI. To run the tests against another directory of
vector files, set `CLOGD_VECTORS` to it.

## License

MIT
