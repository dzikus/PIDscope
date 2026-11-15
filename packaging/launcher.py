"""The packaged program: the window, or the CLI when given a subcommand (pidscope.cli.app_main)."""
import sys

from pidscope.cli import app_main

if __name__ == '__main__':
    sys.exit(app_main())
