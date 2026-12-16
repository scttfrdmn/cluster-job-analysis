"""State for incremental exports (--incremental): where the last export ended.

The state file is JSON, owner-only, and replaced in one step:

    {"format": "sjexport-state", "version": 1, "scheduler": "slurm",
     "covered_until": "2024-01-31T23:59:59", "last_run": "2024-02-01T06:00:12",
     "last_output": "slurm_jobs_with_users_20240201.csv", "records": 1234}

covered_until is local time, like the schedulers' own dates. A state saved
from epoch seconds (HTCondor) also keeps them, as covered_until_epoch, since a
local time in the hour clocks go back is ambiguous. Commands:

    export_state next <state> <scheduler> <strftime>   the next start date, or nothing
    export_state since <state> <scheduler>             covered_until as epoch seconds, or nothing
    export_state save <state> <scheduler> <covered_until|@epoch> <output> <records>
    export_state before <date> <strftime> <days>        the date that many days earlier
    export_state ended <csv> <from> <to>                keep the jobs whose end_time is in
                                                        [from, to]; prints kept and dropped

A file that isn't a state file, or one for another scheduler, is an error:
the export stops rather than starting over. --reset starts over.
"""

import csv
import json
import os
import sys
import time
from datetime import datetime, timedelta

FORMAT = 'sjexport-state'
VERSION = 1
TIME_FORMAT = '%Y-%m-%dT%H:%M:%S'


class StateError(Exception):
    """A state file that can't be used."""


def load_state(path, scheduler):
    """The state dict, or None if there is no file yet."""
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StateError(f'{path} is not a readable export state file ({exc.__class__.__name__}).') from None
    if not isinstance(data, dict) or data.get('format') != FORMAT or data.get('version') != VERSION:
        raise StateError(f'{path} is not an export state file.')
    if data.get('scheduler') != scheduler:
        raise StateError(f"{path} is the state of a {data.get('scheduler')} export, not {scheduler}.")
    try:
        data['covered_until'] = datetime.strptime(data.get('covered_until', ''), TIME_FORMAT)
    except (TypeError, ValueError):
        raise StateError(f'{path} has no readable covered_until time.') from None
    epoch = data.get('covered_until_epoch')
    if epoch is not None and (not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 0):
        raise StateError(f'{path} has an unreadable covered_until_epoch.')
    return data


def next_start(state, pattern):
    """The day after the last one covered, in the scheduler's date format."""
    return (state['covered_until'] + timedelta(seconds=1)).strftime(pattern)


def covered_epoch(state):
    """covered_until as epoch seconds, for HTCondor's CompletionDate."""
    if state.get('covered_until_epoch') is not None:
        return state['covered_until_epoch']
    return int(time.mktime(state['covered_until'].timetuple()))


def save_state(path, scheduler, covered_until, output, records, now=None):
    """Write the state file, owner-only, replacing any old one in one step."""
    epoch = None
    if covered_until.startswith('@'):  # epoch seconds, from HTCondor
        epoch = int(covered_until[1:])
        if epoch < 0:
            raise ValueError(f'negative epoch: {epoch}')
        covered_until = datetime.fromtimestamp(epoch).strftime(TIME_FORMAT)
    datetime.strptime(covered_until, TIME_FORMAT)  # refuse a malformed time
    data = {
        'format': FORMAT,
        'version': VERSION,
        'scheduler': scheduler,
        'covered_until': covered_until,
        'last_run': (now or datetime.now()).strftime(TIME_FORMAT),
        'last_output': os.path.basename(output),
        'records': int(records),
    }
    if epoch is not None:
        data['covered_until_epoch'] = epoch
    tmp = f'{path}.tmp.{os.getpid()}'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, indent=2)
            fh.write('\n')
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return data


def days_before(date, pattern, days):
    """date, in the strftime pattern, moved back a number of days."""
    return (datetime.strptime(date, pattern) - timedelta(days=int(days))).strftime(pattern)


def end_key(value):
    """An end_time as 'YYYY-MM-DD HH:MM:SS' for comparison, or '' if it has none."""
    value = value.strip().replace('T', ' ')[:19]
    try:
        datetime.strptime(value, '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return ''
    return value


def keep_ended(path, start, end):
    """Keep the rows of an export whose end_time is in [start, end]: (kept, dropped).

    For exporters whose scheduler selects jobs by start time (UGE's qacct), so
    an --incremental run exports each job once, in the run that covers the day
    it ended. The file is replaced in one step and stays owner-only.
    """
    start, end = end_key(start), end_key(end)
    if not start or not end:
        raise ValueError('expected YYYY-MM-DDTHH:MM:SS bounds')
    kept = dropped = 0
    tmp = f'{path}.tmp.{os.getpid()}'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with open(path, newline='', encoding='utf-8') as src, \
                os.fdopen(fd, 'w', newline='', encoding='utf-8') as out:
            reader = csv.reader(src)
            writer = csv.writer(out)
            header = next(reader, None)
            if header is not None:
                writer.writerow(header)
                if 'end_time' not in header:
                    raise ValueError(f'{path} has no end_time column')
                col = header.index('end_time')
                for row in reader:
                    when = end_key(row[col]) if col < len(row) else ''
                    if when and start <= when <= end:
                        writer.writerow(row)
                        kept += 1
                    else:
                        dropped += 1
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return kept, dropped


def main(argv):
    try:
        if len(argv) == 5 and argv[1] == 'next':
            state = load_state(argv[2], argv[3])
            if state is not None:
                print(next_start(state, argv[4]))
        elif len(argv) == 4 and argv[1] == 'since':
            state = load_state(argv[2], argv[3])
            if state is not None:
                print(covered_epoch(state))
        elif len(argv) == 7 and argv[1] == 'save':
            save_state(argv[2], argv[3], argv[4], argv[5], argv[6])
        elif len(argv) == 5 and argv[1] == 'before':
            print(days_before(argv[2], argv[3], argv[4]))
        elif len(argv) == 5 and argv[1] == 'ended':
            print(*keep_ended(argv[2], argv[3], argv[4]))
        else:
            print('usage: export_state next|since|save ...', file=sys.stderr)
            return 2
    except (StateError, ValueError, OSError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        if isinstance(exc, StateError):
            print('Fix or remove the state file, or run with --reset to start over.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
