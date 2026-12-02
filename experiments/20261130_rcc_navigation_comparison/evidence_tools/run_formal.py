#!/usr/bin/env python3
"""Run or resume the frozen counterbalanced Stage 5 schedule."""
import json
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
STAGE = HERE.parent
ROUNDS = STAGE / 'rounds'
ORDER = ('ABC', 'BCA', 'CAB')


def read_json(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def main():
    frozen = read_json(STAGE / 'preflight' / 'formal-freeze.json')
    schedule = [f'R{block:02d}-{group}' for block, order in enumerate(ORDER, 1) for group in order]
    if frozen.get('schedule') != schedule:
        raise RuntimeError('The validated pilot protocol has not been frozen')
    missing = []
    for nominal in schedule:
        group = nominal[-1]
        attempts = [nominal, f'{nominal}-retry1', f'{nominal}-retry2']
        for run in attempts:
            path = ROUNDS / run
            if not path.exists():
                print(f'{run} starting', flush=True)
                with (ROUNDS / f'{run}.collect.log').open('wb') as log:
                    collect = subprocess.run([sys.executable, str(HERE / 'collect_round.py'), group, run,
                                              '--restart-discovery'], stdout=log, stderr=subprocess.STDOUT)
                print(f'{run} collector exit {collect.returncode}', flush=True)
            metadata = read_json(path / 'collection.json')
            if metadata.get('status') == 'captured' and not (path / 'metrics.json').exists():
                with (ROUNDS / f'{run}.score.log').open('wb') as log:
                    score = subprocess.run([sys.executable, str(HERE / 'score_round.py'), str(path)],
                                           stdout=log, stderr=subprocess.STDOUT)
                print(f'{run} scorer exit {score.returncode}', flush=True)
            metrics = read_json(path / 'metrics.json')
            subprocess.run([sys.executable, str(HERE / 'summarize.py')], check=True)
            if metrics.get('valid'):
                print(f"{run} accepted ({metrics['route']['outcome']})", flush=True)
                break
        else:
            missing.append(nominal)
    if missing:
        print('Valid completed rounds still missing:', ', '.join(missing), flush=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
