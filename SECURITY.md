# Security

Desk Panel is meant to run on a home network. The helper answers only loopback and the Mac's own subnets, needs a
random panel key for data and a separate secret for Claude Code hooks, and never reads Claude credentials.

To report a vulnerability, open a private report under this repository's **Security > Report a vulnerability**.
Please do not file a public issue. Fixes land on `main`; only the latest release is supported.
