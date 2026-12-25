#!/usr/bin/env python3
"""Compatibility facade — delegates all logic to app/test_analysis_core.py (Single Source of Truth)."""
from test_analysis_core import *  # noqa: F401, F403

if __name__ == "__main__":
    main()  # noqa: F405
