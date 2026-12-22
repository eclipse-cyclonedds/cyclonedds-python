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


def _name_id(name: str) -> int:
    # XTypes 1.3, 7.3.1.2.1.1: name hash as little endian uint32, top four bits zeroed
    return int.from_bytes(_name_hash(name), "little") & 0x0FFFFFFF


def _member_ids(cls):
    cls.__idl__.populate()
    return cls.__idl__.member_ids


@dataclass
@annotate.mutable
@annotate.autoid("hash")
class AutoidHashStruct(IdlStruct, typename="kwtest.AutoidHashStruct"):
    _class: types.int32
    annotate.member_name("_class", "class")
    plain: types.int32


@annotate.final
@annotate.autoid("hash")
class AutoidHashUnion(IdlUnion, discriminator=types.int32, typename="kwtest.AutoidHashUnion"):
    _value: types.case[0, types.int32]
    annotate.member_name("_value", "value")
    _from: types.case[1, types.int32]
    annotate.member_name("_from", "from")
    plain: types.case[2, types.int32]


@dataclass
@annotate.mutable
class HashIdStruct(IdlStruct, typename="kwtest.HashIdStruct"):
    _class: types.int32
    annotate.member_name("_class", "class")
    annotate.member_hash_id("_class")
    bar: types.int32
    annotate.member_hash_id("bar", "foo")


def test_autoid_hash_uses_idl_name():
    # 0x0FEDF2A2 is the id idlc -l c assigns to a member named "class"
    assert _member_ids(AutoidHashStruct) == {"_class": 0x0FEDF2A2, "plain": _name_id("plain")}
    assert _member_ids(AutoidHashUnion) == {
        "_value": _name_id("value"), "_from": _name_id("from"), "plain": _name_id("plain")
    }


def test_autoid_hash_union_matches_c_typeid():
    # Minimal TypeIdentifier idlc -l c generates for the equivalent
    # @final @autoid(HASH) union with members value, from and plain
    ti, _ = XTBuilder.process_type(AutoidHashUnion)
    assert bytes(ti.minimal.typeid_with_size.type_id.value).hex() == "398d905976e165ff5c02239707c6"


def test_hashid_uses_idl_name_or_explicit_string():
    assert _member_ids(HashIdStruct) == {"_class": _name_id("class"), "bar": _name_id("foo")}


def test_autoid_hash_member_id_on_the_wire():
    # The mutable encoding carries the member id in the EMHEADER after the
    # 4 byte encapsulation header and the 4 byte DHEADER.
    data = AutoidHashStruct(_class=1, plain=2).serialize()
    assert int.from_bytes(data[8:12], "little") & 0x0FFFFFFF == _name_id("class")
    assert AutoidHashStruct.deserialize(data) == AutoidHashStruct(_class=1, plain=2)


IDL = """
module kwtest {
    @final @nested
    struct MyVariantA {
        uint16 parent_id;
        uint32 class;
    };
    @mutable @autoid(HASH)
    struct AutoidHash {
        long class;
        long plain;
    };
    @mutable
    struct HashId {
        @hashid long class;
        @hashid("foo") long bar;
    };
};
"""

# Minimal TypeIdentifiers (EK_MINIMAL hash) that idlc -l c generates for the
# types above. Minimal TypeObjects contain no type name, so they do not depend on
# the module the types are declared in.
IDLC_C_MINIMAL_IDS = {
    "MyVariantA": "95f2dc66e6c655251ccbe83e778e",
    "AutoidHash": "42237e3f92a1ebe977d028a388e8",
    "HashId": "155fd7873d9d39ca9786f5871bb9",
}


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

    minimal_ids = {
        name: bytes(XTBuilder.process_type(getattr(module, name))[0].minimal.typeid_with_size.type_id.value).hex()
        for name in IDLC_C_MINIMAL_IDS
    }
    assert minimal_ids == IDLC_C_MINIMAL_IDS
