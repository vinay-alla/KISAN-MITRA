"""Regenerates the "Results" section of README.md from real files and real test runs.

    python scripts/readme_results.py            # run every test suite, then rewrite the section
    python scripts/readme_results.py --check    # exit 1 if the README's figures are out of date
    python scripts/readme_results.py --keep-test-counts   # refresh forecast/load figures only (used by the weekly workflow)

Forecast figures come from ml/results.json (python -m ml.evaluate), load figures from
docs/PERFORMANCE.json (python -m server.loadtest --write docs/PERFORMANCE.md), test counts from running
the suites, and languages from js/store.js. Needs Node, Python and `npm install` (to list browser tests).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ml.evaluate import VERDICT_TEXT, versus, versus_table   # noqa: E402

START, END = '<!-- results:start -->', '<!-- results:end -->'


def run(cmd):
    exe = shutil.which(cmd[0]) or cmd[0]
    p = subprocess.run([exe, *cmd[1:]], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if p.returncode:
        raise SystemExit(f"{' '.join(cmd)} failed:\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return p.stdout + p.stderr


def count(pattern, text, what):
    m = re.search(pattern, text, re.M)
    if not m:
        raise SystemExit(f'could not read the number of {what}')
    return int(m.group(1))


def test_counts():
    return {
        'Front end (`node --test`)': count(r'^. tests (\d+)', run(['node', '--test']), 'front-end tests'),
        'API (`unittest`)': count(r'^Ran (\d+) tests', run([sys.executable, '-W', 'ignore', '-m', 'unittest', 'discover', '-s', 'server/tests', '-t', '.']), 'API tests'),
        'ML pipeline (`unittest`)': count(r'^Ran (\d+) tests', run([sys.executable, '-W', 'ignore', '-m', 'unittest', 'discover', '-s', 'ml/tests', '-t', '.']), 'ML tests'),
        'Browser end-to-end (Playwright)': count(r'^Total: (\d+) tests?', run(['npx', '--no-install', 'playwright', 'test', '--list']), 'browser tests'),
    }


def existing_counts(text):
    """The test counts already in the README's results table (so a forecast refresh need not rerun every suite)."""
    block = text[text.index(START):text.index(END)]
    found = {m.group(1): int(m.group(2)) for m in re.finditer(r'^\| (?!\*\*Total)([^|]+?) \| (\d+) \|$', block, re.M)}
    if not found:
        raise SystemExit('no test counts in the README to keep; run without --keep-test-counts')
    return found


def section(tests):
    res = json.loads((ROOT / 'ml' / 'results.json').read_text(encoding='utf-8'))
    perf = json.loads((ROOT / 'docs' / 'PERFORMANCE.json').read_text(encoding='utf-8'))
    langs = re.findall(r"'([^']+)'", re.search(r'LANGUAGES = \[([^\]]+)\]', (ROOT / 'js' / 'store.js').read_text(encoding='utf-8')).group(1))
    run_ = res['run']
    columns = [('naive', 'Last price'), ('ma7', '7-day average'), ('seasonal', 'Same weekday last week'), ('model', 'LightGBM'), ('gated', 'Used by the app')]
    lines = [START, '', f"### Price forecasting — {res['overall']['n']:,} out-of-sample forecasts", '',
             f"{run_['dailyRecords']:,} daily mandi records ({run_['dataFrom']} to {run_['dataThrough']}), {run_['series']} market series, "
             f"{run_['folds']} walk-forward folds of {run_['testDays']} days, 1–{run_['horizonDays']} days ahead. MAPE in %, lower is better; **bold** is the best in the row.", '',
             '| Crop | ' + ' | '.join(n for _, n in columns) + ' |', '|---|' + '---:|' * len(columns)]
    for name, s in [*res['byCrop'].items(), ('All crops', res['overall'])]:
        best = min(s[k]['mape'] for k, _ in columns)
        lines.append(f'| {name} | ' + ' | '.join(f"**{s[k]['mape']}**" if s[k]['mape'] == best else str(s[k]['mape']) for k, _ in columns) + ' |')
    o = res['overall']
    best_simple = min(('naive', 'ma7', 'seasonal'), key=lambda k: o[k]['mape'])
    verdict = 'beats' if o['model']['mape'] < o[best_simple]['mape'] else 'does not beat'
    better = [c for c, s in res['byCrop'].items() if s['model']['mape'] < min(s[k]['mape'] for k in ('naive', 'ma7', 'seasonal'))]
    rows = versus(res)
    lines += ['', "#### LightGBM against last week's price", '',
              "The naive baseline is the price on the same weekday a week before the day being forecast. MAPE in %; a negative change means LightGBM had the smaller error.", '',
              *versus_table(rows), '']
    lines += [f"**Overall the model {verdict} the best simple baseline** ({o['model']['mape']}% against {o[best_simple]['mape']}% for the "
              f"{dict(columns)[best_simple].lower()}). It is the best method for: {', '.join(better) if better else 'no crop'}. "
              f"The 80% error band held the true price {o['bandCoveragePct']}% of the time. Full tables: [ml/results.md](ml/results.md).", '',
              '### Load test', '',
              f"{perf['buyers']} buyers bidding at once with {perf['farmers']} farmers connected live, on one development machine "
              f"([method and caveats](docs/PERFORMANCE.md)):", '', '| | p50 | p95 |', '|---|---:|---:|',
              f"| Place a bid | {perf['placeBid']['p50_ms']} ms | {perf['placeBid']['p95_ms']} ms |",
              f"| Bid sent → farmer notified | {perf['bidToFarmerScreen']['p50_ms']} ms | {perf['bidToFarmerScreen']['p95_ms']} ms |", '',
              f"{perf['requestsPerSecond']} requests/second during the burst; {perf['bidToFarmerScreen']['count']} of {perf['notificationsExpected']} notifications delivered; "
              f"{len(perf['errors'])} server errors.", '', '### Tests and languages', '', '| Suite | Tests |', '|---|---:|']
    lines += [f'| {k} | {v} |' for k, v in tests.items()]
    lines += [f'| **Total** | **{sum(tests.values())}** |', '', f"Interface languages: {len(langs)} ({', '.join(langs)}).", '',
              '<sub>Generated by `python scripts/readme_results.py`; do not edit by hand.</sub>', '', END]
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--check', action='store_true', help='do not write; fail if the section is out of date')
    ap.add_argument('--keep-test-counts', action='store_true', help='reuse the test counts already in the README instead of running every suite')
    args = ap.parse_args(argv)
    readme = ROOT / 'README.md'
    text = readme.read_text(encoding='utf-8')
    if START not in text or END not in text:
        raise SystemExit('README.md is missing the results markers')
    updated = text[:text.index(START)] + section(existing_counts(text) if args.keep_test_counts else test_counts()) + text[text.index(END) + len(END):]
    if args.check:
        if updated != text:
            raise SystemExit('README.md results are out of date: run python scripts/readme_results.py')
        print('README.md results are up to date')
    else:
        readme.write_text(updated, encoding='utf-8', newline='\n')
        print('README.md results updated')


if __name__ == '__main__':
    main()
