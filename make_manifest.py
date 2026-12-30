from pathlib import Path
import hashlib,json
root=Path(__file__).resolve().parent/'source'
files={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
       for folder in ('zapret_base','templates') for p in sorted((root/folder).rglob('*')) if p.is_file()}
(root/'files.json').write_text(json.dumps(files,indent=2),encoding='utf8')
