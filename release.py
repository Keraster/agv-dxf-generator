"""Build a clean distributable; never copy workspace maps or user registries."""
import argparse
import hashlib
import json
import shutil
import zipfile
from dataclasses import asdict
from pathlib import Path

from agv_core import VERSION, LabelSettings, create_dxf
from agv_3d import export_print_files, PRINT_INSTRUCTIONS
from product_ui import HELP


def package(executable, destination):
    source = Path(__file__).resolve().parent
    folder = Path(destination)/f'AGV-Metki-{VERSION}'
    if folder.exists():
        raise ValueError(f'Папка поставки уже существует: {folder}. Выберите новую папку вывода.')
    folder.mkdir(parents=True)
    shutil.copy2(executable, folder/'AGV_DXF_Generator.exe')
    for name in ('README.md', 'THIRD_PARTY_NOTICES.md', 'Просмотр-меток.html'):
        shutil.copy2(source/name, folder/name)
    shutil.copytree(source/'licenses', folder/'licenses')
    source_folder = folder/'source'
    source_folder.mkdir()
    for path in source.glob('*.py'):
        shutil.copy2(path, source_folder/path.name)
    for name in ('AGV_DXF_Generator.spec', 'build.ps1', 'installer.iss',
                 'requirements.txt', 'windows-version.txt'):
        shutil.copy2(source/name, source_folder/name)
    shutil.copytree(source/'assets', source_folder/'assets')
    (folder/'Руководство.html').write_text(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>AGV Метки — руководство</title><style>body{font:17px/1.65 Segoe UI,sans-serif;max-width:850px;'
        'margin:40px auto;padding:0 24px;color:#17263c;background:#f4f6fa}h1,h2{line-height:1.2}h2{margin-top:36px}</style>'
        +HELP+'</html>', encoding='utf-8')
    for filled, container, no_base, name in ((False, False, False, 'Два слоя'), (True, False, False, 'С заполнением'), (True, True, False, 'С креплением к таре'), (True, True, True, 'Тара без чёрной подложки')):
        settings = LabelSettings(fill_voids=filled,container_mode=container,container_no_base=no_base)
        example = folder/'Примеры'/name
        (example/'DXF').mkdir(parents=True)
        create_dxf(519, settings).saveas(example/'DXF/TAG_00000519.dxf')
        export_print_files(example, 519, settings, grouped=True)
        (example/'Параметры.json').write_text(json.dumps({'example_only': True, 'tag': 519,
            'settings': asdict(settings)}, ensure_ascii=False, indent=2), encoding='utf-8')
        (example/'Печать.txt').write_text(PRINT_INSTRUCTIONS, encoding='utf-8-sig')
    hashes = {str(p.relative_to(folder)).replace('\\','/'): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(folder.rglob('*')) if p.is_file()}
    (folder/'checksums.json').write_text(json.dumps(hashes, ensure_ascii=False, indent=2), encoding='utf-8')
    archive = Path(destination)/f'AGV-Metki-{VERSION}-Portable.zip'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(folder.rglob('*')):
            if p.is_file(): z.write(p, p.relative_to(folder.parent))
    print(folder.resolve())
    return folder


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args=parser.parse_args()
    package(args.exe, args.output)
