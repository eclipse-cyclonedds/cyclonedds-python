"""
An IDL char is a single ISO 8859-1 byte, in Python it is a string of one character.
"""

from dataclasses import dataclass
import random

import pytest

import cyclonedds.internal
from cyclonedds.domain import DomainParticipant
from cyclonedds.dynamic import get_types_for_typeid
from cyclonedds.idl import IdlStruct, IdlUnion
from cyclonedds.idl import annotations as annotate
from cyclonedds.idl.types import case, char, default, int32
from cyclonedds.pub import DataWriter
from cyclonedds.sub import DataReader
from cyclonedds.topic import Topic
from cyclonedds.util import duration


@annotate.final
class CharUnion(IdlUnion, discriminator=char):
    a: case["a", int32]
    b: case["\xe9", str]


@annotate.final
class AsciiUnion(IdlUnion, discriminator=char):
    a: case[[chr(i) for i in range(128)], int32]
    b: default[str]


@pytest.mark.parametrize("use_version_2", [False, True])
def test_char_is_unsigned_byte(use_version_2):
    @dataclass
    class CharStruct(IdlStruct):
        c: char

    for c in ("\0", "a", "\x7f", "\x80", "\xe9", "\xff"):
        data = CharStruct(c).serialize(use_version_2=use_version_2)
        assert data[4] == ord(c)
        assert CharStruct.deserialize(data) == CharStruct(c)


def test_char_union_default_discriminator_is_not_a_label():
    class CharDefaultUnion(IdlUnion, discriminator=char):
        a: case[["\0", "\x01"], int32]
        b: default[int32]

    sample = CharDefaultUnion(b=1)
    assert CharDefaultUnion.deserialize(sample.serialize()).b == 1


def test_char_union_default_discriminator_above_ascii():
    sample = AsciiUnion(b="x")
    assert sample.serialize()[4] == 0x80
    assert AsciiUnion.deserialize(sample.serialize()).b == "x"


@pytest.mark.skipif(not cyclonedds.internal.feature_type_discovery, reason="type discovery is disabled")
@pytest.mark.parametrize("union", [CharUnion, AsciiUnion])
def test_char_union_from_type_object(union):
    dp = DomainParticipant(0)
    tp = Topic(dp, f"CharUnion{random.randint(1000000, 9999999)}", union)
    dr = DataReader(dp, tp)

    type_id = union.__idl__.get_type_id()
    datatype, _ = get_types_for_typeid(dp, type_id, duration(seconds=1))
    assert datatype.__idl__.get_type_id() == type_id

    dw = DataWriter(dp, Topic(dp, tp.name, datatype))
    dw.write(datatype(b="x"))
    assert dr.take_next().b == "x"
