"""
Members whose IDL name is a Python keyword (e.g. ``class``) are renamed for Python
(``_class``). The XTypes TypeObjects must still describe them by their IDL name,
otherwise the TypeIdentifier differs from other implementations (idlc C, ...) and
readers/writers fail to match with TYPE_CONSISTENCY_ENFORCEMENT incompatible QoS.
"""

import importlib
import importlib.machinery
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from hashlib import md5

import pytest

import cyclonedds
from cyclonedds.idl import IdlStruct, IdlUnion
from cyclonedds.idl import annotations as annotate
from cyclonedds.idl import types
from cyclonedds.idl._xt_builder import XTBuilder


def _name_hash(name: str) -> bytes:
    return md5(name.encode("utf8")).digest()[:4]


def _type_objects(cls):
    _, type_map = XTBuilder.process_type(cls)
    minimal = {bytes(p.type_identifier.value): p.type_object for p in type_map.identifier_object_pair_minimal}
    complete = {bytes(p.type_identifier.value): p.type_object for p in type_map.identifier_object_pair_complete}
    return minimal, complete


@dataclass
@annotate.final
@annotate.autoid("sequential")
class KeywordStruct(IdlStruct, typename="kwtest.KeywordStruct"):
    parent_id: types.uint16
    _class: types.uint32
    annotate.member_name("_class", "class")


class KeywordUnion(IdlUnion, discriminator=types.int32, typename="kwtest.KeywordUnion"):
    _from: types.case[0, types.uint32]
    annotate.member_name("_from", "from")
    other: types.case[1, types.uint32]


def test_struct_keyword_member_minimal_uses_idl_name():
    minimal, _ = _type_objects(KeywordStruct)
    to = minimal[bytes(XTBuilder.process_type(KeywordStruct)[0].minimal.typeid_with_size.type_id.value)]
    members = to.value.value.member_seq
    assert members[0].detail.name_hash == _name_hash("parent_id")
    assert members[1].detail.name_hash == _name_hash("class")


def test_struct_keyword_member_complete_uses_idl_name():
    _, complete = _type_objects(KeywordStruct)
    to = complete[bytes(XTBuilder.process_type(KeywordStruct)[0].complete.typeid_with_size.type_id.value)]
    assert [m.detail.name for m in to.value.value.member_seq] == ["parent_id", "class"]


def test_union_keyword_member_uses_idl_name():
    ti, _ = XTBuilder.process_type(KeywordUnion)
    minimal, complete = _type_objects(KeywordUnion)
    min_members = minimal[bytes(ti.minimal.typeid_with_size.type_id.value)].value.value.member_seq
    cpl_members = complete[bytes(ti.complete.typeid_with_size.type_id.value)].value.value.member_seq
    assert [m.detail.name_hash for m in min_members] == [_name_hash("from"), _name_hash("other")]
    assert [m.detail.name for m in cpl_members] == ["from", "other"]


IDL = """
module kwtest {
    @final @nested
    struct MyVariantA {
        uint16 parent_id;
        uint32 class;
    };
};
"""

# Minimal TypeIdentifier (EK_MINIMAL hash) that idlc -l c generates for the
# struct above. Minimal TypeObjects contain no type name, so it does not depend on
# the module the struct is declared in.
IDLC_C_MINIMAL_ID = bytes.fromhex("95f2dc66e6c655251ccbe83e778e")


def _idlc():
    home = os.environ.get("CYCLONEDDS_HOME")
    if home:
        candidate = os.path.join(home, "bin", "idlc")
        if os.path.exists(candidate):
            return candidate
    return shutil.which("idlc")


def _idlpy():
    # Use the idlpy backend built for the running interpreter, so the test does
    # not depend on which _idlpy* library `idlc -l py` happens to pick up.
    package_dir = os.path.dirname(cyclonedds.__file__)
    for suffix in importlib.machinery.EXTENSION_SUFFIXES:
        candidate = os.path.join(package_dir, "_idlpy" + suffix)
        if os.path.exists(candidate):
            return candidate
    return None


@pytest.mark.skipif(_idlc() is None or _idlpy() is None, reason="idlc or idlpy not found")
def test_idlc_generated_keyword_member_matches_c_typeid(tmp_path):
    idl_file = tmp_path / "kw.idl"
    idl_file.write_text(IDL)
    subprocess.run([_idlc(), "-l", _idlpy(), "-f", "case-sensitive", str(idl_file)],
                   cwd=tmp_path, check=True, capture_output=True)

    generated = (tmp_path / "kwtest" / "_kw.py").read_text()
    assert 'annotate.member_name("_class","class")' in generated

    sys.path.insert(0, str(tmp_path))
    try:
        for name in [m for m in sys.modules if m == "kwtest" or m.startswith("kwtest.")]:
            del sys.modules[name]
        module = importlib.import_module("kwtest")
    finally:
        sys.path.pop(0)

    ti, _ = XTBuilder.process_type(module.MyVariantA)
    assert bytes(ti.minimal.typeid_with_size.type_id.value) == IDLC_C_MINIMAL_ID
