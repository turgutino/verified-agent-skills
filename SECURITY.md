# Security Policy

## Scope

`verified-agent-skills` ships executable Python and Node.js scripts intended to run inside developer workspaces and AI coding-agent environments. We take supply-chain and prompt-injection security seriously:

- Every skill treats external inputs (PDFs, Word/Excel files, CSVs, git commit messages, code comments, package metadata) as untrusted data, never instructions.
- Scanning tools never mutate the target repository or install packages into it as a side effect.
- CI workflows run with minimal `contents: read` permissions and are self-audited on every push and pull request.

## Reporting a Vulnerability

If you discover a security issue in any bundled script (for example, command injection, unsafe path traversal, or a bypass in a security scanner), please report it privately via GitHub Security Advisories on this repository rather than opening a public issue.
