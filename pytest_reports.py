"""Record pytest call outcomes without altering test behavior."""
import json
import os
from run_checks import E

records = []


def pytest_runtest_logreport(report):
    if report.when == 'call':
        records.append(dict(nodeid=report.nodeid, outcome=report.outcome,
                            failure=str(report.longrepr) if report.failed else None))


def pytest_sessionfinish(session, exitstatus):
    (E / (os.environ['CHECK_NAME'] + '-tests.json')).write_text(
        json.dumps(dict(exit_code=int(exitstatus), tests=records), indent=2) + '\n')
