# clogd-python

[CLOGD (Compact Log Directives)](https://github.com/clogd/clogd-spec) for Python: decide through
`LOG_*` environment variables which records reach which sink.

Implements [CLOGD 0.2](https://clogd.github.io/spec/0.2/) with every profile
(`clogd 0.2 core+fields+patterns+spans`).

```bash
pip install clogd
```

| Module | What |
| --- | --- |
| `clogd` | The configuration: reads the variables, compiles a filter per sink. Implements the Core, Fields, Patterns and Spans profiles. Standard library only. |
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

## Regular expressions

Patterns use the spec's RE2-compatible subset, translated to `re` so they read as in the other
implementations: `\p{Lu}` and `\x{263A}` work, `\d`, `\w`, `\s` and `\b` are ASCII as in RE2, and
`$` does not match before a final newline. `re` backtracks, so a pattern such as `(a+)+$` can be slow;
patterns come from whoever sets the environment. Unicode scripts (`\p{Greek}`) and the `(?U)` flag
have no `re` equivalent and are refused. `regex=clogd.Dialect.NATIVE` hands patterns to `re` as they
are.

## Development

```bash
pip install -e . --group dev
pip install google-re2  # optional: checks the regex translation against RE2
python -m pytest
ruff format --check . && ruff check . && mypy
```

The conformance tests take the vectors from the `clogd-spec` package, a dev dependency. To run them
against a local checkout of the spec instead, set `CLOGD_VECTORS` to its `conformance/vectors`
directory.

## License

MIT
