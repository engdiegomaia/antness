import argparse
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import antness


class Terminal(io.StringIO):
    def __init__(self, encoding='utf-8', tty=True):
        super().__init__()
        self._encoding = encoding
        self._tty = tty

    @property
    def encoding(self):
        return self._encoding

    def isatty(self):
        return self._tty


class BrandingTests(unittest.TestCase):
    def test_unicode_logo_matches_asset(self):
        asset = Path(antness.__file__).parent / 'assets/branding/logo-unicode.txt'
        self.assertEqual(asset.read_text(encoding='utf-8').rstrip(),
                         antness.LOGO + '\n\n  ' + antness.TAGLINE)

    def test_ascii_fallback(self):
        result = antness.render_banner(Terminal('ascii'), no_color=True, columns=80)
        result.encode('ascii')
        self.assertIn('A N T N E S S', result)

    def test_narrow_terminal(self):
        self.assertEqual(antness.render_banner(Terminal(), columns=20),
                         f'Antness {antness.VERSION}')

    def test_no_color(self):
        with patch.dict(os.environ, {'NO_COLOR': '1'}):
            self.assertNotIn('\x1b', antness.render_banner(Terminal(), columns=80))
        self.assertNotIn('\x1b', antness.render_banner(Terminal(), no_color=True, columns=80))

    def test_color(self):
        with patch.dict(os.environ, {'TERM': 'xterm'}, clear=True):
            self.assertIn('\x1b[92m', antness.render_banner(Terminal(), columns=80))

    def test_banner_only_interactive_text(self):
        for fmt, hidden, tty in [('json', False, True), ('text', True, True), ('text', False, False)]:
            with self.subTest(fmt=fmt, hidden=hidden, tty=tty):
                stream = Terminal(tty=tty)
                args = argparse.Namespace(format=fmt, no_banner=hidden, no_color=True)
                antness.show_banner(args, stream)
                self.assertEqual(stream.getvalue(), '')
        stream = Terminal()
        args = argparse.Namespace(format='text', no_banner=False, no_color=True)
        antness.show_banner(args, stream)
        self.assertIn(antness.LOGO, stream.getvalue())

    def test_cli_json_and_version(self):
        cli = [sys.executable, str(Path(antness.__file__).resolve())]
        with tempfile.TemporaryDirectory() as root:
            for cmd in [['project', 'inspect'], ['init']]:
                result = subprocess.run(cli + ['--project', root, '--format', 'json'] + cmd,
                                        capture_output=True, text=True, check=True)
                self.assertEqual(json.loads(result.stdout)['project'], Path(root).name)
            self.assertFalse((Path(root) / '.antness').exists())
        result = subprocess.run(cli + ['--version'], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), f'Antness {antness.VERSION}')


if __name__ == '__main__':
    unittest.main()
