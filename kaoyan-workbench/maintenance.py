#!/usr/bin/env python3
"""Consistent backups and non-destructive restore into a NEW directory."""
import argparse, datetime, hashlib, json, os, shutil, sqlite3, tempfile, zipfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def check(folder):
    con=sqlite3.connect(f'file:{folder / "study.sqlite3"}?mode=ro',uri=True)
    assert con.execute('PRAGMA integrity_check').fetchone()[0]=='ok', '数据库完整性检查失败'
    assert not con.execute('PRAGMA foreign_key_check').fetchall(), '外键检查失败'
    for (name,) in con.execute('SELECT saved_name FROM uploads'):
        assert Path(name).name==name and (folder/'uploads'/name).is_file(), f'附件缺失: {name}'
    counts={t:con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('entries','cards','reviews','tasks','daily','exams','uploads')}
    con.close()
    return counts

def restore(archive,destination):
    destination=Path(destination).resolve()
    if destination.exists():
        raise SystemExit('恢复目标必须是不存在的新目录；禁止覆盖现有数据')
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            p=Path(item.filename)
            if p.is_absolute() or '..' in p.parts or (item.external_attr >> 16)&0o170000==0o120000:
                raise SystemExit('备份包含不安全路径')
        destination.mkdir(mode=0o700,parents=True)
        z.extractall(destination)
    (destination/'uploads').mkdir(exist_ok=True)
    manifest=destination/'manifest.json'
    if manifest.exists():
        for name,digest in json.loads(manifest.read_text())['sha256'].items():
            assert hashlib.sha256((destination/name).read_bytes()).hexdigest()==digest, f'校验失败: {name}'
    for p in destination.rglob('*'):
        p.chmod(0o700 if p.is_dir() else 0o600)
    return check(destination)

def backup(data,output,retain):
    data=Path(data).resolve();output=Path(output).resolve();output.mkdir(parents=True,exist_ok=True,mode=0o700)
    os.umask(0o077)
    name='kaoyan-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.zip'
    target=output/name
    with tempfile.TemporaryDirectory() as tmp:
        stage=Path(tmp)/'stage';stage.mkdir();(stage/'uploads').mkdir()
        src=sqlite3.connect(f'file:{data / "study.sqlite3"}?mode=ro',uri=True);dst=sqlite3.connect(stage/'study.sqlite3');src.backup(dst);dst.close();src.close()
        # Copy precisely the files referenced by the database snapshot.
        con=sqlite3.connect(stage/'study.sqlite3')
        for (filename,) in con.execute('SELECT saved_name FROM uploads'):
            assert Path(filename).name==filename
            shutil.copy2(data/'uploads'/filename,stage/'uploads'/filename)
        con.close()
        counts=check(stage)
        hashes={str(p.relative_to(stage)):hashlib.sha256(p.read_bytes()).hexdigest() for p in stage.rglob('*') if p.is_file()}
        (stage/'manifest.json').write_text(json.dumps({'counts':counts,'sha256':hashes},ensure_ascii=False))
        with zipfile.ZipFile(str(target)+'.partial','w',zipfile.ZIP_DEFLATED) as z:
            for p in stage.rglob('*'):
                if p.is_file():z.write(p,str(p.relative_to(stage)))
        restored=restore(str(target)+'.partial',Path(tmp)/'restored')
        assert restored==counts
        Path(str(target)+'.partial').replace(target)
    if retain:
        for old in sorted(output.glob('kaoyan-*.zip'),reverse=True)[retain:]:old.unlink()
    print(json.dumps({'backup':str(target),'restore_verified':True,'counts':counts},ensure_ascii=False))

if __name__=='__main__':
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='action',required=True)
    b=sub.add_parser('backup');b.add_argument('--data',type=Path,default=ROOT/'data');b.add_argument('--output',type=Path,default=ROOT/'backups');b.add_argument('--retain',type=int,default=14)
    r=sub.add_parser('restore');r.add_argument('archive');r.add_argument('destination')
    c=sub.add_parser('check');c.add_argument('directory',type=Path)
    a=parser.parse_args()
    if a.action=='backup':backup(a.data,a.output,a.retain)
    elif a.action=='restore':print(restore(a.archive,a.destination))
    else:print(check(a.directory))
