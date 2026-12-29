"""Stage the device tree without modifying vendor files or following external links."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

VS = 'x86_64-kvm_x86_64-r0'
ARM = 'arm64-qemu_armv8a-r0'
ASICS = set('''aspeed barefoot broadcom broadcom-dnx broadcom-legacy-th centec
               centec-arm64 clounix generic marvell-prestera marvell-teralynx
               mellanox nephos nokia-vs nvidia-bluefield p4 pddf pensando vpp vs'''.split())


def check_platform(board):
    asic = board / 'platform_asic'
    markers = ('default_sku', 'installer.conf', 'led_proc_init.soc', 'asic.conf')
    if asic.exists() or any((board / name).is_file() for name in markers):
        values = set(asic.read_text().splitlines())
        if not values or not values <= ASICS:
            raise ValueError(f'{asic}: invalid ASICs: {values - ASICS}')

    for path in board.rglob('*.json'):
        if path.name not in ('platform.json', 'hwsku.json', 'media_settings.json'):
            continue
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError as error:
            raise ValueError(f'{path}: {error}') from error
        if not isinstance(data, dict) or not data:
            raise ValueError(f'{path}: expected a nonempty object')
        if path.name == 'media_settings.json':
            if not all(isinstance(v, dict) for v in data.values()):
                raise ValueError(f'{path}: invalid media settings')
            continue
        if not isinstance(data.get('interfaces'), dict):
            raise ValueError(f'{path}: invalid interfaces')
        required = ({'index': str, 'lanes': str, 'breakout_modes': dict}
                    if path.name == 'platform.json' else {'default_brkout_mode': str})
        for port, attrs in data['interfaces'].items():
            if not (port.startswith('Ethernet') and port[8:].isdigit() and isinstance(attrs, dict)):
                raise ValueError(f'{path}: invalid port {port}')
            for key, kind in required.items():
                if not attrs.get(key) or not isinstance(attrs[key], kind):
                    raise ValueError(f'{path}: invalid {key} for {port}')


def mark_simx(board):
    for profile in board.rglob('sai.profile'):
        data = profile.read_bytes()
        if any(line.startswith(b'SAI_KEY_IS_SIMX=') for line in data.splitlines()):
            continue
        with profile.open('ab') as stream:
            if data and not data.endswith(b'\n'):
                stream.write(b'\n')
            stream.write(b'SAI_KEY_IS_SIMX=1\n')


def stage(root, dest):
    alias = root / 'virtual' / ARM
    if alias.readlink() != Path(VS):
        raise ValueError(f'Unexpected VS alias: {alias}')
    vendors = {v for v in root.glob('[!.]*') if v.name != 'debian' and v.is_dir()}
    for vendor in sorted(vendors):
        if vendor.is_symlink():
            raise ValueError(f'Unexpected vendor link: {vendor}')
        for path in vendor.rglob('*'):
            if path.is_symlink() and not vendors.intersection(path.resolve(strict=True).parents):
                raise ValueError(f'Link outside device data: {path}')

    for vendor in sorted(vendors):
        for board in sorted(vendor.glob('[!.]*')):
            if board == alias:
                continue
            if board.name == ARM:
                raise ValueError(f'Duplicate VS alias: {board}')
            target = dest / board.name
            shutil.copytree(board, target)
            if board.name == VS:
                (target / 'platform_asic').write_text('vs\nvpp\n')
            if vendor.name == 'mellanox' and '_simx' in board.name:
                mark_simx(target)
            check_platform(target)

    generator = Path(__file__).parent / 'vs' / 'generate_vs_hwsku.py'
    subprocess.run([sys.executable, '-I', generator, dest], check=True)
    subprocess.run(['cp', '-al', dest / VS, dest / ARM], check=True)


if __name__ == '__main__':
    stage(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
