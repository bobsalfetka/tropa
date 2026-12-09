"""Сохраняет код, документацию и согласованный снимок базы."""
from argparse import ArgumentParser
from pathlib import Path
import sqlite3
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
EXCLUDES = {'.venv', 'instance', '__pycache__', '.git', 'backups'}

parser = ArgumentParser(description=__doc__)
parser.add_argument('archive', type=Path, help='Новый ZIP-файл')
args = parser.parse_args()
target = args.archive.resolve()

with ZipFile(target, 'x', ZIP_DEFLATED) as archive:
    for source in sorted(ROOT.rglob('*')):
        relative = source.relative_to(ROOT)
        if source.is_file() and not EXCLUDES.intersection(relative.parts) and source.suffix != '.zip':
            archive.write(source, relative.as_posix())
    database = ROOT / 'instance' / 'tropnik.sqlite'
    if database.is_file():
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            snapshot = Path(temp) / 'snapshot.sqlite'
            connection = sqlite3.connect(database)
            replacement = sqlite3.connect(snapshot)
            try:
                connection.backup(replacement)
            finally:
                replacement.close()
                connection.close()
            archive.write(snapshot, 'instance/tropnik.sqlite')
print(f'Сохранено: {target}')

