"""Made with skewtape (https://skewtape.com). The demo agent on a fake API and a fake model, run as a command:
the recorder's test records this in a pseudo-terminal."""

import sys

from test_demo_agent import demo, fake_toolkit, the_script

sys.exit(demo.main(sys.argv[1:], model=the_script(), toolkit=fake_toolkit()))
