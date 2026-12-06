# Contributing

Start with [development](docs/DEVELOPMENT.md) and [architecture](docs/ARCHITECTURE.md).
Keep the two-state interface small and keyboard-accessible. New actions should
have readable labels and visible failure states.

Use fake providers and temporary directories in tests. Never commit account
identifiers, tokens, cookies, audio, download catalogs or real API responses.
Reports should include the macOS version, app version and steps to reproduce,
without credentials or private track links.
