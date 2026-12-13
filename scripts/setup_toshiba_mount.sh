#!/usr/bin/env bash
#
# Mounts the "toshiba" SMB share at /mnt/toshiba automatically.
#
# Run once with root privileges:
#     sudo bash scripts/setup_toshiba_mount.sh
#
# The SMB password is asked for once and stored in
# /etc/samba/credentials-toshiba (mode 600, root only).
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Please run this script with sudo: sudo bash $0" >&2
    exit 1
fi

SERVER="${SERVER:-192.168.31.41}"
SHARE="${SHARE:-toshiba}"
MOUNT_POINT="${MOUNT_POINT:-/mnt/toshiba}"
SMB_USER="${SMB_USER:-user}"
SMB_DOMAIN="${SMB_DOMAIN:-WORKGROUP}"
TARGET_UID="${SUDO_UID:-1000}"
TARGET_GID="${SUDO_GID:-1000}"
CREDENTIALS="/etc/samba/credentials-${SHARE}"

if ! command -v mount.cifs >/dev/null 2>&1; then
    echo "cifs-utils is required: apt install cifs-utils" >&2
    exit 1
fi

mkdir -p "$MOUNT_POINT"

if [ ! -f "$CREDENTIALS" ]; then
    read -r -s -p "SMB password for ${SMB_USER}@${SERVER}: " SMB_PASSWORD
    echo
    install -d -m 700 /etc/samba
    umask 077
    {
        echo "username=${SMB_USER}"
        echo "password=${SMB_PASSWORD}"
        echo "domain=${SMB_DOMAIN}"
    } > "$CREDENTIALS"
    unset SMB_PASSWORD
fi
chmod 600 "$CREDENTIALS"

STAMP="$(date +%Y%m%d-%H%M%S)"
cp -a /etc/fstab "/etc/fstab.malka-backup-${STAMP}"

ENTRY="//${SERVER}/${SHARE} ${MOUNT_POINT} cifs credentials=${CREDENTIALS},uid=${TARGET_UID},gid=${TARGET_GID},iocharset=utf8,file_mode=0664,dir_mode=0775,nobrl,nofail,_netdev,x-systemd.automount,x-systemd.idle-timeout=120 0 0"

# Remove previous entries for this share and add the fresh one.
grep -v -F "//${SERVER}/${SHARE} " /etc/fstab > "/etc/fstab.tmp.${STAMP}" || true
printf '%s\n' "$ENTRY" >> "/etc/fstab.tmp.${STAMP}"
mv "/etc/fstab.tmp.${STAMP}" /etc/fstab

systemctl daemon-reload || true
systemctl restart "$(systemd-escape -p --suffix=automount "$MOUNT_POINT")" 2>/dev/null || true

if mountpoint -q "$MOUNT_POINT"; then
    umount "$MOUNT_POINT" 2>/dev/null || true
fi

echo "Mounting ${MOUNT_POINT} ..."
if mount "$MOUNT_POINT"; then
    echo "OK: ${MOUNT_POINT} is mounted."
    ls "$MOUNT_POINT" | head -n 5
else
    echo "Mount failed. Check the password and the server, then run:" >&2
    echo "    sudo mount ${MOUNT_POINT}" >&2
    exit 1
fi

echo
echo "The share is now mounted at ${MOUNT_POINT} and will be available"
echo "automatically after every boot (mounted on first access)."
echo "Add ${MOUNT_POINT} as a library folder in Malka."
