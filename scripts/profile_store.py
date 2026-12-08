#!/usr/bin/env python3
"""Encrypt/decrypt Chromium profile archives with password-derived AES-256-GCM."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"SCOUTPRF1"
SALT_SIZE = 16
NONCE_SIZE = 12
TAG_SIZE = 16
CHUNK = 1024 * 1024
SKIP_NAMES = {
    "SingletonLock", "SingletonCookie", "SingletonSocket", "DevToolsActivePort",
    "Crashpad", "Crash Reports", "BrowserMetrics", "Cache", "Code Cache",
    "GPUCache", "GrShaderCache", "ShaderCache", "DawnCache",
    "GraphiteDawnCache", "Media Cache", "optimization_guide_model_store",
}


def derive_key(passphrase: str, salt: bytes) -> bytes:
    if len(passphrase) < 20:
        raise ValueError("PROFILE_ENCRYPTION_KEY must contain at least 20 characters.")
    kdf = Scrypt(salt=salt, length=32, n=2**14, r=8, p=1)
    return kdf.derive(passphrase.encode("utf-8"))


def tar_filter(info: tarfile.TarInfo):
    parts = PurePosixPath(info.name).parts
    if any(part in SKIP_NAMES for part in parts):
        return None
    if any(part.startswith("Singleton") for part in parts):
        return None
    if info.name.endswith("/LOCK") or info.name.endswith("/LOCK.tmp"):
        return None
    if info.issym() or info.islnk() or info.isdev():
        return None
    return info


def make_archive(source: Path, destination: Path):
    if not source.is_dir():
        raise FileNotFoundError(f"Profile folder not found: {source}")
    with tarfile.open(destination, "w:gz", compresslevel=3) as archive:
        for entry in source.iterdir():
            archive.add(entry, arcname=entry.name, recursive=True, filter=tar_filter)


def encrypt_file(source: Path, destination: Path, passphrase: str):
    salt = os.urandom(SALT_SIZE)
    nonce = os.urandom(NONCE_SIZE)
    header = MAGIC + salt + nonce
    key = derive_key(passphrase, salt)
    encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(header)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, destination.open("wb") as dst:
        dst.write(header)
        while chunk := src.read(CHUNK):
            dst.write(encryptor.update(chunk))
        dst.write(encryptor.finalize())
        dst.write(encryptor.tag)


def decrypt_file(source: Path, destination: Path, passphrase: str):
    total = source.stat().st_size
    header_size = len(MAGIC) + SALT_SIZE + NONCE_SIZE
    if total < header_size + TAG_SIZE:
        raise ValueError("Encrypted profile file is incomplete.")
    with source.open("rb") as src:
        header = src.read(header_size)
        if not header.startswith(MAGIC):
            raise ValueError("Unknown profile archive format.")
        salt = header[len(MAGIC):len(MAGIC) + SALT_SIZE]
        nonce = header[len(MAGIC) + SALT_SIZE:]
        src.seek(-TAG_SIZE, os.SEEK_END)
        tag = src.read(TAG_SIZE)
        src.seek(header_size)

        key = derive_key(passphrase, salt)
        decryptor = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        decryptor.authenticate_additional_data(header)
        remaining = total - header_size - TAG_SIZE
        with destination.open("wb") as dst:
            while remaining:
                block = src.read(min(CHUNK, remaining))
                if not block:
                    raise ValueError("Encrypted profile file ended unexpectedly.")
                remaining -= len(block)
                dst.write(decryptor.update(block))
            dst.write(decryptor.finalize())


def safe_extract(archive_path: Path, destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "r:gz") as archive:
        members = archive.getmembers()
        for member in members:
            rel = PurePosixPath(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError("Unsafe path detected in profile archive.")
            if not (member.isdir() or member.isfile()):
                continue
            target = destination.joinpath(*rel.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            stream = archive.extractfile(member)
            if stream is None:
                continue
            with stream, target.open("wb") as output:
                shutil.copyfileobj(stream, output, length=CHUNK)
            try:
                os.chmod(target, member.mode & 0o700)
            except OSError:
                pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("encrypt", "decrypt"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    passphrase = os.environ.get("PROFILE_ENCRYPTION_KEY", "")
    if len(passphrase) < 20:
        raise SystemExit("Set PROFILE_ENCRYPTION_KEY to a secret of at least 20 characters.")

    try:
        with tempfile.TemporaryDirectory(prefix="scout-profile-") as temp:
            archive = Path(temp) / "profile.tar.gz"
            if args.mode == "encrypt":
                make_archive(args.source, archive)
                encrypt_file(archive, args.destination, passphrase)
                print(f"Encrypted profile created: {args.destination}")
            else:
                decrypt_file(args.source, archive, passphrase)
                safe_extract(archive, args.destination)
                print(f"Profile restored to: {args.destination}")
    except Exception as exc:
        print(f"Profile {args.mode} failed: {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
