import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import { auditWorkflowText, auditWorkflowsDir } from "./audit-workflows.mjs";

test("detects pwn-request checkout, script injection, write-all, and unpinned action", () => {
  const yml = `
name: Risky CI
on: pull_request_target
permissions: write-all
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@main
        with:
          ref: \${{ github.event.pull_request.head.sha }}
      - name: Greet
        run: |
          echo "PR: \${{ github.event.pull_request.title }}"
`;
  const findings = auditWorkflowText(yml, "risky.yml");
  const rules = new Set(findings.map((f) => f.rule));
  assert.ok(rules.has("pwn-request-checkout"));
  assert.ok(rules.has("workflow-script-injection"));
  assert.ok(rules.has("overly-broad-permissions"));
  assert.ok(rules.has("unpinned-action-ref"));
});

test("clean least-privilege workflow produces zero findings", () => {
  const yml = `
name: Safe CI
on: pull_request
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Test
        env:
          PR_TITLE: \${{ github.event.pull_request.title }}
        run: echo "$PR_TITLE"
`;
  const findings = auditWorkflowText(yml, "safe.yml");
  assert.equal(findings.length, 0);
});

test("auditWorkflowsDir scans .github/workflows inside a repo", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "wf-audit-"));
  try {
    const wfDir = path.join(tmp, ".github", "workflows");
    fs.mkdirSync(wfDir, { recursive: true });
    fs.writeFileSync(
      path.join(wfDir, "ci.yml"),
      "on: push\npermissions: write-all\n",
      "utf8",
    );
    const report = auditWorkflowsDir(tmp);
    assert.equal(report.filesScanned, 1);
    assert.equal(report.highSeverityCount, 1);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});
