import os
import sys

# Make `playtodecker` (plugin/py_modules) and the test helpers importable, as Decky does at run time.
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "py_modules"))
sys.path.insert(0, HERE)
