"""The command itself."""
from tests.support import KitTest


class CommandTest(KitTest):
    def test_help_and_mistakes(self):
        self.assertEqual(self.evalkit("--help").returncode, 0)
        self.assertEqual(self.evalkit().returncode, 2)
        self.assertEqual(self.evalkit("no-such-command").returncode, 2)
