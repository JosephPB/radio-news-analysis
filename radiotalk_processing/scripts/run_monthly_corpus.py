"""Download and index one RadioTalk month at a time and publish a pinned search profile."""
import argparse
import fcntl
from pathlib import Path
from radiotalk.monthly_corpus import (
    MONTHS, GIB, SCOPES, inventory, month_config, read_month_report, check_month, run
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path('.local/ec2/opensearch.json'))
    parser.add_argument('--data-dir', type=Path, default=Path('data'))
    parser.add_argument('--october-builds', type=Path, default=Path('data/aws-october/builds'))
    parser.add_argument('--work-dir', type=Path, default=Path('data/monthly-corpus'))
    parser.add_argument('--output', type=Path, default=Path('.local/ec2/october-march.json'))
    parser.add_argument('--min-free-gib', type=int, default=100)
    parser.add_argument('--reclaim-staging', action='store_true', help='Remove generated SQLite staging after each verified new month')
    parser.add_argument('--resume', action='store_true', help='Retry an exact interrupted unpublished month')
    args = parser.parse_args()
    if args.min_free_gib < 1:
        parser.error('--min-free-gib must be positive')
    if args.output.resolve() == args.config.resolve():
        parser.error('The output profile must be separate from the original October profile')
    args.work_dir.mkdir(parents=True, exist_ok=True)
    with (args.work_dir / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, 'Another monthly corpus runner is using this work directory\n')
        try:
            run(args)
        except (OSError, ValueError, RuntimeError) as exc:
            parser.exit(1, f'Monthly corpus stopped: {exc}\n')


if __name__ == '__main__':
    main()
