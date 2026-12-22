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


def test_complete_type_object_keeps_hashid_of_renamed_member():
    _, complete = _type_objects(HashIdStruct)
    to = complete[bytes(XTBuilder.process_type(HashIdStruct)[0].complete.typeid_with_size.type_id.value)]
    details = [m.detail for m in to.value.value.member_seq]
    assert [(d.name, d.ann_builtin and d.ann_builtin.hash_id) for d in details] == [("class", ""), ("bar", "foo")]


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
    @final @autoid(HASH)
    union AutoidHashUnion switch (long) {
        case 0: long value;
        case 1: long from;
        case 2: long plain;
    };
    @final
    union MemberIdUnion switch (long) {
        case 0: @id(7) long value;
        case 1: @hashid long from;
        case 2: @hashid("foo") long bar;
        case 3: long plain;
    };
    @mutable
    struct EscapedHashId {
        @hashid("a\\"b") long quoted;
        @hashid("path\\\\end") long backslash;
    };
    const string ESCAPED = "a\\"b\\\\c\\n\\x01'd";
    const char QUOTE = '\\'';
    const char BACKSLASH = '\\\\';
    const char HIGH = '\\351';
    @final
    union CharUnion switch (char) {
        case '\\'': long quote;
        case '\\\\': long backslash;
        case '\\351': long high;
    };
    const string NOT_UTF8 = "\\351 \\303\\251 \\355\\240\\200";
    @final struct HashIdBytes {
        @hashid("\\351") long latin1;
        @hashid("\\303\\251") long utf8;
    };
    @final union HashIdBytesUnion switch (long) {
        case 1: @hashid("\\351") long latin1;
        case 2: @hashid("\\377\\303\\251") long mixed;
    };
};
"""

# TypeIdentifiers (EK_MINIMAL and EK_COMPLETE hashes) that idlc -l c generates for
# the types above. Minimal TypeObjects contain no type name, so those do not depend
# on the module the types are declared in; the complete ones do.
IDLC_C_MINIMAL_IDS = {
    "CharUnion": "79fed6d3c81f756a106d39654c6b",
    "MyVariantA": "95f2dc66e6c655251ccbe83e778e",
    "EscapedHashId": "dfd973b66cdc469d8ccd7fd852d2",
    "AutoidHash": "42237e3f92a1ebe977d028a388e8",
    "HashId": "155fd7873d9d39ca9786f5871bb9",
    "AutoidHashUnion": "398d905976e165ff5c02239707c6",
    "MemberIdUnion": "ba4c31725fbea61674216627a74d",
    "HashIdBytes": "c722d228acd616358ca09934f7f0",
    "HashIdBytesUnion": "6105ae80acbd7e045af8084b5787",
}
IDLC_C_COMPLETE_IDS = {
    "CharUnion": "37f273055c1d11aa5275e45ee8d9",
    "EscapedHashId": "5cc06cbc693eb5594942199e2dcb",
    "AutoidHash": "025cbc9f403d9e14a53b058b48fe",
    "HashId": "6dcc04a88fec76c6bbbabf10adb7",
    "AutoidHashUnion": "05bca868e3ab7987f3ff55ce92a7",
    "MemberIdUnion": "01961c87612bf1cb17fdc759fe09",
    "HashIdBytes": "b2d726911346cfb3942ff29d08ca",
    "HashIdBytesUnion": "ec816a031d0ec74ec0b04609f343",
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

    type_info = {name: XTBuilder.process_type(getattr(module, name))[0] for name in IDLC_C_MINIMAL_IDS}
    assert {
        name: bytes(ti.minimal.typeid_with_size.type_id.value).hex() for name, ti in type_info.items()
    } == IDLC_C_MINIMAL_IDS
    assert {
        name: bytes(type_info[name].complete.typeid_with_size.type_id.value).hex() for name in IDLC_C_COMPLETE_IDS
    } == IDLC_C_COMPLETE_IDS

    # Strings and characters have to be escaped in the generated Python source
    assert module.ESCAPED == "a\"b\\c\n\x01'd"
    assert (module.QUOTE, module.BACKSLASH, module.HIGH) == ("'", "\\", "\xe9")
    assert module.CharUnion(quote=1).discriminator == "'"
    assert module.CharUnion(backslash=1).discriminator == "\\"
    assert module.CharUnion(high=1).discriminator == "\xe9"

    # IDL strings may contain bytes that are not valid UTF-8
    assert module.NOT_UTF8.encode("utf-8", "surrogateescape") == b"\xe9 \xc3\xa9 \xed\xa0\x80"
    assert module.NOT_UTF8 == "\udce9 \xe9 \udced\udca0\udc80"
