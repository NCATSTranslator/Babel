"""Tests for downloading over FTP: pull_via_ftp(), and the timeout on every FTP connection Babel opens."""

import ftplib
import gzip
import socket
import threading
import time

import pytest

from src.babel_utils import pull_via_ftp
from src.datahandlers.chembl import get_latest_chembl_name
from src.utils import download

# A SERVER THAT STOPS RESPONDING (offline)
#
# The server is a stub on this machine, because the point is what a real socket does when nothing arrives.

# Short, so that the tests are quick; the real one is download.FTP_TIMEOUT_SECS.
TEST_TIMEOUT_SECS = 1


class _StubFTPServer:
    """An FTP server for one client, whose behaviour is set by the transfer function it is given.

    ``transfer`` is called with the data connection of each RETR or NLST, and with the event that is set when the test
    ends. The server reports the transfer as complete once it returns, so one that waits for the event is a server that
    has gone quiet.
    """

    def __init__(self, transfer):
        self.transfer = transfer
        self.stopped = threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        client, _ = self.listener.accept()
        with client, client.makefile("rw", newline="\r\n") as control:

            def reply(line):
                control.write(line + "\n")
                control.flush()

            reply("220 ready")
            for line in control:
                command = line.split()[0].upper()
                if command == "PASV":
                    data_listener = socket.create_server(("127.0.0.1", 0))
                    port = data_listener.getsockname()[1]
                    reply(f"227 ok (127,0,0,1,{port // 256},{port % 256})")
                elif command in ("RETR", "NLST"):
                    with data_listener, data_listener.accept()[0] as data:
                        reply("150 sending")
                        self.transfer(data, self.stopped)
                    if self.stopped.is_set():
                        return
                    reply("226 complete")
                elif command == "USER":
                    reply("230 logged in")
                else:
                    reply("200 ok")

    def stop(self):
        self.stopped.set()
        self.listener.close()
        self.thread.join(timeout=5)


@pytest.fixture
def stub_ftp(monkeypatch, tmp_path):
    """Return a function that starts a _StubFTPServer and sends every FTP connection to it, whatever its host name."""
    servers = []
    connect = ftplib.FTP.connect

    def start(transfer):
        server = _StubFTPServer(transfer)
        servers.append(server)
        monkeypatch.setattr(ftplib.FTP, "connect", lambda self, host: connect(self, "127.0.0.1", server.port))

    monkeypatch.setattr(download, "FTP_TIMEOUT_SECS", TEST_TIMEOUT_SECS)
    monkeypatch.setattr("src.babel_utils.get_config", lambda: {"download_directory": str(tmp_path)})
    yield start
    for server in servers:
        server.stop()


def _go_quiet_after(body):
    """A transfer that sends body and then nothing more, without closing the connection."""

    def transfer(data, stopped):
        data.sendall(body)
        stopped.wait()

    return transfer


@pytest.mark.unit
@pytest.mark.timeout(10)
@pytest.mark.parametrize("decompress_data", [False, True])
def test_pull_via_ftp_fails_when_the_server_goes_quiet(stub_ftp, tmp_path, decompress_data):
    """A server that stops partway through a file should raise TimeoutError, and leave no file behind."""
    stub_ftp(_go_quiet_after(b"x" * 1000))

    with pytest.raises(TimeoutError):
        pull_via_ftp("ftp.example.org", "/pub", "file", decompress_data=decompress_data, outfilename="out/file")

    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.unit
@pytest.mark.timeout(10)
def test_get_latest_chembl_name_fails_when_the_server_goes_quiet(stub_ftp):
    """ChEMBL's directory listing, which opens its own connection, should raise TimeoutError too."""
    stub_ftp(_go_quiet_after(b"chembl_36.0_cco.ttl.gz\r\n"))

    with pytest.raises(TimeoutError):
        get_latest_chembl_name()


@pytest.mark.unit
@pytest.mark.timeout(10)
def test_pull_via_ftp_allows_a_download_longer_than_the_timeout(stub_ftp, tmp_path):
    """The timeout should limit each wait for data, not the whole download: a slow server still sends its file."""

    def send_slowly(data, stopped):
        for _ in range(5):
            time.sleep(TEST_TIMEOUT_SECS * 0.3)
            data.sendall(b"x" * 100)

    stub_ftp(send_slowly)
    pull_via_ftp("ftp.example.org", "/pub", "file", outfilename="out/file")

    assert (tmp_path / "out" / "file").read_bytes() == b"x" * 500


# NCBI'S SERVER

# FTP doesn't play nicely with travis-ci, so these are marked so they can be excluded.
# See: https://blog.travis-ci.com/2018-07-23-the-tale-of-ftp-at-travis-ci
# for FTP/Travis conundrum.:w


@pytest.mark.network
def test_pull_text_to_memory():
    """Pull a text file into memory so it will be usable"""
    data = pull_via_ftp("ftp.ncbi.nlm.nih.gov", "gene/DATA/", "stopwords_gene")
    lines = data.split("\n")
    assert len(lines) > 100
    assert lines[0] == "a"


@pytest.mark.network
def test_pull_text_to_file():
    """Pull a text file into local file"""
    ofname = "test_text"
    outname = pull_via_ftp("ftp.ncbi.nlm.nih.gov", "gene/DATA/", "stopwords_gene", outfilename=ofname)
    with open(outname) as inf:
        lines = inf.read().split("\n")
    assert len(lines) > 100
    assert lines[0] == "a"


@pytest.mark.network
def test_pull_gzip_to_memory():
    """Pull a gzipped file into memory, decompressed"""
    data = pull_via_ftp("ftp.ncbi.nlm.nih.gov", "gene/DATA/", "gene_group.gz", decompress_data=True)
    lines = data.split("\n")
    assert len(lines) > 1000
    assert lines[0].startswith("#tax_id")


@pytest.mark.network
def test_pull_gzip_to_uncompressed_file():
    """Pull a gzipped file into memory, decompressed"""
    ofname = "test_gz_text"
    outname = pull_via_ftp(
        "ftp.ncbi.nlm.nih.gov", "gene/DATA/", "gene_group.gz", decompress_data=True, outfilename=ofname
    )
    with open(outname) as inf:
        lines = inf.read().split("\n")
    assert len(lines) > 1000
    assert lines[0].startswith("#tax_id")


@pytest.mark.network
def test_pull_gzip_to_compressed_file():
    """Pull a gzipped file into memory, decompressed"""
    ofname = "test_gz.gz"
    outname = pull_via_ftp("ftp.ncbi.nlm.nih.gov", "gene/DATA/", "gene_group.gz", outfilename=ofname)
    with gzip.open(outname, "rt") as inf:
        lines = inf.read().split("\n")
    assert len(lines) > 1000
    assert lines[0].startswith("#tax_id")
