"""Atomic, hashed downloads, shared by pull_via_ftp() in src.babel_utils (including its decompressed output), the
MeSH HTTPS downloader and the Ensembl geneset downloader."""

import hashlib
import os
from contextlib import contextmanager


@contextmanager
def atomic_hashed_write(out_path, algorithm="sha1"):
    """Yield ``(write, digest)`` for saving a download to out_path.

    write(chunk) appends chunk to out_path.part and adds it to digest, a hashlib object for ``algorithm`` (SHA-1 by
    default; Ensembl publishes MD5s), so a caller that verifies or records the checksum need not read the file again. out_path.part is renamed to out_path only if the with block exits cleanly, and is
    removed otherwise, so an interrupted or rejected download (raise inside the block to reject one) never leaves a
    partial file under the name a later run, or a Snakemake rerun, checks for.
    """
    part_path = f"{out_path}.part"
    digest = hashlib.new(algorithm)
    try:
        with open(part_path, "wb") as outf:

            def write(chunk):
                digest.update(chunk)
                outf.write(chunk)

            yield write, digest
        os.replace(part_path, out_path)
    finally:
        if os.path.exists(part_path):
            os.remove(part_path)


def retrieve_ftp_file(ftp, ftpfile, out_path) -> str:
    """Download ftpfile (relative to ftp's working directory, or absolute) to out_path; return its SHA-1 hex digest.

    ftp is an open, logged-in ftplib.FTP. The file is written through atomic_hashed_write().
    """
    with atomic_hashed_write(out_path) as (write, sha1):
        ftp.retrbinary(f"RETR {ftpfile}", write)
    return sha1.hexdigest()
