#!/usr/bin/env node
/**
 * Zero-dependency read-only security auditor for .github/workflows/*.yml|*.yaml.
 *
 * Detects high-impact CI/CD & agentic workflow risks:
 * - pull_request_target combined with untrusted PR head checkout (Pwn Request RCE)
 * - Untrusted GitHub context interpolation inside `run:` blocks (script injection)
 * - Overly broad `permissions: write-all`
 * - Unpinned mutable action refs (@main / @master)
 *
 * Usage:
 *   node audit-workflows.mjs <repo_or_workflows_dir>
 *
 * Prints JSON report to stdout.
 * Exit codes: 0 (no high findings), 2 (high findings detected), 1 (invalid path).
 */

import fs from "node:fs";
import path from "node:path";
import process from "node:process";

const UNTRUSTED_EXPR_RE =
  /\$\{\{\s*github\.(?:event\.(?:issue|pull_request|comment|review|review_comment|discussion|pages|head_commit)\.(?:title|body|name|message)|head_ref)\b[^}]*\}\}/i;

const PR_TARGET_RE = /\bpull_request_target\b/;
const UNTRUSTED_CHECKOUT_RE =
  /ref\s*:\s*\$\{\{\s*github\.event\.pull_request\.head\.(?:sha|ref)\s*\}\}/i;
const WRITE_ALL_RE = /^\s*permissions\s*:\s*write-all\b/i;
const MUTABLE_USES_RE = /^\s*-?\s*uses\s*:\s*([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)?)@(main|master)\b/i;

export function auditWorkflowText(text, fileLabel) {
  const findings = [];
  const lines = text.split(/\r?\n/);

  const hasPrTarget = PR_TARGET_RE.test(text);
  const hasUntrustedCheckout = UNTRUSTED_CHECKOUT_RE.test(text);

  if (hasPrTarget && hasUntrustedCheckout) {
    const lineNo = lines.findIndex((l) => UNTRUSTED_CHECKOUT_RE.test(l)) + 1;
    findings.push({
      file: fileLabel,
      line: lineNo || 1,
      rule: "pwn-request-checkout",
      severity: "high",
      message:
        "pull_request_target checks out untrusted PR head ref, allowing arbitrary code execution with write/secret privileges",
      snippet: (lines[(lineNo || 1) - 1] || "").trim().slice(0, 140),
    });
  }

  let inRunBlock = false;
  let runIndent = -1;

  for (let i = 0; i < lines.length; i += 1) {
    const raw = lines[i];
    const trimmed = raw.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;

    const indent = raw.length - raw.trimStart().length;

    if (inRunBlock && indent <= runIndent && !trimmed.startsWith("-")) {
      inRunBlock = false;
      runIndent = -1;
    }

    if (/^\s*-?\s*run\s*:/.test(raw)) {
      if (UNTRUSTED_EXPR_RE.test(raw)) {
        findings.push({
          file: fileLabel,
          line: i + 1,
          rule: "workflow-script-injection",
          severity: "high",
          message:
            "Untrusted GitHub event expression interpolated directly into shell run: command; pass via env: instead",
          snippet: trimmed.slice(0, 140),
        });
      }
      if (/:\s*[|>][-+]?\s*$/.test(raw)) {
        inRunBlock = true;
        runIndent = indent;
      }
      continue;
    }

    if (inRunBlock && UNTRUSTED_EXPR_RE.test(raw)) {
      findings.push({
        file: fileLabel,
        line: i + 1,
        rule: "workflow-script-injection",
        severity: "high",
        message:
          "Untrusted GitHub event expression interpolated inside multi-line run: script; bind to an env variable first",
        snippet: trimmed.slice(0, 140),
      });
    }

    if (WRITE_ALL_RE.test(raw)) {
      findings.push({
        file: fileLabel,
        line: i + 1,
        rule: "overly-broad-permissions",
        severity: "high",
        message:
          "Workflow grants permissions: write-all instead of least-privilege scoped permissions",
        snippet: trimmed.slice(0, 140),
      });
    }

    const usesMatch = MUTABLE_USES_RE.exec(raw);
    if (usesMatch) {
      findings.push({
        file: fileLabel,
        line: i + 1,
        rule: "unpinned-action-ref",
        severity: "medium",
        message: `Action '${usesMatch[1]}@${usesMatch[2]}' tracks a mutable branch; pin to a commit SHA or immutable tag`,
        snippet: trimmed.slice(0, 140),
      });
    }
  }

  return findings;
}

export function auditWorkflowsDir(targetPath) {
  const resolved = path.resolve(targetPath);
  if (!fs.existsSync(resolved)) {
    return { error: `Path not found: ${targetPath}` };
  }

  let workflowsDir = resolved;
  const candidate = path.join(resolved, ".github", "workflows");
  if (fs.existsSync(candidate) && fs.statSync(candidate).isDirectory()) {
    workflowsDir = candidate;
  }

  const files = [];
  if (fs.statSync(workflowsDir).isFile()) {
    files.push(workflowsDir);
  } else {
    for (const entry of fs.readdirSync(workflowsDir).sort()) {
      if (entry.endsWith(".yml") || entry.endsWith(".yaml")) {
        files.push(path.join(workflowsDir, entry));
      }
    }
  }

  const findings = [];
  for (const file of files) {
    const text = fs.readFileSync(file, "utf8");
    findings.push(...auditWorkflowText(text, file));
  }

  const highCount = findings.filter((f) => f.severity === "high").length;
  return {
    target: workflowsDir,
    filesScanned: files.length,
    findingCount: findings.length,
    highSeverityCount: highCount,
    findings,
  };
}

const isDirectRun =
  process.argv[1] &&
  path.resolve(process.argv[1]) === path.resolve(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));

if (isDirectRun) {
  const target = process.argv[2] || ".";
  const report = auditWorkflowsDir(target);
  console.log(JSON.stringify(report, null, 2));
  if (report.error) process.exit(1);
  process.exit(report.highSeverityCount > 0 ? 2 : 0);
}
