# Set KM_TEST_HANG_DUMP to a number of seconds to make a test run that is still going after that long print where every thread is, and stop.
# CI uses it: a hung test would otherwise sit until the job's time limit with nothing to say which one it was.
import faulthandler
import os
import sys

_seconds = os.environ.get('KM_TEST_HANG_DUMP')
if _seconds:
    faulthandler.dump_traceback_later(int(_seconds), exit=True, file=sys.stderr)
