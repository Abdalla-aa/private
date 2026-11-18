# Dry run of `scripts/verify_on_mac.sh`, phase A, in the build sandbox

What this shows: the verification script works end to end from a clean clone, collects its results and refuses
to pack anything that contains a secret. What it does not show: the official base images (the sandbox has no
registry access, so `OFFLINE=1` used the stand-ins) or the real models (no Ollama here, so `--skip-model`).
Both are what the run on the author's Mac adds.

    git clone <repository> rfa-evidence && cd rfa-evidence
    OFFLINE=1 EGRESS_PROBE_IMAGE=rfa-local/nginx:1.24.0-noble scripts/verify_on_mac.sh --skip-model --yes

(`BUILD_CA_FILE` was also set, to trust the sandbox's TLS-intercepting proxy during the build.)

```
run: 20261118T155140Z (UTC), 197 s
options: port=8443 skip_model=yes skip_e2e=no
commit: 88e2e605be63cd371a34a20b6a5b742a26b5a1a4 (88e2e60)
uncommitted files when the run started: 0
os: Linux 6.18.44-fc-v595 x86_64
cpu:  Intel(R) Xeon(R) Processor @ 2.10GHz
memory: 7 GiB
docker: client 29.9.2, server 29.9.2 linux/amd64
docker resources: 2 CPUs, 8413851648 bytes
compose: 5.6.1
uv: uv 0.11.32 (x86_64-unknown-linux-gnu)
```

| Step | Result | Seconds |
| --- | --- | --- |
| secrets | PASS | 1 |
| clean-existing | PASS | 3 |
| python-env | PASS | 1 |
| build | PASS | 2 |
| up | PASS | 26 |
| seed | PASS | 103 |
| demo-users | PASS | 5 |
| smoke-mock | PASS | 7 |
| check-networks | PASS | 0 |
| egress-test | PASS | 2 |
| browser-tests | PASS | 47 |

- 11 of 11 steps passed in 197 s. The build took 2 s because an earlier clone had filled the build cache; the cold
  build is timed in `clean-clone.txt` (54 s). `clean-existing` removed the previous dry run's stack.
- The smoke test passed 23 of 23 checks; the network check passed (17 networks, 14 services); the egress test
  found no route out from any internal container (the edge reaches out, as expected without the host rules).
- 18 of 18 browser tests passed; their screenshots and axe report went into the results, not into
  `eval/results/e2e`, and the working tree had 0 changed files before and after the run.
- The secret check found nothing from `secrets/` in the results, and the archive was packed. In an earlier dry
  run it refused to pack, because a failing browser test had printed the demo passwords; that is fixed
  (`docs/testing.md`, defects table).
