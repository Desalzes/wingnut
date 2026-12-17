# Append-Only Candidate Submissions

Every LLM or human run writes to its own isolated directory:

```text
candidates/<packet_id>/<run_id>/
  ├── candidate.json        # Your wiring graph / solution artifact
  └── result_envelope.json  # Generated automatically by verify.py
```

## Naming Convention

Use `<run_id> = YYYYMMDD-HHMMSS-<model-slug>-<shortid>` (e.g. `20261216-213000-glm-4f9a`).

## Rules

- **Never edit** another run's directory—this keeps parallel multi-model runs 100% merge-conflict free.
- **Always run `verify.py`** before opening a PR or claiming an improvement.
- Try the bundled example right now:
  ```bash
  python3 verify.py --candidate candidates/SAT-001/example-shared-netlist --packet-id SAT-001 --tier sweeper
  ```
