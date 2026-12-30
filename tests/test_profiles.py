"""Portable approximation for fixture tests. Build.cmd also runs the Win32 parser."""
import re
import sys
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from smooth import storage
from source import zapret_lite as core

def portable(s):
    return [v.replace('"','') for v in re.findall(r'(?:[^\s"]+|"[^"]*")+',s)]

class Profiles(unittest.TestCase):
    def test_templates(self):
        base=Path(__file__).resolve().parents[1]/'source'
        with tempfile.TemporaryDirectory() as tmp:
            storage.init(Path(tmp))
            context=nullcontext() if sys.platform=='win32' else patch.object(core,'split_win_args',portable)
            with context:
                for profile in core.template_filenames():
                    for enabled in (False,True):
                        with self.subTest(profile=profile,discord=enabled):
                            args=core.build_runtime_args(profile,base/'zapret_base',enabled)
                            text=' '.join(args).lower()
                            self.assertIn('--wf-tcp-out=',text)
                            self.assertNotIn('gamefilter',text)
                            self.assertNotIn('--ipset=',text)
                            self.assertEqual('discord voice' in text,enabled)
