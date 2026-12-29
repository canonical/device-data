import runpy
import tempfile
import unittest
from pathlib import Path


packaging = Path(__file__).resolve().parent
stage = runpy.run_path(packaging / 'stage.py')['stage']
VS = 'x86_64-kvm_x86_64-r0'
ARM = 'arm64-qemu_armv8a-r0'


class SourceTest(unittest.TestCase):
    def test_native_source_includes_vendor_libraries(self):
        for name in ('supermicro/x86_64-supermicro_sse_t7132s-r0/lib_ivm_serdes_pltfm.so',
                     'wistron/x86_64-wistron_sw_to3200k-r0/libplatform.so'):
            self.assertTrue((packaging.parent / name).is_file(), name)


class StageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'src'
        self.dest = Path(tmp.name) / 'device'
        self.vs = self.root / 'virtual' / VS
        self.vs.mkdir(parents=True)
        (self.vs.parent / ARM).symlink_to(VS)

    def test_flatten_and_generate(self):
        shared = self.root / 'common/profiles/ports'
        shared.parent.mkdir(parents=True)
        shared.write_text('# ports\n\nEthernet0 1,2 etp1 0 Ext 100000 Eth1 3 4\n')
        board = self.root / 'vendor/board'
        sku = board / 'Example'
        sku.mkdir(parents=True)
        (sku / 'port_config.ini').symlink_to('../../../common/profiles/ports')
        (sku / 'context_config.json').write_text('{}')
        (board / 'platform_asic').write_text('broadcom\n')
        (board / 'asic.conf').write_text('NUM_ASIC=2\n')
        (board / 'chassisdb.conf').touch()
        for i in ('0', '1'):
            (sku / i).mkdir()
            (sku / i / 'port_config.ini').symlink_to('../port_config.ini')
        (self.root / 'debian/tools').mkdir(parents=True)
        (self.root / '.git/objects').mkdir(parents=True)
        stage(self.root, self.dest)

        self.assertEqual({p.name for p in self.dest.iterdir()}, {VS, ARM, 'profiles', 'board'})
        self.assertFalse(any(p.is_symlink() for p in self.dest.rglob('*')))
        self.assertTrue((sku / 'port_config.ini').is_symlink())
        self.assertFalse((self.vs / 'platform_asic').exists())
        self.assertEqual((self.dest / VS / 'platform_asic').read_text(), 'vs\nvpp\n')
        target = self.dest / VS / 'Example'
        self.assertEqual((target / 'asic.conf').read_text(), 'NUM_ASIC=2\n')
        self.assertFalse((target / 'context_config.json').exists())
        self.assertEqual((target / 'lanemap.ini').read_text(), 'eth2:1,2\nCpu0:999\n')
        self.assertEqual((target / '0/coreportindexmap.ini').read_text(), 'eth2:3,4\nCpu0:0,0\n')
        self.assertEqual((target / '1/lanemap.ini').read_text(), 'eth4:1,2\nCpu0:999\n')
        for name in ('sai', 'sai_mlnx', 'sai_vpp', 'pai'):
            self.assertEqual((target / f'{name}.profile').read_bytes(),
                             (packaging / 'vs' / f'{name}.vs_profile').read_bytes())
        for path in target.rglob('*'):
            if path.is_file():
                self.assertTrue(path.samefile(self.dest / ARM / 'Example' / path.relative_to(target)))

    def test_simx_isolated_and_existing_vs_preserved(self):
        sku = self.root / 'mellanox/board/Example'
        sku.mkdir(parents=True)
        (sku / 'sai.profile').write_text('KEY=1')
        (sku.parent.parent / 'board_simx-r0').symlink_to('board')
        (self.vs / 'Example').mkdir()
        (self.vs / 'Example/lanemap.ini').write_text('eth1:8\n')
        stage(self.root, self.dest)
        self.assertEqual((self.dest / 'board_simx-r0/Example/sai.profile').read_text(),
                         'KEY=1\nSAI_KEY_IS_SIMX=1\n')
        self.assertEqual((self.dest / 'board/Example/sai.profile').read_text(), 'KEY=1')
        self.assertEqual((self.dest / VS / 'Example/lanemap.ini').read_text(), 'eth1:8\n')

    def test_reject_external_link(self):
        (self.vs / 'escape').symlink_to(self.root.parent)
        with self.assertRaisesRegex(ValueError, 'outside device data'):
            stage(self.root, self.dest)

    def test_reject_duplicate_platform(self):
        for vendor in ('one', 'two'):
            (self.root / vendor / 'board').mkdir(parents=True)
        with self.assertRaises(FileExistsError):
            stage(self.root, self.dest)

    def test_reject_unknown_asic(self):
        board = self.root / 'vendor/board'
        board.mkdir(parents=True)
        (board / 'platform_asic').write_text('unknown\n')
        with self.assertRaisesRegex(ValueError, 'unknown'):
            stage(self.root, self.dest)

    def test_reject_invalid_breakout(self):
        (self.vs / 'hwsku.json').write_text('{"interfaces":{"Ethernet0":{}}}')
        with self.assertRaisesRegex(ValueError, 'default_brkout_mode'):
            stage(self.root, self.dest)


if __name__ == '__main__':
    unittest.main()
