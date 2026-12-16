"""Unit conversions for scheduler memory values."""
import re

QACCT_MEM_RE = re.compile(r'^(\d+(?:\.\d+)?)([KMGTP]?)B?$', re.IGNORECASE)
QACCT_MEM_MULTIPLIERS = {'': 1, 'K': 1024, 'M': 1024 ** 2, 'G': 1024 ** 3,
                         'T': 1024 ** 4, 'P': 1024 ** 5}


def qacct_mem_mb(value, unit_bytes=1):
    """Convert a qacct memory value to whole MB (MiB), or '' if not reported.

    qacct prints memory with a 1024-based suffix: '2.479G' (SGE, OGS, Univa
    and Altair Grid Engine) or '2.479GB' (Son of Grid Engine). Values below
    1 KiB have no suffix, and some builds print every value as a plain
    number, so a plain number is a count of unit_bytes: 1 for maxvmem, which
    is in bytes, and 1024 for ru_maxrss, which is getrusage's KB. Son of Grid
    Engine prints ru_maxrss with the same suffixes without converting it from
    KB, so its '7.004KB' is 7.004 * 1024 KB; multiplying by unit_bytes
    covers that too. Zero means the value wasn't collected, so it is blank,
    as is anything that can't be read.
    """
    match = QACCT_MEM_RE.match((value or '').strip())
    if not match:
        return ''
    size = float(match.group(1)) * QACCT_MEM_MULTIPLIERS[match.group(2).upper()] * unit_bytes
    if size <= 0:
        return ''
    return str(int(size / (1024 * 1024)))
