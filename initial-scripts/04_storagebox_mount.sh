#!/bin/sh
# Numai pentru o instalare nouă. Nu remonta o bibliotecă Immich activă.
set -eu
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
umask 077
cred=/etc/cifs-media-credentials.txt

if mountpoint -q /mnt/sb || findmnt --fstab -n --mountpoint /mnt/sb >/dev/null; then
    echo 'STOP: /mnt/sb este deja configurat. Nu modific instalarea existentă.' >&2
    exit 1
fi

sudo apt install cifs-utils
sudo mkdir -p /mnt/sb
# Nu afișa parola, nu o pune în argumente și nu suprascrie un fișier existent.
sudo /usr/bin/python3 -I -c '
import os, sys
path=sys.argv[1]
try:
    fd=os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    sys.exit("STOP: fișierul de credențiale există deja. Nu îl modific.")
else:
    os.close(fd)
' "$cred"

printf '%s\n' 'În editor completează două linii: username= și password=. Nu trimite valorile în chat sau Git.'
sudoedit "$cred"
sudo test -s "$cred" || { echo 'STOP: fișier gol.' >&2; exit 1; }
sudo chmod 0600 "$cred"

# Adaugă manual în /etc/fstab după înlocuirea numelui serverului. Păstrează seal.
# //SB_USERNAME.your-storagebox.de/backup /mnt/sb cifs seal,vers=3,iocharset=utf8,rw,credentials=/etc/cifs-media-credentials.txt,uid=0,gid=0,file_mode=0600,dir_mode=0700 0 0
