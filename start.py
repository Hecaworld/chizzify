#!/usr/bin/env python3
"""Open the dependency-free guided system installer before any app packages exist."""
import os
import sys
ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    if sys.version_info < (3, 10):
        print('Open the Start Chizzify launcher for your OS; it can install a supported Python.')
        return 1
    sys.path.insert(0, os.path.join(ROOT, 'bootstrap'))
    import installer
    installer.serve()
    return 0


if __name__ == '__main__':
    sys.exit(main())
