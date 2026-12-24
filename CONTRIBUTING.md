# Contributing

## Tests

You need Python 3.13, Flask, OpenSSL and Node.js. No test needs a Pi. Use Debian 13 if you can, as on the Pi: some tests fail on Ubuntu 24.04.

```bash
python3 -m unittest discover -s tests
node --test tests/orbits.test.js
python3 scripts/check_privacy.py
```

Tests of the web process are skipped if Flask is not installed.

## Demonstration server

It serves both pages with invented data on your own computer. Any user name and password work, and nothing can be changed.

```bash
node scripts/demo_server.cjs
```

Open `http://127.0.0.1:8791/`. The options are `--port` and `--now`, which fixes the time, for example `--now 2030-01-09T14:30:00Z`.

## Screenshots

Take screenshots from the demonstration server only. A screenshot of a real server shows the names and addresses of its clients, and the sky view gives away roughly where it is.

```bash
NODE_PATH=<folder that contains playwright> node scripts/capture_screenshots.cjs
```

This replaces every screenshot in `docs/images/`. Look at each one before you commit it. Remove metadata, serial numbers and codes from photos.

## Changes

1. Add tests for changed behaviour, with invented values: `ntp.example.com`, `operator` and `10.0.0.0/24`.
2. Update the documentation that describes it, and `CHANGELOG.md`, newest entry first.
3. Run the tests and the privacy check. To make the check look for your own names too, list them in `privacy.local.txt`, one per line. Git ignores that file.
4. Say what you tested, and whether it ran on a real Pi.

By contributing, you agree to release your work under the [MIT licence](LICENSE).
