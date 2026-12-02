"""A file one function writes into a directory and another lists by a pattern holding its name --
``codemap.panda.filechannels`` -- on the shape of the recovery requests file_server_api writes into
``panda_config.cache_dir`` and recover_lost_files_daemon globs there."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import pathcond
from bamboo.codemap.gitsource import blob_sha
from bamboo.codemap.models import (
    PIECE_CONFIG,
    PIECE_HOLE,
    PIECE_TEXT,
    FileChannel,
    SourceModule,
)
from bamboo.codemap.panda import filechannels
from bamboo.codemap.panda.recognizers import sqlwrite

API = "pandaserver/api/file_api.py"
DAEMON = "pandaserver/daemons/recover_daemon.py"
CACHE = "pandaserver.config.panda_config.cache_dir"

SOURCES = {
    API: """\
        import os
        import shutil
        import uuid

        from pandaserver.config import panda_config


        def put_request(data):
            file_name = f"{panda_config.cache_dir}/recov.{str(uuid.uuid4())}"
            with open(file_name, "w") as f:  # W1
                f.write(data)


        def put_upload(name, data):
            with open(f"{panda_config.cache_dir}/{name}", "w") as f:  # W2
                f.write(data)


        def read_back(name):
            with open(f"{panda_config.cache_dir}/recov.{name}") as f:  # R0
                return f.read()


        def put_workflow(data):
            with open(f"{panda_config.cache_dir}//workflow.{uuid.uuid4()}", "a") as f:  # W4
                f.write(data)


        def put_evp(source):
            path = os.path.join(panda_config.cache_dir, "evp." + str(uuid.uuid4()))
            shutil.move(source, path)  # W3
        """,
    DAEMON: """\
        import glob

        from pandaserver.config import panda_config


        def main():
            prefix = "recov."
            pattern = panda_config.cache_dir + "/" + prefix + "*"
            files = sorted(glob.glob(pattern))  # L1

            def again():
                return glob.glob(pattern)  # L2

            return files, again


        def evp(target):
            if not target:
                patt = panda_config.cache_dir + "/" + "/evp.*"
            else:
                patt = target
            return glob.glob(patt)  # L3


        WORKFLOWS = panda_config.cache_dir + "/workflow.*"


        def workflows():
            return glob.glob(WORKFLOWS)  # L6


        def stray():
            stray_pattern = panda_config.cache_dir + "/recov.*"
            return stray_pattern


        def reads_stray():
            return glob.glob(stray_pattern)  # L7


        def everything():
            return glob.glob(panda_config.cache_dir + "/*")  # L4


        def other_directory():
            return glob.glob(panda_config.log_dir + "/recov.*")  # L5
        """,
}


def _at(rel: str, marker: str) -> str:
    (found,) = [
        number
        for number, held in enumerate(textwrap.dedent(SOURCES[rel]).splitlines(), 1)
        if held.rstrip().endswith(f"# {marker}")
    ]
    return f"{rel}:{found}"


@pytest.fixture(scope="module")
def found(tmp_path_factory: pytest.TempPathFactory) -> list[FileChannel]:
    tmp_path: Path = tmp_path_factory.mktemp("fc")
    modules = []
    for rel, text in SOURCES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))
        parsed = calls_mod.parsed(path)
        assert parsed is not None
        pathcond.attach_parents(parsed[1])
        modules.append(
            SourceModule(
                package="pandaserver", rel_path=rel, tree=parsed[1], source=textwrap.dedent(text), blob_sha=blob_sha(text)
            )
        )
    calls = sqlwrite.corpus_calls(modules, {"pandaserver": tmp_path / "pandaserver"})
    assert calls is not None
    return filechannels.channels(calls.types, modules)


def test_each_pattern_holding_a_written_name_from_one_directory_is_a_channel(found: list[FileChannel]) -> None:
    """The daemon's pattern, read through its names (and from the function inside), holds the requests' names; the
    evp pattern's first binding holds the moved file's; the module's pattern the appended workflow's -- not an
    uploaded file's own name, not a read, not a pattern of no name's start or of another directory, nor a name the
    module binds nowhere (another function's local of that name is no global)."""
    assert {(one.writer, one.reader) for one in found} == {
        (_at(API, "W1"), _at(DAEMON, "L1")),
        (_at(API, "W1"), _at(DAEMON, "L2")),
        (_at(API, "W3"), _at(DAEMON, "L3")),
        (_at(API, "W4"), _at(DAEMON, "L6")),
    }


def test_a_channel_says_both_paths_piece_by_piece(found: list[FileChannel]) -> None:
    (one,) = [one for one in found if one.reader == _at(DAEMON, "L1")]
    assert (one.writer_owner, one.reader_owner, one.directory, one.prefix) == (
        f"{API}::put_request",
        f"{DAEMON}::main",
        CACHE,
        "/recov.",
    )
    assert [(piece.kind, piece.text) for piece in one.written] == [
        (PIECE_CONFIG, CACHE),
        (PIECE_TEXT, "/recov."),
        (PIECE_HOLE, "str(uuid.uuid4())"),
    ]
    assert [(piece.kind, piece.text) for piece in one.pattern] == [(PIECE_CONFIG, CACHE), (PIECE_TEXT, "/recov.*")]
    (moved,) = [one for one in found if one.reader == _at(DAEMON, "L3")]
    assert moved.prefix == "/evp."
    assert [(piece.kind, piece.text) for piece in moved.written] == [
        (PIECE_CONFIG, CACHE),
        (PIECE_TEXT, "/evp."),
        (PIECE_HOLE, "str(uuid.uuid4())"),
    ]
