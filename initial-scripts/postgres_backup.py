"""Backup PostgreSQL pentru cron pe Hetzner. --check nu atinge fișierul publicat."""
import argparse
import fcntl
import gzip
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys

MOUNT = Path('/mnt/sb')
TARGET = MOUNT / 'immich-dbbackup'
SERVICES = {
    'immich': ('immich_postgres', 'postgres'),
    'ryot': ('ryot-db', 'postgres'),
    'ghostfolio': ('gf-postgres', 'user'),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify_mount():
    result = subprocess.run(['/usr/bin/findmnt', '-n', '-o', 'FSTYPE', '--mountpoint', str(MOUNT)],
                            capture_output=True, text=True)
    require(result.returncode == 0 and result.stdout.strip() in ('cifs', 'smb3'),
            'Storage Box CIFS indisponibil; nu scriu pe discul local')
    require(not TARGET.is_symlink() and os.path.samefile('.', TARGET)
            and os.stat('.').st_dev == MOUNT.stat().st_dev, 'destinația nu corespunde montării')


def validate(path):
    # Citim până la EOF: gzip verifică inclusiv CRC și dimensiunea. Nu încărcăm SQL în RAM.
    header = table = trailer = False
    last = b''
    with gzip.open(path, 'rb') as f:
        while True:
            block = f.read(1024 * 1024)
            if not block:
                break
            buf = last + block
            header |= b'-- PostgreSQL database cluster dump' in buf
            table |= b'\nCREATE TABLE ' in buf
            trailer |= b'-- PostgreSQL database cluster dump complete' in buf
            last = buf[-128:]
    require(header and table and trailer, 'dump incomplet sau fără tabele')


def dump_to(output, name):
    container, role = SERVICES[name]
    # Fără pseudo-terminal: mesajele de eroare nu intră în SQL. Nu cerem parole în cron.
    cmd = ['/usr/bin/docker', 'exec', container, 'pg_dumpall', '-w', '-c', '-U', role]
    with subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as proc:
        try:
            with gzip.GzipFile(filename='', mode='wb', compresslevel=6, fileobj=output) as sink:
                shutil.copyfileobj(proc.stdout, sink, length=256 * 1024)
            rc = proc.wait()
            require(rc == 0, f'docker exec / pg_dumpall a eșuat (cod {rc})')
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise
    output.flush()
    os.fsync(output.fileno())


def backup(name, check_only):
    os.umask(0o077)
    fd = os.open(f'/run/lock/hetzner-pg-{name}.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'r+b') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('un alt backup rulează deja') from None
        # Referințe relative în directorul montat: nu revenim implicit pe discul local.
        os.chdir(TARGET)
        verify_mount()
        final = Path(f'{name}-database.sql.gz')
        require(not final.is_symlink() and (not final.exists() or final.is_file()), 'destinație neobișnuită')
        prefix = f'.{name}-{secrets.token_hex(12)}'
        tmp, probe = Path(prefix+'.part'), Path(prefix+'.test')
        owned = set()
        try:
            with tmp.open('xb') as out:
                owned.add(tmp)
                dump_to(out, name)
            validate(tmp)
            verify_mount()
            if check_only:
                # Probăm înlocuirea unei ținte existente, dar numai pe fișierele noastre.
                with probe.open('xb') as test:
                    owned.add(probe)
                    test.write(b'check')
                os.replace(tmp, probe)
                owned.discard(tmp)
                validate(probe)
                info = probe.stat()
                print(f'CHECK OK {name}: {info.st_size} bytes, mod {stat.S_IMODE(info.st_mode):04o}; fără publicare')
            else:
                # Nu există fallback prin ștergerea arhivei vechi.
                os.replace(tmp, final)
                owned.discard(tmp)
        finally:
            for item in owned:
                item.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('service', choices=SERVICES)
    parser.add_argument('--check', action='store_true', help='export de probă și verificare fără publicare')
    args = parser.parse_args()
    try:
        backup(args.service, args.check)
    except (OSError, RuntimeError, EOFError, subprocess.SubprocessError) as exc:
        sys.exit(f'EROARE backup {args.service}: {exc}')
