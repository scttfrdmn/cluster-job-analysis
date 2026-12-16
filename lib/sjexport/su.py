"""Service units (SUs) from a job export: su <jobs> <jobs_out> <prefix> <config|-> <by|auto> <period|->

Reads any job export (CSV, JSON or JSON Lines), adds per-job columns and
writes one summary CSV per grouping column. Per job:

    core_hours    cpus x walltime_used / 3600
    cpu_hours     cpu_time_used / 3600
    gpu_hours     gpus x walltime_used / 3600
    mem_gb_hours  mem_used (MB) / 1024 x walltime_used / 3600
    su_weight     from the config's [weights], by partition, queue or node_type
    su            the model's value x su_weight

cpus is the first of cpus_alloc, cpus_req, cpus and slots that the job has;
gpus the first of gpu_count and gpu_req. A value the export lacks leaves the
columns that need it blank, and blank rows count as no hours in the summaries.

The config is INI (see su.example.ini):

    [model]
    type = core_hours            ; or cpu_hours, normalized, custom
    [weights]
    default = 1.0
    gpu = 10.0                   ; partition, queue or node_type name (any case)
    [normalized]
    cpu_factor = 1.0             ; per CPU-hour
    memory_factor = 0.25         ; per GB-hour of mem_used
    gpu_factor = 0.0             ; per GPU-hour
    [custom]
    formula = core_hours + 4 * gpu_hours

A custom formula is arithmetic only: numbers, the variables in VARIABLES,
+ - * / // %, parentheses and min(), max(), abs(). It is parsed, never run.
"""

import ast
import configparser
import csv
import math
import os
import sys
from collections import OrderedDict
from datetime import date

from sjexport.tables import open_table, table_writer

MODELS = ('core_hours', 'cpu_hours', 'normalized', 'custom')
DIMENSIONS = ('user', 'group', 'account', 'partition', 'queue', 'qos', 'node_type')
PERIODS = ('day', 'week', 'month')
SU_COLUMNS = ['core_hours', 'cpu_hours', 'gpu_hours', 'mem_gb_hours', 'su_weight', 'su']
SUMMARY_COLUMNS = ['jobs', 'core_hours', 'cpu_hours', 'gpu_hours', 'mem_gb_hours', 'su',
                   'avg_su_per_job']
CPU_COLUMNS = ('cpus_alloc', 'cpus_req', 'cpus', 'slots')
GPU_COLUMNS = ('gpu_count', 'gpu_req')
WEIGHT_COLUMNS = ('partition', 'queue', 'node_type')
VARIABLES = ('cpus', 'gpus', 'nodes', 'walltime_hours', 'cpu_hours', 'core_hours', 'gpu_hours',
             'memory_gb', 'mem_gb_hours')
FUNCTIONS = {'min': min, 'max': max, 'abs': abs}
ARITY = {'min': (2, 20), 'max': (2, 20), 'abs': (1, 1)}
MAX_FORMULA = 500


class SUError(Exception):
    """A config or input that can't be used."""


# ---------------------------------------------------------------------------
# Custom formulas: a small arithmetic evaluator over a parsed expression
# ---------------------------------------------------------------------------

BINARY = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
}
UNARY = {ast.UAdd: lambda a: a, ast.USub: lambda a: -a}


def number_of(node):
    """The value of a numeric literal node, or None (ast.Num before 3.8)."""
    value = getattr(node, 'value', getattr(node, 'n', None))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def check_formula(text):
    """Parse a custom formula and check every part of it; return the tree."""
    if not text or not text.strip():
        raise SUError('[custom] formula is empty')
    if len(text) > MAX_FORMULA:
        raise SUError(f'[custom] formula is longer than {MAX_FORMULA} characters')
    try:
        tree = ast.parse(text.strip(), mode='eval')
    except SyntaxError:
        raise SUError('[custom] formula is not a valid expression') from None

    def check(node):
        if isinstance(node, ast.Expression):
            return check(node.body)
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            return check(node.left) and check(node.right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY:
            return check(node.operand)
        if isinstance(node, ast.Name) and node.id in VARIABLES:
            return True
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in FUNCTIONS and not node.keywords):
            low, high = ARITY[node.func.id]
            if not low <= len(node.args) <= high:
                raise SUError(f'[custom] formula: {node.func.id}() takes '
                              f"{low if low == high else f'{low} to {high}'} argument(s)")
            return all(check(a) for a in node.args)
        if number_of(node) is not None and type(node).__name__ in ('Num', 'Constant'):
            return True
        if isinstance(node, ast.Name):
            raise SUError(f"[custom] formula: unknown name '{node.id}'. "
                          f"Variables: {', '.join(VARIABLES)}; functions: min, max, abs")
        raise SUError('[custom] formula: only numbers, variables, + - * / // %, '
                      'parentheses and min(), max(), abs() are allowed')
    check(tree)
    return tree


def evaluate(tree, values):
    """Evaluate a checked formula; None if a variable it uses is blank.

    Raises ZeroDivisionError or OverflowError as Python does.
    """
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.BinOp):
            left, right = ev(node.left), ev(node.right)
            if left is None or right is None:
                return None
            return BINARY[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp):
            operand = ev(node.operand)
            return None if operand is None else UNARY[type(node.op)](operand)
        if isinstance(node, ast.Name):
            return values.get(node.id)
        if isinstance(node, ast.Call):
            args = [ev(a) for a in node.args]
            return None if any(a is None for a in args) else FUNCTIONS[node.func.id](*args)
        return number_of(node)
    return ev(tree)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def positive_float(section, key, text):
    try:
        value = float(text)
    except ValueError:
        raise SUError(f'[{section}] {key} = {text!r} is not a number') from None
    if not math.isfinite(value) or value < 0:
        raise SUError(f'[{section}] {key} must be a number, zero or more')
    return value


def default_config():
    return {'model': 'core_hours', 'weights': {}, 'default_weight': 1.0,
            'factors': {'cpu_factor': 1.0, 'memory_factor': 0.0, 'gpu_factor': 0.0},
            'formula': None, 'formula_text': ''}


def load_config(path):
    """The SU config from an INI file; the default (core-hours, weight 1) for None."""
    config = default_config()
    if path is None:
        return config
    parser = configparser.ConfigParser(inline_comment_prefixes=('#', ';'), interpolation=None)
    try:
        with open(path, encoding='utf-8') as fh:
            parser.read_file(fh)
    except configparser.Error as exc:
        raise SUError(f'{path} is not a valid INI file ({exc.__class__.__name__})') from None
    known = {'model', 'weights', 'normalized', 'custom'}
    unknown = set(parser.sections()) - known
    if unknown:
        raise SUError(f"{path}: unknown section(s): {', '.join(sorted(unknown))}")
    model = parser.get('model', 'type', fallback='core_hours').strip().lower()
    if model not in MODELS:
        raise SUError(f"[model] type = {model!r}: expected one of {', '.join(MODELS)}")
    config['model'] = model
    if parser.has_section('weights'):
        for key, text in parser.items('weights'):
            weight = positive_float('weights', key, text)
            if key == 'default':
                config['default_weight'] = weight
            else:
                config['weights'][key.lower()] = weight
    if parser.has_section('normalized'):
        for key, text in parser.items('normalized'):
            if key not in config['factors']:
                raise SUError(f"[normalized] {key}: expected {', '.join(config['factors'])}")
            config['factors'][key] = positive_float('normalized', key, text)
    if model == 'custom':
        text = parser.get('custom', 'formula', fallback='')
        config['formula'] = check_formula(text)
        config['formula_text'] = text.strip()
    return config


def describe(config):
    """One line saying how SUs are counted."""
    model = config['model']
    if model == 'normalized':
        f = config['factors']
        how = (f"normalized: ({f['cpu_factor']:g} x core_hours + {f['memory_factor']:g} x "
               f"mem_gb_hours + {f['gpu_factor']:g} x gpu_hours)")
    elif model == 'custom':
        how = f"custom: {config['formula_text']}"
    else:
        how = model
    weights = ', '.join(f'{k}={v:g}' for k, v in sorted(config['weights'].items()))
    return f"SU = {how} x weight (default {config['default_weight']:g}{'; ' + weights if weights else ''})"


# ---------------------------------------------------------------------------
# Per job
# ---------------------------------------------------------------------------

def to_number(text):
    """A cell as a float, or None if blank or not a number (or negative)."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def first_number(job, columns):
    for column in columns:
        value = to_number(job.get(column))
        if value is not None:
            return value
    return None


def job_weight(job, config):
    """The weight of the first of partition, queue and node_type that the config names."""
    for column in WEIGHT_COLUMNS:
        for name in (job.get(column) or '').lower().split(','):
            name = name.strip()
            if name and name in config['weights']:
                return config['weights'][name]
    return config['default_weight']


def job_values(job, has_gpu_columns):
    """The variables a model or formula can use, None where the export lacks them."""
    cpus = first_number(job, CPU_COLUMNS)
    gpus = first_number(job, GPU_COLUMNS)
    if gpus is None and has_gpu_columns:
        gpus = 0.0  # the export reports GPUs, and this job had none
    wall = to_number(job.get('walltime_used'))
    hours = None if wall is None else wall / 3600
    mem_mb = to_number(job.get('mem_used'))
    cpu_time = to_number(job.get('cpu_time_used'))

    def times(a, b):
        return None if a is None or b is None else a * b
    memory_gb = None if mem_mb is None else mem_mb / 1024
    return {
        'cpus': cpus, 'gpus': gpus, 'nodes': to_number(job.get('nodes')),
        'walltime_hours': hours,
        'cpu_hours': None if cpu_time is None else cpu_time / 3600,
        'core_hours': times(cpus, hours),
        'gpu_hours': times(gpus, hours),
        'memory_gb': memory_gb,
        'mem_gb_hours': times(memory_gb, hours),
    }


def model_value(values, config):
    model = config['model']
    if model in ('core_hours', 'cpu_hours'):
        return values[model]
    if model == 'normalized':
        f = config['factors']
        total = 0.0
        for factor, name in ((f['cpu_factor'], 'core_hours'), (f['memory_factor'], 'mem_gb_hours'),
                             (f['gpu_factor'], 'gpu_hours')):
            if factor:
                if values[name] is None:
                    return None
                total += factor * values[name]
        return total
    try:
        value = evaluate(config['formula'], values)
    except (ZeroDivisionError, OverflowError):
        return None
    return value if value is not None and math.isfinite(value) else None


def fmt(value):
    """A number for the output: blank for None, at most 4 decimal places."""
    if value is None:
        return ''
    text = f'{value:.4f}'.rstrip('0').rstrip('.')
    return '0' if text in ('', '-0') else text


def job_su(job, config, has_gpu_columns):
    """The SU columns of one job, as numbers (None = blank)."""
    values = job_values(job, has_gpu_columns)
    weight = job_weight(job, config)
    raw = model_value(values, config)
    return {
        'core_hours': values['core_hours'], 'cpu_hours': values['cpu_hours'],
        'gpu_hours': values['gpu_hours'], 'mem_gb_hours': values['mem_gb_hours'],
        'su_weight': weight, 'su': None if raw is None else raw * weight,
    }


# ---------------------------------------------------------------------------
# Summaries
# ---------------------------------------------------------------------------

def period_of(job, period):
    """The day, ISO week or month a job ended in ('' if it has no end time)."""
    when = (job.get('end_time') or '').strip().replace('T', ' ')
    if len(when) < 10 or when[4] != '-' or when[7] != '-':
        return ''
    if period == 'month':
        return when[:7]
    if period == 'day':
        return when[:10]
    try:
        year, week, _ = date(int(when[:4]), int(when[5:7]), int(when[8:10])).isocalendar()
    except ValueError:
        return ''
    return f'{year}-W{week:02d}'


def new_totals():
    return {'jobs': 0, 'core_hours': 0.0, 'cpu_hours': 0.0, 'gpu_hours': 0.0,
            'mem_gb_hours': 0.0, 'su': 0.0}


def add(totals, su):
    totals['jobs'] += 1
    for key in ('core_hours', 'cpu_hours', 'gpu_hours', 'mem_gb_hours', 'su'):
        if su[key] is not None:
            totals[key] += su[key]


def summary_rows(groups, period):
    """Summary rows, largest SU first within each period."""
    rows = []
    keys = sorted(groups, key=lambda k: (k[0], -groups[k]['su'], k[1]))
    for key in keys:
        t = groups[key]
        row = [key[0]] if period else []
        row += [key[1], str(t['jobs'])]
        row += [fmt(t[k]) for k in ('core_hours', 'cpu_hours', 'gpu_hours', 'mem_gb_hours', 'su')]
        row.append(fmt(t['su'] / t['jobs']) if t['jobs'] else '')
        rows.append(row)
    return rows


def write_csv(path, header, rows):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', newline='', encoding='utf-8') as out:
        writer = csv.writer(out)
        writer.writerow(header)
        writer.writerows(rows)
    os.chmod(path, 0o600)


AUTO_DIMENSIONS = ('user', 'account', 'partition', 'queue')


def report(jobs_path, jobs_out, prefix, config, by, period):
    """Write the jobs file with SU columns and one summary per column in by.

    by None means user, account and partition or queue: those the file has
    and at least one job has a value in.
    Returns (jobs, jobs_without_su, {dimension: summary path}).
    """
    jobs = no_su = 0
    with open_table(jobs_path) as (header, rows):
        if not header:
            raise SUError(f'{jobs_path} is empty')
        auto = by is None
        if auto:
            by = [d for d in AUTO_DIMENSIONS if d in header]
        groups = {dim: OrderedDict() for dim in by}
        missing = [dim for dim in by if dim not in header]
        if missing:
            raise SUError(f"{jobs_path} has no {', '.join(missing)} column; "
                          f"its columns: {', '.join(header)}")
        clash = [c for c in SU_COLUMNS if c in header]
        if clash:
            raise SUError(f"{jobs_path} already has {', '.join(clash)}: is it an SU report?")
        has_gpu_columns = any(c in header for c in GPU_COLUMNS)
        out_header = header + SU_COLUMNS
        with table_writer(jobs_out, out_header) as write:
            for cells in rows:
                job = dict(zip(header, cells))
                su = job_su(job, config, has_gpu_columns)
                write(list(cells) + [''] * (len(header) - len(cells))
                      + [fmt(su[c]) for c in SU_COLUMNS])
                jobs += 1
                if su['su'] is None:
                    no_su += 1
                when = period_of(job, period) if period else ''
                for dim in by:
                    key = (when, job.get(dim) or '')
                    add(groups[dim].setdefault(key, new_totals()), su)
    os.chmod(jobs_out, 0o600)
    if auto:
        # Skip a column no job has a value in, such as HTCondor's queue
        by = [dim for dim in by if any(key[1] for key in groups[dim])]
    paths = {}
    for dim in by:
        path = f'{prefix}_su_by_{dim}.csv'
        header = ([period] if period else []) + [dim] + SUMMARY_COLUMNS
        write_csv(path, header, summary_rows(groups[dim], period))
        paths[dim] = path
    return jobs, no_su, paths


def main(argv):
    if len(argv) != 7:
        print('usage: su <jobs> <jobs_out> <prefix> <config|-> <by,...|auto> <period|->',
              file=sys.stderr)
        return 2
    jobs_path, jobs_out, prefix, config_path, by_text, period = argv[1:]
    try:
        config = load_config(None if config_path == '-' else config_path)
        by = None if by_text == 'auto' else [d for d in by_text.split(',') if d]
        if by is not None and (not by or len(set(by)) != len(by)
                               or any(d not in DIMENSIONS for d in by)):
            raise SUError(f"--by: expected a comma-separated list of {', '.join(DIMENSIONS)}")
        period = None if period == '-' else period
        if period is not None and period not in PERIODS:
            raise SUError(f"--period: expected one of {', '.join(PERIODS)}")
        print(describe(config))
        jobs, no_su, paths = report(jobs_path, jobs_out, prefix, config, by, period)
    except SUError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    except (OSError, ValueError, csv.Error) as exc:
        print(f'ERROR: could not read or write a file ({exc.__class__.__name__}: {exc})',
              file=sys.stderr)
        return 1
    print(f'Jobs: {jobs}')
    if no_su:
        print(f'WARNING: {no_su} of {jobs} jobs have no SU: the export lacks a value the model '
              'needs (CPUs, walltime_used, cpu_time_used or mem_used). They count as no hours.')
    print(f'Jobs with SU columns: {jobs_out}')
    for dim, path in paths.items():
        print(f'Summary by {dim}: {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
