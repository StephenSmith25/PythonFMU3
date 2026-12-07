"""Reports which Python runs it, for test_embedded_python.py. Needs numpy."""
import json
import os
import sys

import numpy as np

from pythonfmu3 import Fmi3Slave, Output


class EmbedProbe(Fmi3Slave):
    total: float = Output(0.0)            # value reference 1

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        report = os.environ.get("PYTHONFMU3_PROBE_REPORT")
        if report:
            libpython = []
            if os.path.exists("/proc/self/maps"):     # Linux: the libpython actually loaded
                with open("/proc/self/maps") as maps:
                    libpython = sorted({line.split()[-1] for line in maps if "/libpython3" in line})
            with open(report, "w") as f:
                json.dump({"prefix": sys.prefix, "version": list(sys.version_info[:2]), "libpython": libpython,
                           "numpy": np.__file__, "pythonfmu3": sys.modules["pythonfmu3"].__file__}, f)

    def do_step(self, current_time, step_size):
        self.total = float(np.arange(4.0).sum())   # 6.0
        return True
