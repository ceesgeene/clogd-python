# Changelog

All notable changes to the `clogd` package are listed here. It follows
[Semantic Versioning](https://semver.org/); before 1.0.0 a minor version may break the API.

## [Unreleased]

## [0.1.0] - 2026-12-31

First release, implementing [CLOGD 0.2](https://clogd.github.io/spec/0.2/).

### Added

- `clogd`: every profile. Sinks from `LOG_SINKS`, `LOG` and contexts; levels per channel with
    globs, level ranges, groups and the channel hierarchy; vetoes; field, pattern and span
    filters, with the spec's RE2-compatible subset translated to `re`; sink options, secret
    options and sink families; configuration exports; Throw, Block and Drop on errors.
    `clogd.load(env, ...)` with keyword arguments. Passes every conformance vector; standard
    library only, typed (`py.typed`).
- `clogd.stdlib`: the `logging` integration, with the logger name as the channel: a handler per
    active sink on the root logger (`configure()`), or filters for `dictConfig` and Django.

Python 3.11 or later.

[Unreleased]: https://github.com/clogd/clogd-python/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/clogd/clogd-python/releases/tag/v0.1.0
