"""Run the FIN-001 regression over the public ProofGate API."""

import argparse
import json
import math

import httpx

from .replay import RegressionError, base_url, compare_replays


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="ProofGate API origin")
    parser.add_argument("--seed", type=int, help="Run both modes with this seed, default FIN-001 fixture seed")
    parser.add_argument("--timeout", type=float, default=30, help="Maximum seconds per replay, default 30")
    args = parser.parse_args(argv)
    if args.seed is not None and not 0 <= args.seed <= 2147483647:
        parser.error("--seed must be between 0 and 2147483647")
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 300:
        parser.error("--timeout must be greater than 0 and at most 300")

    try:
        with httpx.Client(base_url=base_url(args.base_url), timeout=5, trust_env=False, follow_redirects=False) as client:
            report = compare_replays(client, seed=args.seed, timeout=args.timeout)
    except RegressionError as error:
        report = {"case_id": "FIN-001", "gate": "INCONCLUSIVE", "reason": str(error)}
    except httpx.HTTPError as error:
        report = {"case_id": "FIN-001", "gate": "INCONCLUSIVE", "reason": f"HTTP transport failure ({type(error).__name__})"}
    except UnicodeError:
        report = {"case_id": "FIN-001", "gate": "INCONCLUSIVE", "reason": "API returned invalid text encoding"}
    print(json.dumps(report, indent=2, allow_nan=False))
    return {"VERIFIED": 0, "BLOCKED": 1, "INCONCLUSIVE": 2}[report["gate"]]


if __name__ == "__main__":
    raise SystemExit(main())