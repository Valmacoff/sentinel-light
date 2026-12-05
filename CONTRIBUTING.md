# Contributing

Thanks for helping improve VALMAC Sentinel Light.

## Before opening a pull request

1. Keep the public default configuration generic and empty. Never commit personal monitor lists, private IPs, API tokens, passwords, or custom logos.
2. Add or update tests for backend behavior and input validation.
3. Run the test and syntax checks from README.
4. Keep server-side changes compatible with the unprivileged `valmacdash` service account and systemd sandbox.
5. Do not introduce shell execution from monitor declarations or browser controls.
6. Preserve DATA during updates. A change to the DATA format must include a backwards-compatible migration or documented manual path.

## Style

- Python: standard library plus `psutil`; type hints for public helpers.
- Frontend: no build step, no external CDN dependencies, and use DOM text APIs instead of inserting untrusted HTML.
- Keep network monitor targets restricted to local hosts unless an explicit security review changes that policy.
