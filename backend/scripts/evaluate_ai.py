"""Run reproducible synthetic experiments without changing production data."""

import argparse
import asyncio
from decimal import Decimal
import json

from dotenv import load_dotenv

load_dotenv("../.env")

from app.config import settings
from app.services.ai_provider import live_available
from app.synthetic.dialects import DIALECTS
from app.synthetic.duplicate_benchmark import compare_duplicates, febrl_cases, graded_cases
from app.synthetic.mapping_benchmark import evaluate_mapping


async def main(args):
    if args.command == "mapping":
        if args.mode == "live" and not live_available():
            raise SystemExit("Set the selected provider API key before the live experiment.")
        settings.AI_RECORD_SYNTHETIC = args.record
        result = [await evaluate_mapping(dialect, seed, system, args.mode, args.repeats, args.input_price, args.output_price)
                  for dialect in args.dialects for seed in args.seeds for system in args.systems]
    else:
        if args.live_limit and not live_available():
            raise SystemExit("Set the selected provider API key before requesting live duplicate advice.")
        settings.AI_MODE = "live" if args.live_limit else "fuzzy"
        cases = febrl_cases() if args.dataset == "febrl" else graded_cases(args.seed, args.pairs)
        result = {"dataset": args.dataset, "pairs": len(cases), "labelled_matches": sum(item[2] for item in cases),
                  **await compare_duplicates(cases, live_limit=args.live_limit)}
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    mapping = commands.add_parser("mapping")
    mapping.add_argument("--dialects", choices=DIALECTS, nargs="+", default=DIALECTS)
    mapping.add_argument("--seeds", nargs="+", type=int, default=[42])
    mapping.add_argument("--systems", choices=("S0", "S1", "S2", "S3", "S4"), nargs="+", default=["S0"])
    mapping.add_argument("--mode", choices=("recorded", "live"), default="recorded")
    mapping.add_argument("--repeats", type=int, default=5)
    mapping.add_argument("--record", action="store_true", help="Record guarded synthetic provider responses locally.")
    mapping.add_argument("--input-price", type=Decimal, help="USD per million input tokens.")
    mapping.add_argument("--output-price", type=Decimal, help="USD per million output tokens.")
    dedup = commands.add_parser("dedup")
    dedup.add_argument("--dataset", choices=("graded", "febrl"), default="graded")
    dedup.add_argument("--seed", type=int, default=42)
    dedup.add_argument("--pairs", type=int, default=360)
    dedup.add_argument("--live-limit", type=int, default=0)
    asyncio.run(main(parser.parse_args()))
