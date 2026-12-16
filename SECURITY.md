# Security Policy

## Reporting Security Vulnerabilities

If you discover a security vulnerability in this project, please report it by emailing the maintainer directly rather than opening a public issue.

**Please include:**
- Description of the vulnerability
- Steps to reproduce
- Potential impact
- Suggested fix (if any)

We will respond within 48 hours and work with you to address the issue.

---

## Security Audit Summary

Last audit: 2026-02-12
**Phase 1 Security Enhancements: 2026-02-12**
**Phase 2 Security Enhancements: 2026-02-12**

**Overall Security Grade: A** (upgraded from A-)

The codebase demonstrates exceptional security practices with comprehensive input validation, security logging, data validation, integrity verification, and error sanitization. Phase 1 and Phase 2 security enhancements complete.

### Findings

- **Critical**: 0
- **High**: 0
- **Medium**: 0 (all resolved)
- **Low**: 2 (acceptable for production use)

### Phase 1 Enhancements Completed

✅ **Input validation** - Date validation integrated into all export scripts
✅ **Injection protection** - Detects command injection, path traversal, special characters
✅ **Security logging** - Comprehensive audit trail for all operations
✅ **Input sanitization** - Automatic cleaning of potentially dangerous inputs
✅ **Fuzzing tests** - Automated security test suite with 25+ test cases

### Phase 2 Enhancements Completed

✅ **CSV column validation** - Validates detected columns contain expected data types
✅ **Array content validation** - File arrays validated before processing
✅ **Checksum generation** - SHA256 integrity verification for all exports
✅ **Permission tests** - Automated testing of file permissions (600 for sensitive files)
✅ **Error sanitization** - VERBOSE mode prevents information disclosure

### Key Security Features

✓ **Safe bash practices**: `set -euo pipefail` in all scripts
✓ **Secure temporary files**: Proper use of `mktemp` with cleanup
✓ **No dangerous operations**: No eval, exec, or shell=True
✓ **Quoted variables**: Consistent variable quoting throughout
✓ **Secure permissions**: Mapping files protected with chmod 600
✓ **No hardcoded secrets**: Uses system authentication only
✓ **Safe CSV handling**: Uses csv module, not manual parsing
✓ **Input validation**: File existence and permission checks

---

## Security Best Practices for Users

### 1. Protect Sensitive Data

Job data and mapping files contain sensitive information:

```bash
# Exports are written 600 already; anything you copy or derive from them
# should be restricted the same way
chmod 600 *.csv
chmod 600 *mapping*

# Store mapping files securely
sudo mv mapping.txt /root/secure/
# or encrypt them
gpg --encrypt --recipient you@example.com mapping.txt
```

### 2. Validate Inputs

Always validate date inputs before running scripts:

```bash
# Good - use known-good dates
./export_with_users.sh 2024-01-01 2024-12-31

# Bad - never pass untrusted input directly
USER_INPUT="$1"  # Could be malicious!
./export_with_users.sh "$USER_INPUT"  # Don't do this

# Better - validate first
if [[ "$USER_INPUT" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
    ./export_with_users.sh "$USER_INPUT"
else
    echo "Invalid date format"
fi
```

### 3. Run with Minimal Permissions

```bash
# Don't run as root unless necessary
./export_with_users.sh  # Run as regular user

# Only use sudo when explicitly required (PBS)
sudo ./export_pbs_comprehensive.sh
```

### 4. Verify Scripts Before Running

```bash
# Check script integrity
sha256sum export_with_users.sh

# Review code before first use
less export_with_users.sh
```

### 5. Secure Output Files

```bash
# Export to secure directory
mkdir -p ~/secure_exports
chmod 700 ~/secure_exports
cd ~/secure_exports
~/cluster-job-analysis/export_with_users.sh

# Clean up when done
shred -u *.csv  # Secure deletion
```

---

## Known Security Considerations

### Date Input Validation

**Status**: Being addressed in next release

Date parameters are not fully validated before being passed to scheduler commands. While `set -euo pipefail` provides some protection, we recommend:

```bash
# Current (acceptable):
./export_with_users.sh 2024-01-01 2024-12-31

# Avoid (potential risk):
./export_with_users.sh "$(malicious_command)"
```

**Mitigation**: Only use trusted date values, preferably hardcoded or from known-good sources.

### Information Disclosure in Errors

Error messages may expose file paths and directory structures. This is acceptable for administrative tools but users should:

- Avoid sharing error messages publicly without redaction
- Don't expose detailed errors to untrusted users
- Use `2>/dev/null` to suppress errors in production scripts

### Temporary File Permissions

Temporary files are created with secure permissions (0600) using `mktemp`. This is secure by default.

The LSF exporter also keeps bacct's job records in a temporary SQLite file
while it merges them with bhist's, so memory stays flat on large exports. It
is created with `tempfile.mkstemp` (0600, in `TMPDIR`) and removed when the
export ends, including when it fails.

**No action needed** - current implementation is correct.

---

## Security Features by Component

### Export Scripts (export_*.sh)

**Security Level**: Good ✓

- Uses `set -euo pipefail` for error handling
- Runs all Python with `python3 -I -B lib/sje.py` (isolated mode), so modules in
  the working directory, `PYTHONPATH` and the user site directory are never
  imported, and no `__pycache__` is written
- All Python is in `lib/`, where bandit scans it. Before v1.5 it was embedded in
  heredocs that bandit never saw
- Refuses XML with a DTD or entity declarations (`qhost -xml`), which rules out
  entity expansion attacks with the standard library parser
- Sets `umask 077` (`lib/common.sh`), so every export, checksum and temporary
  file is owner-only from the moment it is created, then confirms the export is
  600 and writes its SHA256 checksum
- Validates and logs every date argument in every job exporter, including the
  `*_data.sh` ones, and rejects a range whose start is after its end
- Accepts only a whole number of days (1 to 36500) for the HTCondor exporter,
  which writes it into a `condor_history` constraint expression
- PBS: checks every accounting file is a readable regular file before the
  parser opens it
- No eval or dangerous operations
- Proper variable quoting

**Limitations**:
- Error messages may expose paths. `sje_die` shows details only with
  `VERBOSE=1`, but not every message uses it yet

### Anonymization (anonymize_cluster_data.sh)

**Security Level**: Excellent ✓

- Anonymizes these columns (matched by header name, case-insensitive):
  - `user`, `uid`, `username` → `user_NNNN`
  - `group`, `gid`, `groupname` → `group_NNNN`
  - `account` → `account_NNNN`
  - `partition`, `queue`, `qos`, `reservation` → `partition_NNNN`, `queue_NNNN`, `qos_NNNN`, `reservation_NNNN` (each element of a comma-separated list)
  - `pe_name` → `pe_NNNN`
  - `hostname`, `nodename`, `nodelist`, `host`, `node`, `exec_host` → `node_NNNN` (host lists expanded, each host mapped)
- Blanks `job_name` / `jobname` by default. `--job-names hash` writes an HMAC-SHA256 of user and job name, keyed by a secret stored in the mapping file. `--job-names keep` passes job names through
- `--project-pattern` adds a `project` column (`project_NNNN`) derived from the real account name. Project numbers are kept only in the mapping file, all new IDs are numbered in random order while the option is used, and the pattern itself is never printed or logged
- Passes through known non-identifying columns (times, counts, states, hardware). Every other column is reported as unreviewed, and the "can be shared" message is withheld while any column passes through unreviewed
- Never prints real names to the terminal
- IDs are sequential, not hashes of the name, so they can't be reversed by guessing names. The mapping file is JSON, written atomically with permissions 600, and reused on later runs so IDs stay consistent across files
- Parses CSV with the `csv` module (quoted cells, embedded commas)
- Validates file paths (no directory traversal) and logs the run to the security log

### Testing (test_exports.sh, lint_python.sh)

**Security Level**: Good ✓

- Safe temporary file handling
- No execution of untrusted code
- Proper cleanup on exit

---

## Threat Model

### In Scope

This project is designed for:
- **Trusted administrators** collecting cluster data
- **Secure environments** with controlled access
- **Known schedulers** (SLURM, LSF, PBS, UGE, HTCondor)

### Out of Scope

Not designed for:
- Untrusted user input from web forms
- Public-facing APIs or services
- Real-time data processing
- Multi-tenant environments without isolation

### Assumptions

- Users have legitimate access to scheduler commands
- Scripts run in trusted administrative environments
- Input dates come from trusted sources
- File system permissions are properly configured
- Output files are stored securely

---

## Compliance

### GDPR / Privacy

The anonymization script is designed to help with GDPR compliance:

✓ Removes personally identifiable information (PII)
✓ Maintains data utility for analysis
✓ Provides secure mapping file for re-identification
✓ Warns users about sensitive data handling

**Note**: Organizations must still ensure proper data handling procedures, obtain necessary consents, and secure mapping files according to their policies.

### CWE Coverage

The codebase addresses common security weaknesses:

- **CWE-78** (OS Command Injection): Protected by quoting and pipefail
- **CWE-377** (Insecure Temporary File): Uses mktemp correctly
- **CWE-732** (Incorrect Permissions): Mapping files secured
- **CWE-209** (Information Exposure): Minimal exposure in errors
- **CWE-116** (Improper Encoding): CSV module handles encoding

---

## Security Checklist for Maintainers

When modifying code:

- [ ] Run `./test_exports.sh` before committing
- [ ] Run `./lint_python.sh` if available
- [ ] Review all user inputs for validation
- [ ] Check that variables are quoted
- [ ] Ensure temporary files are cleaned up
- [ ] Verify file permissions on sensitive data
- [ ] Test with malicious inputs (fuzzing)
- [ ] Update SECURITY.md if threats change
- [ ] No secrets or credentials in code
- [ ] Document security implications of changes

---

## Security Updates

### 2026-12-15 (v1.4.1)
- Fixed: embedded Python ran as `python3 -`, which puts the current directory
  first on `sys.path`. A `csv.py` (or any other imported module name) in the
  directory where an exporter or the anonymizer ran was imported in place of the
  standard library and ran with the caller's privileges, which is root when the
  script runs under `sudo`. All blocks now run with `python3 -I`. Two security
  tests cover it: a run from a directory of planted modules, and a check that no
  script runs embedded Python without `-I` (#41)

### 2026-02-12
- Initial security audit completed
- Overall grade: B+
- 0 critical, 0 high, 3 medium, 5 low issues identified
- Key security features documented
- Recommendations provided

---

## Resources

- [OWASP Secure Coding Practices](https://owasp.org/www-project-secure-coding-practices-quick-reference-guide/)
- [CWE Top 25 Most Dangerous Software Weaknesses](https://cwe.mitre.org/top25/)
- [Bash Security Best Practices](https://mywiki.wooledge.org/BashGuide/Practices)
- [Python Security Best Practices](https://python.readthedocs.io/en/stable/library/security_warnings.html)

---

## License

This security policy is part of the Scheduler Data Export project and is licensed under Apache 2.0.

Copyright 2026 Scott Friedman
